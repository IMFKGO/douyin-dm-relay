# -*- coding: utf-8 -*-
"""主流程：扫描私信气泡 → 判定新分享 → 下载转码 → 交给发送端。

流程对照（`--new` 模式）
-----------------------
1. 逐气泡滚动 + 点击，拦详情接口拿权威数据
2. 用 `seen`（modal_id）+ `sent-hash`（内容哈希）双层去重
3. 用「气泡指纹增量」过滤抖音对未读私信的重复提醒
4. 按气泡 y 坐标排序（越大越靠下 = 越近分享）
5. 下载 → 转码 → 发 → 写去重状态
"""
from __future__ import annotations

import random
import re
import time
from pathlib import Path

from . import fetch as F
from . import output as O
from .config import Config
from .log import log


def _on_detail_factory(store: dict):
    """详情接口回调：拿到这条 aweme_id 的权威 desc / 类型 / 原图 / 播放地址。"""

    def _on_detail(r):
        u = r.url
        if ("/aweme/v1/web/multi/aweme/detail/" not in u
                and "/aweme/v1/web/aweme/detail/" not in u):
            return
        try:
            d = r.json()
        except Exception:  # noqa: BLE001
            return
        arr = list(d.get("aweme_details") or [])
        if d.get("aweme_detail"):
            arr.append(d["aweme_detail"])
        for a in arr:
            if not isinstance(a, dict):
                continue
            aid = str(a.get("aweme_id") or "")
            if not aid:
                continue
            imgs: list[dict] = []
            raw = (a.get("images") or a.get("image_list")
                   or a.get("original_images") or [])
            for im in raw:
                if not isinstance(im, dict):
                    continue
                urls = im.get("url_list") or []
                pick = next((x for x in urls if ".jpeg" in x or ".jpg" in x),
                            urls[0] if urls else "")
                if pick:
                    imgs.append({"img": pick, "clip": _img_clip(im)})
            video = a.get("video") or {}
            vid = ""
            for addr in (video.get("play_addr"), video.get("download_addr")):
                urls = (addr or {}).get("url_list") or []
                vid = next((x for x in urls
                            if "douyinvod" in x or "/video/tos/" in x),
                           urls[0] if urls else "")
                if vid:
                    break
            if not vid:
                for br in (video.get("bit_rate") or []):
                    urls = ((br.get("play_addr") or {}).get("url_list") or [])
                    if urls:
                        vid = urls[0]
                        break
            store[aid] = {
                "desc": str(a.get("desc") or "").strip(),
                "type": int(a.get("aweme_type") or 0),
                "images": imgs,
                "vid": vid,
            }

    return _on_detail


def _img_clip(im: dict) -> str:
    """实况照片/图文里，一张图对应的短视频直链。"""
    for key in ("video", "live_photo", "video_info", "clip"):
        v = im.get(key)
        if isinstance(v, str) and v.startswith("http"):
            return v
        if isinstance(v, dict):
            for ak in ("play_addr", "play_addr_h264", "download_addr"):
                urls = ((v.get(ak) or {}).get("url_list") or [])
                if urls:
                    return urls[0]
            urls = v.get("url_list") or []
            if urls:
                return urls[0]
    for key in ("video_url", "live_photo_url", "clip_url"):
        v = im.get(key)
        if isinstance(v, str) and v.startswith("http"):
            return v
    return ""


def _materialize(cfg: Config, c: dict, k: int, stamp: str, request_ctx,
                 diag: list[str], hashes: dict[str, float],
                 now: float) -> dict | None:
    """把一个候选下载/转码成可发项。失败返回 None 并把原因写进 diag。"""
    out_dir = cfg.out_dir
    # ── 图集 ──
    if c["kind"] == "album" and c["pics"]:
        h = F.album_hash(c)
        if F.dup_hit(h, hashes, now, cfg.dedupe_window):
            diag.append(f"album {c['key']}: 内容已发过（{h[:8]}）")
            return {"dup": True, "kind": "album", "key": c["key"],
                    "hash": h, "title": c["title"]}
        paths: list[str] = []
        clips = c.get("clips") or {}
        for j, u in enumerate(c["pics"][:9], 1):
            clip = clips.get(F.pic_uri(u))
            if clip:
                # 实况照片：这一张是短视频 → 转 GIF，按图发
                vp = out_dir / f"{stamp}-{k}-p{j}.mp4"
                gif = out_dir / f"{stamp}-{k}-p{j}.gif"
                ok, note = F.download(clip, vp, min_bytes=20 * 1024,
                                      request_ctx=request_ctx)
                if ok:
                    ok, note = F.video_to_gif(cfg, vp, gif)
                vp.unlink(missing_ok=True)
                if ok:
                    paths.append(str(gif))
                else:
                    diag.append(f"album {c['key']} p{j} gif: {note}")
                continue
            dst = out_dir / f"{stamp}-{k}-p{j}.jpg"
            ok, note = F.download(u, dst, min_bytes=8 * 1024,
                                  request_ctx=request_ctx)
            if ok:
                paths.append(str(dst))
            else:
                diag.append(f"album {c['key']} p{j}: {note}")
        if paths:
            return {"kind": "album", "paths": paths, "images": paths,
                    "count": len(paths), "title": c["title"],
                    "key": c["key"], "hash": h}
        return None
    # ── 视频 ──
    if c["vid"]:
        vp = out_dir / f"{stamp}-{k}.video.mp4"
        ap = out_dir / f"{stamp}-{k}.audio.mp4"
        ok, note = F.download(c["vid"], vp, min_bytes=100 * 1024,
                              request_ctx=request_ctx)
        if not ok:
            diag.append(f"video {c['key']}: 下载失败 {note}")
            return None
        # 哈希认源文件：以后改转码参数也照样认得出同一条内容
        h = F.file_sha1(vp)
        if F.dup_hit(h, hashes, now, cfg.dedupe_window):
            diag.append(f"video {c['key']}: 内容已发过（{h[:8]}）")
            vp.unlink(missing_ok=True)
            return {"dup": True, "kind": "video", "key": c["key"],
                    "hash": h, "title": c["title"]}
        out = out_dir / f"{stamp}-{k}-qq.mp4"
        has_audio = bool(c["aud"]) and F.download(
            c["aud"], ap, min_bytes=50 * 1024, request_ctx=request_ctx)[0]
        ok, note = F.transcode(cfg, vp, out, ap if has_audio else None)
        vp.unlink(missing_ok=True)
        ap.unlink(missing_ok=True)
        if not ok:
            # ffmpeg 不可用/失败时退到原文件，至少别把内容丢了
            if not F.find_ffmpeg(cfg) and c["vid"]:
                log.warn("无 ffmpeg，直接发原文件（可能较大）")
                out = out_dir / f"{stamp}-{k}-raw.mp4"
                ok2, note2 = F.download(c["vid"], out, min_bytes=100 * 1024,
                                        request_ctx=request_ctx)
                if not ok2:
                    diag.append(f"video {c['key']}: 转码失败且回退失败 {note2}")
                    return None
            else:
                diag.append(f"video {c['key']}: 转码失败 {note}")
                out.unlink(missing_ok=True)
                return None
        return {"kind": "video", "path": str(out),
                "size_mb": round(out.stat().st_size / 1048576, 1),
                "title": c["title"], "key": c["key"], "hash": h}
    diag.append(f"{c['key']}: 无图无视频（kind={c['kind']} "
                f"pics={len(c.get('pics') or [])} vid={bool(c.get('vid'))}）丢弃")
    return None


def fetch_new(cfg: Config, page, request_ctx=None, *,
              max_items: int | None = None, probe: bool = False,
              scan_limit: int | None = None) -> dict:
    """扫聊天里未处理过的分享，下载转码后返回可发项（不负责发送）。"""
    max_items = max_items or cfg.max_per_fetch
    scan_limit = scan_limit or cfg.scan_limit
    msgs = page.locator(cfg.sel_msg_item)
    n = msgs.count()
    if not n:
        return {"ok": False, "error": "聊天里没有消息气泡"}

    cands: list[dict] = []
    diag: list[str] = []
    key_counts: dict = {}
    scan_state = F.load_chat_state(cfg)
    dead_now: dict = dict(scan_state.get("dead") or {})
    detail_map: dict[str, dict] = {}

    on_detail = _on_detail_factory(detail_map)
    page.on("response", on_detail)
    # 从 DOM 尾部取最近 scan_limit 个气泡。DOM 顺序 = 聊天从上到下 = 旧→新，
    # 从头取会永远只看最老的一批，底部的新分享扫不到。
    start = max(0, n - min(max(1, scan_limit), n))
    for idx in range(start, n):
        media: list[str] = []
        pics: list[str] = []

        def _on_req(r, mv=media, pc=pics):
            u = r.url
            if "douyinvod" in u or "media-video" in u or "media-audio" in u:
                mv.append(u)
            elif "douyinpic" in u and "~tplv" in u:
                pc.append(u)

        F.close_modal(page, cfg)
        # 等残留弹窗真正关掉：URL 里还有 modal_id 时点气泡会被遮罩吞掉
        for _ in range(6):
            if not F.modal_id(page):
                break
            F.close_modal(page, cfg)
            page.wait_for_timeout(random.randint(400, 700))
        page.on("request", _on_req)
        try:
            # 没有 <img> 也没有 video-desc 的气泡是纯文本，点了也不会有弹窗
            try:
                looks_like_card = msgs.nth(idx).evaluate(
                    "(e, sel) => !!(e.querySelector('img') || e.querySelector(sel))",
                    cfg.sel_video_desc)
            except Exception:  # noqa: BLE001
                looks_like_card = True
            if not looks_like_card:
                diag.append(f"#{idx}: 纯文本气泡，跳过")
                continue
            # 滚进视口中心：虚拟列表会就地渲染，否则点了等于没点
            try:
                msgs.nth(idx).evaluate(
                    "e => e.scrollIntoView({block:'center', behavior:'instant'})")
                page.wait_for_timeout(random.randint(300, 600))
            except Exception:  # noqa: BLE001
                pass
            # 三种点法轮试：单一点击常被残留遮罩吞掉
            mid = ""
            el = msgs.nth(idx)
            for how in ("locator", "coords", "js"):
                try:
                    if how == "locator":
                        el.click(timeout=8000)
                    elif how == "coords":
                        bb = el.bounding_box() or {}
                        if bb.get("x") is None:
                            continue
                        page.mouse.click(bb["x"] + bb["width"] / 2,
                                         bb["y"] + bb["height"] / 2)
                    else:
                        el.evaluate("e => e.click()")
                except Exception as exc:  # noqa: BLE001
                    diag.append(f"#{idx} click-{how}: {type(exc).__name__}")
                    continue
                mid = F.wait_new_modal(page, 5000)
                if mid:
                    break
                F.close_modal(page, cfg)
                page.wait_for_timeout(random.randint(300, 600))
            if not mid:
                # 点不开的气泡（表情/贴纸卡）按文本指纹记忆 3 天，不再每轮重试
                fp = ""
                try:
                    import hashlib
                    fp = hashlib.md5(
                        (el.inner_text() or "").strip()[:60].encode("utf-8")
                    ).hexdigest()
                except Exception:  # noqa: BLE001
                    pass
                known = bool(fp) and fp in (scan_state.get("dead") or {})
                if fp and not known:
                    dead_now[fp] = time.time()
                diag.append(f"#{idx}: 点不开"
                            f"（{'已知，不计漏取' if known else '计漏取'}）")
                continue
            F.pause_autoplay(page)      # 立刻掐连播，否则 modal_id 会被改写
            page.wait_for_timeout(random.randint(2500, 4500))
            if not media and not pics:
                try:
                    page.mouse.click(cfg.fallback_click_x, cfg.fallback_click_y)
                    page.wait_for_timeout(random.randint(2500, 4500))
                except Exception:  # noqa: BLE001
                    pass
            F.pause_autoplay(page)
            drift = F.modal_id(page)
            if drift and drift != mid:
                diag.append(f"#{idx} mid={mid}: 连播漂到 {drift}，已锁定原 id")
            key_counts[mid] = key_counts.get(mid, 0) + 1
            for _ in range(10):        # 等详情接口
                if mid in detail_map:
                    break
                page.wait_for_timeout(400)
            meta = detail_map.get(mid) or {}
            vid = str(meta.get("vid") or "")
            if not vid:
                vid = next((u for u in media
                            if "/video/tos/" in u or "media-video" in u), "")
            if not vid:
                vid = next((u for u in media
                            if "douyinvod" in u and "/audio/" not in u
                            and "media-audio" not in u), "")
            aud = "" if meta.get("vid") else next(
                (u for u in media if "/audio/" in u or "media-audio" in u), "")
            info = F.modal_info(page, cfg)
            dom_urls = F.dedupe_pics(list(info.get("pics") or []))
            net_pics = F.dedupe_pics(pics)
            if dom_urls:
                by_uri = {F.pic_uri(u): u for u in net_pics}
                ordered, seen_uri = [], set()
                for u in dom_urls:
                    uri = F.pic_uri(u)
                    if uri in seen_uri:
                        continue
                    seen_uri.add(uri)
                    ordered.append(by_uri.get(uri, u))
                for u in net_pics:
                    if F.pic_uri(u) not in seen_uri:
                        ordered.append(u)
                pics_final = ordered
            else:
                pics_final = net_pics
            # 详情接口的 images 是原图，比弹窗封面/聊天卡片都可靠
            api_urls: list[str] = []
            clips: dict[str, str] = {}
            for x in (meta.get("images") or []):
                if isinstance(x, str):
                    api_urls.append(x)
                elif isinstance(x, dict) and x.get("img"):
                    api_urls.append(x["img"])
                    if x.get("clip"):
                        clips[F.pic_uri(x["img"])] = x["clip"]
            api_urls = F.dedupe_pics(api_urls)
            if api_urls:
                pics_final = api_urls
            desc = str(meta.get("desc") or info.get("desc") or "")
            first_line = (desc or "").split("\n")[0].strip()
            title = F.clean_title(first_line or desc)
            # 判定类型：接口 type=68 或带多图 → 图集；有播放器+视频流 → 视频
            is_album = int(meta.get("type") or 0) == 68 or len(api_urls) >= 2
            if is_album:
                kind = "album"
            elif meta and int(meta.get("type") or 0) == 0:
                kind = "video" if vid else ""
            elif info.get("hasVideo") and vid:
                kind = "video"
            elif len(pics_final) >= 2 or (len(pics_final) == 1 and not vid):
                kind = "album"
            else:
                kind = "video" if vid else ""
            if not kind:
                diag.append(f"#{idx} mid={mid}: 无可用内容")
                continue
            bb = msgs.nth(idx).bounding_box() or {}
            cands.append({"id": int(mid), "idx": idx, "kind": kind,
                          "vid": vid, "aud": aud, "pics": pics_final,
                          "clips": clips, "title": title,
                          # Playwright bounding_box 的键是 y（不是 top）
                          "y": float(bb.get("y") or 0), "key": mid})
        except Exception as exc:  # noqa: BLE001
            diag.append(f"#{idx}: {type(exc).__name__}")
        finally:
            try:
                page.remove_listener("request", _on_req)
            except Exception:  # noqa: BLE001
                pass
    try:
        # 必须删注册时那个函数对象；新建一个 factory({}) 是另一个对象，删不掉
        page.remove_listener("response", on_detail)
    except Exception:  # noqa: BLE001
        pass

    # 逐气泡滚动会改变视口坐标 → 排序前统一重测 y
    try:
        ys = page.evaluate(
            "(sel) => Array.from(document.querySelectorAll(sel))"
            ".map(e => e.getBoundingClientRect().top)", cfg.sel_msg_item)
        for c in cands:
            i = c["idx"]
            if isinstance(ys, list) and i < len(ys):
                c["y"] = float(ys[i])
    except Exception:  # noqa: BLE001
        pass

    missed = sum(1 for d in diag if "计漏取" in d)

    if probe:
        # probe 是只读诊断：绝不写 chat_state。写了会把 counts 推进到当前值，
        # 下一轮 --once 判定「没有增量」→ 这批内容永远发不出去。
        return {"ok": True, "missed": missed, "probe": [
            {"idx": c["idx"], "key": c["key"], "kind": c["kind"],
             "title": c["title"], "pics": len(c["pics"]),
             "vid": bool(c["vid"]), "y": c["y"]} for c in cands], "diag": diag}

    if not cands:
        F.save_chat_state(cfg, key_counts, dead_now)
        return {"ok": False, "error": "前几条点开都没拿到可发内容",
                "missed": missed, "diag": diag}

    # 同一 modal_id 只留信息最全的一条
    by_mid: dict[str, dict] = {}
    for c in cands:
        old = by_mid.get(c["key"])
        if old is None or len(c["pics"]) > len(old["pics"]):
            by_mid[c["key"]] = c
    cands = list(by_mid.values())

    seen = F.load_seen(cfg)
    now = time.time()
    prev_counts = scan_state.get("counts") or {}

    if not cfg.chat_state_file.exists():
        F.save_chat_state(cfg, key_counts, dead_now)
        diag.append("首次扫描：只建立气泡基线，不发送存量分享")
        return {"ok": True, "skip": "首次建立气泡基线", "count": 0,
                "missed": missed, "diag": diag}

    fresh = [c for c in cands if c["key"] and (
        c["key"] not in seen
        or (cfg.dedupe_window > 0
            and now - seen[c["key"]] > cfg.dedupe_window))]
    dropped = [c for c in fresh
               if not F.bubble_is_increment(c["key"], key_counts, prev_counts)]
    if dropped:
        fresh = [c for c in fresh
                 if F.bubble_is_increment(c["key"], key_counts, prev_counts)]
        diag.append(f"气泡无增量 {len(dropped)} 条（重复提醒），跳过不重发")

    # 全零 y（bounding_box 失败）时退回 DOM 序，否则「最新」会退化成最旧
    if fresh and all(float(c.get("y") or 0) == 0 for c in fresh):
        for c in fresh:
            c["y"] = float(c.get("idx") or 0)
        diag.append("y 全为 0，退回 DOM 序排序")
    fresh.sort(key=lambda c: c.get("y", 0), reverse=True)
    if not fresh:
        F.save_chat_state(cfg, key_counts, dead_now)
        return {"ok": True, "skip": "没有新内容", "count": 0,
                "missed": missed, "diag": diag}

    to_send = sorted(fresh, key=lambda c: float(c.get("y") or 0),
                     reverse=True)[:max_items]
    backlog = fresh[len(to_send):]
    to_send.sort(key=lambda c: float(c.get("y") or 0))   # 同批发按旧→新
    if backlog:
        diag.append(f"跳过积压 {len(backlog)} 条")

    cfg.out_dir.mkdir(parents=True, exist_ok=True)
    # 秒级精度不够：同一秒内连续取件会让文件名撞车，后一次覆盖前一次的文件，
    # pending 里还引用着旧路径时会补发出错内容。加毫秒后缀。
    stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{int(time.time() * 1000) % 1000:03d}"
    hashes = F.load_hashes(cfg)
    items: list[dict] = []
    dups: list[dict] = []
    failed: set[str] = set()
    for k, c in enumerate(to_send, 1):
        it = _materialize(cfg, c, k, stamp, request_ctx, diag, hashes, now)
        if not it:
            if c.get("key"):
                failed.add(str(c["key"]))
            continue
        (dups if it.get("dup") else items).append(it)

    # 只把「本轮真正处理完」的写 seen：成功产出的 items + 内容哈希重复的 dups。
    # 下载/转码失败的不写（下次重试）；超出 max_per_fetch 的积压不写（下轮补发）。
    # 早期版本这里遍历 fresh 把积压一并标记已读，等于静默丢内容。
    handled = {str(i["key"]) for i in items + dups if i.get("key")}
    all_keys = {k: now for k in handled}
    F.save_seen(cfg, {**seen, **all_keys})
    # chat_state 的 counts 也要「只推进已处理项」。否则积压 key 被记成当前值，
    # 下一轮 bubble_is_increment 判定 cur==prev（无增量）→ 照样补发不出来。
    unhandled = ({str(c["key"]) for c in to_send + backlog if c.get("key")}
                 - handled)
    counts_out = dict(key_counts)
    for k in unhandled:
        if k in prev_counts:
            counts_out[k] = prev_counts[k]     # 沿用旧值，下轮仍是增量
        else:
            counts_out.pop(k, None)            # 上轮没有 → 下轮 cur>prev(0)
    new_hashes = dict(hashes)
    for i in items:
        if i.get("hash"):
            new_hashes[i["hash"]] = now
    for i in dups:
        if i.get("hash"):
            new_hashes.setdefault(i["hash"], now)
    F.save_hashes(cfg, new_hashes)

    if not items:
        if dups:
            F.save_chat_state(cfg, counts_out, dead_now)
            return {"ok": True, "skip": f"内容已发过（{len(dups)} 条哈希重复）",
                    "count": 0, "missed": missed, "diag": diag}
        return {"ok": False, "error": "下载/转码失败",
                "missed": missed, "diag": diag}

    F.save_chat_state(cfg, counts_out, dead_now)
    return {"ok": True, "items": items, "count": len(items), "at": stamp,
            "cands": len(cands), "skipped_backlog": len(backlog),
            "dup": len(dups), "missed": missed, "diag": diag}

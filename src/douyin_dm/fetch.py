# -*- coding: utf-8 -*-
"""抖音私信取件：打开网页版私信，点开分享气泡，解析出视频/图集。

本模块只负责「拿到候选 + 下载 + 转码」，不负责发送。

从生产脚本迁移时保留的关键经验（每条都对应一次真实故障）
------------------------------------------------------
1. **必须 headless=False**：无头会被抖音识别并弹验证码，只能有窗口 + 窗口移到屏幕外。
2. **三种点法轮试**（locator / 坐标 / JS）：单一点击常被残留遮罩吞掉，
   导致「点开了但拿到上一条」。
3. **一打开弹窗就 `_pause_autoplay`**：否则视频播完自动切推荐流，
   URL 里的 modal_id 被改写 → 去重失效 → 同一条反复发。
4. **权威数据以详情接口为准**：`/aweme/v1/web/multi/aweme/detail/` 给出
   这条 aweme_id 的 desc / aweme_type / images / play_addr。
   网络拦截与 DOM 只做兜底，因为它们可能混进推荐流的内容。
5. **两层去重**：modal_id + 内容哈希。弹窗连播会改 id，光靠 id 拦不住。
6. **气泡指纹增量**：抖音会对未读私信反复提醒，通知签名反复变；
   只把「比上轮多出来的气泡」当新分享，否则老分享会被反复重发。
7. **排序按气泡的 y 坐标**：雪花 ID 是发布时间，老视频今天转发 ID 依然很小；
   聊天里的位置才反映「什么时候分享的」。
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from .config import Config, find_ffmpeg
from .log import log

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# 反自动化检测（抖音会看 navigator.webdriver）
STEALTH = """
Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
Object.defineProperty(navigator, 'languages', {get: () => ['zh-CN', 'zh']});
Object.defineProperty(navigator, 'plugins', {get: () => [1, 2, 3, 4, 5]});
window.chrome = window.chrome || {runtime: {}};
"""

MSG_SELECTOR = '[data-e2e="msg-item-content"]'


# ── 浏览器上下文 ────────────────────────────────────────────────
def make_context(p, cfg: Config):
    """有头 + 窗口移出屏幕。headless 会被风控，见模块文档第 1 条。"""
    args = [
        "--disable-blink-features=AutomationControlled",
        "--autoplay-policy=no-user-gesture-required",
        "--disable-features=IsolateOrigins,site-per-process",
    ]
    if not cfg.headless:
        args.append("--window-position=-2400,-2400")
    ctx = p.chromium.launch_persistent_context(
        str(cfg.profile_dir),
        headless=cfg.headless,
        viewport={"width": 1280, "height": 900},
        locale="zh-CN",
        timezone_id="Asia/Shanghai",
        args=args,
    )
    try:
        ctx.add_init_script(STEALTH)
    except Exception:  # noqa: BLE001
        pass
    return ctx


# ── 会话列表（给用户填配置用）──────────────────────────────────
def list_conversations(page, cfg: Config) -> list[str]:
    """列出私信抽屉里可见的会话名，帮用户填 `douyin.conversations`。"""
    try:
        page.get_by_text(cfg.ui_text_message, exact=True).first.click(timeout=8000)
    except Exception:  # noqa: BLE001
        return []
    page.wait_for_timeout(random.randint(3000, 5000))
    try:
        names = page.evaluate(
            f"""() => Array.from(document.querySelectorAll('{cfg.sel_conversation}'))
                .map(e => (e.innerText || '').split('\\n')[0].trim())
                .filter(Boolean)""")
        if names:
            return [str(x) for x in names][:50]
    except Exception:  # noqa: BLE001
        pass
    # 兜底：抓抽屉里较长的文本节点
    try:
        txt = page.evaluate(
            """() => Array.from(document.querySelectorAll('div,span'))
                .filter(e => e.children.length === 0)
                .map(e => (e.innerText || '').trim())
                .filter(t => t.length >= 2 && t.length <= 20)""")
        seen, out = set(), []
        for t in (txt or []):
            if t not in seen:
                seen.add(t)
                out.append(t)
        return out[:60]
    except Exception:  # noqa: BLE001
        return []


def open_chat(page, cfg: Config) -> bool:
    """打开消息抽屉并进入会话。必须看到气泡才算成功。"""
    if not cfg.conversations:
        log.warn("未配置会话名，无法进入私信")
        return False
    for attempt in range(3):
        try:
            page.goto("https://www.douyin.com/", wait_until="domcontentloaded",
                      timeout=60000)
        except Exception:  # noqa: BLE001
            continue
        page.wait_for_timeout(6000 + attempt * 2000 + random.randint(0, 1500))
        if "验证码" in (page.title() or "") or "captcha" in (page.url or "").lower():
            log.warn("遇到验证码：需要人工在浏览器窗口里过验证（窗口在屏幕外 -2400,-2400）")
            return False
        try:
            page.get_by_text(cfg.ui_text_message, exact=True).first.click(timeout=8000)
        except Exception:  # noqa: BLE001
            continue
        page.wait_for_timeout(random.randint(6000, 8500))
        for name in cfg.conversations:
            try:
                page.get_by_text(name).first.click(timeout=6000)
            except Exception:  # noqa: BLE001
                continue
            page.wait_for_timeout(random.randint(7000, 9500))
            # 用配置里的选择器判定「是否真的进了会话」；写死常量会让改版后
            # 用户改 config.json 也救不回来。
            if page.locator(cfg.sel_msg_item).count() > 0:
                log.info("已进入会话：%s", name)
                return True
            shot = cfg.out_dir / f"fail-{attempt}.png"
            try:
                page.screenshot(path=str(shot))
                log.warn("会话 %s 没有气泡，截图 %s", name, shot)
            except Exception:  # noqa: BLE001
                pass
    return False


# ── 弹窗工具 ────────────────────────────────────────────────────
def modal_id(page) -> str:
    """从 URL 取当前弹窗的作品 ID（雪花 ID 17-20 位）。"""
    url = page.url or ""
    m = re.search(r"(?:modal_id=|/video/|/note/)(\d{17,20})", url)
    return m.group(1) if m else ""


def close_modal(page, cfg: Config | None = None) -> None:
    """关掉弹窗。不关的话下一次点击会点到遮罩，读到上一条的标题/图。"""
    if not modal_id(page):
        return
    raw = (cfg.sel_close_btn if cfg else
           '[data-e2e="video-detail-close"], [data-e2e="close"], '
           '[aria-label="关闭"], [aria-label="close"]')
    for sel in [x.strip() for x in raw.split(",") if x.strip()]:
        try:
            el = page.query_selector(sel)
            if el and el.is_visible():
                el.click(timeout=2000)
                page.wait_for_timeout(random.randint(300, 600))
                return
        except Exception:  # noqa: BLE001
            pass
    try:
        page.keyboard.press("Escape")
        page.wait_for_timeout(random.randint(300, 600))
    except Exception:  # noqa: BLE001
        pass


def wait_new_modal(page, timeout_ms: int = 9000) -> str:
    """等弹窗打开并返回 id。调用前已确保旧弹窗关净，所以任何 id 都属于刚点的那条。"""
    waited = 0
    while waited < timeout_ms:
        mid = modal_id(page)
        if mid:
            return mid
        page.wait_for_timeout(400)
        waited += 400
    return ""


def pause_autoplay(page) -> None:
    """掐掉自动连播。见模块文档第 3 条——这是去重失效的头号元凶。"""
    try:
        page.evaluate(
            "() => document.querySelectorAll('video').forEach(v => {"
            " v.autoplay = false; v.loop = true;"
            " try { v.pause(); } catch (e) {} })")
    except Exception:  # noqa: BLE001
        pass


def modal_info(page, cfg: Config | None = None) -> dict:
    """读弹窗自己的标题与大图（只在弹窗作用域内找）。

    聊天列表里的分享卡片也有 `[data-e2e="video-desc"]` 且排在弹窗前面，
    直接用 querySelector 会拿到卡片文案（张冠李戴）。这里取页面上最靠下的
    那个 desc，再向上找「不含聊天列表」的最高祖先当作用域。
    """
    msg_sel = (cfg.sel_msg_item if cfg else MSG_SELECTOR)
    js = r"""() => {
      const MSG_SEL = arguments[0];
      const out = {desc: '', pics: [], hasVideo: false};
      const visible = (el) => {
        const r = el.getBoundingClientRect();
        const s = getComputedStyle(el);
        return r.width > 0 && r.height > 0 && s.display !== 'none'
            && s.visibility !== 'hidden' && r.bottom > 0 && r.top < innerHeight + 300;
      };
      const ds = Array.from(document.querySelectorAll(arguments[1]))
        .filter(visible);
      if (!ds.length) return out;
      ds.sort((a, b) => b.getBoundingClientRect().top - a.getBoundingClientRect().top);
      const descEl = ds[0];
      out.desc = (descEl.innerText || '').trim();
      let scope = descEl, p = descEl.parentElement;
      for (let i = 0; i < 12 && p; i++) {
        if (p.querySelector(MSG_SEL)) break;
        scope = p;
        p = p.parentElement;
      }
      const abs = (u) => { try { return new URL(u, location.href).href; } catch (e) { return u; } };
      const bestSrc = (im) => {
        const set = im.getAttribute('srcset') || im.getAttribute('data-srcset') || '';
        if (set) {
          const cands = set.split(',').map(s => s.trim()).filter(Boolean).map(s => {
            const p = s.split(/\s+/);
            return {u: p[0], w: parseFloat(p[1]) || 0};
          });
          if (cands.length) { cands.sort((a, b) => b.w - a.w); return cands[0].u; }
        }
        return im.getAttribute('data-origin-src') || im.getAttribute('data-src')
            || im.currentSrc || im.src || '';
      };
      scope.querySelectorAll('img').forEach(im => {
        const src = abs(bestSrc(im));
        if (!src.includes('douyinpic')) return;
        if ((im.naturalWidth || 0) < 400 || (im.naturalHeight || 0) < 400) return;
        out.pics.push(src);
      });
      // 图文封面可能走 CSS background-image，没有 <img>
      scope.querySelectorAll('*').forEach(el => {
        const bg = getComputedStyle(el).backgroundImage || '';
        const m = bg.match(/url\(["']?(https?:\/\/[^"')]+)["']?\)/);
        if (!m) return;
        const src = abs(m[1]);
        if (!src.includes('douyinpic')) return;
        if ((el.offsetWidth || 0) < 400 || (el.offsetHeight || 0) < 400) return;
        out.pics.push(src);
      });
      out.hasVideo = Array.from(scope.querySelectorAll('video')).some(v => {
        const r = v.getBoundingClientRect();
        const s = getComputedStyle(v);
        return r.width >= 300 && r.height >= 300
            && s.display !== 'none' && s.visibility !== 'hidden';
      });
      return out;
    }"""
    try:
        return page.evaluate(js, msg_sel,
                             cfg.sel_video_desc if cfg else '[data-e2e="video-desc"]') \
            or {"desc": "", "pics": [], "hasVideo": False}
    except Exception:  # noqa: BLE001
        return {"desc": "", "pics": [], "hasVideo": False}


# ── 去重状态 ────────────────────────────────────────────────────
def _load_json(p: Path, default):
    try:
        d = json.loads(p.read_text("utf-8"))
        return d if isinstance(d, dict) else default
    except (OSError, ValueError):
        return default


def _atomic_write(p: Path, obj: Any) -> None:
    """原子写：进程被杀落在写一半会让去重状态整体清零 → 已发内容重发一轮。"""
    try:
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_text(json.dumps(obj, ensure_ascii=False), "utf-8")
        tmp.replace(p)
    except OSError:
        pass


def load_seen(cfg: Config) -> dict[str, float]:
    d = _load_json(cfg.seen_file, {})
    items = d.get("items") if isinstance(d.get("items"), dict) else d
    out: dict[str, float] = {}
    if isinstance(items, dict):
        for k, v in items.items():
            try:
                out[str(k)] = float(v)
            except (TypeError, ValueError):
                continue
    return out


def save_seen(cfg: Config, items: dict[str, float]) -> None:
    trimmed = dict(sorted(items.items(), key=lambda kv: kv[1])[-2000:])
    _atomic_write(cfg.seen_file, {"items": trimmed})


def load_hashes(cfg: Config) -> dict[str, float]:
    d = _load_json(cfg.hash_file, {})
    items = d.get("items") if isinstance(d.get("items"), dict) else {}
    out: dict[str, float] = {}
    if isinstance(items, dict):
        for k, v in items.items():
            try:
                out[str(k)] = float(v)
            except (TypeError, ValueError):
                continue
    return out


def save_hashes(cfg: Config, items: dict[str, float]) -> None:
    trimmed = dict(sorted(items.items(), key=lambda kv: kv[1])[-2000:])
    _atomic_write(cfg.hash_file, {"items": trimmed})


def load_chat_state(cfg: Config) -> dict:
    d = _load_json(cfg.chat_state_file, {})
    counts = d.get("counts") if isinstance(d.get("counts"), dict) else {}
    dead = d.get("dead") if isinstance(d.get("dead"), dict) else {}
    return {"counts": counts, "dead": dead}


def save_chat_state(cfg: Config, counts: dict, dead: dict) -> None:
    now = time.time()
    dead2 = {k: v for k, v in dead.items()
             if now - float(v) < 3 * 86400}          # 指纹 3 天过期
    dead2 = dict(sorted(dead2.items(), key=lambda kv: -kv[1])[:30])
    _atomic_write(cfg.chat_state_file,
                  {"at": now, "counts": counts, "dead": dead2})


def bubble_is_increment(key: str, cur: dict, prev: dict) -> bool:
    """这条气泡是不是比上轮多出来的。

    同一视频重新分享 = 同 key 新气泡 → 次数 +1 → 增量（应发）；
    抖音对未读私信的重复提醒 → 气泡没变 → 非增量（不该重发）。
    """
    return int(cur.get(str(key), 0)) > int(prev.get(str(key), 0))


def dup_hit(h: str, sent: dict[str, float], now: float,
            window: int) -> bool:
    if not h or h not in sent:
        return False
    if window <= 0:
        return True            # 窗口 0 = 见过就永不重发
    return now - sent[h] <= window


def file_sha1(p: Path) -> str:
    h = hashlib.sha1()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pic_uri(u: str) -> str:
    """图片归一化键：去掉 ~tplv 尺寸后缀与查询串。"""
    return re.sub(r"~tplv[^/]*$", "", (u or "").split("?")[0])


def album_hash(c: dict) -> str:
    uris = sorted({pic_uri(u) for u in (c.get("pics") or [])[:9]})
    return hashlib.sha1("\n".join(uris).encode("utf-8")).hexdigest()


def dedupe_pics(urls: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for u in urls:
        k = pic_uri(u)
        if k in seen:
            continue
        seen.add(k)
        out.append(u)
    return out


# ── 下载 / 转码 ─────────────────────────────────────────────────
def download(url: str, dst: Path, *, min_bytes: int = 8 * 1024,
             request_ctx=None) -> tuple[bool, str]:
    """下载媒体。优先走浏览器请求上下文（带 cookie，直链会 403）。"""
    note = ""
    data: bytes | None = None
    if request_ctx is not None:
        try:
            resp = request_ctx.get(url, timeout=120000,
                                   headers={"Referer": "https://www.douyin.com/",
                                            "User-Agent": UA})
            if resp.ok:
                data = resp.body()
            else:
                note = f"http {resp.status}"
        except Exception as exc:  # noqa: BLE001
            note = f"browser {type(exc).__name__}"
    if data is None:
        import urllib.request
        req = urllib.request.Request(url, headers={
            "User-Agent": UA, "Referer": "https://www.douyin.com/"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read()
        except Exception as exc:  # noqa: BLE001
            note = (note + " / " if note else "") + f"urllib {type(exc).__name__}"
    if not data:
        return False, note or "empty body"
    if len(data) < min_bytes:
        return False, f"too small {len(data)}B"
    try:
        dst.write_bytes(data)
    except OSError as exc:
        return False, f"write {type(exc).__name__}"
    return True, ""


def _run_ffmpeg(cfg: Config, args: list[str], out: Path,
                min_bytes: int = 30 * 1024) -> tuple[bool, str]:
    exe = find_ffmpeg(cfg)
    if not exe:
        return False, "ffmpeg not found"
    cmd = [exe, "-y", "-hide_banner", "-loglevel", "error", *args, str(out)]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=600)
        err = (p.stderr or "").strip().splitlines()
        ok = p.returncode == 0 and out.exists() and out.stat().st_size > min_bytes
        return ok, (err[-1][:160] if err else f"rc={p.returncode}")
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


def _video_filter(cfg: Config) -> str:
    h = int(cfg.video_height or 0)
    return f"scale=-2:'min({h},ih)'" if h > 0 else "scale=-2:ih"


def transcode(cfg: Config, src: Path, out: Path,
              audio: Path | None = None) -> tuple[bool, str]:
    """转码成兼容性好的 mp4（H.264 + AAC + faststart，QQ/微信都能直接播）。"""
    if not find_ffmpeg(cfg):
        return False, "ffmpeg not found"
    args: list[str] = []
    if audio is not None:
        args += ["-i", str(src), "-i", str(audio)]
    else:
        args += ["-i", str(src)]
    args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
             "-profile:v", "main", "-pix_fmt", "yuv420p",
             "-vf", _video_filter(cfg), "-r", "30",
             "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart"]
    return _run_ffmpeg(cfg, args, out)


def video_to_gif(cfg: Config, src: Path, dst: Path, *,
                 width: int = 480, fps: int = 12,
                 max_sec: float = 5.0) -> tuple[bool, str]:
    """实况照片/图文里的短视频 → GIF，按图片发出去。"""
    vf = (f"fps={fps},scale={width}:-1:flags=lanczos,"
          "split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse")
    ok, note = _run_ffmpeg(
        cfg, ["-t", str(max_sec), "-i", str(src), "-vf", vf, "-loop", "0"],
        dst, min_bytes=1024)
    if ok and dst.stat().st_size < 10 * 1024:
        dst.unlink(missing_ok=True)
        return False, "gif too small"
    return ok, note


def cleanup_cache(cfg: Config, protect_prefix: str = "") -> str:
    """缓存超上限就从最旧的删。protect_prefix 是本次新下载的前缀，绝不删。"""
    if cfg.cache_max_mb <= 0 or not cfg.out_dir.exists():
        return ""
    try:
        files = [p for p in cfg.out_dir.iterdir() if p.is_file()]
    except OSError:
        return ""
    total = sum(p.stat().st_size for p in files)
    limit = cfg.cache_max_mb * 1024 * 1024
    if total <= limit:
        return f"{total / 1048576:.0f}MB"
    removed = n = 0
    for p in sorted(files, key=lambda x: x.stat().st_mtime):
        if total <= limit:
            break
        if protect_prefix and p.name.startswith(protect_prefix):
            continue
        try:
            sz = p.stat().st_size
            p.unlink()
            total -= sz
            removed += sz
            n += 1
        except OSError:
            pass
    return f"清理 {n} 个 / {removed / 1048576:.0f}MB，剩 {total / 1048576:.0f}MB"


def clean_title(raw: str) -> str:
    """抖音标题清洗：去 #标签 与结尾的「 - 抖音」。"""
    t = str(raw or "")
    t = re.sub(r"-\s*抖音\s*$", "", t)
    t = re.sub(r"#[^\s#]+", "", t)
    t = re.sub(r"\s{2,}", " ", t).strip(" -—|")
    return t[:80]

# -*- coding: utf-8 -*-
"""发送端：把下载好的视频/图集发到目标会话。

三种后端
--------
- `astrbot`：走 AstrBot 的 HTTP API（`/api/v1/message/send`），最省事，
  适合已经用 AstrBot 的人。
- `webhook`：POST 到任意 URL，JSON 里带文件路径与标题。任何 bot 框架
  写个十几行就能接（OneBot / 企业微信机器人 / Telegram bot 都行）。
- `none`：只下载不发送，用来验证抓取是否正常。

发送失败一律写 pending（`data/pending.json`），下次跑的时候重试，
最多 `output.max_send_attempts` 次——QQ 掉线不会让内容丢掉。
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .config import Config
from .log import log


# ── pending 队列 ────────────────────────────────────────────────
def _pending_file(cfg: Config) -> Path:
    return cfg.out_dir / "pending.json"


def load_pending(cfg: Config) -> list[dict]:
    try:
        d = json.loads(_pending_file(cfg).read_text("utf-8"))
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def save_pending(cfg: Config, items: list[dict]) -> None:
    p = _pending_file(cfg)
    try:
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False), "utf-8")
        tmp.replace(p)
    except OSError:
        pass


def item_id(it: dict) -> str:
    """同一条内容在 pending 里的身份：优先内容哈希，其次路径。"""
    h = str(it.get("hash") or "")
    if h:
        return h
    p = str(it.get("path") or "")
    if p:
        return p
    paths = it.get("paths") or []
    return "|".join(str(x) for x in paths) if paths else str(it.get("key") or "")


def pending_fail(cfg: Config, *, kind: str, title: str, error: str,
                 key: str = "", hash_: str = "", path: str = "",
                 paths: list[str] | None = None) -> None:
    items = load_pending(cfg)
    ident = item_id({"hash": hash_, "path": path, "paths": paths or [],
                     "key": key})
    for x in items:
        if item_id(x) == ident:
            x["attempts"] = int(x.get("attempts") or 0) + 1
            x["lastError"] = str(error)[:200]
            x["lastTryAt"] = int(time.time())
            save_pending(cfg, items)
            log.warn("发送失败（第 %s 次）：%s", x["attempts"], str(error)[:120])
            return
    items.append({
        "kind": kind, "title": title, "key": key, "hash": hash_,
        "path": path, "paths": list(paths or []),
        "attempts": 1, "lastError": str(error)[:200],
        "firstFailedAt": int(time.time()), "lastTryAt": int(time.time()),
    })
    save_pending(cfg, items)
    log.warn("已挂起待重试：%s", str(error)[:120])


def _abandoned_file(cfg: Config) -> Path:
    return cfg.out_dir / "abandoned.json"


def pending_abandon(cfg: Config, items: list[dict]) -> None:
    """把放弃重试的条目归档，而不是无声删除（便于人工补发/排查）。"""
    if not items:
        return
    p = _abandoned_file(cfg)
    try:
        old = json.loads(p.read_text("utf-8"))
        if not isinstance(old, list):
            old = []
    except (OSError, ValueError):
        old = []
    merged = old + items
    try:
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(merged[-200:], ensure_ascii=False), "utf-8")
        tmp.replace(p)
    except OSError:
        pass


def pending_ok(cfg: Config, ident: str) -> None:
    items = load_pending(cfg)
    kept = [x for x in items if item_id(x) != ident]
    if len(kept) != len(items):
        save_pending(cfg, kept)


# ── 后端实现 ────────────────────────────────────────────────────
def _send_astrbot(cfg: Config, *, kind: str, title: str,
                  path: str = "", paths: list[str] | None = None) -> tuple[bool, str]:
    """AstrBot HTTP API。需要在 AstrBot 侧开启 API 并拿到 token。"""
    url = cfg.webhook_url or ""      # 复用 webhook_url 存 AstrBot 地址
    if not url:
        return False, "astrbot: 未配置 output.webhook_url（填 AstrBot 的 API 地址）"
    if not cfg.astrbot_group_id:
        return False, "astrbot: 未配置 output.astrbot_group_id"
    payload: dict[str, Any] = {
        "group_id": cfg.astrbot_group_id,
        "kind": kind,
        "title": title,
        "files": list(paths or ([path] if path else [])),
    }
    return _post_json(url, payload, cfg.webhook_token)


def _send_webhook(cfg: Config, *, kind: str, title: str,
                  path: str = "", paths: list[str] | None = None) -> tuple[bool, str]:
    """通用 webhook：POST JSON，文件以本地绝对路径给出。

    接收方约定（见 docs/WEBHOOK.md）：
        { "kind": "video"|"album", "title": str, "files": [abs_path, ...] }
    """
    if not cfg.webhook_url:
        return False, "webhook: 未配置 output.webhook_url"
    payload = {
        "kind": kind,
        "title": title,
        "files": list(paths or ([path] if path else [])),
        "source": "douyin-dm-relay",
    }
    return _post_json(cfg.webhook_url, payload, cfg.webhook_token)


def _post_json(url: str, payload: dict, token: str = "") -> tuple[bool, str]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json; charset=utf-8",
               "User-Agent": "douyin-dm-relay/1.0"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            if 200 <= r.status < 300:
                return True, ""
            return False, f"http {r.status}"
    except urllib.error.HTTPError as exc:
        return False, f"http {exc.code}"
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


def send_item(cfg: Config, it: dict) -> tuple[bool, str]:
    """按配置的后端发一条。返回 (ok, error)。"""
    kind = str(it.get("kind") or "video")
    title = str(it.get("title") or "")
    path = str(it.get("path") or "")
    paths = [str(x) for x in (it.get("paths") or it.get("images") or [])]

    if cfg.output_mode == "none":
        log.info("[dry-run] 不发送：%s %s", kind, title[:40])
        return True, ""
    if cfg.output_mode == "astrbot":
        return _send_astrbot(cfg, kind=kind, title=title, path=path, paths=paths)
    if cfg.output_mode == "webhook":
        return _send_webhook(cfg, kind=kind, title=title, path=path, paths=paths)
    return False, f"未知 output.mode: {cfg.output_mode}"


def flush_pending(cfg: Config) -> int:
    """重试挂起的条目，返回成功条数。

    达到 max_send_attempts 的条目移出 pending 并归档到 abandoned.json，
    否则队列只增不减、每轮重复打「放弃重试」告警。
    """
    items = load_pending(cfg)
    if not items:
        return 0
    limit = cfg.max_send_attempts
    exhausted = [it for it in items
                 if int(it.get("attempts") or 0) >= limit]
    if exhausted:
        for it in exhausted:
            log.error("放弃重试（已达 %s 次）：%s；已归档到 abandoned.json",
                      it.get("attempts"), str(it.get("title") or "")[:40])
        pending_abandon(cfg, exhausted)
        alive = [x for x in items if x not in exhausted]
        save_pending(cfg, alive)
        items = alive
    ok_n = 0
    for it in list(items):
        ok, err = send_item(cfg, it)
        if ok:
            pending_ok(cfg, item_id(it))
            ok_n += 1
            log.info("补发成功：%s", str(it.get("title") or "")[:40])
        else:
            pending_fail(cfg, kind=str(it.get("kind") or ""),
                         title=str(it.get("title") or ""), error=err,
                         key=str(it.get("key") or ""),
                         hash_=str(it.get("hash") or ""),
                         path=str(it.get("path") or ""),
                         paths=it.get("paths") or [])
    return ok_n

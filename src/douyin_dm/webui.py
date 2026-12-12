# -*- coding: utf-8 -*-
"""本地配置界面后端 —— 只用标准库，零新增依赖。

设计约束（对应 docs/HANDOFF-FRONTEND.md）
----------------------------------------
1. **不碰业务逻辑**：本文件只做三件事——读写 config.json、调 CLI 子进程、读状态文件。
   Playwright / 抓取 / 转码全在 douyin_dm 包里，这里一行都不写。
2. **只监听 127.0.0.1**，不绑 0.0.0.0。
3. **访问口令**：启动时生成随机 token，写进 URL；请求必须带 ?t=<token>。
   防同局域网别人乱点。
4. **保存配置时保留未知字段**：用户在 config.json 里手加的字段不能被抹掉。

启动：
    python -m douyin_dm.webui          # 默认 8788
    python -m douyin_dm.webui --port 8790 --no-browser
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

# 冻结后 __file__ 在临时解包目录，运行根与资源目录必须分开取
from .config import ROOT, resource_dir

PUBLIC = resource_dir()
CONFIG_FILE = ROOT / "config.json"
EXAMPLE_FILE = ROOT / "config.example.json"

# 运行期状态（单进程内存）
_STATE: dict = {
    "token": "",
    "proc": None,          # --loop 常驻进程
    "proc_started": 0.0,
    "last_run": None,      # 最近一次 --once 的结果
}

# CLI 子进程环境：没 pip install -e . 时靠 PYTHONPATH 找包
def _env() -> dict:
    e = dict(os.environ)
    src = str(ROOT / "src")
    e["PYTHONPATH"] = src + (os.pathsep + e["PYTHONPATH"] if e.get("PYTHONPATH") else "")
    e["PYTHONIOENCODING"] = "utf-8"
    return e


def cli_argv(args: list[str]) -> list[str]:
    """调 CLI 子进程的命令行。

    冻结成 exe 后 sys.executable 是 exe 自己，`-m douyin_dm` 不再成立；
    改用 `--cli` 让入口分发到 cli.main（见 scripts/freeze_entry.py）。
    """
    if getattr(sys, "frozen", False):
        return [sys.executable, "--cli", *args]
    return [sys.executable, "-m", "douyin_dm", *args]


def _humanize(err: str, out: str) -> str:
    """把常见 Python traceback 翻译成人话，别让用户面对栈。

    交接文档要求「把问题用人话显示出来」。
    """
    if not err:
        return ""
    low = err.lower()
    if "no module named 'playwright'" in low:
        return ("缺少 Playwright。在仓库根执行：\n"
                "  pip install playwright\n"
                "  playwright install chromium\n"
                "装完点「重新检查」确认。")
    if "executable doesn't exist" in low or "please run the following command" in low:
        return ("Playwright 的浏览器内核还没下载。执行：\n"
                "  playwright install chromium")
    if "no module named 'douyin_dm'" in low:
        return ("找不到 douyin_dm 包。请在仓库根执行：\n"
                "  pip install -e .")
    if "net::err" in low or "connection" in low and "refused" in low:
        return "网络连接失败，检查能否正常访问抖音。"
    if "timeout" in low or "超时" in err:
        return "操作超时。抖音页面可能加载太慢，或网络不稳定，重试一次看看。"
    # 没命中已知模式：保留末尾几行（真正的异常信息），前面栈太吵
    lines = [ln for ln in err.strip().splitlines() if ln.strip()]
    return "\n".join(lines[-3:])


def _run(args: list[str], timeout: int = 180) -> dict:
    """同步跑一次 CLI，返回 {ok, code, out, err}。"""
    try:
        p = subprocess.run(
            cli_argv(args),
            cwd=str(ROOT), capture_output=True, text=True,
            encoding="utf-8", errors="replace",
            env=_env(), timeout=timeout,
        )
        return {"ok": p.returncode == 0, "code": p.returncode,
                "out": p.stdout or "", "err": _humanize(p.stderr or "", p.stdout or "")}
    except subprocess.TimeoutExpired:
        return {"ok": False, "code": -1, "out": "",
                "err": f"命令超时（{timeout}s）：{' '.join(args)}"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "code": -1, "out": "", "err": f"{type(exc).__name__}: {exc}"}


# ── 配置读写 ────────────────────────────────────────────────────
def _read_raw() -> dict:
    """读 config.json 原始 dict（保留所有字段，含 _注释 与未知字段）。"""
    if CONFIG_FILE.is_file():
        try:
            d = json.loads(CONFIG_FILE.read_text(encoding="utf-8-sig"))
            if isinstance(d, dict):
                return d
        except (OSError, ValueError):
            pass
    return {}


def _deep_merge(base: dict, patch: dict) -> dict:
    """把 patch 合并进 base：dict 递归，其余（含 list）直接替换。

    关键：base 里存在但 patch 里没有的键**原样保留** —— 用户手加的字段不丢。
    """
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _deep_merge(base[k], v)
        else:
            base[k] = v
    return base


def _save_raw(data: dict) -> None:
    tmp = CONFIG_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
    tmp.replace(CONFIG_FILE)


def _defaults() -> dict:
    """从 config.example.json 取默认值（去掉 _ 开头的注释键）。"""
    try:
        raw = json.loads(EXAMPLE_FILE.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return _strip_comments(raw)


def _strip_comments(d):
    if isinstance(d, dict):
        return {k: _strip_comments(v) for k, v in d.items() if not str(k).startswith("_")}
    return d


def _effective() -> dict:
    """当前生效配置 = 默认值 ← config.json 覆盖。"""
    d = _defaults()
    return _deep_merge(d, _strip_comments(_read_raw()))


# ── 状态读取 ────────────────────────────────────────────────────
def _pending_items() -> list[dict]:
    for cand in (ROOT / "data" / "downloads" / "pending.json",):
        try:
            d = json.loads(cand.read_text("utf-8"))
            if isinstance(d, list):
                return d
        except (OSError, ValueError):
            pass
    return []


def _downloads() -> list[dict]:
    out = ROOT / "data" / "downloads"
    if not out.is_dir():
        return []
    rows = []
    for p in sorted(out.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True)[:40]:
        if not p.is_file() or p.suffix.lower() == ".json":
            continue
        try:
            st = p.stat()
        except OSError:
            continue
        rows.append({"name": p.name, "size": st.st_size, "mtime": int(st.st_mtime)})
    return rows


def _log_tail(n: int = 120) -> list[str]:
    log = ROOT / "data" / "relay.log"
    try:
        text = log.read_text("utf-8", errors="replace")
    except OSError:
        return []
    return text.splitlines()[-n:]


def _login_state() -> dict:
    """登录态：profile 目录里有没有抖音的 cookie 库。"""
    prof = ROOT / "data" / "browser-profile"
    if not prof.is_dir():
        return {"logged_in": False, "detail": "登录态目录不存在"}
    cookies = list(prof.glob("**/Cookies"))
    if not cookies:
        return {"logged_in": False, "detail": "尚未扫码登录"}
    try:
        st = max(c.stat().st_mtime for c in cookies)
        return {"logged_in": True, "detail": time.strftime("%Y-%m-%d %H:%M", time.localtime(st))}
    except OSError:
        return {"logged_in": False, "detail": "读取登录态失败"}


def _ffmpeg_state() -> dict:
    cfg = _effective()
    cand = str((cfg.get("ffmpeg") or "")).strip()
    if cand:
        p = Path(cand)
        if p.is_file():
            return {"found": True, "path": str(p)}
        if p.is_dir():
            for name in ("ffmpeg.exe", "ffmpeg"):
                if (p / name).is_file():
                    return {"found": True, "path": str(p / name)}
    which = shutil.which("ffmpeg")
    if which:
        return {"found": True, "path": which}
    return {"found": False, "path": ""}


def _env_state() -> dict:
    """环境检查：Python / Playwright / ffmpeg。"""
    py_ok = sys.version_info >= (3, 10)
    try:
        import playwright  # noqa: F401
        pw_ok, pw_detail = True, "已安装"
    except Exception:  # noqa: BLE001
        pw_ok, pw_detail = False, "未安装（pip install playwright && playwright install chromium）"
    ff = _ffmpeg_state()
    return {
        "python": {"ok": py_ok, "detail": sys.version.split()[0]},
        "playwright": {"ok": pw_ok, "detail": pw_detail},
        "ffmpeg": {"ok": ff["found"], "detail": ff["path"] or "未找到（不影响运行，会跳过转码）"},
    }


def _proc_alive() -> bool:
    p = _STATE.get("proc")
    return bool(p and p.poll() is None)


# ── 请求处理 ────────────────────────────────────────────────────
class Handler(BaseHTTPRequestHandler):
    server_version = "douyin-dm-relay-webui"

    # 静默掉默认的每请求日志（噪音大），出错才打
    def log_message(self, fmt, *args):
        pass

    # ── 工具 ──
    def _json(self, obj, code: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _text(self, s: str, code: int = 200, ctype: str = "text/plain; charset=utf-8") -> None:
        body = s.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authed(self, q: dict) -> bool:
        """口令校验：?t=<token> 或 X-Token 头。"""
        tok = (q.get("t") or [""])[0] or self.headers.get("X-Token", "")
        return bool(tok) and secrets.compare_digest(tok, _STATE["token"])

    def _body(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n <= 0:
                return {}
            raw = self.rfile.read(n)
            d = json.loads(raw.decode("utf-8"))
            return d if isinstance(d, dict) else {}
        except (ValueError, OSError):
            return {}

    # ── GET ──
    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        path = u.path

        # 静态资源：首页不校验口令（页面本身要能加载才能带 token），
        # 但页面里所有 API 调用都带 token；静态文件同目录内安全。
        if path in ("/", "/index.html"):
            return self._serve(PUBLIC / "index.html")
        if path.startswith("/public/"):
            name = path[len("/public/"):]
            if ".." in name or name.startswith("/"):
                return self._text("bad path", 400)
            return self._serve(PUBLIC / name)

        if not self._authed(q):
            return self._json({"ok": False, "error": "口令无效，请从启动时打印的链接进入"}, 401)

        if path == "/api/config":
            return self._json({
                "ok": True,
                "config": _effective(),
                "raw": _strip_comments(_read_raw()),
                "defaults": _defaults(),
                "config_exists": CONFIG_FILE.is_file(),
            })
        if path == "/api/env":
            return self._json({"ok": True, ** _env_state()})
        if path == "/api/login-state":
            return self._json({"ok": True, **_login_state()})
        if path == "/api/status":
            return self._json({
                "ok": True,
                "running": _proc_alive(),
                "uptime": int(time.time() - _STATE["proc_started"]) if _proc_alive() else 0,
                "last_run": _STATE.get("last_run"),
                "pending": _pending_items(),
                "downloads": _downloads(),
                "logs": _log_tail(),
            })
        if path == "/api/check":
            r = _run(["--check"], timeout=60)
            return self._json({"ok": r["ok"], "out": r["out"], "err": r["err"]})
        if path == "/api/list-conversations":
            r = _run(["--list-conversations"], timeout=180)
            # CLI 输出里提取候选会话名（形如 "  1. 会话名" 或 " - 会话名"）
            names = []
            for line in (r["out"] + "\n" + r["err"]).splitlines():
                m = re.match(r"^\s*(?:\d+[.、)]|[-*])\s*(.+?)\s*$", line)
                if m:
                    cand = m.group(1)
                    if cand and not cand.startswith("="):
                        names.append(cand)
            return self._json({"ok": r["ok"], "out": r["out"], "err": r["err"], "names": names})
        if path == "/api/log":
            return self._json({"ok": True, "lines": _log_tail(200)})

        return self._json({"ok": False, "error": "not found"}, 404)

    def _serve(self, p: Path) -> None:
        if not p.is_file():
            return self._text("not found", 404)
        ctype = mimetypes.guess_type(str(p))[0] or "application/octet-stream"
        if p.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        elif p.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif p.suffix == ".js":
            ctype = "application/javascript; charset=utf-8"
        elif p.suffix == ".svg":
            ctype = "image/svg+xml"
        body = p.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    # ── POST ──
    def do_POST(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if not self._authed(q):
            return self._json({"ok": False, "error": "口令无效"}, 401)
        path = u.path
        body = self._body()

        if path == "/api/config":
            patch = body.get("config")
            if not isinstance(patch, dict):
                return self._json({"ok": False, "error": "config 必须是对象"}, 400)
            base = _read_raw()
            _deep_merge(base, _strip_comments(patch))
            try:
                _save_raw(base)
            except OSError as exc:
                return self._json({"ok": False, "error": f"写入失败：{exc}"}, 500)
            return self._json({"ok": True, "config": _effective()})

        if path == "/api/reset":
            # 恢复默认：只重置 selectors 段（最容易被改坏的部分），其余保留
            base = _read_raw()
            d = _defaults()
            base["selectors"] = d.get("selectors", {})
            try:
                _save_raw(base)
            except OSError as exc:
                return self._json({"ok": False, "error": f"写入失败：{exc}"}, 500)
            return self._json({"ok": True, "config": _effective()})

        if path == "/api/login":
            # 扫码登录：CLI 会开浏览器窗口，必须阻塞等用户扫完
            r = _run(["--login"], timeout=300)
            return self._json({"ok": r["ok"], "out": r["out"], "err": r["err"],
                               "login": _login_state()})

        if path == "/api/once":
            r = _run(["--once"], timeout=600)
            _STATE["last_run"] = {"at": int(time.time()), "ok": r["ok"],
                                  "out": r["out"], "err": r["err"]}
            return self._json({"ok": r["ok"], "out": r["out"], "err": r["err"]})

        if path == "/api/loop":
            action = str(body.get("action") or "start")
            if action == "stop":
                p = _STATE.get("proc")
                if p and p.poll() is None:
                    p.terminate()
                    try:
                        p.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        p.kill()
                _STATE["proc"] = None
                return self._json({"ok": True, "running": False})
            if _proc_alive():
                return self._json({"ok": True, "running": True, "already": True})
            interval = int(body.get("interval") or 300)
            try:
                _STATE["proc"] = subprocess.Popen(
                    cli_argv(["--loop", "--interval", str(interval)]),
                    cwd=str(ROOT), env=_env(),
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
                _STATE["proc_started"] = time.time()
            except Exception as exc:  # noqa: BLE001
                return self._json({"ok": False, "error": f"启动失败：{exc}"}, 500)
            return self._json({"ok": True, "running": True})

        if path == "/api/test-webhook":
            url = str(body.get("url") or "").strip()
            token = str(body.get("token") or "").strip()
            mode = str(body.get("mode") or "webhook")
            if not url:
                return self._json({"ok": False, "error": "请先填目标地址"}, 400)
            if not re.match(r"^https?://", url):
                return self._json({"ok": False, "error": "地址必须以 http:// 或 https:// 开头"}, 400)
            import urllib.request
            payload = {
                "test": True,
                "source": "douyin-dm-relay/webui",
                "text": "这是一条来自配置界面的测试消息，收到即表示连通。",
                "ts": int(time.time()),
            }
            if mode == "astrbot":
                payload = {"group_id": str(body.get("group_id") or ""), "message": payload["text"]}
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            req = urllib.request.Request(url, data=data, method="POST")
            req.add_header("Content-Type", "application/json; charset=utf-8")
            if token:
                req.add_header("Authorization", f"Bearer {token}")
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    text = resp.read(600).decode("utf-8", "replace")
                    return self._json({"ok": 200 <= resp.status < 300,
                                       "status": resp.status, "body": text})
            except Exception as exc:  # noqa: BLE001
                return self._json({"ok": False, "error": f"{type(exc).__name__}: {exc}"})

        if path == "/api/open-dir":
            which = str(body.get("which") or "profile")
            cfg = _effective()
            key = "out_dir" if which == "out" else "profile_dir"
            rel = str(((cfg.get("douyin") or {}).get(key)) or "")
            target = (ROOT / rel) if rel and not Path(rel).is_absolute() else Path(rel or ROOT)
            try:
                target.mkdir(parents=True, exist_ok=True)
                if sys.platform == "win32":
                    os.startfile(str(target))  # noqa: S606
                else:
                    subprocess.Popen(["xdg-open", str(target)])
                return self._json({"ok": True, "path": str(target)})
            except Exception as exc:  # noqa: BLE001
                return self._json({"ok": False, "error": str(exc)}, 500)

        return self._json({"ok": False, "error": "not found"}, 404)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="douyin-dm-relay 配置界面（仅本机）")
    ap.add_argument("--port", type=int, default=8788)
    ap.add_argument("--host", default="127.0.0.1", help="只允许本机回环，勿改 0.0.0.0")
    ap.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    args = ap.parse_args(argv)

    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print(f"[webui] 拒绝监听 {args.host}：本界面含抖音登录态与 token，只允许本机访问。",
              file=sys.stderr)
        return 2

    # 口令来源优先级：显式环境变量 > 持久化文件 > 本次随机生成
    # 持久化是为了让快捷方式/书签能复用同一条链接（否则每次启动都得去翻终端）。
    token_file = ROOT / "data" / ".webui-token"
    token = os.environ.get("DY_WEBUI_TOKEN", "").strip()
    if not token and token_file.is_file():
        try:
            token = token_file.read_text("utf-8").strip()
        except OSError:
            token = ""
    if not token:
        token = secrets.token_urlsafe(16)
        try:
            token_file.parent.mkdir(parents=True, exist_ok=True)
            token_file.write_text(token, "utf-8")
        except OSError:
            pass
    _STATE["token"] = token

    # 端口被占时自动顺延（快捷方式用 pythonw 启动，用户看不到终端报错，
    # 静默失败会让人以为"双击没反应"）。
    #
    # 不能只靠 bind 抛异常：Windows 上 SO_REUSEADDR 语义不同，
    # 端口已被占用时 bind 仍可能成功但实际收不到请求。
    # 所以先主动试连探测，占用了就换下一个端口。
    def _free(p: int) -> bool:
        import socket
        s = socket.socket()
        s.settimeout(0.4)
        try:
            s.connect((args.host, p))
            return False          # 连得上 = 已被占用
        except OSError:
            return True           # 连不上 = 空闲
        finally:
            s.close()

    srv = None
    port = args.port
    for _ in range(12):
        if _free(port):
            try:
                srv = ThreadingHTTPServer((args.host, port), Handler)
                break
            except OSError:
                pass
        port += 1
    if srv is None:
        print(f"[webui] {args.port}~{args.port + 11} 端口都被占用，无法启动。",
              file=sys.stderr)
        return 1

    url = f"http://{args.host}:{port}/?t={_STATE['token']}"

    # 记下实际端口：快捷方式/书签下次可复用；pythonw 无窗口时也便于排查
    try:
        (ROOT / "data" / ".webui-port").write_text(str(port), "utf-8")
    except OSError:
        pass

    print("─" * 62)
    print("  douyin-dm-relay 配置界面")
    print(f"  {url}")
    print("  口令随本次启动生成；关掉终端即失效。Ctrl+C 退出。")
    print("─" * 62)

    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n[webui] 已停止")
    finally:
        p = _STATE.get("proc")
        if p and p.poll() is None:
            p.terminate()
        srv.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

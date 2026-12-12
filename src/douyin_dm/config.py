# -*- coding: utf-8 -*-
"""配置加载：把原先写死在脚本里的绝对路径/私人会话名全部外置。

设计原则
--------
1. **零配置可跑**：不放 config.json 也能跑，所有路径默认落在本仓库的 `data/` 下。
2. **配置文件优先**：`config.json` > 环境变量 > 默认值。
3. **路径全部相对仓库根**：别人 clone 到任何目录都不会失效。
4. **没有私人信息**：真实会话名一律通过配置注入，代码里不留任何账号痕迹。

配置项说明见 `config.example.json`。
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

# 运行根：config.json / data/ / 登录态都落在这里。
# 源码运行：src/douyin_dm/config.py → 上两级 = 仓库根。
# PyInstaller 冻结：__file__ 指向 _MEIPASS 临时解包目录，绝不能拿它当根，
# 否则登录态与去重记录每次启动都丢。此时以 exe 所在目录为准。
def _detect_root() -> Path:
    env = os.environ.get("DY_ROOT", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent.parent


ROOT = _detect_root()
CONFIG_FILE = ROOT / "config.json"


def resource_dir() -> Path:
    """静态资源目录（webui 的 public/）。冻结时在 _MEIPASS 里。"""
    bundle = getattr(sys, "_MEIPASS", "")
    if bundle:
        cand = Path(bundle) / "douyin_dm" / "public"
        if cand.is_dir():
            return cand
    return Path(__file__).resolve().parent / "public"


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass
class Config:
    """运行期配置。所有路径都是绝对路径（由 ROOT 拼出）。"""

    # ── 抖音侧 ──────────────────────────────────────────────
    # 私信会话名：点开哪个会话取分享。多个按顺序尝试，命中即用。
    conversations: list[str] = field(default_factory=list)
    # 浏览器登录态目录（扫码一次，长期有效）
    profile_dir: Path = ROOT / "data" / "browser-profile"
    # 下载缓存目录
    out_dir: Path = ROOT / "data" / "downloads"

    # ── 页面选择器（抖音改版时改这里，不用动代码）──────────────
    # 这些是 DOM 选择器/UI 文案，抖音前端一改版就可能失效。
    # 全部外置，让使用者自己能在前端里改，不必等我发新版本。
    sel_msg_item: str = '[data-e2e="msg-item-content"]'
    sel_video_desc: str = '[data-e2e="video-desc"]'
    sel_conversation: str = '[data-e2e="conversation-item"]'
    sel_close_btn: str = '[data-e2e="video-detail-close"], [data-e2e="close"], [aria-label="关闭"], [aria-label="close"]'
    # 「消息」入口的按钮文案（抖音中文界面是「消息」，英文界面是 Messages）
    ui_text_message: str = "消息"
    # 弹窗没自动播放时的兜底点击坐标（相对视口中心附近）
    fallback_click_x: int = 640
    fallback_click_y: int = 450

    # ── 行为 ────────────────────────────────────────────────
    # 每次最多转发几条
    max_per_fetch: int = 3
    # 扫描最近多少个气泡
    scan_limit: int = 12
    # 视频转码目标高度（px），0 = 不转码直接发原文件
    video_height: int = 720
    # 下载缓存上限（MB）
    cache_max_mb: int = 500
    # 去重窗口（秒）。自动扫描用 0 = 见过就永不重发
    dedupe_window: int = 0
    # 浏览器窗口是否移到屏幕外（无头模式会被风控，只能有头+移出屏幕）
    headless: bool = False

    # ── 外部程序 ────────────────────────────────────────────
    # ffmpeg 可执行文件。留空则从 PATH 找，找不到就跳过转码直接发原文件。
    ffmpeg: str = ""

    # ── 输出端 ──────────────────────────────────────────────
    # 输出方式：astrbot / webhook / none
    #   astrbot  = 走 AstrBot 插件（需要配 astrbot.group_id）
    #   webhook  = POST 到自定义 URL（任何 bot 框架都能接）
    #   none     = 只下载不发送（调试用）
    output_mode: str = "none"
    # output_mode=astrbot 时：目标 QQ 群号
    astrbot_group_id: str = ""
    # output_mode=webhook 时：目标 URL 与可选鉴权头
    webhook_url: str = ""
    webhook_token: str = ""
    # 发送失败时挂起重试的最多次数
    max_send_attempts: int = 3

    # ── 评论学习（可选，默认关）──────────────────────────────
    # 原脚本会扒评论区写进语料库/表情库。开源版默认关闭，
    # 因为它依赖使用者的语料库格式，强开只会制造垃圾数据。
    learn_comments: bool = False
    corpus_file: Path = ROOT / "data" / "corpus.jsonl"
    stickers_dir: Path = ROOT / "data" / "stickers"

    # ── 日志 ────────────────────────────────────────────────
    log_file: Path = ROOT / "data" / "relay.log"
    debug: bool = False

    # ── 派生 ────────────────────────────────────────────────
    @property
    def seen_file(self) -> Path:
        return self.profile_dir / "seen.json"

    @property
    def hash_file(self) -> Path:
        return self.profile_dir / "sent-hash.json"

    @property
    def chat_state_file(self) -> Path:
        return self.profile_dir / "chat-scan.json"

    @property
    def lock_file(self) -> Path:
        return self.profile_dir / ".relay.lock"

    def ensure_dirs(self) -> None:
        """建好所有需要的目录。启动时调一次。"""
        for p in (self.profile_dir, self.out_dir, self.corpus_file.parent,
                  self.stickers_dir, self.log_file.parent):
            try:
                p.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass


def _as_bool(v, default: bool = False) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, str):
        return v.strip().lower() in {"1", "true", "yes", "on"}
    return default


def _as_int(v, default: int) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def _resolve(p: str, base: Path) -> Path:
    """相对路径按仓库根解析；绝对路径原样保留。"""
    if not p:
        return base
    path = Path(p).expanduser()
    return path if path.is_absolute() else (ROOT / path)


def load(path: Path | None = None) -> Config:
    """读配置。文件不存在就用默认值（零配置可跑）。"""
    cfg = Config()
    target = path or CONFIG_FILE
    raw: dict = {}
    if target.is_file():
        try:
            raw = json.loads(target.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            print(f"[config] 读取 {target} 失败，改用默认配置：{exc}", file=sys.stderr)
            raw = {}
    if not isinstance(raw, dict):
        raw = {}

    douyin = raw.get("douyin") or {}
    behavior = raw.get("behavior") or {}
    output = raw.get("output") or {}
    learn = raw.get("learn") or {}

    convs = douyin.get("conversations")
    if isinstance(convs, str):
        convs = [x.strip() for x in convs.split(",") if x.strip()]
    if isinstance(convs, list) and convs:
        cfg.conversations = [str(x).strip() for x in convs if str(x).strip()]
    elif _env("DY_CONVERSATIONS"):
        cfg.conversations = [x.strip() for x in _env("DY_CONVERSATIONS").split(",") if x.strip()]

    cfg.profile_dir = _resolve(str(douyin.get("profile_dir") or ""), cfg.profile_dir)
    cfg.out_dir = _resolve(str(douyin.get("out_dir") or ""), cfg.out_dir)

    sel = raw.get("selectors") or {}
    if isinstance(sel, dict):
        for key, attr in (("msg_item", "sel_msg_item"),
                          ("video_desc", "sel_video_desc"),
                          ("conversation", "sel_conversation"),
                          ("close_btn", "sel_close_btn"),
                          ("ui_text_message", "ui_text_message")):
            v = str(sel.get(key) or "").strip()
            if v:
                setattr(cfg, attr, v)
        cfg.fallback_click_x = _as_int(sel.get("fallback_click_x"), cfg.fallback_click_x)
        cfg.fallback_click_y = _as_int(sel.get("fallback_click_y"), cfg.fallback_click_y)

    cfg.max_per_fetch = max(1, _as_int(behavior.get("max_per_fetch"), cfg.max_per_fetch))
    cfg.scan_limit = max(1, _as_int(behavior.get("scan_limit"), cfg.scan_limit))
    cfg.video_height = max(0, _as_int(behavior.get("video_height"), cfg.video_height))
    cfg.cache_max_mb = max(0, _as_int(behavior.get("cache_max_mb"), cfg.cache_max_mb))
    cfg.dedupe_window = max(0, _as_int(behavior.get("dedupe_window"), cfg.dedupe_window))
    cfg.headless = _as_bool(behavior.get("headless"), cfg.headless)

    cfg.ffmpeg = str(raw.get("ffmpeg") or _env("DY_FFMPEG") or "").strip()

    mode = str(output.get("mode") or cfg.output_mode).strip().lower()
    if mode not in {"astrbot", "webhook", "none"}:
        mode = "none"
    cfg.output_mode = mode
    cfg.astrbot_group_id = str(output.get("astrbot_group_id") or "").strip()
    cfg.webhook_url = str(output.get("webhook_url") or _env("DY_WEBHOOK_URL") or "").strip()
    cfg.webhook_token = str(output.get("webhook_token") or _env("DY_WEBHOOK_TOKEN") or "").strip()
    cfg.max_send_attempts = max(1, _as_int(output.get("max_send_attempts"),
                                           cfg.max_send_attempts))

    cfg.learn_comments = _as_bool(learn.get("enabled"), cfg.learn_comments)
    cfg.corpus_file = _resolve(str(learn.get("corpus_file") or ""), cfg.corpus_file)
    cfg.stickers_dir = _resolve(str(learn.get("stickers_dir") or ""), cfg.stickers_dir)

    cfg.log_file = _resolve(str(raw.get("log_file") or ""), cfg.log_file)
    cfg.debug = _as_bool(raw.get("debug"), cfg.debug)
    return cfg


def validate(cfg: Config) -> list[str]:
    """返回配置问题列表；空列表 = 可以跑。

    只检查**会让人一脸懵**的项，不阻止启动——比如没配会话名，
    脚本会列出当前聊天里能看到的会话名帮用户填。
    """
    problems: list[str] = []
    if not cfg.conversations:
        problems.append(
            "未配置 douyin.conversations（要读哪个私信会话）。"
            "可先运行 `python -m douyin_dm --list-conversations` 查看候选。")
    if cfg.output_mode == "astrbot" and not cfg.astrbot_group_id:
        problems.append("output.mode=astrbot 时必须填 output.astrbot_group_id（目标群号）。")
    if cfg.output_mode == "webhook" and not cfg.webhook_url:
        problems.append("output.mode=webhook 时必须填 output.webhook_url。")
    if cfg.video_height > 0 and not find_ffmpeg(cfg):
        problems.append(
            f"未找到 ffmpeg（配置项 ffmpeg 或 PATH）。"
            f"不装也能跑——会跳过转码直接发原文件，但大视频可能发不出去。")
    return problems


def find_ffmpeg(cfg: Config) -> str:
    """定位 ffmpeg：配置项 > PATH。返回空串表示没找到。"""
    if cfg.ffmpeg:
        p = Path(cfg.ffmpeg)
        if p.is_file():
            return str(p)
        # 配置项可能是目录
        if p.is_dir():
            for name in ("ffmpeg.exe", "ffmpeg"):
                cand = p / name
                if cand.is_file():
                    return str(cand)
        return ""
    import shutil
    return shutil.which("ffmpeg") or ""

# -*- coding: utf-8 -*-
"""抖音私信转发器：把抖音私信里的分享自动转发到 QQ / 微信 / 任意 webhook。

用法
----
    python -m douyin_dm --check                # 检查配置和环境
    python -m douyin_dm --login                # 打开浏览器扫码登录（只需一次）
    python -m douyin_dm --list-conversations   # 列出私信会话名（填配置用）
    python -m douyin_dm --probe                # 只列候选，不下载不发送
    python -m douyin_dm --once                 # 取一次并发送（最常用）
    python -m douyin_dm --loop                 # 常驻：定时取件
    python -m douyin_dm --retry-pending        # 重试挂起的发送
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import config as C
from . import fetch as F
from . import output as O
from . import pipeline as P
from .log import log


def _open_browser(cfg: C.Config):
    from playwright.sync_api import sync_playwright
    return sync_playwright()


def _with_page(cfg: C.Config, fn):
    """起浏览器 → 执行 fn(page, ctx) → 关浏览器。"""
    with _open_browser(cfg) as p:
        ctx = F.make_context(p, cfg)
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            return fn(page, ctx)
        finally:
            try:
                ctx.close()
            except Exception:  # noqa: BLE001
                pass


def cmd_check(cfg: C.Config) -> int:
    print("=== 配置检查 ===")
    print(f"  仓库根      : {C.ROOT}")
    print(f"  配置文件    : {C.CONFIG_FILE} {'(存在)' if C.CONFIG_FILE.is_file() else '(未创建，用默认值)'}")
    print(f"  私信会话    : {cfg.conversations or '(未配置)'}")
    print(f"  登录态目录  : {cfg.profile_dir}")
    print(f"  下载目录    : {cfg.out_dir}")
    print(f"  输出方式    : {cfg.output_mode}")
    if cfg.output_mode == "astrbot":
        print(f"  目标群号    : {cfg.astrbot_group_id or '(未配置)'}")
        print(f"  AstrBot API : {cfg.webhook_url or '(未配置)'}")
    if cfg.output_mode == "webhook":
        print(f"  Webhook URL : {cfg.webhook_url or '(未配置)'}")
    ff = C.find_ffmpeg(cfg)
    print(f"  ffmpeg      : {ff or '(未找到，将跳过转码)'}")
    print(f"  每轮最多    : {cfg.max_per_fetch} 条")

    problems = C.validate(cfg)
    print()
    if problems:
        print("=== 需要处理 ===")
        for x in problems:
            print(f"  ! {x}")
        return 1
    print("=== 配置看起来没问题 ===")
    return 0


def cmd_login(cfg: C.Config) -> int:
    """打开浏览器让用户扫码。窗口不挪到屏幕外（要看得见）。"""
    from playwright.sync_api import sync_playwright
    cfg.ensure_dirs()
    print("即将打开浏览器窗口。请在里面扫码登录抖音，登录完成后按回车关闭。")
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(
            str(cfg.profile_dir), headless=False,
            viewport={"width": 1280, "height": 900},
            locale="zh-CN", timezone_id="Asia/Shanghai",
            args=["--disable-blink-features=AutomationControlled"],
        )
        try:
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto("https://www.douyin.com/", wait_until="domcontentloaded",
                      timeout=60000)
            try:
                input("登录完成后按回车…")
            except (EOFError, KeyboardInterrupt):
                pass
            print(f"登录态已保存到：{cfg.profile_dir}")
        finally:
            try:
                ctx.close()
            except Exception:  # noqa: BLE001
                pass
    return 0


def cmd_list_conversations(cfg: C.Config) -> int:
    def _run(page, ctx):
        page.goto("https://www.douyin.com/", wait_until="domcontentloaded",
                  timeout=60000)
        page.wait_for_timeout(6000)
        names = F.list_conversations(page, cfg)
        if not names:
            print("没读到会话列表。可能没登录，或页面结构变了。")
            print("先跑 `python -m douyin_dm --login` 扫码登录。")
            return 1
        print("=== 可见的私信会话 ===")
        for x in names:
            print(f"  {x}")
        print("\n把要读的会话名填进 config.json 的 douyin.conversations")
        return 0
    return _with_page(cfg, _run)


def cmd_probe(cfg: C.Config) -> int:
    def _run(page, ctx):
        if not F.open_chat(page, cfg):
            return 1
        res = P.fetch_new(cfg, page, request_ctx=ctx.request, probe=True)
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0 if res.get("ok") else 1
    return _with_page(cfg, _run)


def cmd_once(cfg: C.Config) -> int:
    cfg.ensure_dirs()
    O.flush_pending(cfg)          # 先补发上次失败的

    def _run(page, ctx):
        if not F.open_chat(page, cfg):
            return 1
        res = P.fetch_new(cfg, page, request_ctx=ctx.request)
        for d in (res.get("diag") or []):
            log.info("diag: %s", d)
        items = res.get("items") or []
        if not items:
            log.info("本轮无新内容：%s", res.get("skip") or res.get("error") or "")
            return 0
        sent = 0
        for it in items:
            ok, err = O.send_item(cfg, it)
            ident = O.item_id(it)
            if ok:
                O.pending_ok(cfg, ident)
                sent += 1
                log.info("已发送：%s %s", it.get("kind"),
                         str(it.get("title") or "")[:40])
            else:
                O.pending_fail(cfg, kind=str(it.get("kind") or ""),
                               title=str(it.get("title") or ""), error=err,
                               key=str(it.get("key") or ""),
                               hash_=str(it.get("hash") or ""),
                               path=str(it.get("path") or ""),
                               paths=it.get("paths") or [])
        log.info("本轮完成：发送 %s/%s 条", sent, len(items))
        return 0 if sent == len(items) else 1
    return _with_page(cfg, _run)


def cmd_loop(cfg: C.Config, interval: int) -> int:
    cfg.ensure_dirs()
    log.info("常驻模式启动，间隔 %ss（Ctrl+C 退出）", interval)
    while True:
        try:
            cmd_once(cfg)
        except KeyboardInterrupt:
            log.info("收到退出信号")
            return 0
        except Exception as exc:  # noqa: BLE001
            log.error("本轮异常：%s: %s", type(exc).__name__, exc)
        try:
            time.sleep(max(30, interval))
        except KeyboardInterrupt:
            return 0


def cmd_retry(cfg: C.Config) -> int:
    n = O.flush_pending(cfg)
    print(f"补发成功 {n} 条")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="douyin-dm-relay",
        description="抖音私信转发器：私信里的分享 → 自动转发到 QQ / 微信 / webhook")
    ap.add_argument("--config", default="", help="配置文件路径（默认 ./config.json）")
    ap.add_argument("--check", action="store_true", help="检查配置与环境")
    ap.add_argument("--login", action="store_true", help="扫码登录抖音（只需一次）")
    ap.add_argument("--list-conversations", action="store_true",
                    help="列出私信会话名")
    ap.add_argument("--probe", action="store_true", help="只列候选，不下载不发送")
    ap.add_argument("--once", action="store_true", help="取一次并发送")
    ap.add_argument("--loop", action="store_true", help="常驻定时取件")
    ap.add_argument("--interval", type=int, default=300,
                    help="--loop 的间隔秒数（默认 300）")
    ap.add_argument("--retry-pending", action="store_true", help="重试挂起的发送")
    ap.add_argument("--max", type=int, default=0, help="本次最多转发几条")
    ap.add_argument("--scan", type=int, default=0, help="扫描最近多少个气泡")
    args = ap.parse_args(argv)

    cfg = C.load(Path(args.config) if args.config else None)
    if args.max:
        cfg.max_per_fetch = args.max
    if args.scan:
        cfg.scan_limit = args.scan
    cfg.ensure_dirs()
    log.setup(cfg.log_file, cfg.debug)

    if args.check:
        return cmd_check(cfg)
    if args.login:
        return cmd_login(cfg)
    if args.list_conversations:
        return cmd_list_conversations(cfg)
    if args.probe:
        return cmd_probe(cfg)
    if args.retry_pending:
        return cmd_retry(cfg)
    if args.loop:
        return cmd_loop(cfg, args.interval)
    if args.once:
        return cmd_once(cfg)

    # 没有参数：先检查配置，有问题就提示
    if cmd_check(cfg) != 0:
        return 1
    print("\n用 --once 取一次，--loop 常驻，--help 看全部用法")
    return 0


if __name__ == "__main__":
    sys.exit(main())

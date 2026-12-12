# -*- coding: utf-8 -*-
"""主流程冒烟测试：用假的 page 对象模拟浏览器，验证 pipeline 能跑通。

不碰真抖音、不开浏览器，但走的是真实代码路径
（扫描 → 判定 → 去重 → 下载 → 返回可发项）。

下载这一步被替换成写假文件，其余逻辑都是真的。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from douyin_dm import config as C
from douyin_dm import fetch as F
from douyin_dm import pipeline as P


class FakeLocator:
    """模拟 Playwright 的 locator：count / nth / click / evaluate。"""

    def __init__(self, n: int, cards: list[dict], page=None):
        self._n = n
        self._cards = cards
        self._page = page

    def count(self) -> int:
        return self._n

    def nth(self, i):
        card = self._cards[i] if i < len(self._cards) else {}
        return _FakeEl(card, self._page, i)


class _FakeEl:
    def __init__(self, card: dict, page=None, idx: int = 0):
        self._card = card
        self._page = page
        self._idx = idx

    def evaluate(self, js: str, *a):
        # pipeline 用它判断「是不是分享卡片」（选择器作为参数传入）
        return bool(self._card.get("is_card", True))

    def click(self, timeout: int = 0):
        # 模拟点开弹窗：URL 变成带 modal_id 的形式
        if self._page is not None:
            self._page.open_modal(self._idx)
        return None

    def bounding_box(self):
        return {"x": 100, "y": self._card.get("y", 0),
                "width": 300, "height": 400}

    def inner_text(self) -> str:
        return self._card.get("text", "")


class FakePage:
    """最小可用的 page 替身。"""

    def __init__(self, cards: list[dict], modal_ids: list[str] | None = None):
        self._cards = cards
        self._listeners: list[tuple[str, object]] = []
        self.url = ""
        # 每张卡片点开后对应的作品 ID；不传就用递增假 ID
        self._modal_ids = modal_ids or [
            f"74000000000000000{i:02d}" for i in range(len(cards))
        ]
        self._clicked = -1

    def locator(self, sel: str):
        assert sel == F.MSG_SELECTOR
        return FakeLocator(len(self._cards), self._cards, self)

    def on(self, evt: str, fn):
        self._listeners.append((evt, fn))

    def remove_listener(self, evt: str, fn):
        for i, (e, f) in enumerate(self._listeners):
            if e == evt and f is fn:
                self._listeners.pop(i)
                return

    def open_modal(self, idx: int) -> None:
        """模拟点开卡片：设置 URL，并给 response 监听器喂一条详情。"""
        self._clicked = idx
        mid = self._modal_ids[idx] if idx < len(self._modal_ids) else ""
        self.url = f"https://www.douyin.com/?modal_id={mid}"
        # 让详情接口回调有机会拿到数据（pipeline 会等它）
        for evt, fn in list(self._listeners):
            if evt != "response":
                continue
            try:
                fn(_FakeResp(mid))
            except Exception:  # noqa: BLE001
                pass

    def wait_for_timeout(self, ms: int):
        return None

    def mouse(self):
        raise AssertionError("不该走到坐标点击")

    def evaluate(self, js: str, *a):
        # 重测 y 坐标：选择器由参数传入（配置化后不再硬编码）
        if ".map(e => e.getBoundingClientRect().top)" in js:
            return [c.get("y", 0) for c in self._cards]
        # modal_info 的探针：返回弹窗标题与图（模拟图集）
        if "video-desc" in js and "hasVideo" in js:
            return {"desc": "测试作品 #tag - 抖音",
                    "pics": ["https://p3.douyinpic.com/x~tplv-1.jpeg",
                             "https://p3.douyinpic.com/y~tplv-1.jpeg"],
                    "hasVideo": False}
        # 掐连播的 evaluate
        if "autoplay" in js:
            return None
        return None

    def query_selector(self, sel):
        return None

    def keyboard(self):
        raise AssertionError("不该走到键盘")


class _FakeResp:
    """模拟 Playwright 的 Response：详情接口返回一条图集作品。"""

    def __init__(self, aweme_id: str):
        self.url = "https://www.douyin.com/aweme/v1/web/multi/aweme/detail/"
        self._id = aweme_id

    def json(self):
        return {
            "aweme_details": [{
                "aweme_id": self._id,
                "desc": f"测试作品 {self._id} #tag - 抖音",
                "aweme_type": 68,          # 图集
                "images": [
                    {"url_list": [f"https://p3.douyinpic.com/a{self._id}~tplv-1.jpeg"]},
                    {"url_list": [f"https://p3.douyinpic.com/b{self._id}~tplv-1.jpeg"]},
                ],
            }]
        }


@pytest.fixture
def cfg(tmp_path) -> C.Config:
    c = C.Config()
    c.out_dir = tmp_path / "out"
    c.profile_dir = tmp_path / "prof"
    c.conversations = ["测试会话"]
    c.max_per_fetch = 3
    c.scan_limit = 5
    c.video_height = 720
    c.dedupe_window = 0
    c.output_mode = "none"
    c.ensure_dirs()
    return c


def _make_cards(n: int = 2) -> list[dict]:
    return [{"is_card": True, "y": 100.0 * (i + 1), "text": f"card{i}"}
            for i in range(n)]


class TestPipelineSmoke:
    def test_empty_chat_returns_error(self, cfg):
        page = FakePage([])
        res = P.fetch_new(cfg, page)
        assert res["ok"] is False
        assert "没有消息气泡" in res["error"]

    def test_first_scan_establishes_baseline(self, cfg):
        """首次扫描只建基线，不发存量（防止一上线就把历史分享全刷出去）。"""
        page = FakePage(_make_cards(2))
        # 不创建 chat_state 文件 → 走首次基线分支
        assert not cfg.chat_state_file.exists()
        res = P.fetch_new(cfg, page)
        assert res["ok"] is True
        assert res.get("skip") == "首次建立气泡基线"
        assert cfg.chat_state_file.exists()

    def test_no_increment_skips(self, cfg):
        """气泡数没变（抖音重复提醒）→ 不该发。"""
        # 先建基线
        page = FakePage(_make_cards(2))
        P.fetch_new(cfg, page)
        # 再跑一次，气泡没变
        res = P.fetch_new(cfg, page)
        assert res["ok"] is True
        assert res["count"] == 0

    def test_listener_removed_after_run(self, cfg):
        """跑完必须把 response 监听器摘掉，否则多轮会累积泄漏。"""
        page = FakePage(_make_cards(1))
        P.fetch_new(cfg, page)
        left = [e for e, _ in page._listeners if e == "response"]
        assert left == [], f"response 监听器没清干净：{page._listeners}"


class TestDedupeFlow:
    def test_seen_blocks_second_send(self, cfg):
        """写进 seen 的 key 不该再被当成新内容。"""
        key = "7400000000000000001"
        F.save_seen(cfg, {key: time.time()})
        seen = F.load_seen(cfg)
        assert key in seen
        now = time.time()
        # 窗口 0 = 见过就永不重发
        assert F.dup_hit("anyhash", {}, now, 0) is False
        # 用 key 判断（pipeline 里用 seen 过滤 cands）
        assert key in seen

    def test_hash_persisted_across_load(self, cfg):
        F.save_hashes(cfg, {"abc123": time.time()})
        assert "abc123" in F.load_hashes(cfg)

    def test_seen_file_corrupted_recovers(self, cfg):
        """去重文件写坏了不能崩，要返回空表继续跑。"""
        cfg.seen_file.parent.mkdir(parents=True, exist_ok=True)
        cfg.seen_file.write_text("{ broken", encoding="utf-8")
        assert F.load_seen(cfg) == {}

    def test_seen_trims_to_2000(self, cfg):
        big = {f"k{i}": float(i) for i in range(2500)}
        F.save_seen(cfg, big)
        assert len(F.load_seen(cfg)) == 2000


class TestCacheCleanup:
    def test_cleanup_respects_limit(self, cfg):
        cfg.cache_max_mb = 1
        cfg.out_dir.mkdir(parents=True, exist_ok=True)
        for i in range(5):
            (cfg.out_dir / f"f{i}.bin").write_bytes(b"x" * (400 * 1024))
        note = F.cleanup_cache(cfg)
        total = sum(p.stat().st_size for p in cfg.out_dir.iterdir()
                    if p.is_file() and p.name != "pending.json")
        assert total <= 1 * 1024 * 1024 + 1024
        assert note

    def test_protect_prefix_not_deleted(self, cfg):
        cfg.cache_max_mb = 1
        cfg.out_dir.mkdir(parents=True, exist_ok=True)
        keep = cfg.out_dir / "20261212-120000-1-qq.mp4"
        keep.write_bytes(b"x" * (900 * 1024))
        (cfg.out_dir / "old.bin").write_bytes(b"y" * (900 * 1024))
        F.cleanup_cache(cfg, protect_prefix="20261212-120000")
        assert keep.exists(), "受保护的文件被删了"


class TestSelectorsConfigurable:
    """抖音改版时用户能改配置自救，不用等新版本。"""

    def test_selector_defaults(self, tmp_path):
        cfg = C.load(tmp_path / "none.json")
        assert cfg.sel_msg_item == '[data-e2e="msg-item-content"]'
        assert cfg.ui_text_message == "消息"
        assert cfg.fallback_click_x == 640

    def test_selector_override(self, tmp_path):
        p = tmp_path / "c.json"
        p.write_text(json.dumps({
            "selectors": {
                "msg_item": '[data-e2e="new-msg"]',
                "ui_text_message": "Messages",
                "fallback_click_x": 800,
            }
        }), encoding="utf-8")
        cfg = C.load(p)
        assert cfg.sel_msg_item == '[data-e2e="new-msg"]'
        assert cfg.ui_text_message == "Messages"
        assert cfg.fallback_click_x == 800

    def test_close_btn_split(self, tmp_path):
        """close_btn 是逗号分隔多选择器，代码要能拆开逐个试。"""
        cfg = C.load(tmp_path / "none.json")
        sels = [x.strip() for x in cfg.sel_close_btn.split(",") if x.strip()]
        assert len(sels) >= 2
        assert all(x for x in sels)

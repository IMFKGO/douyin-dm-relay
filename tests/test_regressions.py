# -*- coding: utf-8 -*-
"""回归测试：交接审阅中发现的缺陷，每条对应一个真实故障场景。

这些测试**不碰浏览器和网络**，用假 page + 打桩的下载函数走真实代码路径。
按 HANDOFF-MAINTENANCE.md §5.1 的规矩：先让测试红，再修代码，测试不红
= 测试没在测东西。
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from douyin_dm import config as C
from douyin_dm import fetch as F
from douyin_dm import output as O
from douyin_dm import pipeline as P

from test_pipeline import FakePage, _make_cards


# ── 打桩下载/转码：让 _materialize 真的产出可发项 ──────────────
@pytest.fixture
def stub_media(monkeypatch):
    """把下载与转码换成写假文件，其余逻辑全是真的。"""
    def fake_download(url, dst, **kw):
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(b"x" * 200_000)
        return True, ""

    def fake_transcode(cfg, src, out, audio=None):
        out.write_bytes(b"y" * 200_000)
        return True, ""

    monkeypatch.setattr(F, "download", fake_download)
    monkeypatch.setattr(F, "transcode", fake_transcode)
    monkeypatch.setattr(F, "file_sha1", lambda p: "hash-" + p.name)


def _cfg(tmp_path, **kw) -> C.Config:
    d = Path(tmp_path) / "case"
    c = C.Config()
    c.out_dir = d / "out"
    c.profile_dir = d / "prof"
    c.conversations = ["测试会话"]
    c.max_per_fetch = 3
    c.scan_limit = 8
    c.dedupe_window = 0
    c.output_mode = "none"
    for k, v in kw.items():
        setattr(c, k, v)
    c.ensure_dirs()
    return c


def _grow(page: FakePage, n: int) -> None:
    """模拟聊天里新增气泡：替换假 page 的卡片与弹窗 ID。"""
    page._cards = _make_cards(n)
    page._modal_ids = [f"74000000000000000{i:02d}" for i in range(n)]


class TestProbeIsReadOnly:
    """--probe 文档承诺「只列候选，不下载不发送」，就不能改动去重基线。"""

    def test_probe_does_not_advance_chat_state(self, tmp_path, stub_media):
        cfg = _cfg(tmp_path)
        page = FakePage(_make_cards(1))
        F.save_chat_state(cfg, {}, {})
        before = json.loads(cfg.chat_state_file.read_text("utf-8"))

        _grow(page, 2)
        res = P.fetch_new(cfg, page, probe=True)
        assert res.get("ok") is True
        assert res.get("probe"), "probe 应该列出候选"

        after = json.loads(cfg.chat_state_file.read_text("utf-8"))
        assert after.get("counts") == before.get("counts"), \
            "probe 推进了气泡计数基线，会吃掉下一轮的增量"

    def test_probe_then_once_still_sends(self, tmp_path, stub_media):
        """对照：新气泡来了，probe 一下，再 once —— 内容必须还在。"""
        cfg = _cfg(tmp_path)
        page = FakePage(_make_cards(1))
        assert P.fetch_new(cfg, page).get("skip") == "首次建立气泡基线"

        _grow(page, 2)          # 新分享到达
        P.fetch_new(cfg, page, probe=True)
        res = P.fetch_new(cfg, page)
        assert res.get("count") == 1, \
            "probe 之后新分享消失了（当前实现返回：%s）" % (
                res.get("skip") or res.get("error"))


class TestBacklogIsNotLost:
    """> max_per_fetch 的积压必须留给下一轮，不能被静默标记已读。"""

    def test_backlog_not_written_to_seen(self, tmp_path, stub_media):
        cfg = _cfg(tmp_path, max_per_fetch=1, scan_limit=8)
        page = FakePage(_make_cards(3))
        F.save_chat_state(cfg, {}, {})      # 已建基线，counts 空

        res = P.fetch_new(cfg, page)
        sent_keys = [i["key"] for i in (res.get("items") or [])]
        assert len(sent_keys) == 1

        seen = F.load_seen(cfg)
        assert set(seen) == set(sent_keys), \
            "积压被写进 seen 就永远发不出去了（seen=%s, 实际发出=%s）" % (
                sorted(seen), sent_keys)

    def test_backlog_sends_on_next_round(self, tmp_path, stub_media):
        """积压在下一轮应该补发，而不是永久消失。"""
        cfg = _cfg(tmp_path, max_per_fetch=1, scan_limit=8)
        page = FakePage(_make_cards(3))
        F.save_chat_state(cfg, {}, {})

        r1 = P.fetch_new(cfg, page)
        first = [i["key"] for i in (r1.get("items") or [])]
        r2 = P.fetch_new(cfg, page)
        second = [i["key"] for i in (r2.get("items") or [])]

        assert len(first) == 1
        assert second, "下一轮没有补发积压（skip=%s / error=%s）" % (
            r2.get("skip"), r2.get("error"))
        assert not (set(first) & set(second)), "补发的是已发内容，重复了"


class TestScanWindowTakesNewest:
    """scan_limit 的语义是「最近 N 个气泡」，聊天变长后不能只扫最旧的。"""

    def test_scan_limit_selects_tail_bubbles(self, tmp_path):
        cfg = _cfg(tmp_path, scan_limit=2)
        page = FakePage(_make_cards(6))
        res = P.fetch_new(cfg, page, probe=True)
        idxs = [x["idx"] for x in (res.get("probe") or [])]
        assert idxs == [4, 5], \
            "扫到了 DOM 头部（最旧气泡）而不是尾部最新气泡：%s" % idxs

    def test_newest_share_is_scanned(self, tmp_path, stub_media):
        """聊天里气泡多于 scan_limit 时，底部的新分享要能被取到。"""
        cfg = _cfg(tmp_path, scan_limit=2)
        page = FakePage(_make_cards(6))
        F.save_chat_state(cfg, {}, {})
        res = P.fetch_new(cfg, page)
        keys = [i["key"] for i in (res.get("items") or [])]
        assert any(k.endswith(("04", "05")) for k in keys), \
            "最新分享没被扫描到，取到的都是老内容：%s" % keys


class SpyPage:
    """记录 open_chat 用了哪个选择器来判定「已进入会话」。"""

    def __init__(self, live_selector: str):
        self.live_selector = live_selector
        self.locator_calls: list[str] = []
        self.url = "https://www.douyin.com/"

    def goto(self, *a, **kw):
        return None

    def wait_for_timeout(self, *a, **kw):
        return None

    def title(self):
        return "抖音"

    def get_by_text(self, *a, **kw):
        return self

    @property
    def first(self):
        return self

    def click(self, *a, **kw):
        return None

    def locator(self, sel):
        self.locator_calls.append(sel)
        return self

    def count(self):
        return 1 if self.live_selector in self.locator_calls else 0

    def screenshot(self, *a, **kw):
        return None


class TestOpenChatUsesConfiguredSelector:
    """抖音改版时用户改 config.json 就能自救，open_chat 不能写死选择器。"""

    def test_open_chat_uses_cfg_sel_msg_item(self, tmp_path):
        cfg = _cfg(tmp_path)
        custom = '[data-e2e="new-msg-item"]'
        cfg.sel_msg_item = custom
        page = SpyPage(custom)
        assert F.open_chat(page, cfg) is True, \
            "配置的选择器生效但 open_chat 仍写死 MSG_SELECTOR，改版后无法进会话"
        assert custom in page.locator_calls


class TestPendingQueueDoesNotAccumulate:
    """达到 max_send_attempts 的条目要移出队列，不能每轮重复告警。"""

    def test_exhausted_item_is_removed(self, tmp_path, caplog):
        cfg = _cfg(tmp_path, output_mode="webhook",
                   webhook_url="http://127.0.0.1:9/nope", max_send_attempts=3)
        O.pending_fail(cfg, kind="video", title="t", error="boom", hash_="h1")
        for _ in range(6):
            O.flush_pending(cfg)
        assert O.load_pending(cfg) == [], \
            "放弃重试的条目永久留在 pending.json，队列只增不减"

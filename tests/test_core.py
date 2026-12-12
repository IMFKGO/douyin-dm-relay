# -*- coding: utf-8 -*-
"""核心纯逻辑测试：去重、气泡指纹、标题清洗、配置加载。

这些都不依赖浏览器/网络，可以在任何机器上跑：
    pytest -q
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from douyin_dm import config as C
from douyin_dm import fetch as F


# ── 去重 ────────────────────────────────────────────────────────
class TestDedupe:
    def test_dup_hit_window_zero_means_forever(self):
        """窗口 0 = 见过就永不重发（自动扫描的默认行为）。"""
        now = time.time()
        sent = {"abc": now - 999999}
        assert F.dup_hit("abc", sent, now, 0) is True

    def test_dup_hit_within_window(self):
        now = time.time()
        assert F.dup_hit("abc", {"abc": now - 100}, now, 86400) is True

    def test_dup_hit_outside_window(self):
        now = time.time()
        assert F.dup_hit("abc", {"abc": now - 90000}, now, 86400) is False

    def test_dup_hit_unknown_hash(self):
        assert F.dup_hit("nope", {"abc": time.time()}, time.time(), 0) is False

    def test_dup_hit_empty_hash(self):
        """空哈希不能算命中，否则所有无哈希项会被当成重复。"""
        assert F.dup_hit("", {"": time.time()}, time.time(), 0) is False


# ── 气泡指纹 ────────────────────────────────────────────────────
class TestBubbleIncrement:
    def test_new_key_is_increment(self):
        """上轮没出现过的 key → 新分享。"""
        assert F.bubble_is_increment("k1", {"k1": 1}, {}) is True

    def test_same_count_not_increment(self):
        """气泡数没变 = 抖音重复提醒，不该重发。"""
        assert F.bubble_is_increment("k1", {"k1": 1}, {"k1": 1}) is False

    def test_more_bubbles_is_increment(self):
        """同 key 气泡 +1 = 主人又分享了一次，应该发。"""
        assert F.bubble_is_increment("k1", {"k1": 2}, {"k1": 1}) is True

    def test_missing_key_in_current(self):
        assert F.bubble_is_increment("k1", {}, {"k1": 1}) is False


# ── 图片 URI 归一化 ─────────────────────────────────────────────
class TestPicUri:
    def test_strip_tplv_suffix(self):
        a = "https://p3.douyinpic.com/img/abc~tplv-dy-aweme-images:q75.jpeg"
        b = "https://p3.douyinpic.com/img/abc~tplv-other:q80.jpeg"
        assert F.pic_uri(a) == F.pic_uri(b)

    def test_strip_query(self):
        a = "https://x.com/a.jpeg?from=1"
        assert F.pic_uri(a) == "https://x.com/a.jpeg"

    def test_different_images_not_equal(self):
        a = "https://x.com/a~tplv-1.jpeg"
        b = "https://x.com/b~tplv-1.jpeg"
        assert F.pic_uri(a) != F.pic_uri(b)

    def test_dedupe_pics_keeps_first(self):
        urls = [
            "https://x.com/a~tplv-1.jpeg",
            "https://x.com/a~tplv-2.jpeg",
            "https://x.com/b~tplv-1.jpeg",
        ]
        out = F.dedupe_pics(urls)
        assert len(out) == 2
        assert out[0].endswith("a~tplv-1.jpeg")


# ── 图集哈希 ────────────────────────────────────────────────────
class TestAlbumHash:
    def test_order_independent(self):
        """同一批图不同顺序 → 同一哈希（否则重发拦不住）。"""
        a = {"pics": ["https://x/a~tplv-1.jpeg", "https://x/b~tplv-1.jpeg"]}
        b = {"pics": ["https://x/b~tplv-1.jpeg", "https://x/a~tplv-1.jpeg"]}
        assert F.album_hash(a) == F.album_hash(b)

    def test_different_albums_differ(self):
        a = {"pics": ["https://x/a~tplv-1.jpeg"]}
        b = {"pics": ["https://x/b~tplv-1.jpeg"]}
        assert F.album_hash(a) != F.album_hash(b)


# ── 标题清洗 ────────────────────────────────────────────────────
class TestCleanTitle:
    def test_strip_douyin_suffix(self):
        assert F.clean_title("今天天气真好 - 抖音") == "今天天气真好"

    def test_strip_hashtags(self):
        assert F.clean_title("今天天气真好 #日常 #随手拍") == "今天天气真好"

    def test_strip_both(self):
        assert F.clean_title("标题 #tag - 抖音") == "标题"

    def test_truncate_long(self):
        assert len(F.clean_title("啊" * 200)) == 80

    def test_empty(self):
        assert F.clean_title("") == ""


# ── 配置加载 ────────────────────────────────────────────────────
class TestConfig:
    def test_defaults_without_file(self, tmp_path):
        """没有配置文件也要能跑（零配置）。"""
        cfg = C.load(tmp_path / "nonexistent.json")
        assert cfg.max_per_fetch == 3
        assert cfg.output_mode == "none"
        assert cfg.dedupe_window == 0
        assert cfg.profile_dir.is_absolute()

    def test_read_config_file(self, tmp_path):
        p = tmp_path / "config.json"
        p.write_text(json.dumps({
            "douyin": {"conversations": ["甲", "乙"]},
            "behavior": {"max_per_fetch": 5, "video_height": 1080},
            "output": {"mode": "webhook", "webhook_url": "http://x/y"},
        }, ensure_ascii=False), encoding="utf-8")
        cfg = C.load(p)
        assert cfg.conversations == ["甲", "乙"]
        assert cfg.max_per_fetch == 5
        assert cfg.video_height == 1080
        assert cfg.output_mode == "webhook"
        assert cfg.webhook_url == "http://x/y"

    def test_conversations_from_string(self, tmp_path):
        p = tmp_path / "c.json"
        p.write_text(json.dumps({"douyin": {"conversations": "甲, 乙 ,丙"}},
                                ensure_ascii=False), encoding="utf-8")
        cfg = C.load(p)
        assert cfg.conversations == ["甲", "乙", "丙"]

    def test_invalid_json_falls_back(self, tmp_path):
        """配置写坏了不能崩，要退回默认值。"""
        p = tmp_path / "bad.json"
        p.write_text("{ not json", encoding="utf-8")
        cfg = C.load(p)
        assert cfg.max_per_fetch == 3

    def test_invalid_output_mode(self, tmp_path):
        p = tmp_path / "c.json"
        p.write_text(json.dumps({"output": {"mode": "乱写"}}), encoding="utf-8")
        cfg = C.load(p)
        assert cfg.output_mode == "none"

    def test_negative_values_clamped(self, tmp_path):
        p = tmp_path / "c.json"
        p.write_text(json.dumps({"behavior": {"max_per_fetch": -5,
                                              "scan_limit": -1}}), encoding="utf-8")
        cfg = C.load(p)
        assert cfg.max_per_fetch >= 1
        assert cfg.scan_limit >= 1

    def test_relative_path_resolved_to_root(self, tmp_path):
        p = tmp_path / "c.json"
        p.write_text(json.dumps({"douyin": {"profile_dir": "data/myprofile"}}),
                     encoding="utf-8")
        cfg = C.load(p)
        assert cfg.profile_dir.is_absolute()
        assert cfg.profile_dir.name == "myprofile"

    def test_ensure_dirs_creates(self, tmp_path):
        p = tmp_path / "c.json"
        p.write_text(json.dumps({
            "douyin": {"profile_dir": str(tmp_path / "prof"),
                       "out_dir": str(tmp_path / "out")},
        }), encoding="utf-8")
        cfg = C.load(p)
        cfg.ensure_dirs()
        assert cfg.profile_dir.is_dir()
        assert cfg.out_dir.is_dir()


# ── 配置校验 ────────────────────────────────────────────────────
class TestValidate:
    def test_missing_conversations_reported(self):
        cfg = C.Config()
        problems = C.validate(cfg)
        assert any("conversations" in x for x in problems)

    def test_astrbot_needs_group_id(self):
        cfg = C.Config()
        cfg.conversations = ["x"]
        cfg.output_mode = "astrbot"
        cfg.astrbot_group_id = ""
        problems = C.validate(cfg)
        assert any("astrbot_group_id" in x for x in problems)

    def test_webhook_needs_url(self):
        cfg = C.Config()
        cfg.conversations = ["x"]
        cfg.output_mode = "webhook"
        cfg.webhook_url = ""
        problems = C.validate(cfg)
        assert any("webhook_url" in x for x in problems)


# ── pending 队列 ────────────────────────────────────────────────
class TestPending:
    def test_fail_then_ok(self, tmp_path):
        from douyin_dm import output as O
        cfg = C.Config()
        cfg.out_dir = tmp_path
        cfg.output_mode = "none"

        O.pending_fail(cfg, kind="video", title="t", error="boom",
                       hash_="h1", path="/tmp/a.mp4")
        items = O.load_pending(cfg)
        assert len(items) == 1
        assert items[0]["attempts"] == 1

        # 同一条再失败 → attempts +1，不新增
        O.pending_fail(cfg, kind="video", title="t", error="boom2",
                       hash_="h1", path="/tmp/a.mp4")
        items = O.load_pending(cfg)
        assert len(items) == 1
        assert items[0]["attempts"] == 2

        # 成功后移除
        O.pending_ok(cfg, O.item_id(items[0]))
        assert O.load_pending(cfg) == []

    def test_different_hash_separate_entries(self, tmp_path):
        from douyin_dm import output as O
        cfg = C.Config()
        cfg.out_dir = tmp_path
        O.pending_fail(cfg, kind="video", title="a", error="e", hash_="h1")
        O.pending_fail(cfg, kind="video", title="b", error="e", hash_="h2")
        assert len(O.load_pending(cfg)) == 2


# ── 发送端 dry-run ──────────────────────────────────────────────
class TestOutputDryRun:
    def test_none_mode_succeeds_silently(self, tmp_path):
        from douyin_dm import output as O
        cfg = C.Config()
        cfg.out_dir = tmp_path
        cfg.output_mode = "none"
        ok, err = O.send_item(cfg, {"kind": "video", "title": "x",
                                    "path": "/tmp/a.mp4"})
        assert ok is True
        assert err == ""

    def test_webhook_without_url_fails(self, tmp_path):
        from douyin_dm import output as O
        cfg = C.Config()
        cfg.out_dir = tmp_path
        cfg.output_mode = "webhook"
        cfg.webhook_url = ""
        ok, err = O.send_item(cfg, {"kind": "video", "title": "x"})
        assert ok is False
        assert "webhook_url" in err

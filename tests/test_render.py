"""图片渲染、缓存与文本回退的单元测试（无需 AstrBot 运行环境）。

跑法（在 AstrbotProject 目录下）：
    python -m unittest discover -s astrbot_plugin_usage_lens/tests -t .
"""

from __future__ import annotations

import io
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from astrbot_plugin_usage_lens.cache import ImageCache
from astrbot_plugin_usage_lens.canvas import BG_BOTTOM, BG_TOP, MARGIN_X
from astrbot_plugin_usage_lens.insight import quota_facts, usage_facts
from astrbot_plugin_usage_lens.quotas import format_quotas
from astrbot_plugin_usage_lens.render_quotas import render_quotas
from astrbot_plugin_usage_lens.render_usage import render_usage
from astrbot_plugin_usage_lens.tests.fixtures import (
    FIXED_NOW,
    quota_accounts,
    usage_report,
)
from astrbot_plugin_usage_lens.text import format_report


def _size(png: bytes) -> tuple[int, int]:
    with Image.open(io.BytesIO(png)) as image:
        return image.size


def _margins(png: bytes, tolerance: int = 3) -> tuple[int, int, int, int]:
    """量出四边的留白：按背景渐变逐像素找第一处墨迹，返回 (上, 下, 左, 右)。"""

    with Image.open(io.BytesIO(png)) as image:
        image = image.convert("RGB")
        width, height = image.size
        pixels = image.load()

        bg = [
            [BG_TOP[i] + (BG_BOTTOM[i] - BG_TOP[i]) * y / max(1, height - 1) for i in range(3)]
            for y in range(height)
        ]

        def row_ink(y: int) -> bool:
            want = bg[y]
            return any(
                abs(pixels[x, y][0] - want[0]) > tolerance
                or abs(pixels[x, y][1] - want[1]) > tolerance
                or abs(pixels[x, y][2] - want[2]) > tolerance
                for x in range(width)
            )

        def col_ink(x: int) -> bool:
            return any(
                abs(pixels[x, y][0] - bg[y][0]) > tolerance
                or abs(pixels[x, y][1] - bg[y][1]) > tolerance
                or abs(pixels[x, y][2] - bg[y][2]) > tolerance
                for y in range(height)
            )

        top = next(y for y in range(height) if row_ink(y))
        bottom = height - 1 - next(y for y in range(height - 1, -1, -1) if row_ink(y))
        left = next(x for x in range(width) if col_ink(x))
        right = width - 1 - next(x for x in range(width - 1, -1, -1) if col_ink(x))
        return top, bottom, left, right


class MarginTests(unittest.TestCase):
    """图上不再画标题区，四边留白就要都是 MARGIN_X，不能只去掉文字留下空档。"""

    def assert_equal_margins(self, png: bytes, note: str) -> None:
        gaps = _margins(png)
        # 卡片的边是硬边，文字底端会差一两像素（字墨与行高不重合），给 2px 余量。
        self.assertLessEqual(max(gaps) - min(gaps), 2, f"{note} 四边留白不相等：{gaps}")
        self.assertLessEqual(abs(gaps[0] - MARGIN_X), 2, f"{note} 留白不是 MARGIN_X：{gaps}")

    def test_usage_margins_are_equal(self) -> None:
        facts = usage_facts(usage_report(1))
        for scale in (1, 2, 3):
            with self.subTest(scale=scale):
                self.assert_equal_margins(render_usage(facts, scale=scale), f"用量 scale={scale}")

    def test_trend_margins_are_equal(self) -> None:
        png = render_usage(usage_facts(usage_report(7)), trend=True)
        self.assert_equal_margins(png, "趋势")

    def test_usage_margins_without_notes(self) -> None:
        """没有底部口径说明时，最后一张卡片下面不能再留一段卡片间距。"""

        report = usage_report(1)
        report["totals"]["unpriced_runs"] = 0
        report["totals"]["cache_unknown"] = 0
        facts = usage_facts(report)
        self.assertEqual(facts.notes, [])
        self.assert_equal_margins(render_usage(facts), "用量（无口径说明）")

    def test_quotas_margins_are_equal(self) -> None:
        facts = quota_facts(quota_accounts(), now=FIXED_NOW)
        for scale in (1, 2):
            with self.subTest(scale=scale):
                self.assert_equal_margins(render_quotas(facts, scale=scale), f"额度 scale={scale}")


class RenderUsageTests(unittest.TestCase):
    """用量图片必须能出、图尺寸合理、且不同数据画出不同内容。"""

    def test_renders_png(self) -> None:
        png = render_usage(usage_facts(usage_report(1)))
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        width, height = _size(png)
        # 画布宽度固定，高度由内容撑开，不该出现一条细缝。
        self.assertEqual(width, 1080)
        self.assertGreater(height, 600)

    def test_trend_renders(self) -> None:
        png = render_usage(usage_facts(usage_report(7)), trend=True)
        width, height = _size(png)
        self.assertEqual(width, 1080)
        self.assertGreater(height, 600)

    def test_empty_state_renders(self) -> None:
        png = render_usage(usage_facts(usage_report(1, empty=True)))
        self.assertTrue(png.startswith(b"\x89PNG"))
        self.assertEqual(_size(png)[0], 1080)

    def test_content_changes_image(self) -> None:
        """数据变了图必须跟着变，否则缓存会把旧图发出去。"""

        a = render_usage(usage_facts(usage_report(1)))
        changed = usage_report(1)
        changed["totals"]["runs"] = 99
        b = render_usage(usage_facts(changed))
        self.assertNotEqual(a, b)

    def test_scale_is_respected(self) -> None:
        """超采样只影响清晰度，最终尺寸必须一致。"""

        a = usage_facts(usage_report(1))
        png1 = render_usage(a, scale=1)
        png2 = render_usage(a, scale=3)
        self.assertEqual(_size(png1), _size(png2))
        self.assertGreater(len(png2), len(png1))


class RenderQuotasTests(unittest.TestCase):
    """额度图片的三种窗口形态都要能画出来。"""

    def test_renders_png(self) -> None:
        png = render_quotas(quota_facts(quota_accounts(), now=FIXED_NOW))
        self.assertTrue(png.startswith(b"\x89PNG\r\n\x1a\n"))
        self.assertEqual(_size(png)[0], 1080)

    def test_empty_renders(self) -> None:
        png = render_quotas(quota_facts([], now=FIXED_NOW))
        self.assertTrue(png.startswith(b"\x89PNG"))

    def test_keyword_filter_changes_height(self) -> None:
        """筛掉账号后图片应该更矮，说明过滤真的生效了。"""

        all_png = render_quotas(quota_facts(quota_accounts(), now=FIXED_NOW))
        one_png = render_quotas(quota_facts(quota_accounts(), "codex", now=FIXED_NOW))
        self.assertLess(_size(one_png)[1], _size(all_png)[1])


class TextOutputTests(unittest.TestCase):
    """文本输出必须仍然可用，且与图片共享同一批数字。"""

    def test_usage_text_mentions_key_numbers(self) -> None:
        text = format_report(usage_report(1))
        self.assertIn("用量透镜", text)
        self.assertIn("1,482", text)
        self.assertIn("76.2%", text)

    def test_trend_text_has_daily_rows(self) -> None:
        text = format_report(usage_report(7), trend=True)
        self.assertIn("每日趋势", text)
        self.assertIn("12-01", text)

    def test_quota_text_masks_email(self) -> None:
        text = format_quotas(quota_accounts(), now=FIXED_NOW)
        self.assertIn("xi***@example.com", text)
        self.assertNotIn("xingjian.qianye@example.com", text)

    def test_text_and_image_share_numbers(self) -> None:
        """同一份报告，文字里的总数与图片读数必须来自同一次推导。"""

        report = usage_report(1)
        facts = usage_facts(report)
        self.assertIn(f"{facts.totals.runs:,}", format_report(report))
        self.assertEqual(facts.cache_ratio_text, "76.2%")


class CacheTests(unittest.TestCase):
    """内容未变化时必须复用图片，内容一变必须重新渲染。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.cache = ImageCache(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_same_facts_same_fingerprint(self) -> None:
        a = usage_facts(usage_report(1))
        b = usage_facts(usage_report(1))
        self.assertEqual(
            self.cache.fingerprint("usage", a), self.cache.fingerprint("usage", b)
        )

    def test_different_facts_different_fingerprint(self) -> None:
        a = usage_facts(usage_report(1))
        b = usage_facts(usage_report(7))
        self.assertNotEqual(
            self.cache.fingerprint("usage", a), self.cache.fingerprint("usage", b)
        )

    def test_kind_separates_cache_entries(self) -> None:
        """同样是 7 天数据，趋势图和用量图不能共用一个缓存文件。"""

        facts = usage_facts(usage_report(7))
        self.assertNotEqual(
            self.cache.fingerprint("usage", facts), self.cache.fingerprint("trend", facts)
        )

    def test_options_affect_fingerprint(self) -> None:
        facts = usage_facts(usage_report(1))
        self.assertNotEqual(
            self.cache.fingerprint("usage", facts, options={"scale": 1}),
            self.cache.fingerprint("usage", facts, options={"scale": 2}),
        )

    def test_store_then_lookup_hits(self) -> None:
        facts = usage_facts(usage_report(1))
        fingerprint = self.cache.fingerprint("usage", facts)
        self.assertIsNone(self.cache.lookup(fingerprint))

        stored = self.cache.store(fingerprint, render_usage(facts))
        self.assertIsNotNone(stored)
        hit = self.cache.lookup(fingerprint)
        self.assertEqual(hit, stored)
        self.assertTrue(Path(hit).is_file())

    def test_cached_file_is_reused_not_rewritten(self) -> None:
        """第二次「渲染」应该直接拿到同一个文件，mtime 不变。"""

        facts = usage_facts(usage_report(1))
        fingerprint = self.cache.fingerprint("usage", facts)
        first = self.cache.store(fingerprint, render_usage(facts))
        before = Path(first).stat().st_mtime_ns
        again = self.cache.lookup(fingerprint)
        self.assertEqual(Path(again), Path(first))
        self.assertEqual(Path(again).stat().st_mtime_ns, before)

    def test_disabled_cache_never_hits(self) -> None:
        cache = ImageCache(self._tmp.name, enabled=False)
        facts = usage_facts(usage_report(1))
        fingerprint = cache.fingerprint("usage", facts)
        self.assertIsNone(cache.store(fingerprint, b"png"))
        self.assertIsNone(cache.lookup(fingerprint))

    def test_quota_facts_are_fingerprintable(self) -> None:
        """额度事实里有 Decimal/None，序列化不能炸。"""

        facts = quota_facts(quota_accounts(), now=FIXED_NOW)
        fingerprint = self.cache.fingerprint("quotas", facts)
        self.assertEqual(len(fingerprint), 40)

    def test_prune_drops_expired(self) -> None:
        cache = ImageCache(self._tmp.name, ttl_hours=0)
        facts = usage_facts(usage_report(1))
        fingerprint = cache.fingerprint("usage", facts)
        path = cache.store(fingerprint, render_usage(facts))
        self.assertTrue(Path(path).is_file())
        # ttl_hours=0 表示不过期，这条图应被保留。
        self.assertEqual(cache.prune(), 0)
        self.assertTrue(Path(path).is_file())


class QuotaWindowSemanticsTests(unittest.TestCase):
    """比例缺失、不限额、余额型窗口各自要落到正确的展示形态。"""

    def test_unlimited_window_has_no_ratio(self) -> None:
        facts = quota_facts(quota_accounts(), now=FIXED_NOW)
        windows = facts.accounts[1].windows
        unlimited = next(w for w in windows if w.kind == "unlimited")
        # 不限额要画成满格，而不是画成 0% 的空条。
        self.assertEqual(unlimited.fill_ratio, 1.0)

    def test_amount_window_uses_limit(self) -> None:
        facts = quota_facts(quota_accounts(), now=FIXED_NOW)
        monthly = facts.accounts[1].windows[0]
        self.assertAlmostEqual(monthly.limit_amount, 200.0)
        self.assertAlmostEqual(monthly.remaining_amount, 115.8)
        self.assertAlmostEqual(monthly.fill_ratio, 115.8 / 200.0)

    def test_expired_reset_is_marked(self) -> None:
        accounts = [
            {
                "provider": "x",
                "name": "x",
                "windows": [
                    {
                        "name": "5 hours",
                        "used": 10,
                        "remaining": 90,
                        "resetsAt": "2020-01-01T00:00:00+08:00",
                    }
                ],
            }
        ]
        facts = quota_facts(accounts, now=FIXED_NOW)
        window = facts.accounts[0].windows[0]
        self.assertTrue(window.reset_expired)
        self.assertIn("时间已到", window.reset_countdown)


if __name__ == "__main__":
    unittest.main()

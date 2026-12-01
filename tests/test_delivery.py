"""端到端测试：用最小 AstrBot 桩跑通命令，验证图片优先与文本回退。

跑法（在 AstrbotProject 目录下）：
    python -m unittest astrbot_plugin_usage_lens.tests.test_delivery
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
import types
import unittest
from pathlib import Path

from astrbot_plugin_usage_lens.cache import ImageCache
from astrbot_plugin_usage_lens.insight import quota_facts, usage_facts
from astrbot_plugin_usage_lens.quotas import format_quota_facts
from astrbot_plugin_usage_lens.tests.fixtures import FIXED_NOW, quota_accounts, usage_report
from astrbot_plugin_usage_lens.text import format_usage_facts


def _install_stubs() -> None:
    """注入最小 AstrBot 模块桩，让 main.py 可以脱离宿主导入。

    main.py 在模块级导入了 astrbot.api 等宿主模块；测试环境没有它们，
    这里只补到「导入不报错」为止，不模拟宿主行为。
    """

    if "astrbot" in sys.modules:
        return

    astrbot = types.ModuleType("astrbot")
    api = types.ModuleType("astrbot.api")
    event = types.ModuleType("astrbot.api.event")
    star = types.ModuleType("astrbot.api.star")
    web = types.ModuleType("astrbot.api.web")
    utils = types.ModuleType("astrbot.core.utils.astrbot_path")

    class _Logger:
        def __getattr__(self, _name):
            return lambda *a, **k: None

    api.AstrBotConfig = dict
    api.logger = _Logger()

    class _Filter:
        @staticmethod
        def command(*_a, **_k):
            def wrap(fn):
                return fn

            return wrap

    event.AstrMessageEvent = object
    event.filter = _Filter()

    class _Star:
        def __init__(self, *_a, **_k):
            pass

    star.Context = object
    star.Star = _Star

    web.AstrBotConfig = dict
    web.request = types.SimpleNamespace(username="", query={})
    web.error_response = lambda *a, **k: None
    web.json_response = lambda *a, **k: None
    utils.get_astrbot_temp_path = lambda: tempfile.gettempdir()

    core = types.ModuleType("astrbot.core")
    core_utils = types.ModuleType("astrbot.core.utils")
    for name, module in (
        ("astrbot", astrbot),
        ("astrbot.api", api),
        ("astrbot.api.event", event),
        ("astrbot.api.star", star),
        ("astrbot.api.web", web),
        ("astrbot.core", core),
        ("astrbot.core.utils", core_utils),
        ("astrbot.core.utils.astrbot_path", utils),
    ):
        sys.modules[name] = module


_install_stubs()

from astrbot_plugin_usage_lens.main import UsageLens  # noqa: E402


class _Event:
    """够用的消息事件桩：记录被发出的图片与文本。"""

    def __init__(self, admin: bool = True) -> None:
        self._admin = admin
        self.images: list[str] = []
        self.texts: list[str] = []

    def is_admin(self) -> bool:
        return self._admin

    def plain_result(self, text: str):
        return ("text", text)

    def image_result(self, path: str):
        return ("image", path)

    def stop_event(self) -> None:
        return None


def _collect(agen):
    async def run():
        return [item async for item in agen]

    return asyncio.run(run())


class DeliveryTests(unittest.TestCase):
    """图片优先、失败回退、纯文本模式三条路径。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.plugin = UsageLens.__new__(UsageLens)
        self.plugin.config = {"output_mode": "image", "render_scale": 2}
        self.plugin.image_cache = ImageCache(self._tmp.name)
        self.plugin._render_available = True

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_usage_returns_image_when_render_works(self) -> None:
        facts = usage_facts(usage_report(1))
        event = _Event()
        results = _collect(self.plugin._deliver(event, "usage", facts, "TEXT"))
        self.assertEqual(results[0][0], "image")
        self.assertTrue(Path(results[0][1]).is_file())

    def test_quota_returns_image(self) -> None:
        facts = quota_facts(quota_accounts(), now=FIXED_NOW)
        event = _Event()
        results = _collect(self.plugin._deliver(event, "quotas", facts, "TEXT"))
        self.assertEqual(results[0][0], "image")

    def test_text_mode_never_renders(self) -> None:
        self.plugin.config["output_mode"] = "text"
        facts = usage_facts(usage_report(1))
        results = _collect(self.plugin._deliver(_Event(), "usage", facts, "TEXT"))
        self.assertEqual(results, [("text", "TEXT")])

    def test_render_failure_falls_back_to_text(self) -> None:
        """渲染抛异常时必须退回文本，用户不能拿不到结果。"""

        self.plugin._render_available = False
        facts = usage_facts(usage_report(1))
        results = _collect(self.plugin._deliver(_Event(), "usage", facts, "TEXT"))
        self.assertEqual(results, [("text", "TEXT")])

    def test_breakage_inside_render_falls_back(self) -> None:
        """即使探测说能渲染，真正画图崩了也要退文本。"""

        broken = usage_facts(usage_report(1))
        broken.totals.runs = "not-an-int"  # 让渲染阶段取格式化时报错
        results = _collect(self.plugin._deliver(_Event(), "usage", broken, "TEXT"))
        self.assertEqual(results[0][0], "text")

    def test_same_content_reuses_cached_file(self) -> None:
        """连续两次同样内容，第二次必须命中缓存、拿到同一个文件。"""

        facts = usage_facts(usage_report(1))
        first = _collect(self.plugin._deliver(_Event(), "usage", facts, "TEXT"))
        second = _collect(self.plugin._deliver(_Event(), "usage", facts, "TEXT"))
        self.assertEqual(first[0][1], second[0][1])
        # 缓存目录里应该只有一个 PNG。
        pngs = list(Path(self._tmp.name).glob("*.png"))
        self.assertEqual(len(pngs), 1)


if __name__ == "__main__":
    unittest.main()

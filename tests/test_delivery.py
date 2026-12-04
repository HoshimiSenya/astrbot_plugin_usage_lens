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


def _install_fake_botpy() -> None:
    """装一个最小假 botpy，让 media._api 里的 Route 能构造出来。"""

    if "botpy" in sys.modules:
        return
    fake_botpy = types.ModuleType("botpy")
    fake_http = types.ModuleType("botpy.http")
    fake_http.Route = lambda method, path, **kw: types.SimpleNamespace(
        method=method, path=path
    )
    fake_botpy.http = fake_http
    sys.modules["botpy"] = fake_botpy
    sys.modules["botpy.http"] = fake_http


def _fake_event(handler) -> object:
    """造一个只带 bot.api._http 的事件，供 media 模块用。"""

    class _HTTP:
        async def request(self, route, **kwargs):
            return await handler(route, kwargs)

    return types.SimpleNamespace(
        bot=types.SimpleNamespace(api=types.SimpleNamespace(_http=_HTTP()))
    )


class _Event:
    """够用的消息事件桩：记录被发出的图片与文本。"""

    def __init__(self, admin: bool = True, platform: str = "aiocqhttp") -> None:
        self._admin = admin
        self._platform = platform
        self.images: list[str] = []
        self.texts: list[str] = []
        self.markdown_flags: list[bool | None] = []

    def is_admin(self) -> bool:
        return self._admin

    def get_platform_name(self) -> str:
        return self._platform

    def plain_result(self, text: str):
        event = self

        class _Result(tuple):
            """既是 ("text", text) 元组，又能链式调用 use_markdown。"""

            def use_markdown(self, use: bool | None = True):
                event.markdown_flags.append(use)
                return self

        return _Result(("text", text))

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
        from astrbot_plugin_usage_lens.media import MediaCache

        self.plugin.media_cache = MediaCache(Path(self._tmp.name) / "media.json")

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




class MarkdownDeliveryTests(unittest.TestCase):
    """QQ 官方机器人走 markdown：优先内联图片，失败退回文字 markdown。"""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.plugin = UsageLens.__new__(UsageLens)
        self.plugin.config = {"output_mode": "auto", "render_scale": 2}
        self.plugin.image_cache = ImageCache(self._tmp.name)
        self.plugin._render_available = True
        from astrbot_plugin_usage_lens.media import MediaCache

        self.plugin.media_cache = MediaCache(Path(self._tmp.name) / "media.json")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_qq_official_embeds_image_in_markdown(self) -> None:
        """上传成功时输出内联图片语法，并带真实尺寸。"""

        from astrbot_plugin_usage_lens import main as plugin_main

        _install_fake_botpy()

        async def fake_upload(event, png, cache=None, **kwargs):
            return "qqbot-media://image/v1/tok"

        original = plugin_main.upload_image
        plugin_main.upload_image = fake_upload
        try:
            facts = usage_facts(usage_report(1))
            event = _Event(platform="qq_official")
            results = _collect(self.plugin._deliver(event, "usage", facts, "TEXT"))
        finally:
            plugin_main.upload_image = original

        self.assertEqual(len(results), 1)
        self.assertIn("qqbot-media://image/v1/tok", results[0][1])
        from astrbot_plugin_usage_lens.canvas import CANVAS_W

        self.assertIn(f"#{CANVAS_W}px", results[0][1])
        self.assertEqual(event.markdown_flags, [True])

    def test_markdown_falls_back_to_text_when_upload_fails(self) -> None:
        """上传失败要退回文字 markdown，不能什么都不发。"""

        from astrbot_plugin_usage_lens import main as plugin_main

        _install_fake_botpy()

        async def fake_upload(event, png, cache=None, **kwargs):
            return None

        original = plugin_main.upload_image
        plugin_main.upload_image = fake_upload
        try:
            facts = usage_facts(usage_report(1))
            event = _Event(platform="qq_official")
            results = _collect(self.plugin._deliver(event, "usage", facts, "纯文本内容"))
        finally:
            plugin_main.upload_image = original

        self.assertEqual(len(results), 1)
        self.assertIn("纯文本内容", results[0][1])
        self.assertEqual(event.markdown_flags, [True])

    def test_other_platform_still_returns_image(self) -> None:
        """非 QQ 官方平台保持图片输出。"""

        facts = usage_facts(usage_report(1))
        event = _Event(platform="aiocqhttp")
        results = _collect(self.plugin._deliver(event, "usage", facts, "TEXT"))
        self.assertEqual(results[0][0], "image")
        self.assertEqual(event.markdown_flags, [])

    def test_markdown_image_switch_off(self) -> None:
        """关掉 markdown_image 后，QQ 平台也只发文字 markdown。"""

        self.plugin.config["markdown_image"] = False
        facts = usage_facts(usage_report(1))
        event = _Event(platform="qq_official")
        results = _collect(self.plugin._deliver(event, "usage", facts, "纯文本内容"))
        self.assertIn("纯文本内容", results[0][1])
        self.assertNotIn("![](", results[0][1])



class MediaUploadTests(unittest.TestCase):
    """素材上传与清理：三步流程、撞上限自愈、只删自己的。"""

    def setUp(self) -> None:
        _install_fake_botpy()
        from astrbot_plugin_usage_lens.media import MediaCache

        self._tmp = tempfile.TemporaryDirectory()
        self.cache = MediaCache(Path(self._tmp.name) / "m.json")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_upload_three_steps(self) -> None:
        """prepare -> PUT -> complete，返回引用。"""

        import hashlib

        from astrbot_plugin_usage_lens import media

        calls: list[str] = []

        async def handler(route, kwargs):
            calls.append(route.path)
            if route.path.endswith("/prepare"):
                return {"upload_id": "u1", "presigned_url": "https://x"}
            if route.method == "GET":
                return {"images": [], "next_cursor": ""}
            return {"image_id": "i1", "url": "qqbot-media://t", "ttl": 1}

        original = media._put_presigned
        media._put_presigned = lambda url, data: "etag"
        try:
            png = b"\x89PNG\r\n\x1a\n" + b"x" * 64
            url = asyncio.run(media.upload_image(_fake_event(handler), png, self.cache))
        finally:
            media._put_presigned = original

        self.assertEqual(url, "qqbot-media://t")
        self.assertTrue(any(c.endswith("/prepare") for c in calls))
        self.assertTrue(any(c.endswith("/complete") for c in calls))

    def test_cleanup_spares_other_plugins(self) -> None:
        """清理只动 usage_lens_ 前缀的素材。"""

        from astrbot_plugin_usage_lens import media

        deleted: list[str] = []

        async def handler(route, kwargs):
            if route.method == "GET":
                return {
                    "images": [
                        {"image_id": "a4", "file_name": "usage_lens_4.png", "created_at": 40},
                        {"image_id": "a3", "file_name": "usage_lens_3.png", "created_at": 30},
                        {"image_id": "a2", "file_name": "usage_lens_2.png", "created_at": 20},
                        {"image_id": "a1", "file_name": "usage_lens_1.png", "created_at": 10},
                        {"image_id": "other", "file_name": "task_list_9.png", "created_at": 5},
                    ],
                    "next_cursor": "",
                }
            if route.method == "DELETE":
                deleted.append(route.path)
                return {}
            return {}

        removed = asyncio.run(
            media.cleanup_images(_fake_event(handler), self.cache, keep=2)
        )
        self.assertEqual(removed, 2)
        self.assertFalse(any("other" in d for d in deleted), "别的插件素材不能删")
        self.assertFalse(any("a4" in d for d in deleted), "最新的要留")

if __name__ == "__main__":
    unittest.main()

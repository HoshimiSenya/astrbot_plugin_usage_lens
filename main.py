"""Chat commands for Magpie gateway usage reports."""

import asyncio
from datetime import datetime
from pathlib import Path

import httpx

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star
from astrbot.api.web import error_response, json_response, request

from .cache import ImageCache
from .insight import quota_facts, usage_facts
from .media import MediaCache, image_markdown, upload_image
from .quotas import collect_quotas, format_quota_facts
from .stats import CN_TIME, collect_usage
from .text import format_usage_facts

HELP = """用量透镜 · Usage Lens
/用量 [天数] — Magpie Token、缓存命中率、费用和模型排行
/用量趋势 — Magpie 近 7 个自然日趋势图与每日明细
/额度 [账号或厂商关键词] — 各账号剩余额度、已用比例和重置时间
/用量帮助 — 查看帮助
例：/用量、/用量 7、/用量趋势、/额度、/额度 codex
数据来自 Magpie 网关，覆盖其全部 Agent；用量和额度查询仅限 AstrBot 管理员。
天数支持 1–30，也可填写 今天、7天、30天。
费用直接使用 Magpie 返回的美元估算。
缓存命中率 = 缓存读取 ÷ 全部已知缓存状态的输入。
默认返回图片，可在插件配置中改为纯文本。"""

DEFAULT_CACHE_MAX_MB = 32
DEFAULT_CACHE_TTL_HOURS = 168
DEFAULT_SCALE = 2
LOG_PREFIX = "[用量透镜]"

# 原生支持 markdown 卡片的消息平台。QQ 官方机器人走 msg_type=2 通道，
# 图片内联进 markdown 后按原尺寸展开，比发图片附件（缩略图）大得多。
MARKDOWN_PLATFORMS = frozenset({"qq_official"})

# QQ 素材引用缓存文件名，和图片缓存放同一个插件数据目录。
MEDIA_CACHE_FILE = "media_cache.json"


def _config_bool(config, key: str, default: bool) -> bool:
    """读取布尔配置。AstrBot 的 WebUI 可能把值存成字符串，这里统一兜住。"""

    value = config.get(key, default)
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on", "是", "开启"}
    return bool(default if value is None else value)


def _config_int(config, key: str, default: int) -> int:
    """读取整数配置，非法值退回默认值。"""

    try:
        return int(config.get(key, default))
    except (TypeError, ValueError):
        return default


def _config_str(config, key: str, default: str = "") -> str:
    """读取字符串配置，None 视为默认值。"""

    value = config.get(key, default)
    return default if value is None else str(value)


def _png_size(png: bytes) -> tuple[int, int]:
    """读 PNG 尺寸，用来给 markdown 图片写 #宽px #高px。"""

    try:
        import io

        from PIL import Image

        with Image.open(io.BytesIO(png)) as image:
            return image.size
    except Exception:  # noqa: BLE001 - 拿不到尺寸就用常见画布宽度兜底
        return (1080, 1600)


def _markdown_alt(kind: str, trend: bool) -> str:
    """markdown 图片的替代文字，同时当作卡片标题。"""

    if kind == "quotas":
        return "账号额度"
    return "用量趋势" if trend else "用量报告"


def _plugin_data_dir() -> Path:
    """插件自己的数据目录，用来缓存图片。

    优先用 AstrBot 官方的 plugin_data 目录（升级/重装插件不会丢），
    老版本没有这个工具函数时退回插件目录下的 data/。
    """

    try:
        from astrbot.core.utils.astrbot_path import get_astrbot_plugin_data_path

        base = Path(get_astrbot_plugin_data_path()) / "astrbot_plugin_usage_lens"
    except Exception:  # noqa: BLE001 - 老版本 AstrBot 没有这个模块
        base = Path(__file__).resolve().parent / "data"
    return base / "image_cache"


class UsageLens(Star):
    """Expose read-only usage reports from Magpie's gateway API."""

    def __init__(self, context: Context, config: AstrBotConfig):
        """Store dashboard-managed gateway connection settings.

        Args:
            context: Active AstrBot runtime.
            config: Magpie gateway URL, API key, and timeout settings.
        """
        super().__init__(context)
        self.config = config

        self.image_cache = ImageCache(
            _plugin_data_dir(),
            enabled=_config_bool(config, "image_cache", True),
            max_bytes=max(0, _config_int(config, "cache_max_mb", DEFAULT_CACHE_MAX_MB))
            * 1024
            * 1024,
            ttl_hours=float(
                max(0, _config_int(config, "cache_ttl_hours", DEFAULT_CACHE_TTL_HOURS))
            ),
        )
        # QQ 素材引用缓存：同一张图只上传一次，之后反复用同一个 qqbot-media:// 链接。
        self.media_cache = MediaCache(_plugin_data_dir().parent / MEDIA_CACHE_FILE)

        # 渲染依赖 Pillow 与中文字体，两者都可能在精简系统上缺失。
        # 先探一次，缺了就整场走文字，避免每次命令都抛异常刷日志。
        self._render_available = self._probe_render()
        if not self._render_available:
            logger.warning(f"{LOG_PREFIX} Pillow 或中文字体不可用，将以文字模式输出")

    async def initialize(self):
        """Register authenticated endpoints used by the built-in plugin view."""
        for path, handler, description in (
            ("usage", self.page_usage, "Read Magpie usage dashboard"),
            ("quotas", self.page_quotas, "Read Magpie account allowances"),
        ):
            self.context.register_web_api(
                f"/astrbot_plugin_usage_lens/{path}", handler, ["GET"], description
            )

    async def page_usage(self):
        """Return usage data to the authenticated dashboard administrator.

        Returns:
            A usage report or a public validation or connection error.
        """
        admin = self.context.get_config().get("dashboard", {}).get("username")
        if not request.username or request.username != admin:
            return error_response(
                "仅 AstrBot 管理员可查看 Magpie 用量。", status_code=403
            )
        try:
            report = await collect_usage(
                str(self.config.get("magpie_url", "http://127.0.0.1:3425")).strip(),
                str(self.config.get("magpie_api_key", "magpie")).strip(),
                days=int(request.query.get("days", "7")),
                timeout=float(self.config.get("timeout_seconds", 15)),
            )
        except ValueError:
            return error_response("无法读取用量，请检查查询天数及 Magpie 配置。")
        except httpx.HTTPError:
            return error_response(
                "连接 Magpie 用量接口失败，请检查网关地址和密钥。", status_code=502
            )
        return json_response(
            {"report": report, "updated_at": datetime.now(CN_TIME).isoformat()},
            headers={"Cache-Control": "no-store"},
        )

    async def page_quotas(self):
        """Return only displayable allowance fields, with masked account emails.

        Returns:
            Account cards or a public connection error.
        """
        admin = self.context.get_config().get("dashboard", {}).get("username")
        if not request.username or request.username != admin:
            return error_response(
                "仅 AstrBot 管理员可查看 Magpie 账号额度。", status_code=403
            )
        try:
            accounts = await collect_quotas(
                str(self.config.get("magpie_url", "http://127.0.0.1:3425")).strip(),
                str(self.config.get("magpie_api_key", "magpie")).strip(),
                timeout=float(self.config.get("timeout_seconds", 15)),
            )
        except ValueError:
            return error_response("无法读取账号额度，请检查 Magpie 配置。")
        except httpx.HTTPError:
            return error_response(
                "连接 Magpie 额度接口失败，请检查网关地址和密钥。", status_code=502
            )
        cards = []
        for account in accounts:
            card = {
                field: account[field]
                for field in (
                    "provider",
                    "name",
                    "alias",
                    "user",
                    "plan",
                    "balance",
                    "asOf",
                    "readAt",
                    "readDeferred",
                )
                if field in account
            }
            if account.get("error"):
                card["error"] = "账号额度读取失败，请在 Magpie 中查看详情。"
            for field in ("name", "alias", "user"):
                value = str(card.get(field) or "")
                if "@" in value:
                    local, domain = value.rsplit("@", 1)
                    card[field] = f"{local[:2]}***@{domain}"
            card["windows"] = [
                {
                    field: window[field]
                    for field in (
                        "name",
                        "used",
                        "remaining",
                        "resetsAt",
                        "display",
                        "text",
                        "amount",
                        "limit",
                        "unit",
                        "pool",
                        "balance",
                        "unlimited",
                    )
                    if field in window
                }
                for window in account.get("windows", [])
            ]
            cards.append(card)
        return json_response(
            {"accounts": cards, "updated_at": datetime.now(CN_TIME).isoformat()},
            headers={"Cache-Control": "no-store"},
        )

    # ────────────────────────── 命令 ──────────────────────────

    @filter.command("用量", alias={"usage"})
    async def usage(
        self, event: AstrMessageEvent, days: str = "1", scope: str = "全局"
    ):
        """Show usage totals and estimated costs for a calendar period.

        Args:
            event: Incoming chat command.
            days: Calendar day count or a supported Chinese period label.
            scope: Optional global scope retained for existing commands.
        """
        if days in {"全局", "global"}:
            days, scope = "1", "全局"
        period = {"今天": "1", "7天": "7", "30天": "30"}.get(days, days)
        try:
            count = int(period)
        except ValueError:
            yield event.plain_result("天数须为 1–30，例如 /用量 7。\n" + HELP)
            return
        async for result in self.send_report(event, count, scope):
            yield result

    @filter.command("用量趋势", alias={"usage_trend"})
    async def trend(self, event: AstrMessageEvent, scope: str = "全局"):
        """Show seven local calendar days as a stacked bar chart.

        Args:
            event: Incoming chat command.
            scope: Optional global scope retained for existing commands.
        """
        async for result in self.send_report(event, 7, scope, trend=True):
            yield result

    @filter.command("用量帮助", alias={"usage_help"})
    async def help(self, event: AstrMessageEvent):
        """Show available commands and the Magpie data source.

        Args:
            event: Incoming chat command.
        """
        yield event.plain_result(HELP)

    @filter.command("额度", alias={"账号额度", "magpie_quota"})
    async def quotas(self, event: AstrMessageEvent, keyword: str = ""):
        """Show account quota windows, remaining amounts, and reset clocks.

        Args:
            event: Incoming chat command and permission context.
            keyword: Optional account or provider substring.
        """
        if not event.is_admin():
            yield event.plain_result("Magpie 账号额度仅限 AstrBot 管理员查询。")
            return
        try:
            accounts = await collect_quotas(
                base_url=str(
                    self.config.get("magpie_url", "http://127.0.0.1:3425")
                ).strip(),
                api_key=str(self.config.get("magpie_api_key", "magpie")).strip(),
                timeout=float(self.config.get("timeout_seconds", 15)),
            )
        except ValueError as exc:
            yield event.plain_result(str(exc))
            return
        except httpx.TimeoutException:
            yield event.plain_result("读取 Magpie 账号额度超时，请稍后重试。")
            return
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status in {401, 403}:
                text = "Magpie 拒绝访问，请检查网关密钥的额度读取权限。"
            elif status == 404:
                text = "Magpie 额度接口不存在，请检查网关根地址及 Magpie 版本。"
            else:
                text = f"Magpie 额度接口返回 HTTP {status}。"
            yield event.plain_result(text)
            return
        except httpx.RequestError:
            yield event.plain_result("连接 Magpie 失败，请检查插件中的网关地址。")
            return
        except Exception:
            logger.exception("Usage Lens failed to read Magpie account quotas")
            yield event.plain_result("读取 Magpie 账号额度失败，请查看插件日志。")
            return

        facts = quota_facts(accounts, keyword)
        async for result in self._deliver(
            event, "quotas", facts, format_quota_facts(facts)
        ):
            yield result

    # ────────────────────────── 输出 ──────────────────────────

    async def send_report(
        self, event: AstrMessageEvent, days: int, scope: str, trend: bool = False
    ):
        """Check administrator access, query Magpie, and deliver a report.

        Args:
            event: Incoming chat command and permission context.
            days: Number of local calendar days to include.
            scope: Optional global scope name.
            trend: Whether to render a seven-day trend image.
        """
        if not event.is_admin():
            yield event.plain_result("Magpie 用量仅限 AstrBot 管理员查询。")
            return
        if scope not in {"全局", "global"}:
            yield event.plain_result(
                "当前数据源为 Magpie 全局用量，请使用 /用量 或 /用量 7。"
            )
            return
        try:
            report = await collect_usage(
                base_url=str(
                    self.config.get("magpie_url", "http://127.0.0.1:3425")
                ).strip(),
                api_key=str(self.config.get("magpie_api_key", "magpie")).strip(),
                days=days,
                timeout=float(self.config.get("timeout_seconds", 15)),
            )
        except ValueError as exc:
            yield event.plain_result(str(exc))
            return
        except httpx.TimeoutException:
            yield event.plain_result("读取 Magpie 用量超时，请确认网关正在运行。")
            return
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status in {401, 403}:
                message = "Magpie 拒绝访问，请检查网关密钥和用量读取权限。"
            elif status == 404:
                message = "Magpie 用量接口不存在，请检查网关根地址及 Magpie 版本。"
            else:
                message = f"Magpie 用量接口返回 HTTP {status}。"
            yield event.plain_result(message)
            return
        except httpx.RequestError:
            yield event.plain_result("连接 Magpie 失败，请检查插件中的网关地址。")
            return
        except Exception:
            logger.exception("Usage Lens failed to read Magpie usage")
            yield event.plain_result("读取 Magpie 用量失败，请查看插件日志。")
            return

        facts = usage_facts(report)
        async for result in self._deliver(
            event,
            "trend" if trend else "usage",
            facts,
            format_usage_facts(facts, trend),
            trend=trend,
        ):
            yield result

    def _should_use_markdown(self, event) -> bool:
        """判断这次该不该用 markdown 卡片输出。

        判定顺序：显式配置 markdown -> 用；显式配置 image/text -> 不用；
        auto（默认）-> 看平台是否原生支持 markdown。
        做成 auto 而不是「检测到就强制」，是因为 platform_meta.name 只反映适配器
        类型，不代表这个机器人真开通了 markdown 权限——留个开关能覆盖。
        """

        mode = _config_str(self.config, "output_mode", "auto").strip().lower()
        if mode == "markdown":
            return True
        if mode in {"image", "text"}:
            return False
        try:
            platform_name = str(event.get_platform_name() or "").strip().lower()
        except Exception:  # noqa: BLE001 - 老版本事件对象可能没有这个方法
            return False
        return platform_name in MARKDOWN_PLATFORMS

    async def _markdown_image(self, event, kind: str, facts, trend: bool = False) -> str | None:
        """渲染图片并上传到素材库，返回可内联进 markdown 的图片语法。

        任何一步失败都返回 None，由调用方退回文字。
        """

        if not self._render_available:
            return None
        if not _config_bool(self.config, "markdown_image", True):
            return None
        try:
            path = await self._render_cached(kind, facts, trend=trend)
            if path is None:
                return None
            png = await asyncio.to_thread(path.read_bytes)
            url = await upload_image(event, png, self.media_cache)
            if not url:
                logger.warning(
                    f"{LOG_PREFIX} 素材上传失败，本次退回文字输出（图片模式仍可用）"
                )
                return None
            width, height = _png_size(png)
            return image_markdown(url, width, height, alt=_markdown_alt(kind, trend))
        except Exception:  # noqa: BLE001 - 图发不出去就退回文字，不能让命令失败
            logger.debug(f"{LOG_PREFIX} markdown 内联图片失败，退回文字输出", exc_info=True)
            return None

    async def _deliver(self, event, kind: str, facts, text: str, trend: bool = False):
        """图片优先，失败或关闭时回退文字。

        用户永远拿得到结果：渲染出错只影响「有没有图」，不影响「有没有答案」。
        支持 markdown 的平台（QQ 官方机器人）走内联图片，客户端按原尺寸展开，
        比图片附件缩略图大得多。
        """

        mode = _config_str(self.config, "output_mode", "auto").strip().lower()
        if self._should_use_markdown(event):
            markdown = await self._markdown_image(event, kind, facts, trend=trend)
            if markdown:
                yield event.plain_result(markdown).use_markdown(True)
                return
            # 内联图片失败：仍然用 markdown 通道发文字，排版比纯文本好看。
            yield event.plain_result(f"**{_markdown_alt(kind, trend)}**\n\n{text}").use_markdown(True)
            return

        wants_image = mode != "text"
        if wants_image and self._render_available:
            path = await self._render_cached(kind, facts, trend=trend)
            if path is not None:
                yield event.image_result(str(path))
                return
            logger.warning(f"{LOG_PREFIX} 图片渲染失败，本次改为文字输出")
        yield event.plain_result(text)

    async def _render_cached(self, kind: str, facts, *, trend: bool = False) -> Path | None:
        """按内容指纹取图：命中就复用，没命中就渲染并写回缓存。"""

        options = {"scale": self._scale(), "trend": bool(trend)}
        fingerprint = self.image_cache.fingerprint(kind, facts, options=options)
        cached = self.image_cache.lookup(fingerprint)
        if cached is not None:
            logger.debug(f"{LOG_PREFIX} 命中图片缓存，复用 {cached.name}")
            return cached

        try:
            png = await asyncio.to_thread(self._render, kind, facts, trend, options["scale"])
        except Exception:  # noqa: BLE001 - 渲染失败的兜底由调用方负责
            logger.exception(f"{LOG_PREFIX} 渲染图片失败")
            return None

        stored = self.image_cache.store(fingerprint, png)
        if stored is not None:
            return stored

        # 缓存写不进去（磁盘满/权限问题）时，仍然要能把图发出去：
        # 换到系统临时目录再写一次，那是最后一道可写的地方。
        try:
            import tempfile

            fd, temp_path = tempfile.mkstemp(prefix="astrbot_usage_lens_", suffix=".png")
            import os

            with os.fdopen(fd, "wb") as handle:
                handle.write(png)
            return Path(temp_path)
        except OSError:
            logger.exception(f"{LOG_PREFIX} 图片写入失败")
            return None

    def _scale(self) -> int:
        return min(4, max(1, _config_int(self.config, "render_scale", DEFAULT_SCALE)))

    @staticmethod
    def _render(kind: str, facts, trend: bool, scale: int) -> bytes:
        """同步渲染入口，放到线程里跑，避免阻塞事件循环。"""

        from .render_quotas import render_quotas
        from .render_usage import render_usage

        if kind == "quotas":
            return render_quotas(facts, scale=scale)
        return render_usage(facts, trend=trend, scale=scale)

    def _probe_render(self) -> bool:
        """探测 Pillow 与中文字体是否就绪。"""

        try:
            import PIL  # noqa: F401
        except Exception:  # noqa: BLE001
            return False
        try:
            from .fonts import find_cjk_font

            find_cjk_font(False)
            find_cjk_font(True)
        except Exception as exc:  # noqa: BLE001 - 字体缺失属于可预期的降级场景
            logger.info(f"{LOG_PREFIX} 未找到可用中文字体：{exc}")
            return False
        return True

    async def terminate(self) -> None:
        """插件被停用时顺手清一次缓存，别把过期图片一直留在磁盘上。"""

        try:
            self.image_cache.prune()
        except Exception:  # noqa: BLE001 - 清理失败不影响卸载
            logger.debug(f"{LOG_PREFIX} 退出时清理图片缓存失败", exc_info=True)

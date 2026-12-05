"""把用量与额度的原始数据推导成「事实」，供文字与图片两种输出共用。

图文一致不能靠两份各自实现来保证：只要推导逻辑写两遍，早晚会漂。
所以这里只做一次推导，`stats.format_report` / `quotas.format_quotas` 用这些
字段拼文字，`render` 用同一批字段画图 —— 两边看到的数字、比例、倒计时
必然来自同一处计算。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from math import isfinite

from .stats import CN_TIME, TOKEN_FIELDS

# 额度窗口的中文名。Magpie 用英文窗口名，直接印在中文报告里很突兀。
WINDOW_NAMES = {"5 hours": "5 小时", "7 days": "7 天", "Month": "月度"}


def mask_email(value: str) -> str:
    """遮罩邮箱本地部分，只留前两位。"""

    if "@" not in value:
        return value
    local, domain = value.rsplit("@", 1)
    return f"{local[:2]}***@{domain}"


def _number(value) -> float | None:
    """只接受有限实数，其余（None、字符串、NaN）一律当「未提供」。"""

    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if isfinite(value) else None


def _trim(value: float) -> str:
    """把 63.0 打印成 63，和上游 `:g` 的处理保持一致。"""

    return f"{value:g}"


# ────────────────────────── 用量 ──────────────────────────


@dataclass
class TokenBucket:
    """一份四段式 Token 构成，代表总计或单个模型/单日。"""

    runs: int
    input_other: int
    input_cached: int
    cache_write: int
    cache_unknown: int
    output: int
    cost: Decimal
    unpriced_runs: int

    @property
    def tokens_with_cache(self) -> int:
        """含缓存读写的总 Token，也是报告主口径。"""

        return self.input_other + self.input_cached + self.cache_write + self.output

    @property
    def input_total(self) -> int:
        """输入侧总量（未缓存 + 缓存读取 + 缓存写入）。"""

        return self.input_other + self.input_cached + self.cache_write

    @property
    def known_input(self) -> int:
        """可判定缓存状态的输入量，作为命中率分母。"""

        return max(0, self.input_total - self.cache_unknown)

    @property
    def cache_ratio(self) -> float | None:
        """缓存命中率；分母为 0 时无意义，返回 None。"""

        return self.input_cached / self.known_input if self.known_input else None

    @property
    def segments(self) -> list[tuple[str, int]]:
        """按固定顺序给出的四段构成，图表与图例共用。"""

        return [(field_name, int(getattr(self, field_name))) for field_name in TOKEN_FIELDS]

    @property
    def priced_runs(self) -> int:
        return max(0, self.runs - self.unpriced_runs)

    def cost_text(self, *, integer: bool = False) -> str:
        """费用文案。未定价调用存在时标注为「部分」。"""

        if not self.runs:
            return "—"
        if not self.priced_runs:
            return "未定价"
        amount = f"{self.cost:.6f}"
        return f"USD {amount}" + ("（部分）" if self.unpriced_runs else "")


@dataclass
class UsageModelView:
    """模型排行里的一行。"""

    provider: str
    model: str
    bucket: TokenBucket

    @property
    def caption(self) -> str:
        return f"{self.provider} · {self.model}"


@dataclass
class UsageDayView:
    """趋势里的一天。"""

    date: str
    bucket: TokenBucket
    bar: str
    ratio: float

    @property
    def short_date(self) -> str:
        return self.date[5:]


@dataclass
class UsageFacts:
    """一份用量报告的全部可展示事实。"""

    scope: str
    period: str
    timezone: str
    totals: TokenBucket
    models: list[UsageModelView] = field(default_factory=list)
    daily: list[UsageDayView] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def cache_ratio_text(self) -> str:
        ratio = self.totals.cache_ratio
        return f"{ratio:.1%}" if ratio is not None else "—"

    @property
    def uncached_tokens(self) -> int:
        """Magpie 原有口径：不含缓存读写。"""

        return self.totals.input_other + self.totals.output

    @property
    def cost_label(self) -> str:
        return "已定价部分费用估算" if self.totals.unpriced_runs else "费用估算"

    @property
    def cost_text(self) -> str:
        if not self.totals.priced_runs:
            return "Magpie 暂无已定价数据"
        return f"USD {self.totals.cost:.6f}"

    @property
    def empty(self) -> bool:
        return not self.totals.runs


def _bucket(item: dict) -> TokenBucket:
    return TokenBucket(
        runs=int(item.get("runs", 0)),
        input_other=int(item.get("input_other", 0)),
        input_cached=int(item.get("input_cached", 0)),
        cache_write=int(item.get("cache_write", 0)),
        cache_unknown=int(item.get("cache_unknown", 0)),
        output=int(item.get("output", 0)),
        cost=Decimal(str(item.get("cost", 0))),
        unpriced_runs=int(item.get("unpriced_runs", 0)),
    )


# 命中率口径旁注。文字报告要说明分母怎么来的，图片不放这句。
CACHE_UNKNOWN_NOTE = "缓存状态未知的输入已从命中率分母中排除。"


def usage_facts(report: dict) -> UsageFacts:
    """把 collect_usage 的返回值推导成展示事实。"""

    totals = _bucket(report["totals"])
    facts = UsageFacts(
        scope=str(report.get("scope", "")),
        period=str(report.get("period", "")),
        timezone=str(report.get("timezone", "")),
        totals=totals,
    )

    if totals.unpriced_runs:
        facts.notes.append(f"Magpie 未定价：{totals.unpriced_runs:,} 次调用。")
    if totals.cache_unknown:
        facts.notes.append(CACHE_UNKNOWN_NOTE)
    if not totals.runs:
        facts.notes.append("Magpie 本时段暂无用量记录。")

    facts.models = [
        UsageModelView(
            provider=str(item.get("provider_id", "")),
            model=str(item.get("model", "")),
            bucket=_bucket(item),
        )
        for item in report.get("models", [])
    ]

    daily_raw = report.get("daily", [])
    # 柱子长度按当期最大值归一，否则某天特别高时其余几天会缩成一条线。
    peak = max(
        (sum(item[field] for field in TOKEN_FIELDS) for item in daily_raw),
        default=0,
    )
    for item in daily_raw:
        bucket = _bucket(item)
        count = sum(item[field] for field in TOKEN_FIELDS)
        ratio = count / peak if peak else 0.0
        facts.daily.append(
            UsageDayView(
                date=str(item.get("date", "")),
                bucket=bucket,
                bar="█" * max(1, round(ratio * 10)) if count else "·",
                ratio=ratio,
            )
        )
    return facts


# ────────────────────────── 额度 ──────────────────────────

# 窗口呈现类型：决定画什么，也决定文字怎么写。
KIND_UNLIMITED = "unlimited"
KIND_BALANCE = "balance"
KIND_TEXT = "text"
KIND_PERCENT = "percent"


@dataclass
class QuotaWindowView:
    """一个额度窗口。"""

    name: str
    kind: str
    status: str
    unit: str = ""
    # 比例型窗口的百分比；余额/纯文本窗口为 None，画图时不画进度条。
    remaining_percent: float | None = None
    used_percent: float | None = None
    remaining_amount: float | None = None
    limit_amount: float | None = None
    balance_amount: float | None = None
    reset_text: str = ""
    reset_countdown: str = ""
    reset_expired: bool = False

    @property
    def fill_ratio(self) -> float | None:
        """进度条该画多满；无可用比例时返回 None。"""

        if self.kind == KIND_UNLIMITED:
            return 1.0
        if self.remaining_amount is not None and self.limit_amount:
            return max(0.0, min(1.0, self.remaining_amount / self.limit_amount))
        if self.remaining_percent is not None:
            return max(0.0, min(1.0, self.remaining_percent / 100))
        return None

    @property
    def level(self) -> str:
        """剩余紧张程度，用于配色：normal / tight / critical。"""

        ratio = self.fill_ratio
        if ratio is None:
            return "normal"
        if ratio <= 0.1:
            return "critical"
        if ratio <= 0.3:
            return "tight"
        return "normal"


@dataclass
class QuotaAccountView:
    """一个账号及其全部窗口。"""

    index: int
    labels: list[str]
    plan: str | None
    balance_text: str | None
    notices: list[str]
    windows: list[QuotaWindowView]
    read_label: str | None
    empty_notice: str | None = None

    @property
    def title(self) -> str:
        return f"{self.index}. {' · '.join(self.labels)}"


@dataclass
class QuotaFacts:
    """一份额度报告的全部可展示事实。"""

    accounts: list[QuotaAccountView]
    queried_at: str
    keyword: str = ""
    notice: str | None = None

    @property
    def count(self) -> int:
        return len(self.accounts)

    @property
    def summary(self) -> str:
        return f"Magpie 账号额度 · {self.count} 项"


def _window_view(window: dict, now: datetime) -> QuotaWindowView:
    """推导单个窗口的展示形态。

    上游的文字规则在这里只写一遍：图片和文字都读同一份 status，
    所以不可能出现「图上写 37%、文字写 72%」这种错位。
    """

    raw_name = str(window.get("name") or "额度窗口")
    name = WINDOW_NAMES.get(raw_name, raw_name)
    used = _number(window.get("used"))
    remaining = _number(window.get("remaining"))
    balance = _number(window.get("balance"))
    unit = str(window.get("unit") or "")

    view = QuotaWindowView(name=name, kind=KIND_PERCENT, status="", unit=unit)

    if window.get("unlimited"):
        view.kind = KIND_UNLIMITED
        view.status = "剩余不限额｜已用比例不适用"
    elif balance is not None:
        view.kind = KIND_BALANCE
        view.balance_amount = balance
        view.status = f"剩余 {_trim(balance)} {unit}｜已用比例未提供"
    elif window.get("text"):
        view.kind = KIND_TEXT
        view.status = f"额度 {window.get('display') or '未提供'}｜已用比例未提供"
    else:
        if used is not None and remaining is None:
            remaining = max(0.0, 100 - used)
        if remaining is not None and used is None:
            used = max(0.0, 100 - remaining)
        view.status = (
            f"剩余 {_trim(remaining)}%" if remaining is not None else "剩余比例未提供"
        ) + (f"｜已用 {_trim(used)}%" if used is not None else "｜已用比例未提供")
        view.used_percent = used
        view.remaining_percent = remaining
        limit = _number(window.get("limit"))
        amount = _number(window.get("amount")) or 0.0
        if limit is not None and limit > 0:
            view.limit_amount = limit
            view.remaining_amount = max(0.0, limit - amount)
            view.status += f"（剩余 {_trim(view.remaining_amount)}/{_trim(limit)} {unit}）"
        elif window.get("display"):
            view.status += f"（{window['display']}）"

    reset = window.get("resetsAt")
    if not reset:
        view.reset_text = "未提供"
        return view

    try:
        reset_at = datetime.fromisoformat(str(reset).replace("Z", "+00:00"))
        if reset_at.tzinfo is None:
            raise ValueError("Reset time has no timezone")
        reset_at = reset_at.astimezone(CN_TIME)
        seconds = int((reset_at - now).total_seconds())
        if seconds <= 0:
            countdown = "时间已到，待 Magpie 更新"
            view.reset_expired = True
        else:
            minutes = (seconds + 59) // 60
            days, minutes = divmod(minutes, 1440)
            hours, minutes = divmod(minutes, 60)
            countdown = (
                (f"{days}天" if days else "")
                + (f"{hours}小时" if hours else "")
                + (f"{minutes}分钟" if minutes else "")
                + "后"
            )
        view.reset_text = f"{reset_at:%m-%d %H:%M:%S}"
        view.reset_countdown = countdown
    except ValueError:
        view.reset_text = "时间格式无法识别"
    return view


def quota_facts(
    accounts: list[dict], keyword: str = "", now: datetime | None = None
) -> QuotaFacts:
    """把 collect_quotas 的返回值推导成展示事实。"""

    now = (now or datetime.now(CN_TIME)).astimezone(CN_TIME)
    query = keyword.strip().casefold()
    selected = [
        item
        for item in accounts
        if not query
        or any(
            query in str(item.get(field, "")).casefold()
            for field in ("provider", "name", "user", "alias", "plan")
        )
    ]

    facts = QuotaFacts(
        accounts=[],
        queried_at=f"查询时间：{now:%m-%d %H:%M:%S}（北京时间）",
        keyword=keyword,
    )
    if not selected:
        facts.notice = (
            "未找到匹配账号，请使用 /额度 查看全部。"
            if query
            else "Magpie 暂无可查询的账号额度。"
        )
        return facts

    for index, account in enumerate(selected, 1):
        name = str(
            account.get("alias")
            or account.get("name")
            or account.get("provider")
            or "未知账号"
        )
        user = str(account.get("user") or "")
        # 账号名本身也可能是邮箱，两个字段都要遮罩。
        labels: list[str] = []
        for value in (name, user):
            value = mask_email(value)
            if value and value not in labels:
                labels.append(value)

        notices: list[str] = []
        if account.get("error"):
            notices.append("账号额度读取失败，请在 Magpie 中查看详情。")
        if account.get("readDeferred"):
            notices.append("Magpie 暂缓刷新，显示上次读数。")

        windows = [
            _window_view(window, now) for window in (account.get("windows") or [])
        ]

        read_label = None
        read_at = account.get("asOf") or account.get("readAt")
        if read_at:
            try:
                stamp = datetime.fromisoformat(str(read_at).replace("Z", "+00:00"))
                if stamp.tzinfo is None:
                    raise ValueError("Read time has no timezone")
                prefix = "历史读数" if account.get("asOf") else "额度读取"
                read_label = f"{prefix}：{stamp.astimezone(CN_TIME):%m-%d %H:%M:%S}"
            except ValueError:
                read_label = None

        balance = account.get("balance")
        facts.accounts.append(
            QuotaAccountView(
                index=index,
                labels=labels,
                plan=str(account["plan"]) if account.get("plan") else None,
                balance_text=str(balance) if balance else None,
                notices=notices,
                windows=windows,
                read_label=read_label,
                empty_notice=(
                    "剩余额度和已用比例：Magpie 未提供。"
                    if not windows and not balance
                    else None
                ),
            )
        )
    return facts

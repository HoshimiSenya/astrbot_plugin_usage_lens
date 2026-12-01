"""供测试与示例出图复用的假数据，结构与 Magpie 网关返回一致。"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

CN = timezone(timedelta(hours=8))
FIXED_NOW = datetime(2026, 12, 1, 15, 43, 21, tzinfo=CN)


def _totals(**overrides) -> dict:
    """构造一份用量桶，字段名与 stats.normalize_totals 的输出一致。"""

    base = {
        "runs": 0,
        "input_other": 0,
        "input_cached": 0,
        "cache_write": 0,
        "cache_unknown": 0,
        "output": 0,
        "cost": Decimal("0"),
        "unpriced_runs": 0,
    }
    base.update(overrides)
    return base


def usage_report(days: int = 1, empty: bool = False) -> dict:
    """构造 collect_usage 的返回值。"""

    daily = []
    for index in range(days):
        date = (FIXED_NOW.date() - timedelta(days=days - 1 - index)).isoformat()
        if empty:
            daily.append({"date": date, **_totals()})
            continue
        daily.append(
            {
                "date": date,
                **_totals(
                    runs=120 + index * 7,
                    input_other=310_000 + index * 9_000,
                    input_cached=1_240_000 + index * 31_000,
                    cache_write=86_000,
                    output=192_000 + index * 4_100,
                    cost=Decimal("0.842137") + Decimal(index) / 100,
                ),
            }
        )

    if empty:
        totals = _totals()
        models = []
    else:
        totals = _totals(
            runs=1_482,
            input_other=3_180_442,
            input_cached=12_908_731,
            cache_write=884_020,
            cache_unknown=41_200,
            output=1_974_388,
            cost=Decimal("9.481753"),
            unpriced_runs=37,
        )
        models = [
            {
                "provider_id": "anthropic",
                "model": "claude-opus-4-5",
                **_totals(
                    runs=612,
                    input_other=1_904_233,
                    input_cached=8_712_004,
                    cache_write=402_118,
                    output=1_102_884,
                    cost=Decimal("6.204811"),
                ),
            },
            {
                "provider_id": "openai",
                "model": "gpt-5.2-codex",
                **_totals(
                    runs=404,
                    input_other=742_118,
                    input_cached=3_004_559,
                    cache_write=288_402,
                    output=512_338,
                    cost=Decimal("2.118402"),
                ),
            },
            {
                "provider_id": "google",
                "model": "gemini-3-pro",
                **_totals(
                    runs=289,
                    input_other=401_882,
                    input_cached=1_090_442,
                    cache_write=140_882,
                    output=284_118,
                    cost=Decimal("0.884120"),
                ),
            },
            {
                "provider_id": "deepseek",
                "model": "deepseek-v4",
                **_totals(
                    runs=177,
                    input_other=132_209,
                    input_cached=101_726,
                    cache_write=52_618,
                    output=75_048,
                    cost=Decimal("0.274420"),
                    unpriced_runs=37,
                ),
            },
        ]
        models.sort(
            key=lambda item: sum(
                item[field]
                for field in ("input_other", "input_cached", "cache_write", "output")
            ),
            reverse=True,
        )

    start = FIXED_NOW.date() - timedelta(days=days - 1)
    return {
        "daily": daily,
        "models": models,
        "totals": totals,
        "scope": "Magpie 全局",
        "timezone": "UTC+08:00",
        "period": f"{start:%m-%d} 至 {FIXED_NOW:%m-%d %H:%M}（Magpie 时区 UTC+08:00）",
    }


def quota_accounts(empty: bool = False) -> list[dict]:
    """构造 /v1/magpie/quotas 的 data 数组。"""

    if empty:
        return []
    reset_5h = (FIXED_NOW + timedelta(hours=2, minutes=13)).isoformat()
    reset_7d = (FIXED_NOW + timedelta(days=4, hours=6)).isoformat()
    reset_month = (FIXED_NOW + timedelta(days=19, hours=3, minutes=42)).isoformat()
    return [
        {
            "provider": "anthropic",
            "name": "Claude Code Max",
            "alias": "主账号",
            "user": "xingjian.qianye@example.com",
            "plan": "Max 20x",
            "balance": "USD 42.60",
            "readAt": FIXED_NOW.isoformat(),
            "windows": [
                {
                    "name": "5 hours",
                    "used": 63,
                    "remaining": 37,
                    "resetsAt": reset_5h,
                },
                {
                    "name": "7 days",
                    "used": 28,
                    "remaining": 72,
                    "resetsAt": reset_7d,
                },
            ],
        },
        {
            "provider": "openai",
            "name": "codex-team@example.com",
            "user": "codex-team@example.com",
            "plan": "Team",
            "readAt": FIXED_NOW.isoformat(),
            "readDeferred": True,
            "windows": [
                {
                    "name": "Month",
                    "amount": 84.2,
                    "limit": 200,
                    "unit": "USD",
                    "resetsAt": reset_month,
                },
                {
                    "name": "5 hours",
                    "unlimited": True,
                },
            ],
        },
        {
            "provider": "google",
            "name": "Gemini Pro",
            "user": "xingjian@example.com",
            "plan": "Pro",
            "error": "quota probe failed",
            "windows": [],
        },
    ]


def text_ctx() -> dict:
    """固定时间基准，供文本与图片的确定性断言共用。"""

    return {"now": FIXED_NOW}

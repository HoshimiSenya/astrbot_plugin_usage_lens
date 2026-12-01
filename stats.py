"""读取 Magpie 网关的用量汇总，并把结果整理成可直接展示的数据。

采集与格式化分开：collect_usage 只负责取数和校验，怎么排版交给 insight/stats。
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx

CN_TIME = timezone(timedelta(hours=8))
TOKEN_FIELDS = ("input_other", "input_cached", "cache_write", "output")


def normalize_totals(item: dict) -> dict:
    """把 Magpie 的汇总、图表点、模型分组映射成报告字段。

    Args:
        item: Magpie 的 summary、series 点或模型分组。

    Returns:
        Token 计数与 Magpie 自带的美元估算，不做二次定价。
    """
    return {
        "runs": int(item.get("calls", 0)),
        "input_other": int(item.get("input", 0)),
        "input_cached": int(item.get("cache_read", 0)),
        "cache_write": int(item.get("cache_write", 0)),
        "cache_unknown": int(item.get("cache_unknown", 0)),
        "output": int(item.get("output", 0)),
        "cost": Decimal(str(item.get("cost", 0))),
        "unpriced_runs": int(item.get("unpriced", 0)),
    }


async def collect_usage(
    base_url: str,
    api_key: str,
    days: int = 1,
    timeout: float = 15,
    now: datetime | None = None,
) -> dict:
    """取一份 Magpie 汇总，并补齐每天的分桶。

    Args:
        base_url: Magpie 网关根地址，不带 /v1。
        api_key: 网关密钥；本地无鉴权网关留空。
        days: 自然日天数，含今天，取值 1–30。
        timeout: HTTP 超时秒数。
        now: 可选的时间基准，便于测试固定结果。

    Returns:
        Magpie 的每日与模型汇总，含其美元费用估算。

    Raises:
        ValueError: 天数、地址或响应结构不合法。
        httpx.HTTPError: 网关不可用或拒绝访问。
    """
    if not 1 <= days <= 30:
        raise ValueError("查询天数须为 1–30。")
    if not base_url.startswith(("http://", "https://")):
        raise ValueError("请配置 Magpie 网关根地址，例如 http://127.0.0.1:3425。")
    now = now or datetime.now(CN_TIME)
    period = {1: "today", 7: "7d", 30: "30d"}.get(days)
    if period is None:
        start = now.astimezone(CN_TIME).date() - timedelta(days=days - 1)
        period = f"{start.isoformat()}..{now.astimezone(CN_TIME):%Y-%m-%d}"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    async with httpx.AsyncClient(
        base_url=base_url.rstrip("/"),
        headers=headers,
        timeout=timeout,
        trust_env=False,
    ) as client:
        response = await client.get("/v1/magpie/usage", params={"period": period})
        response.raise_for_status()
        payload = response.json()
    required = {
        "since",
        "calls",
        "input",
        "output",
        "cache_read",
        "cache_write",
        "cost",
        "unpriced",
        "series",
        "models",
    }
    if (
        not isinstance(payload, dict)
        or not required.issubset(payload)
        or not isinstance(payload["series"], list)
        or not isinstance(payload["models"], list)
    ):
        raise ValueError("Magpie 用量接口返回的数据不完整，请检查网关地址和版本。")

    start = datetime.fromisoformat(payload["since"].replace("Z", "+00:00"))
    if start.tzinfo is None:
        raise ValueError("Magpie 用量接口没有提供统计时区。")
    now = now.astimezone(start.tzinfo)
    offset = start.strftime("%z")
    zone = f"UTC{offset[:3]}:{offset[3:]}"
    daily = [
        {
            "date": (start.date() + timedelta(days=index)).isoformat(),
            **normalize_totals({}),
        }
        for index in range(days)
    ]
    by_date = {day["date"]: day for day in daily}
    # 今天可能按小时返回，折进同一天。
    for point in payload["series"]:
        date = (
            datetime.fromisoformat(point["time"].replace("Z", "+00:00"))
            .astimezone(start.tzinfo)
            .date()
            .isoformat()
        )
        if date in by_date:
            for field, value in normalize_totals(point).items():
                by_date[date][field] += value

    models = [
        {
            "provider_id": item.get("provider", ""),
            "model": item.get("model") or item.get("id", "未知模型"),
            **normalize_totals(item),
        }
        for item in payload["models"]
    ]
    return {
        "daily": daily,
        "models": sorted(
            models,
            key=lambda item: sum(item[field] for field in TOKEN_FIELDS),
            reverse=True,
        ),
        "totals": normalize_totals(payload),
        "scope": "Magpie 全局",
        "timezone": zone,
        "period": f"{start:%m-%d} 至 {now:%m-%d %H:%M}（Magpie 时区 {zone}）",
    }

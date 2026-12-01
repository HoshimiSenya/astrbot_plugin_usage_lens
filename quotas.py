"""读取 Magpie 账号额度，并把额度事实拼成中文文本。

采集、事实推导、排版三层分开：图片渲染与这里的文字读同一份 facts。
"""

from datetime import datetime

import httpx

from .insight import QuotaFacts, quota_facts


async def collect_quotas(
    base_url: str, api_key: str, timeout: float = 15
) -> list[dict]:
    """取回 Magpie 的账号、订阅与钱包卡片。

    Args:
        base_url: Magpie 网关根地址，不带 /v1。
        api_key: 现有的 Magpie 网关密钥。
        timeout: HTTP 超时秒数。

    Returns:
        Magpie 返回的账号额度卡片。

    Raises:
        ValueError: 地址或响应结构不合法。
        httpx.HTTPError: 网关不可用或拒绝访问。
    """
    if not base_url.startswith(("http://", "https://")):
        raise ValueError("请配置 Magpie 网关根地址，例如 http://127.0.0.1:3425。")
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    async with httpx.AsyncClient(
        base_url=base_url.rstrip("/"),
        headers=headers,
        timeout=timeout,
        trust_env=False,
    ) as client:
        response = await client.get("/v1/magpie/quotas")
        response.raise_for_status()
        payload = response.json()
    if (
        not isinstance(payload, dict)
        or not isinstance(payload.get("data"), list)
        or any(not isinstance(item, dict) for item in payload["data"])
    ):
        raise ValueError("Magpie 额度接口返回的数据不完整，请检查网关地址和版本。")
    return payload["data"]


def format_quotas(
    accounts: list[dict], keyword: str = "", now: datetime | None = None
) -> str:
    """格式化每个账号的额度窗口、百分比与北京时间的重置时刻。

    Args:
        accounts: Magpie 的账号、订阅或钱包卡片。
        keyword: 可选的关键词，大小写不敏感，匹配厂商或账号。
        now: 可选的时间基准，便于测试固定倒计时。

    Returns:
        账号邮箱已遮罩的中文额度报告。
    """

    return format_quota_facts(quota_facts(accounts, keyword, now=now))


def format_quota_facts(facts: QuotaFacts) -> str:
    """用已推导好的事实拼文字，与图片共享同一批字段。"""

    lines = [facts.summary, facts.queried_at]
    if facts.notice:
        lines.append(facts.notice)
        return "\n".join(lines)

    for account in facts.accounts:
        title = account.title
        if account.plan:
            title += f" [{account.plan}]"
        lines.extend(["", title])
        if account.balance_text:
            lines.append(f"账户余额：{account.balance_text}")
        for notice in account.notices:
            lines.append(f"状态：{notice}")

        for window in account.windows:
            lines.append(f"{window.name}：{window.status}")
            if window.reset_countdown:
                lines.append(f"  重置：{window.reset_text}（{window.reset_countdown}）")
            elif window.reset_text == "未提供":
                lines.append("  重置：未提供")
            else:
                lines.append(f"  重置：{window.reset_text}")

        if account.empty_notice:
            lines.append(account.empty_notice)
        if account.read_label:
            lines.append(account.read_label)
    return "\n".join(lines)

"""把用量事实拼成平台无关的中文文本报告。

这里只负责排版，所有数值都来自 insight.usage_facts：
图片渲染读的是同一批事实，所以图文不会各说一套。
"""

from __future__ import annotations

from .insight import UsageFacts, usage_facts


def format_report(report: dict, trend: bool = False) -> str:
    """格式化 Token 用量、加权缓存命中率与美元估算。

    Args:
        report: collect_usage 的返回值。
        trend: 为 True 时追加每日趋势行，否则追加模型明细。

    Returns:
        指明数据源为 Magpie 的中文文本报告。
    """

    return format_usage_facts(usage_facts(report), trend=trend)


def format_usage_facts(facts: UsageFacts, trend: bool = False) -> str:
    """用已推导好的事实拼文字，供缓存与图片共用同一份输入。"""

    totals = facts.totals
    lines = [
        f"用量透镜 · {facts.scope}",
        facts.period,
        f"调用次数：{totals.runs:,}",
        f"Token（Magpie 口径，不含缓存）：{facts.uncached_tokens:,}",
        f"含缓存总 Token：{totals.tokens_with_cache:,}",
        f"输入：{totals.input_total:,}（未缓存 {totals.input_other:,}）",
        f"缓存读取：{totals.input_cached:,} / 写入：{totals.cache_write:,}",
        f"输出：{totals.output:,}",
        f"缓存命中率：{facts.cache_ratio_text}",
    ]
    if totals.priced_runs:
        lines.append(f"{facts.cost_label}（Magpie）：{facts.cost_text}")
    else:
        lines.append("费用估算：Magpie 暂无已定价数据")
    lines.extend(facts.notes)

    if trend:
        lines.extend(["", "每日趋势（含缓存 Token / 缓存命中率 / 美元估算）"])
        for day in facts.daily:
            bucket = day.bucket
            hit = (
                f"{bucket.cache_ratio:.0%}" if bucket.cache_ratio is not None else "—"
            )
            cost = bucket.cost_text()
            lines.append(
                f"{day.short_date} {day.bar} {bucket.tokens_with_cache:,} / {hit} / {cost}"
            )
    elif facts.models:
        lines.extend(["", "模型用量（前 8 项，Token 含缓存）"])
        for model in facts.models[:8]:
            bucket = model.bucket
            cost = "未定价" if bucket.unpriced_runs else f"USD {bucket.cost:.6f}"
            lines.append(
                f"{model.provider} · {model.model}\n"
                f"  {bucket.runs:,} 次 / {bucket.tokens_with_cache:,} Token / {cost}"
            )
    return "\n".join(lines)

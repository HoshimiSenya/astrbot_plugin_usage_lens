"""把用量报告画成一张竖版长图。

画什么由 insight.UsageFacts 决定，这里只负责版面：
标题区 → 四个关键指标 → Token 构成条 →（趋势或模型排行）。

两条排版纪律：
1. 所有行距都用 fonts.line_height 实测，不写死像素 —— 改字号不会压行；
2. 每块都返回自己的结束 y，画布高度由实际内容决定，底部不会留一片空白。

注意：图片里不放任何署名式页脚（插件名、渲染时刻之类），
底部只放数据本身的口径说明。
"""

from __future__ import annotations

from .canvas import (
    ACCENT,
    CANVAS_W,
    CARD_BG,
    CARD_BORDER,
    CARD_GAP,
    CARD_PAD,
    CARD_RADIUS,
    DIVIDER,
    INK,
    INK_FAINT,
    INK_MUTED,
    INK_SOFT,
    MARGIN_X,
    MIN_HEIGHT,
    SOFT_BG,
    TOKEN_COLORS,
    WARN,
    FontSet,
    _Painter,
    background,
    draw_progress,
    ellipsize,
    finalize,
)
from .insight import UsageFacts

HEADER_TOP = 44
INNER_W = CANVAS_W - MARGIN_X * 2 - CARD_PAD * 2

METRIC_GAP = 16
METRIC_H = 126
ROW_H = 76

TOKEN_LABELS = {
    "input_other": "未缓存输入",
    "input_cached": "缓存读取",
    "cache_write": "缓存写入",
    "output": "输出",
}


def _section(painter: _Painter, title: str, fonts: FontSet, y: float) -> float:
    """画分区标题（小色块 + 加粗标题），返回下一段内容的起始 y。"""

    band = fonts.line_height(fonts.section)
    mid = y + band / 2
    painter.rect((MARGIN_X, mid - 7, MARGIN_X + 14, mid + 7), fill=ACCENT, radius=4)
    painter.text((MARGIN_X + 26, mid), title, fonts.section, INK, anchor="lm")
    return y + band + 12


def _metric_card(
    painter: _Painter,
    fonts: FontSet,
    x: float,
    y: float,
    width: float,
    label: str,
    value: str,
    hint: str = "",
    accent: tuple[int, int, int] = INK,
) -> None:
    """画一张指标卡：小标题 + 大数字 + 可选补充说明。

    三段自下而上钉位置：补充说明贴卡片底边，大数字贴说明上方，
    小标题贴卡片顶边 —— 这样即使大数字换行也不会和任何一段压在一起。
    """

    painter.rect(
        (x, y, x + width, y + METRIC_H),
        fill=CARD_BG,
        outline=CARD_BORDER,
        radius=CARD_RADIUS,
    )
    pad = 20
    cursor = y + pad
    painter.text((x + pad, cursor), label, fonts.label, INK_MUTED)
    cursor += fonts.line_height(fonts.label, spacing=1.15) + 6

    # 大数字放不下就先缩字号再省略，绝不让它越过卡片右边缘。
    value_size = fonts.metric
    value_text = value
    limit = width - pad * 2
    for shrink in (0, 4, 10):
        if shrink:
            value_size = fonts.sized(F_METRIC - shrink, bold=True)
        if fonts.measure(value_text, value_size) <= limit:
            break
    else:
        value_text = ellipsize(fonts, value_text, value_size, limit)

    painter.text((x + pad, cursor), value_text, value_size, accent)
    cursor += fonts.line_height(value_size, spacing=1.1) + 2

    if hint:
        painter.text(
            (x + pad, cursor),
            ellipsize(fonts, hint, fonts.tiny, limit),
            fonts.tiny,
            INK_FAINT,
        )


def _composition_height(fonts: FontSet) -> float:
    """Token 构成卡的总高。测量与绘制共用，避免两处算出不同数字。"""

    title_h = fonts.line_height(fonts.label)
    legend_row = fonts.line_height(fonts.meta) + 12
    return 26 + title_h + 16 + 22 + 20 + legend_row * 2 + 8


def _ranking_height(fonts: FontSet, count: int) -> float:
    return 26 + fonts.line_height(fonts.label) + 14 + ROW_H * count + 6


def _trend_height(fonts: FontSet) -> float:
    tick_h = fonts.line_height(fonts.tiny)
    legend_h = tick_h + 14
    return 26 + fonts.line_height(fonts.label) + 18 + 208 + tick_h * 2 + 16 + legend_h + 6


def _composition_card(painter: _Painter, fonts: FontSet, y: float, facts: UsageFacts) -> float:
    """画 Token 构成条与图例，返回下一段的 y。

    四段用堆叠条而不是四个数字并排：一眼能看出「缓存读取占了多大比重」，
    这正是使用者最关心的一件事。
    """

    totals = facts.totals
    segments = [(name, value) for name, value in totals.segments if value > 0]
    total = sum(value for _name, value in segments)

    title_h = fonts.line_height(fonts.label)
    bar_y_off = 26 + title_h + 16
    bar_h = 22
    legend_row = fonts.line_height(fonts.meta) + 12
    card_h = _composition_height(fonts)

    painter.rect(
        (MARGIN_X, y, CANVAS_W - MARGIN_X, y + card_h),
        fill=CARD_BG,
        outline=CARD_BORDER,
        radius=CARD_RADIUS,
    )
    painter.text(
        (MARGIN_X + CARD_PAD, y + 26), "Token 构成（含缓存读写）", fonts.label, INK_MUTED
    )

    bar_x = MARGIN_X + CARD_PAD
    bar_w = INNER_W
    bar_y = y + bar_y_off

    if total <= 0:
        painter.rect((bar_x, bar_y, bar_x + bar_w, bar_y + bar_h), fill=SOFT_BG, radius=11)
    else:
        # 整条一次性画成圆角矩形，再把每段按比例裁上去。
        # 逐段各自圆角会在段与段之间留下白色缝隙，看着像断开的色块。
        cursor = bar_x
        for name, value in segments:
            width = bar_w * value / total
            painter.rect((cursor, bar_y, cursor + width, bar_y + bar_h), fill=TOKEN_COLORS[name])
            cursor += width
        # 两端补圆角遮罩，中间保持直角。
        painter.rect((bar_x, bar_y, bar_x + bar_h, bar_y + bar_h), fill=TOKEN_COLORS[segments[0][0]], radius=11)
        painter.rect(
            (bar_x + bar_w - bar_h, bar_y, bar_x + bar_w, bar_y + bar_h),
            fill=TOKEN_COLORS[segments[-1][0]],
            radius=11,
        )

    legend_y = bar_y + bar_h + 20
    column_w = INNER_W / 2
    for index, (name, value) in enumerate(totals.segments):
        column = index % 2
        row = index // 2
        x = bar_x + column * column_w
        cy = legend_y + row * legend_row
        painter.rect((x, cy + 4, x + 12, cy + 16), fill=TOKEN_COLORS[name], radius=3)
        share = f" · {value / total:.0%}" if total else ""
        painter.text(
            (x + 20, cy + 10), f"{TOKEN_LABELS[name]}{share}", fonts.meta, INK_SOFT, anchor="lm"
        )
        painter.text(
            (x + column_w - 14, cy + 10),
            f"{value:,}",
            fonts.meta,
            INK_MUTED,
            anchor="rm",
        )
    return y + card_h + CARD_GAP


def _ranking_card(painter: _Painter, fonts: FontSet, y: float, facts: UsageFacts) -> float:
    """画模型排行：左侧名称与明细，右侧费用，底部一条占比条。"""

    models = facts.models[:6]
    if not models:
        return y

    title_h = fonts.line_height(fonts.label)
    card_h = _ranking_height(fonts, len(models))

    painter.rect(
        (MARGIN_X, y, CANVAS_W - MARGIN_X, y + card_h),
        fill=CARD_BG,
        outline=CARD_BORDER,
        radius=CARD_RADIUS,
    )
    painter.text(
        (MARGIN_X + CARD_PAD, y + 26), "模型用量排行（Token 含缓存）", fonts.label, INK_MUTED
    )

    peak = max((model.bucket.tokens_with_cache for model in models), default=0) or 1
    text_x = MARGIN_X + CARD_PAD
    right = CANVAS_W - MARGIN_X - CARD_PAD
    cursor = y + 26 + title_h + 14

    detail_h = fonts.line_height(fonts.tiny)
    name_h = fonts.line_height(fonts.body_bold)

    for index, model in enumerate(models):
        bucket = model.bucket
        cost = bucket.cost_text()
        cost_w = fonts.measure(cost, fonts.tiny)

        caption = ellipsize(fonts, model.caption, fonts.body_bold, INNER_W - cost_w - 20)
        painter.text((text_x, cursor), caption, fonts.body_bold, INK)
        painter.text(
            (right, cursor + 4),
            cost,
            fonts.tiny,
            WARN if bucket.unpriced_runs else INK_SOFT,
            anchor="ra",
        )

        detail = f"{bucket.runs:,} 次 · {bucket.tokens_with_cache:,} Token"
        painter.text((text_x, cursor + name_h + 2), detail, fonts.tiny, INK_MUTED)

        # 占比条放在明细下面，行高留够，不会压到任何一行文字。
        bar_y = cursor + name_h + detail_h + 8
        draw_progress(
            painter,
            text_x,
            bar_y,
            INNER_W,
            6,
            bucket.tokens_with_cache / peak,
            ACCENT if index == 0 else (137, 165, 226),
        )
        cursor += ROW_H
    return y + card_h + CARD_GAP


def _trend_card(painter: _Painter, fonts: FontSet, y: float, facts: UsageFacts) -> float:
    """画每日趋势：堆叠柱 + 日期 + 当天缓存命中率。"""

    days = facts.daily
    if not days:
        return y

    title_h = fonts.line_height(fonts.label)
    plot_h = 208
    tick_h = fonts.line_height(fonts.tiny)
    # 图例单独占一行，压在日期标签下面会被遮住。
    legend_h = tick_h + 14
    card_h = _trend_height(fonts)

    painter.rect(
        (MARGIN_X, y, CANVAS_W - MARGIN_X, y + card_h),
        fill=CARD_BG,
        outline=CARD_BORDER,
        radius=CARD_RADIUS,
    )
    painter.text(
        (MARGIN_X + CARD_PAD, y + 26), "每日趋势（含缓存 Token）", fonts.label, INK_MUTED
    )

    plot_top = y + 26 + title_h + 18
    plot_bottom = plot_top + plot_h
    left = MARGIN_X + CARD_PAD + 64
    right = CANVAS_W - MARGIN_X - CARD_PAD

    peak = max((day.bucket.tokens_with_cache for day in days), default=0) or 1
    ceiling = peak * 1.10
    unit = "M" if ceiling >= 1_000_000 else "K" if ceiling >= 1_000 else ""
    for index in range(5):
        gy = plot_bottom - plot_h * index / 4
        painter.line((left, gy), (right, gy), DIVIDER, 1)
        painter.text(
            (left - 12, gy),
            _axis_label(ceiling * index / 4, unit),
            fonts.tiny,
            INK_FAINT,
            anchor="rm",
        )

    step = (right - left) / len(days)
    bar_w = min(44.0, step * 0.5)

    for index, day in enumerate(days):
        cx = left + step * (index + 0.5)
        bottom = float(plot_bottom)
        for field in ("input_other", "input_cached", "cache_write", "output"):
            value = getattr(day.bucket, field)
            if not value:
                continue
            height = value / ceiling * plot_h
            painter.rect(
                (cx - bar_w / 2, bottom - height, cx + bar_w / 2, bottom),
                fill=TOKEN_COLORS[field],
            )
            bottom -= height

        ratio = day.bucket.cache_ratio
        hit = f"{ratio:.0%}" if ratio is not None else "—"
        painter.text(
            (cx, plot_bottom + 8),
            day.short_date,
            fonts.tiny,
            INK if day.bucket.runs else INK_FAINT,
        )
        painter.text(
            (cx, plot_bottom + 10 + tick_h), hit, fonts.tiny, INK_SOFT if day.bucket.runs else INK_FAINT
        )

    legend_y = plot_bottom + tick_h * 2 + 22
    cursor_x = MARGIN_X + CARD_PAD
    for name, text in TOKEN_LABELS.items():
        painter.rect((cursor_x, legend_y + 4, cursor_x + 10, legend_y + 14), fill=TOKEN_COLORS[name], radius=2)
        painter.text((cursor_x + 16, legend_y + 9), text, fonts.tiny, INK_MUTED, anchor="lm")
        cursor_x += fonts.measure(text, fonts.tiny) + 44
    return y + card_h + CARD_GAP


def _compact(value: float) -> str:
    """把刻度值压成易读形式。

    单位按数值本身挑，但同一根轴上会分别出现 M 和 K（2.3M 旁边写 575K），
    读起来要在脑子里换算；所以这里额外接受 unit，让一根轴只用一种单位。
    """

    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if value >= 1_000:
        return f"{value / 1000:.0f}K"
    return f"{value:.0f}"


def _axis_label(value: float, unit: str) -> str:
    """按整根轴统一的单位格式化刻度。"""

    if value == 0:
        return "0"
    if unit == "M":
        return f"{value / 1_000_000:.1f}M"
    if unit == "K":
        return f"{value / 1000:.0f}K"
    return f"{value:.0f}"


def render_usage(facts: UsageFacts, *, trend: bool = False, scale: int = 2) -> bytes:
    """把用量事实画成 PNG。

    Args:
        facts: 已推导好的用量事实。
        trend: 为 True 时画每日趋势，否则画模型排行。
        scale: 超采样倍数，1–4。

    Returns:
        PNG 二进制内容。
    """

    scale = max(1, int(scale))
    fonts = FontSet(scale)
    totals = facts.totals

    # 先算总高再建画布：裁切一张按最小高度创建的图，超出部分会变成黑边。
    header_h = HEADER_TOP - fonts.title_ink_offset + fonts.line_height(fonts.title, spacing=1.06)
    header_h += fonts.line_height(fonts.subtitle, spacing=1.3)
    header_h += fonts.line_height(fonts.tiny, spacing=1.7) + CARD_GAP + 6

    if trend:
        body_h = _trend_height(fonts) + CARD_GAP
    else:
        rows = len(facts.models[:6])
        body_h = (_ranking_height(fonts, rows) + CARD_GAP) if rows else 0

    notes_h = 0.0
    if facts.notes:
        notes_h = fonts.line_height(fonts.tiny, spacing=1.45) * len(facts.notes) + 4

    logical_h = int(
        max(
            MIN_HEIGHT,
            header_h
            + METRIC_H * 2
            + METRIC_GAP
            + CARD_GAP
            + _composition_height(fonts)
            + CARD_GAP
            + body_h
            + notes_h
            + 18,
        )
    )

    image = background(CANVAS_W * scale, logical_h * scale)
    painter = _Painter(image, scale)

    # ── 标题区 ──
    y = HEADER_TOP - fonts.title_ink_offset
    painter.text((MARGIN_X, y), "用量透镜", fonts.title, INK)
    y += fonts.line_height(fonts.title, spacing=1.06)
    painter.text((MARGIN_X, y), facts.scope, fonts.subtitle, INK_SOFT)
    y += fonts.line_height(fonts.subtitle, spacing=1.3)
    painter.text((MARGIN_X, y), facts.period, fonts.tiny, INK_FAINT)
    y += fonts.line_height(fonts.tiny, spacing=1.7)
    painter.line((MARGIN_X, y), (CANVAS_W - MARGIN_X, y), DIVIDER, 2)
    y += CARD_GAP + 6

    # ── 四个关键指标 ──
    card_w = (CANVAS_W - MARGIN_X * 2 - METRIC_GAP) / 2
    metrics = [
        (
            "调用次数",
            f"{totals.runs:,}",
            f"未定价 {totals.unpriced_runs:,} 次" if totals.unpriced_runs else "",
            INK,
        ),
        (
            "含缓存总 Token",
            _compact(totals.tokens_with_cache),
            f"完整值 {totals.tokens_with_cache:,}",
            INK,
        ),
        ("缓存命中率", facts.cache_ratio_text, f"读取 {totals.input_cached:,}", ACCENT),
        (
            "费用估算",
            facts.cost_text.replace("USD ", "$") if totals.priced_runs else "无已定价数据",
            facts.cost_label,
            WARN if totals.priced_runs else INK_MUTED,
        ),
    ]
    for index, (label, value, hint, accent) in enumerate(metrics):
        column = index % 2
        row = index // 2
        _metric_card(
            painter,
            fonts,
            MARGIN_X + column * (card_w + METRIC_GAP),
            y + row * (METRIC_H + METRIC_GAP),
            card_w,
            label,
            value,
            hint,
            accent,
        )
    y += METRIC_H * 2 + METRIC_GAP + CARD_GAP

    # ── Token 构成 ──
    y = _composition_card(painter, fonts, y, facts)

    # ── 主体：趋势或排行 ──
    y = _trend_card(painter, fonts, y, facts) if trend else _ranking_card(painter, fonts, y, facts)

    # ── 口径说明（不含插件名与时间，只是数据本身的解释）──
    if facts.notes:
        for note in facts.notes:
            painter.text((MARGIN_X, y), note, fonts.tiny, INK_FAINT)
            y += fonts.line_height(fonts.tiny, spacing=1.45)

    return finalize(image, CANVAS_W, logical_h)

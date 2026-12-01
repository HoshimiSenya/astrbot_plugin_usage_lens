"""把账号额度画成一张竖版长图。

每个账号一张卡片：标题行（序号 · 账号 · 邮箱 · 套餐）、状态提示、账户余额，
下面逐个窗口一条进度条 + 剩余/已用 + 重置倒计时。

剩余比例越低，进度条越红 —— 这是这张图最需要被一眼看到的信息。
行距全部用 fonts.line_height 实测，改字号不会压行。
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
    ERROR_INK,
    ERROR_SOFT,
    INK,
    INK_FAINT,
    INK_MUTED,
    INK_SOFT,
    MARGIN_X,
    MIN_HEIGHT,
    OK,
    SOFT_BG,
    WARN,
    WARN_SOFT,
    FontSet,
    _Painter,
    background,
    draw_badge,
    draw_progress,
    ellipsize,
    finalize,
)
from .insight import QuotaAccountView, QuotaFacts, QuotaWindowView

HEADER_TOP = 44
INNER_W = CANVAS_W - MARGIN_X * 2 - CARD_PAD * 2

# 窗口名 + 进度条 + 重置行，三段都要留够；最后再补一段行间距，
# 否则上一个窗口的倒计时会紧贴下一个窗口的名字。
WINDOW_H = 92

LEVEL_FILL = {"normal": (47, 111, 208), "tight": (217, 130, 43), "critical": (198, 60, 60)}
LEVEL_TRACK = {"normal": (231, 240, 253), "tight": WARN_SOFT, "critical": ERROR_SOFT}
LEVEL_INK = {"normal": ACCENT, "tight": WARN, "critical": ERROR_INK}


def _account_height(fonts: FontSet, account: QuotaAccountView) -> float:
    """预量一张账号卡片的高度。"""

    height = CARD_PAD
    height += fonts.line_height(fonts.body_title, spacing=1.2) + 14
    if account.notices:
        notice_h = fonts.line_height(fonts.meta, spacing=1.25) + 12
        height += (notice_h + 8) * len(account.notices)
    if account.balance_text:
        height += fonts.line_height(fonts.body_title, spacing=1.2) + 10
    if account.windows:
        height += 14 + WINDOW_H * len(account.windows)
    if account.empty_notice:
        height += fonts.line_height(fonts.meta, spacing=1.3) + 8
    if account.read_label:
        height += fonts.line_height(fonts.tiny, spacing=1.5) + 14
    return height + CARD_PAD


def _window_row(
    painter: _Painter,
    fonts: FontSet,
    window: QuotaWindowView,
    x: float,
    y: float,
    width: float,
) -> None:
    """画一个额度窗口：名字 + 状态 + 进度条 + 重置时刻/倒计时。"""

    level = window.level
    name_h = fonts.line_height(fonts.body_title, spacing=1.15)

    painter.text((x, y), window.name, fonts.body_title, INK)

    has_ratio = window.fill_ratio is not None
    status_color = LEVEL_INK[level] if has_ratio else INK_SOFT
    painter.text(
        (x + width, y + 2),
        _status_label(window),
        fonts.meta,
        status_color,
        anchor="ra",
    )

    bar_y = y + name_h + 2
    ratio = window.fill_ratio
    if ratio is not None:
        draw_progress(
            painter, x, bar_y, width, 10, ratio, LEVEL_FILL[level], track=LEVEL_TRACK[level]
        )
    else:
        # 没有可用比例时画一条淡色底，让这一行的层级和别的窗口保持一致。
        draw_progress(painter, x, bar_y, width, 10, 0.0, LEVEL_FILL[level], track=SOFT_BG)

    reset_y = bar_y + 16
    if window.reset_text and window.reset_text != "未提供":
        painter.text((x, reset_y), f"重置 {window.reset_text}", fonts.tiny, INK_FAINT)
    if window.reset_countdown:
        painter.text(
            (x + width, reset_y),
            window.reset_countdown,
            fonts.tiny,
            WARN if window.reset_expired else INK_SOFT,
            anchor="ra",
        )


def _status_label(window: QuotaWindowView) -> str:
    """右上角状态文案。

    比例型只写「剩余 x%」——已用比例和剩余是同一件事的两种说法，
    两个都印会让这一行挤到看不出重点；文字里仍然两者都给。
    """

    if window.kind == "percent" and window.remaining_percent is not None:
        return f"剩余 {window.remaining_percent:g}%"
    return window.status


def _draw_account(
    painter: _Painter, fonts: FontSet, account: QuotaAccountView, y: float, height: float
) -> None:
    """画一张账号卡片。"""

    x0 = MARGIN_X
    x1 = CANVAS_W - MARGIN_X
    painter.rect(
        (x0, y, x1, y + height), fill=CARD_BG, outline=CARD_BORDER, radius=CARD_RADIUS
    )

    text_x = x0 + CARD_PAD
    right = x1 - CARD_PAD
    title_h = fonts.line_height(fonts.body_title, spacing=1.2)
    cursor = y + CARD_PAD
    mid = cursor + title_h / 2

    # 序号用淡色圆角块，标题文字与它垂直居中对齐。
    painter.rect((text_x, mid - 13, text_x + 26, mid + 13), fill=SOFT_BG, radius=9)
    painter.text((text_x + 13, mid), str(account.index), fonts.tiny, INK_MUTED, anchor="mm")

    title_x = text_x + 38
    badge_w = 0.0
    if account.plan:
        badge_w = draw_badge(
            painter, account.plan, fonts, right, mid - 13, fill=SOFT_BG, ink=INK_SOFT
        )
    painter.text(
        (title_x, mid),
        ellipsize(
            fonts,
            " · ".join(account.labels),
            fonts.body_title,
            right - title_x - badge_w - 16,
        ),
        fonts.body_title,
        INK,
        anchor="lm",
    )
    cursor += title_h + 14

    for notice in account.notices:
        notice_h = fonts.line_height(fonts.meta, spacing=1.25) + 12
        painter.rect((text_x, cursor, right, cursor + notice_h), fill=ERROR_SOFT, radius=9)
        painter.text(
            (text_x + 12, cursor + notice_h / 2),
            notice,
            fonts.meta,
            ERROR_INK,
            anchor="lm",
        )
        cursor += notice_h + 8

    if account.balance_text:
        label_h = fonts.line_height(fonts.tiny, spacing=1.4)
        painter.text((text_x, cursor + label_h * 0.35), "账户余额", fonts.tiny, INK_MUTED)
        painter.text(
            (text_x + fonts.measure("账户余额  ", fonts.tiny), cursor),
            account.balance_text,
            fonts.body_title,
            OK,
        )
        cursor += fonts.line_height(fonts.body_title, spacing=1.2) + 10

    if account.windows:
        cursor += 6
        painter.line((text_x, cursor), (right, cursor), DIVIDER, 1)
        cursor += 14
        for window in account.windows:
            _window_row(painter, fonts, window, text_x, cursor, INNER_W)
            cursor += WINDOW_H

    if account.empty_notice:
        painter.text((text_x, cursor), account.empty_notice, fonts.meta, INK_MUTED)
        cursor += fonts.line_height(fonts.meta, spacing=1.3) + 8

    if account.read_label:
        painter.text((text_x, cursor + 2), account.read_label, fonts.tiny, INK_FAINT)


def render_quotas(facts: QuotaFacts, *, scale: int = 2) -> bytes:
    """把额度事实画成 PNG。

    Args:
        facts: 已推导好的额度事实。
        scale: 超采样倍数，1–4。

    Returns:
        PNG 二进制内容。
    """

    scale = max(1, int(scale))
    fonts = FontSet(scale)

    header_h = HEADER_TOP - fonts.title_ink_offset
    header_h += fonts.line_height(fonts.title, spacing=1.06)
    header_h += fonts.line_height(fonts.subtitle, spacing=1.3)
    header_h += fonts.line_height(fonts.tiny, spacing=1.7) + CARD_GAP + 6

    heights = [_account_height(fonts, account) for account in facts.accounts]
    body_h = sum(heights) + CARD_GAP * max(0, len(heights) - 1)
    notice_h = fonts.line_height(fonts.body, spacing=1.6) if facts.notice else 0

    logical_h = int(max(MIN_HEIGHT, header_h + body_h + notice_h + 24))

    image = background(CANVAS_W * scale, logical_h * scale)
    painter = _Painter(image, scale)

    y = HEADER_TOP - fonts.title_ink_offset
    painter.text((MARGIN_X, y), "账号额度", fonts.title, INK)
    y += fonts.line_height(fonts.title, spacing=1.06)
    painter.text((MARGIN_X, y), facts.summary, fonts.subtitle, INK_SOFT)
    y += fonts.line_height(fonts.subtitle, spacing=1.3)
    painter.text((MARGIN_X, y), facts.queried_at, fonts.tiny, INK_FAINT)
    y += fonts.line_height(fonts.tiny, spacing=1.7)
    painter.line((MARGIN_X, y), (CANVAS_W - MARGIN_X, y), DIVIDER, 2)
    y += CARD_GAP + 6

    if facts.notice:
        painter.text((MARGIN_X, y), facts.notice, fonts.body, INK_MUTED)
        y += notice_h

    for account, height in zip(facts.accounts, heights):
        _draw_account(painter, fonts, account, y, height)
        y += height + CARD_GAP

    return finalize(image, CANVAS_W, logical_h)

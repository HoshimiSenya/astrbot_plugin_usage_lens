"""Pillow 绘制的公共底座：缩放、配色、字体档位、折行与文本测量。

为什么不用 AstrBot 的 T2I（HTML 转图片）服务：
1. 那套要走浏览器或远端服务，慢，而且部分部署根本没配；
2. 报告的排版是固定结构，用 Pillow 直接画又快又稳，离线也能出图。

排版思路：所有尺寸先按「逻辑像素」算，最后统一乘 scale 再缩回去，
这样字体的抗锯齿边缘在手机上看着才不糊。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from PIL import Image, ImageDraw

from .fonts import find_cjk_font, load_font

# ────────────────────────── 版面常量（逻辑像素） ──────────────────────────

CANVAS_W = 1080
MARGIN_X = 44
CARD_GAP = 18
CARD_PAD = 26
CARD_RADIUS = 18
SECTION_GAP = 30

# 配色：浅色渐变底 + 白卡片，对比度够高又不刺眼。
BG_TOP = (238, 242, 248)
BG_BOTTOM = (228, 234, 243)
CARD_BG = (255, 255, 255)
CARD_BORDER = (223, 230, 240)
INK = (32, 39, 51)
INK_SOFT = (78, 91, 110)
INK_MUTED = (128, 141, 160)
INK_FAINT = (163, 174, 190)
DIVIDER = (233, 238, 245)
SOFT_BG = (243, 246, 251)

ACCENT = (47, 111, 208)
ACCENT_SOFT = (231, 240, 253)
WARN = (217, 130, 43)
WARN_SOFT = (253, 241, 228)
ERROR_INK = (198, 60, 60)
ERROR_SOFT = (253, 236, 236)
OK = (32, 138, 90)
OK_SOFT = (226, 245, 235)

# Token 构成色：四段必须一眼分得开，所以用四个不同色相，而不是同色系深浅。
TOKEN_COLORS = {
    "input_other": (89, 126, 235),   # 蓝：未缓存输入
    "input_cached": (43, 183, 157),  # 青：缓存读取
    "cache_write": (167, 134, 217),  # 紫：缓存写入
    "output": (239, 168, 90),        # 橙：输出
}

# 字体档位。数字是逻辑像素，实际绘制时乘 scale。
F_TITLE = 40
F_SUBTITLE = 21
F_SECTION = 27
F_METRIC = 34
F_LABEL = 19
F_BODY = 22
F_META = 19
F_TINY = 17
F_BADGE = 17

_TRAILING_ELLIPSIS = "…"


class _Metrics:
    """量文字宽度用的一次性画布。

    Pillow 量文字必须有一张 Image 和 Draw 对象；每量一次都新建太浪费，
    这里复用同一张 8x8 的小图，只为拿到 textlength。
    """

    def __init__(self) -> None:
        self._image = Image.new("RGB", (8, 8))
        self._draw = ImageDraw.Draw(self._image)

    def width(self, text: str, font) -> float:
        if not text:
            return 0.0
        return float(self._draw.textlength(text, font=font))


_METRICS = _Metrics()

# 行高比例缓存：字体路径 -> (ascent+descent)/size。
# 用固定参考字号算一次，之后所有缩放都乘这个比例，画布高度就不会随 scale 抖动。
_LINE_RATIOS: dict[str, float] = {}
_REFERENCE_SIZE = 200


def _line_ratio(path: str) -> float:
    """返回某款字体「行高 / 字号」的固定比例。"""

    cached = _LINE_RATIOS.get(path)
    if cached is not None:
        return cached
    try:
        probe = load_font(path, _REFERENCE_SIZE) if path else None
        ascent, descent = probe.getmetrics() if probe is not None else (0, 0)
        ratio = (ascent + descent) / _REFERENCE_SIZE if (ascent + descent) else 1.4
    except Exception:  # noqa: BLE001 - 拿不到度量时退回一个安全值
        ratio = 1.4
    _LINE_RATIOS[path] = ratio
    return ratio


# 字墨顶端相对绘制起点的下沉量比例，同样与像素尺寸无关。
_INK_RATIOS: dict[str, float] = {}
_INK_PROBE = "用量透镜"


def _ink_ratio(path: str) -> float:
    """返回某款字体「字墨顶端下沉量 / 字号」的固定比例。"""

    cached = _INK_RATIOS.get(path)
    if cached is not None:
        return cached
    try:
        probe = load_font(path, _REFERENCE_SIZE) if path else None
        ratio = probe.getbbox(_INK_PROBE)[1] / _REFERENCE_SIZE if probe is not None else 0.0
    except Exception:  # noqa: BLE001
        ratio = 0.0
    ratio = max(0.0, float(ratio))
    _INK_RATIOS[path] = ratio
    return ratio


class _Painter:
    """把逻辑像素坐标自动乘 scale 的绘制封装。

    所有绘制方法都收逻辑坐标，缩放只在这里发生一次，
    免得每个调用点都写一遍 * scale，错一处整张图就歪了。
    """

    def __init__(self, image: Image.Image, scale: int) -> None:
        self.image = image
        self.scale = max(1, int(scale))
        self.draw = ImageDraw.Draw(image)

    def rect(
        self,
        box: tuple[float, float, float, float],
        *,
        fill=None,
        outline=None,
        radius: int = 0,
        width: int = 1,
    ) -> None:
        x0, y0, x1, y1 = box
        scaled = tuple(int(value * self.scale) for value in (x0, y0, x1, y1))
        if radius > 0:
            self.draw.rounded_rectangle(
                scaled,
                radius=int(radius * self.scale),
                fill=fill,
                outline=outline,
                width=max(1, int(width * self.scale)),
            )
        else:
            self.draw.rectangle(
                scaled,
                fill=fill,
                outline=outline,
                width=max(1, int(width * self.scale)),
            )

    def line(
        self,
        start: tuple[float, float],
        end: tuple[float, float],
        color,
        width: int = 1,
    ) -> None:
        scaled_start = tuple(int(value * self.scale) for value in start)
        scaled_end = tuple(int(value * self.scale) for value in end)
        self.draw.line(
            [scaled_start, scaled_end],
            fill=color,
            width=max(1, int(width * self.scale)),
        )

    def text(
        self,
        xy: tuple[float, float],
        value: str,
        font,
        fill,
        anchor: str = "la",
    ) -> None:
        if not value:
            return
        self.draw.text(
            (int(xy[0] * self.scale), int(xy[1] * self.scale)),
            value,
            font=font,
            fill=fill,
            anchor=anchor,
        )


class FontSet:
    """一次渲染要用到的全部字号，统一在这里加载好。"""

    def __init__(self, scale: int) -> None:
        self.scale = max(1, int(scale))
        self._regular = find_cjk_font(False)
        self._bold = find_cjk_font(True)
        regular = self._regular
        bold_path = self._bold

        def make(size: int, bold: bool = False):
            path = bold_path if bold else regular
            return load_font(path, max(1, int(size * self.scale)))

        self.title = make(F_TITLE, bold=True)
        self.subtitle = make(F_SUBTITLE)
        self.section = make(F_SECTION, bold=True)
        self.metric = make(F_METRIC, bold=True)
        self.label = make(F_LABEL)
        self.body = make(F_BODY)
        self.body_bold = make(F_BODY, bold=True)
        self.body_title = make(F_BODY + 4, bold=True)
        self.meta = make(F_META)
        self.tiny = make(F_TINY)
        self.badge = make(F_BADGE, bold=True)

        # 标题字墨顶端相对绘制起点的下沉量（逻辑像素）。
        # 上下边距要与左右 MARGIN_X 几何对齐，就得知道中文字墨从 ascent 线往下沉了多少。
        # 同样从参考尺寸换算，否则这个偏移在不同 scale 下会各差半像素。
        self.title_ink_offset = max(0.0, _ink_ratio(self._bold) * F_TITLE)

    def measure(self, text: str, font) -> float:
        """量出文字宽度并换算回逻辑像素。

        字体是按 scale 放大加载的，textlength 给的是设备像素；
        版面计算全部基于逻辑像素，不换算的话折行会提前一半，卡片也会错位。
        """

        return _METRICS.width(text, font) / max(1, self.scale)

    def measure_ratio(self, text: str, font) -> float:
        """按字号归一量宽度，结果与渲染倍数无关。

        直接用 measure 会带上 Pillow 的亚像素取整：同一条文案在 scale=1
        和 scale=3 下量出的逻辑宽度会差零点几像素，
        靠近折行阈值时就会一个折行、一个不折，进而算出两种画布高度。
        这里用「宽度 / 字号」的比例，再乘回逻辑字号，两边必然一致。
        """

        size = getattr(font, "size", None)
        if not size:
            return self.measure(text, font)
        logical = size / max(1, self.scale)
        return _METRICS.width(text, font) / size * logical

    def line_height(self, font, *, spacing: float = 1.0) -> float:
        """一行文字实际占用的高度（逻辑像素）。

        行距靠猜数字最容易出事：字号调大 4px，写死的高度就不够了，
        文字立刻压到下一行。这里直接问字体自己的 ascent/descent。

        换来的是另一件事：同一款字体在不同像素尺寸下 loading 出来的
        ascent/descent 会各自取整，除以 scale 之后就不再相等，
        于是同一份数据在 scale=1 和 scale=3 下会算出不一样的画布高度。
        所以这里不直接用当前字体的度量，而是从固定参考尺寸算出「行高/字号」
        比例，再乘回逻辑字号 —— 结果与渲染倍数无关。
        """

        size = getattr(font, "size", None)
        if not size:
            ascent, descent = font.getmetrics()
            return (ascent + descent) * spacing / max(1, self.scale)
        ratio = _line_ratio(getattr(font, "path", ""))
        return (size / max(1, self.scale)) * ratio * spacing

    def ink_bottom(self, text: str, font) -> float:
        """一行字墨迹底端相对行顶的偏移（逻辑像素）。

        画布底边要跟左右留白对齐，就得知道最后一行字画到哪儿为止：
        行高里含了字身用不到的 descent，按行高收边会多出几像素白。
        同样按参考字号量比例，换倍数不抖动。
        """

        path = getattr(font, "path", "")
        size = getattr(font, "size", None)
        if not text or not path or not size:
            return self.line_height(font) * 0.8
        try:
            probe = load_font(path, _REFERENCE_SIZE)
            ratio = probe.getbbox(text)[3] / _REFERENCE_SIZE
        except Exception:  # noqa: BLE001 - 量不出来时退回行高的八成
            return self.line_height(font) * 0.8
        return max(0.0, float(ratio)) * (size / max(1, self.scale))

    def sized(self, size: int, *, bold: bool = False):
        """按指定逻辑字号临时加载一款字重，用于内容过长时的缩字号。"""

        path = self._bold if bold else self._regular
        return load_font(path, max(1, int(size * self.scale)))


@dataclass
class Line:
    """一段待绘制的文字。

    kind 决定字号与颜色，让上层只描述「这行是什么」而不关心像素：
    title / subtitle / section / metric / label / body / body_bold / meta / tiny。
    """

    text: str
    kind: str = "body"
    color: tuple[int, int, int] | None = None
    indent: int = 0


def ellipsize(fonts: FontSet, text: str, font, max_width: float) -> str:
    """把单行文字裁到指定宽度内，末尾补省略号。"""

    measure = fonts.measure_ratio
    if measure(text, font) <= max_width:
        return text
    cropped = text
    while cropped and measure(cropped + _TRAILING_ELLIPSIS, font) > max_width:
        cropped = cropped[:-1]
    return (cropped + _TRAILING_ELLIPSIS) if cropped else ""


def wrap(
    fonts: FontSet,
    text: str,
    font,
    max_width: float,
    max_lines: int = 2,
) -> list[str]:
    """按宽度折行，超过行数上限就省略。

    中文没有空格可断，只能逐字累加；遇到长英文单词时退化成逐字符断开，
    优先保证不溢出，再保证可读性。
    """

    measure = fonts.measure_ratio
    raw = re.sub(r"\s+", " ", str(text or "").strip())
    if not raw or max_width <= 16:
        return []

    lines: list[str] = []
    current = ""
    for char in raw:
        candidate = current + char
        if measure(candidate, font) <= max_width:
            current = candidate
            continue
        if current:
            lines.append(current)
        current = char
        if len(lines) >= max_lines:
            break

    if current and len(lines) < max_lines:
        lines.append(current)

    if len(lines) == max_lines and len("".join(lines)) < len(raw):
        lines[-1] = ellipsize(fonts, lines[-1], font, max_width)

    return [line for line in lines if line]


def background(width: int, height: int) -> Image.Image:
    """画一张从上到下微微变深的渐变底。

    纯色底看着太「塑料」，一点点渐变能让白色卡片浮起来。
    """

    width = max(1, int(width))
    height = max(1, int(height))
    column = Image.new("RGB", (1, height))
    pixels = column.load()
    for y in range(height):
        ratio = y / max(1, height - 1)
        pixels[0, y] = (
            int(BG_TOP[0] + (BG_BOTTOM[0] - BG_TOP[0]) * ratio),
            int(BG_TOP[1] + (BG_BOTTOM[1] - BG_TOP[1]) * ratio),
            int(BG_TOP[2] + (BG_BOTTOM[2] - BG_TOP[2]) * ratio),
        )
    return column.resize((width, height), Image.Resampling.NEAREST)


def draw_badge(
    painter: _Painter,
    label: str,
    fonts: FontSet,
    x_right: float,
    y: float,
    *,
    fill=SOFT_BG,
    ink=INK_SOFT,
) -> float:
    """在右上角画一个胶囊角标，返回它占的宽度（无文案时返回 0）。"""

    if not label:
        return 0.0
    width = fonts.measure(label, fonts.badge) + 22
    height = 26
    x = x_right - width
    painter.rect((x, y, x + width, y + height), fill=fill, radius=13)
    # 用 lm 锚点把文字钉在胶囊的几何中心线上。按左上角定位时，
    # 字号行高里 ascent/descent 的占比会把字顶偏，色块看起来就歪了。
    painter.text((x + 11, y + height / 2), label, fonts.badge, ink, anchor="lm")
    return width


def draw_progress(
    painter: _Painter,
    x: float,
    y: float,
    width: float,
    height: float,
    ratio: float,
    color: tuple[int, int, int],
    track: tuple[int, int, int] = (232, 238, 246),
) -> None:
    """画一条圆角进度条。ratio 会被夹到 0–1。"""

    ratio = max(0.0, min(1.0, float(ratio)))
    radius = int(height / 2)
    painter.rect((x, y, x + width, y + height), fill=track, radius=radius)
    if ratio > 0:
        filled = max(height, width * ratio)
        painter.rect((x, y, x + filled, y + height), fill=color, radius=radius)


def finalize(image: Image.Image, logical_w: int, logical_h: int) -> bytes:
    """缩回逻辑尺寸并编码成 PNG。

    超采样画完再 LANCZOS 缩小，文字边缘会平滑很多。
    """

    import io

    final = image.resize((logical_w, max(1, logical_h)), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    final.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()

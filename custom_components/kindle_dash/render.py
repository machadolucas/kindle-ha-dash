"""Deterministic, distance-readable Pillow dashboard; no HA or network imports."""

from collections.abc import Iterator
from datetime import datetime, time, timedelta
from functools import lru_cache
from io import BytesIO
from math import ceil, cos, floor, isfinite, pi, sin
from pathlib import Path
from re import split
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from PIL import Image, ImageDraw, ImageFont

from .data import six_day_prices
from .models import DashboardData, Dishwasher, PriceSlot

_FONT_DIR = Path(__file__).parent / "fonts"


@lru_cache(maxsize=32)
def _font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(
        str(_FONT_DIR / f"NotoSans-{'Bold' if bold else 'Regular'}.ttf"), size
    )


def _text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    value: str,
    size: int = 30,
    *,
    bold: bool = True,
    anchor: str = "lt",
    fill: int = 0,
) -> None:
    draw.text(xy, value, font=_font(size, bold), fill=fill, anchor=anchor)


def _fit(draw: ImageDraw.ImageDraw, value: str, size: int, width: int) -> int:
    """Fit exceptional long values without ever shrinking below the reading floor."""
    while size > 30 and draw.textlength(value, font=_font(size)) > width:
        size -= 1
    return size


def _message(draw: ImageDraw.ImageDraw, xy: tuple[float, float], value: str) -> None:
    bounds = draw.textbbox(xy, value, font=_font(40), anchor="mm")
    draw.rectangle((bounds[0] - 8, bounds[1] - 6, bounds[2] + 8, bounds[3] + 6), fill=255)
    _text(draw, xy, value, 40, anchor="mm")


def _fmt(value: float | None, suffix: str = "", digits: int = 1) -> str:
    return "—" if value is None else f"{value:.{digits}f}{suffix}"


def _zone(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except ValueError, ZoneInfoNotFoundError:
        return ZoneInfo("Europe/Helsinki")


def day_bounds(now: datetime, offset: int = 0) -> tuple[datetime, datetime]:
    """Civil midnight boundaries preserve the timezone's 23/24/25 hour days."""
    day = now.date() + timedelta(days=offset)
    return datetime.combine(day, time(), now.tzinfo), datetime.combine(
        day + timedelta(days=1), time(), now.tzinfo
    )


def chart_limits(slots: tuple[PriceSlot, ...]) -> tuple[int, int]:
    """Include official prices, forecast centers and any displayed forecast ranges."""
    low, high = 0.0, 20.0
    for slot in slots:
        price = slot.buy * 100
        low, high = min(low, price), max(high, price)
        band = _forecast_range(slot)
        if band is not None:
            low, high = min(low, band[0]), max(high, band[1])
    return floor(low / 10) * 10, ceil(high / 10) * 10


def weather_icon(
    draw: ImageDraw.ImageDraw,
    condition: str,
    x: float,
    y: float,
    size: int,
    *,
    night: bool = False,
) -> None:
    """Draw solid silhouettes in the reader's 16-level gray palette."""

    def box(a: float, b: float, c: float, d: float) -> tuple[float, float, float, float]:
        return x + a * size, y + b * size, x + c * size, y + d * size

    stroke = max(3, size // 22)
    if condition in {"unknown", "unavailable", "exceptional"}:
        draw.ellipse(box(0.12, 0.1, 0.88, 0.86), fill=221, outline=136, width=stroke)
        _text(
            draw,
            (x + size / 2, y + size * 0.48),
            "!" if condition == "exceptional" else "?",
            max(30, int(size * 0.58)),
            bold=True,
            anchor="mm",
        )
        return
    clear = condition in {"sunny", "clear-night"}
    partly = condition in {"partlycloudy", "partly-cloudy-night"}
    if clear or partly:
        if condition == "clear-night" or night:
            draw.ellipse(box(0.17, 0.08, 0.72, 0.65), fill=119)
            draw.ellipse(box(0.34, 0.02, 0.82, 0.51), fill=255)
        else:
            for angle in range(0, 360, 45):
                angle_r = angle * pi / 180
                draw.line(
                    (
                        x + size * (0.455 + cos(angle_r) * 0.24),
                        y + size * (0.365 + sin(angle_r) * 0.24),
                        x + size * (0.455 + cos(angle_r) * 0.32),
                        y + size * (0.365 + sin(angle_r) * 0.32),
                    ),
                    fill=187,
                    width=stroke * 2,
                )
            draw.ellipse(box(0.28, 0.19, 0.63, 0.54), fill=119)
        if clear:
            return
    if condition in {"windy", "windy-variant"}:
        for index in range(3):
            yy = 0.28 + index * 0.26
            draw.arc(
                box(0.56, yy - 0.20, 0.88, yy),
                270,
                90,
                fill=136,
                width=stroke * 2,
            )
            draw.line(
                box(0.12, yy - stroke / size, 0.72, yy - stroke / size),
                fill=136,
                width=stroke * 2,
            )
        return
    if condition == "fog":
        for index in range(4):
            draw.line(
                box(0.12, 0.22 + index * 0.16, 0.86, 0.22 + index * 0.16),
                fill=153,
                width=stroke * 2,
            )
        return
    # Union the lobes before filling the inset: no internal circle outlines.
    lobes = ((0.12, 0.35, 0.51, 0.72), (0.33, 0.23, 0.76, 0.72), (0.57, 0.39, 0.94, 0.72))
    for lobe in lobes:
        draw.ellipse(box(*lobe), fill=136)
    draw.rectangle(box(0.3, 0.48, 0.77, 0.72), fill=136)
    inset = stroke / size
    for a, b, c, d in lobes:
        draw.ellipse(box(a + inset, b + inset, c - inset, d - inset), fill=204)
    draw.rectangle(box(0.3, 0.48, 0.77, 0.72 - inset), fill=204)
    rainy = condition in {"rainy", "pouring", "snowy-rainy", "lightning-rainy"}
    snowy = condition in {"snowy", "snowy-rainy", "hail"}
    if rainy:
        for index in range(3 if condition == "pouring" else 2):
            a = 0.28 + index * 0.23
            draw.line(box(a + 0.05, 0.78, a, 0.94), fill=85, width=stroke)
    if snowy:
        for a in (0.3, 0.7):
            draw.line(box(a - 0.06, 0.86, a + 0.06, 0.86), fill=85, width=stroke)
            draw.line(box(a, 0.8, a, 0.93), fill=85, width=stroke)
    if condition in {"lightning", "lightning-rainy"}:
        points = [(0.52, 0.7), (0.39, 0.86), (0.52, 0.86), (0.44, 1.0), (0.67, 0.79), (0.54, 0.79)]
        draw.polygon([(x + a * size, y + b * size) for a, b in points], fill=85)


def _weather(draw: ImageDraw.ImageDraw, data: DashboardData, now: datetime) -> None:
    weather = data.weather
    weather_icon(draw, weather.condition, 16, 124, 210, night=now.hour < 7 or now.hour > 17)
    temperature = _fmt(weather.temperature, "°")
    size = _fit(draw, temperature, 115, 260)
    _text(draw, (236, 161), temperature, size)
    # Align the indoor group with the outdoor value, well above the next card.
    draw.polygon(((236, 284), (262, 263), (288, 284)), fill=136)
    draw.rectangle((242, 282, 282, 310), fill=136)
    draw.rectangle((257, 295, 267, 310), fill=255)
    _text(draw, (300, 267), _fmt(weather.indoor_temperature, "°"), 54)
    # Clock-hour targets three hours apart, rather than four adjacent forecasts.
    first = now.replace(minute=0, second=0, microsecond=0).timestamp() + 3 * 3600
    for index in range(4):
        target = datetime.fromtimestamp(first + index * 3 * 3600, now.tzinfo)
        entry = next(
            (entry for entry in weather.hourly if entry.time.timestamp() == target.timestamp()),
            None,
        )
        x = 566 + index * 136
        _text(draw, (x, 122), target.strftime("%H:%M"), 34, anchor="mt")
        weather_icon(
            draw,
            entry.condition if entry else "unknown",
            x - 68,
            146,
            136,
            night=target.hour < 7 or target.hour > 17,
        )
        _text(draw, (x, 291), _fmt(entry.temperature if entry else None, "°"), 50, anchor="mt")


def format_delay(seconds: float) -> str:
    """Round a midpoint-relative delay to the timer's whole hours, half up."""
    hours = floor(max(0, seconds) / 3600 + 0.5)
    return f"In {hours} h" if hours else "Start now"


def dishwasher_summary(
    dish: Dishwasher, now: datetime, next_wake: datetime | None = None
) -> tuple[str, tuple[str, ...]]:
    """Pure operational copy, shared by the renderer and semantic tests."""
    upcoming = sorted(
        (period for period in dish.periods if period.end.timestamp() > now.timestamp()),
        key=lambda period: period.start.timestamp(),
    )
    active = next(
        (period for period in upcoming if period.start.timestamp() <= now.timestamp()), None
    )
    period = active or next(iter(upcoming), None)
    if not dish.enabled:
        return "Scheduling off", ()
    if dish.running or active:
        lines = []
        if active:
            end = active.end.astimezone(now.tzinfo).strftime("%H:%M")
        elif dish.remaining_minutes is not None:
            end = datetime.fromtimestamp(
                now.timestamp() + max(0, dish.remaining_minutes) * 60, now.tzinfo
            ).strftime("%H:%M")
        else:
            end = None
        if end is not None:
            lines.append(f"until {end}")
        if active and active.avg_cost is not None:
            lines.append(f"{active.avg_cost * 100:.1f} c/kWh")
        return "Run now", tuple(lines)
    if not period:
        return "No schedule yet", ()
    start = period.start.astimezone(now.tzinfo)
    day = start.strftime(" %a") if start.date() != now.date() else ""
    lines = [f"start {start:%H:%M}{day}", f"ends {period.end.astimezone(now.tzinfo):%H:%M}"]
    if period.avg_cost is not None:
        lines.append(f"{period.avg_cost * 100:.1f} c/kWh")
    wake_at = next_wake.timestamp() if next_wake is not None else now.timestamp() + 1800
    view_mid = (now.timestamp() + wake_at) / 2
    return format_delay(period.start.timestamp() - view_mid), tuple(lines)


def _dishwasher_icon(draw: ImageDraw.ImageDraw, x: int, y: int) -> None:
    """A filled appliance silhouette in the same grays as the weather icons."""
    draw.rounded_rectangle((x, y, x + 78, y + 94), radius=9, fill=204, outline=136, width=4)
    draw.rounded_rectangle((x + 4, y + 4, x + 74, y + 25), radius=5, fill=153)
    for offset in (12, 24):
        draw.ellipse((x + offset, y + 11, x + offset + 5, y + 16), fill=85)
    draw.ellipse((x + 57, y + 8, x + 68, y + 19), fill=85)
    draw.line((x + 19, y + 35, x + 59, y + 35), fill=85, width=5)
    # A recessed front panel and plate distinguish it from a washing machine.
    draw.rounded_rectangle((x + 12, y + 47, x + 66, y + 81), radius=5, fill=221)
    draw.arc((x + 24, y + 48, x + 54, y + 75), 0, 180, fill=136, width=4)
    draw.line((x + 17, y + 76, x + 61, y + 76), fill=153, width=3)


def _dishwasher(
    draw: ImageDraw.ImageDraw, data: DashboardData, now: datetime, next_wake: datetime | None
) -> None:
    draw.rounded_rectangle((28, 368, 1044, 532), radius=16, outline=136, width=2)
    _text(draw, (160, 386), "DISHWASHER", 30)
    title, lines = dishwasher_summary(data.dishwasher, now, next_wake)
    # Keep a fixed gutter before the details, including states without a schedule.
    size = _fit(draw, title, 116, 568)
    headline_box = draw.textbbox((160, 420), title, font=_font(size), anchor="lt")
    center = (headline_box[1] + headline_box[3]) / 2
    _dishwasher_icon(draw, 52, round(center - 47))
    _text(draw, (160, 420), title, size)
    heights = [draw.textbbox((0, 0), line, font=_font(36), anchor="lt")[3] for line in lines]
    top = center - (sum(heights) + max(0, len(lines) - 1) * 10) / 2
    for line, height in zip(lines, heights, strict=True):
        _text(draw, (1024, top), line, 36, anchor="rt")
        top += height + 10


def _price_label(value: float) -> str:
    return f"{value:.0f}" if value >= 10 else f"{value:.1f}"


def _official_fill(cents: float) -> int:
    if cents < 0:
        return 204
    if cents < 8:
        return 170
    if cents < 16:
        return 119
    if cents < 25:
        return 68
    return 0


def _forecast_range(slot: PriceSlot) -> tuple[float, float] | None:
    if not slot.forecast or slot.p10 is None or slot.p90 is None:
        return None
    low, high = slot.p10 * 100, slot.p90 * 100
    if isfinite(low) and isfinite(high) and low < high:
        return low, high
    return None


def _daily_price_label(slots: tuple[PriceSlot, ...], start: datetime, end: datetime) -> str:
    start_ts, end_ts = start.timestamp(), end.timestamp()
    total, seconds = 0.0, 0.0
    for slot in slots:
        duration = min(end_ts, slot.end.timestamp()) - max(start_ts, slot.start.timestamp())
        if duration > 0:
            total += duration * slot.buy
            seconds += duration
    return _price_label(total / seconds * 100) if seconds else "—"


def _price_legend(draw: ImageDraw.ImageDraw, right: int) -> None:
    entries = (("official", 0), ("forecast", 238), ("P10\u2013P90", 204))
    for label, gray in reversed(entries):
        x = right - ceil(_font(30).getlength(label))
        if label == "official":
            for index, cents in enumerate((-1, 0, 8, 16, 25)):
                x0 = x - 30 + round(index * 22 / 5)
                x1 = x - 31 + round((index + 1) * 22 / 5)
                draw.rectangle((x0, 628, x1, 648), fill=_official_fill(cents))
        else:
            draw.rectangle((x - 30, 628, x - 9, 648), fill=gray)
            if label == "forecast":
                draw.line((x - 30, 628, x - 9, 628), fill=68, width=2)
        _text(draw, (right, 623), label, 30, anchor="rt")
        right = x - 58


def _six_days(draw: ImageDraw.ImageDraw, data: DashboardData, now: datetime) -> None:
    slots = six_day_prices(data.prices.slots, now)
    current = next(
        (
            slot
            for slot in slots
            if slot.start.timestamp() <= now.timestamp() < slot.end.timestamp()
        ),
        None,
    )
    _text(draw, (28, 569), "Next 6 days · c/kWh", 40)
    caption = f"now {_fmt(current.buy * 100 if current else None)} c/kWh"
    _text(draw, (1044, 569), caption, 40, anchor="rt")
    _price_legend(draw, 1044)
    start, _ = day_bounds(now)
    _, end = day_bounds(now, 5)
    start_ts, end_ts = start.timestamp(), end.timestamp()
    low, high = chart_limits(slots)
    step = 10 * ceil((high - low) / 60)
    ticks = range(ceil(low / step) * step, high + 1, step)
    tick_font = _font(30)
    tick_width = max(-tick_font.getbbox(str(tick), anchor="rm")[0] for tick in ticks)
    tick_gutter = 6
    left = 8 + ceil(tick_width) + tick_gutter
    right, top, bottom = 1063, 686, 886

    def xp(instant: datetime) -> float:
        return left + (instant.timestamp() - start_ts) / (end_ts - start_ts) * (right - left)

    def yp(value: float) -> int:
        return round(bottom - (value - low) / (high - low) * (bottom - top))

    for tick in ticks:
        yy = yp(tick)
        draw.line((left, yy, right, yy), fill=221)
        _text(draw, (left - tick_gutter, yy), str(tick), 30, anchor="rm")
    zero = yp(0)
    draw.line((left, zero, right, zero), fill=136)
    for offset in range(7):
        day_start, day_end = day_bounds(now, offset)
        day_x = round(xp(day_start))
        draw.line((day_x, top, day_x, bottom + 9), fill=170)
        if offset == 6:
            continue
        center = (xp(day_start) + xp(day_end)) / 2
        _text(draw, (center, 907), day_start.strftime("%a"), 36, anchor="mt")
        _text(draw, (center, 950), _daily_price_label(slots, day_start, day_end), 34, anchor="mt")
    now_x = round(xp(now))
    for y in range(top, bottom, 8):
        draw.line((now_x, y, now_x, y + 3), fill=68)
    draw.polygon(((now_x - 12, top - 21), (now_x + 12, top - 21), (now_x, top - 2)), fill=0)

    intervals = []
    for slot in slots:
        start_x, end_x = xp(slot.start), xp(slot.end)
        x0, x1 = round(start_x), round(end_x) - 1
        if x1 < x0:
            # A clipped source interval can be narrower than a native pixel.
            x0 = x1 = floor((start_x + end_x) / 2)
        price_y = yp(slot.buy * 100)
        intervals.append((slot, x0, x1, price_y))
        if slot.forecast:
            y0, y1 = sorted((price_y, zero))
            draw.rectangle((x0, y0, x1, y1), fill=238)

    for slot, x0, x1, price_y in intervals:
        band = _forecast_range(slot)
        if band is not None:
            band_top, band_bottom = yp(band[1]), yp(band[0])
            draw.rectangle((x0, band_top, x1, band_bottom), fill=204)
            y0, y1 = sorted((price_y, zero))
            overlap_top, overlap_bottom = max(y0, band_top), min(y1, band_bottom)
            if overlap_top <= overlap_bottom:
                draw.rectangle((x0, overlap_top, x1, overlap_bottom), fill=170)

    # Put the price marks above the ribbon, including where partial intervals
    # share a native pixel.
    for slot, x0, x1, price_y in intervals:
        if slot.forecast:
            cap = price_y - 1 if price_y > zero else price_y
            cap = max(top, min(cap, bottom - 1))
            draw.rectangle((x0, cap, x1, cap + 1), fill=68)
        else:
            y0, y1 = sorted((price_y, zero))
            draw.rectangle((x0, y0, x1, y1), fill=_official_fill(slot.buy * 100))
    if not slots:
        _message(draw, ((left + right) / 2, (top + bottom) / 2), "No prices yet")


_OUTLOOK_LEFT = 28
_OUTLOOK_RIGHT = 1044
_OUTLOOK_WIDTH = _OUTLOOK_RIGHT - _OUTLOOK_LEFT
_OUTLOOK_TEXT_TOP = 1030
_OUTLOOK_TEXT_BOTTOM = 1422
_OUTLOOK_FONT_SIZES = ((44, 34), (42, 32), (40, 30), (38, 28), (36, 26))


def _wrap_outlook(value: str, font: ImageFont.FreeTypeFont) -> Iterator[str]:
    """Wrap words using their rendered width, splitting an oversized token if needed."""

    def fits(value: str) -> bool:
        # Keep glyph measurement bounded even when given a long, unbroken input.
        return len(value) <= 256 and font.getbbox(value, anchor="lt")[2] <= _OUTLOOK_WIDTH

    line = ""
    for word in value.split():
        candidate = f"{line} {word}" if line else word
        if fits(candidate):
            line = candidate
            continue
        if line:
            yield line
        while not fits(word):
            end = 1
            while fits(word[: end + 1]):
                end += 1
            yield word[:end]
            word = word[end:]
        line = word
    if line:
        yield line


def _outlook_block(
    value: str, size: int, top: int, bottom: int
) -> tuple[list[tuple[int, str, int]], int] | None:
    font = _font(size, bold=False)
    lines = []
    for line in _wrap_outlook(value, font):
        line_bottom = top + ceil(font.getbbox(line, anchor="lt")[3])
        if line_bottom > bottom:
            return None
        lines.append((top, line, size))
        top = line_bottom + max(5, size // 5)
    return lines, top


def _outlook_copy(title: str, reason: str) -> list[tuple[int, str, int]]:
    # The bundled Noto Sans lacks U+2212. Use its visible minus before measuring.
    title = title.replace("\u2212", "-")
    reason = reason.replace("\u2212", "-")
    for headline_size, body_size in _OUTLOOK_FONT_SIZES:
        headline = _outlook_block(title, headline_size, _OUTLOOK_TEXT_TOP, _OUTLOOK_TEXT_BOTTOM)
        if headline is None:
            continue
        headline_lines, body_top = headline
        body = _outlook_block(reason, body_size, body_top + 9, _OUTLOOK_TEXT_BOTTOM)
        if body is not None:
            return headline_lines + body[0]

    notice = (1395, "Full outlook in Home Assistant", 28)
    body_bottom = notice[0] - 12
    headline_size, body_size = _OUTLOOK_FONT_SIZES[-1]
    headline = _outlook_block(title, headline_size, _OUTLOOK_TEXT_TOP, body_bottom)
    if headline is None:
        return [(_OUTLOOK_TEXT_TOP, notice[1], notice[2])]

    headline_lines, body_top = headline
    reason = " ".join(reason.split())
    sentences = split(r"""(?<=[.!?…])(?<!\b[A-Za-z]\.)\s+|(?<=[.!?…]["”\u2019')\]])\s+""", reason)
    body_lines = []
    for index in range(1, len(sentences) + 1):
        block = _outlook_block(" ".join(sentences[:index]), body_size, body_top + 9, body_bottom)
        if block is None:
            break
        body_lines = block[0]
    return headline_lines + body_lines + [notice]


def _outlook(draw: ImageDraw.ImageDraw, data: DashboardData, now: datetime) -> None:
    draw.line((_OUTLOOK_LEFT, 1005, _OUTLOOK_RIGHT, 1005), fill=68, width=3)
    outlook = data.outlook
    if not outlook.title.strip():
        _text(draw, (_OUTLOOK_LEFT, _OUTLOOK_TEXT_TOP), "Outlook unavailable", 40, bold=False)
        return

    title = outlook.title
    if outlook.expires is not None and outlook.expires.timestamp() <= now.timestamp():
        title = f"Expired · {title}"
    for top, line, size in _outlook_copy(title, outlook.reason):
        _text(draw, (_OUTLOOK_LEFT, top), line, size, bold=False)


_HEADER_RIGHT = 1044


def _battery(draw: ImageDraw.ImageDraw, level: int) -> None:
    """Gray diagnostic battery, right-aligned with the header rule.

    It sits where the stock UI draws its airplane icon; the Kindle client
    repaints our image after turning wifi off, so the icon never stays.
    """
    label = f"{level}%"
    left = _HEADER_RIGHT - draw.textlength(label, font=_font(34)) - 64
    draw.rectangle((left, 33, left + 44, 61), outline=136, width=3)
    draw.rectangle((left + 45, 41, left + 49, 53), fill=136)
    filled = round(33 * max(0, min(100, level)) / 100)
    if filled:
        draw.rectangle((left + 6, 39, left + 5 + filled, 55), fill=136)
    _text(draw, (_HEADER_RIGHT, 34), label, 34, anchor="rt", fill=136)


def render_dashboard(
    data: DashboardData,
    *,
    now: datetime,
    next_wake: datetime | None = None,
    width: int = 1072,
    height: int = 1448,
) -> bytes:
    """Return an optimized 16-level grayscale PNG; caller supplies the clock."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if next_wake is not None and (next_wake.tzinfo is None or next_wake.utcoffset() is None):
        raise ValueError("next_wake must be timezone-aware")
    if width < 1 or height < 1:
        raise ValueError("Image dimensions must be positive")
    now = now.astimezone(_zone(data.meta.time_zone))
    image = Image.new("L", (1072, 1448), 255)
    draw = ImageDraw.Draw(image)
    draw.fontmode = "1"
    _text(draw, (28, 28), f"{now:%a %d %b} · {now:%H:%M}", 44)
    if data.meta.battery is not None:
        _battery(draw, data.meta.battery)
    draw.line((28, 88, 1044, 88), fill=68, width=3)
    _weather(draw, data, now)
    _dishwasher(draw, data, now, next_wake)
    _six_days(draw, data, now)
    _outlook(draw, data, now)
    if image.size != (width, height):
        image = image.resize((width, height), Image.Resampling.LANCZOS)
    image = image.point([round(value / 17) * 17 for value in range(256)])
    output = BytesIO()
    image.save(output, format="PNG", optimize=True)
    return output.getvalue()

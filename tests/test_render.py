"""Visual transport, timeline and scenario invariants."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import BytesIO
from itertools import pairwise
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from PIL import Image, ImageDraw

from custom_components.kindle_dash.models import (
    Dishwasher,
    DishwasherPeriod,
    Outlook,
    Prices,
    PriceSlot,
)
from custom_components.kindle_dash.render import chart_limits, day_bounds, weather_icon
from tools.preview import SCENARIOS, _render, build_scenario

NOW = datetime.fromisoformat("2026-11-11T14:31:00+02:00")
FIXTURES = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize("scenario", SCENARIOS)
def test_scenarios_produce_deterministic_16_level_portrait_png(scenario: str) -> None:
    data = build_scenario(FIXTURES, NOW, scenario)
    result = _render.render_dashboard(data, now=NOW)
    image = Image.open(BytesIO(result))
    assert image.format == "PNG"
    assert image.size == (1072, 1448)
    assert image.mode == "L"
    assert set(image.tobytes()) <= set(range(0, 256, 17))
    assert result == _render.render_dashboard(data, now=NOW)


@pytest.mark.parametrize(
    ("date", "hours"), [("2026-03-29", 23), ("2026-10-25", 25), ("2026-11-11", 24)]
)
def test_chart_uses_civil_day_duration_across_dst(date: str, hours: int) -> None:
    now = datetime.fromisoformat(date).replace(tzinfo=ZoneInfo("Europe/Helsinki"))
    start, end = day_bounds(now)
    assert (end.timestamp() - start.timestamp()) / 3600 == hours
    assert start.hour == end.hour == 0


def test_chart_scale_includes_forecast_bounds_and_negative_prices() -> None:
    slot = PriceSlot(NOW, NOW + timedelta(minutes=15), -0.031, True, -0.15, 0.47)
    assert chart_limits((slot,)) == (-20, 50)
    assert chart_limits(()) == (0, 20)


def test_all_weather_conditions_and_night_variants_have_visible_icons() -> None:
    conditions = (
        "clear-night",
        "cloudy",
        "exceptional",
        "fog",
        "hail",
        "lightning",
        "lightning-rainy",
        "partlycloudy",
        "pouring",
        "rainy",
        "snowy",
        "snowy-rainy",
        "sunny",
        "windy",
        "windy-variant",
        "unknown",
    )
    for condition in conditions:
        for night in (False, True):
            image = Image.new("L", (110, 110), 255)
            weather_icon(ImageDraw.Draw(image), condition, 5, 5, 90, night=night)
            minimum, maximum = image.getextrema()
            assert maximum == 255
            assert (minimum == 0) == (condition in {"unknown", "exceptional"})


def test_naive_clock_is_rejected_and_requested_dimensions_are_honored() -> None:
    data = build_scenario(FIXTURES, NOW, "normal")
    with pytest.raises(ValueError, match="timezone-aware"):
        _render.render_dashboard(data, now=datetime(2026, 1, 1))
    image = Image.open(BytesIO(_render.render_dashboard(data, now=NOW, width=536, height=724)))
    assert image.size == (536, 724)


def test_scenario_generation_never_mutates_fixture_files() -> None:
    before = {path: path.read_bytes() for path in FIXTURES.glob("*.json")}
    for scenario in SCENARIOS:
        build_scenario(FIXTURES, NOW.astimezone(UTC), scenario)
    assert {path: path.read_bytes() for path in before} == before


def test_published_scenario_covers_tomorrow_civil_day_with_official_prices() -> None:
    data = build_scenario(FIXTURES, NOW, "tomorrow_published")
    zone = ZoneInfo("Europe/Helsinki")
    tomorrow = [
        slot
        for slot in data.prices.slots
        if slot.start.astimezone(zone).date().isoformat() == "2026-11-12"
    ]
    assert len(tomorrow) == 96
    assert not any(slot.forecast for slot in tomorrow)
    assert tomorrow[0].start.astimezone(zone).hour == 0
    assert tomorrow[-1].end.astimezone(zone).hour == 0


def test_official_slot_ignores_unused_forecast_uncertainty() -> None:
    slot = PriceSlot(NOW, NOW.replace(hour=14), 0.12, False, -1, 2)
    assert chart_limits((slot,)) == (0, 20)


@pytest.fixture
def drawn_text(monkeypatch):
    """Record semantic labels while retaining real glyph rendering and metrics."""
    calls = []
    original = _render._text

    def record(draw, xy, value, size=30, *, bold=True, anchor="lt", fill=0):
        bounds = draw.textbbox(xy, value, font=_render._font(size, bold), anchor=anchor)
        calls.append((xy, value, size, bold, bounds))
        original(draw, xy, value, size, bold=bold, anchor=anchor, fill=fill)

    monkeypatch.setattr(_render, "_text", record)
    return calls


@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.parametrize("battery", [None, 0, 9, 24, 25, 83, 100])
def test_header_reserved_corner_readable_fonts_and_text_bounds(scenario, battery, drawn_text):
    data = build_scenario(FIXTURES, NOW, scenario)
    data = replace(data, meta=replace(data.meta, battery=battery))
    image = Image.open(BytesIO(_render.render_dashboard(data, now=NOW)))
    # Nothing is drawn right of the header rule.
    assert image.crop((1046, 0, 1072, 70)).getextrema() == (255, 255)
    labels = [call[1] for call in drawn_text]
    assert "Wed 11 Nov · 14:31" in labels
    battery_labels = [value for (_, y), value, *_ in drawn_text if y < 70 and value.endswith("%")]
    assert battery_labels == ([f"{battery}%"] if battery is not None else [])
    header_right = image.crop((700, 0, 1072, 70))
    assert set(header_right.get_flattened_data()) == ({136, 255} if battery is not None else {255})
    if battery is not None:
        label = next(call for call in drawn_text if call[1] == f"{battery}%")
        left, _, right, _ = label[4]
        assert right <= 1044
        assert image.crop((700, 20, left - 8, 70)).getextrema() == (136, 255)
    for _, value, size, bold, (left, top, right, bottom) in drawn_text:
        assert size >= (26 if top >= 1030 else 30), value
        assert bold == (top < 1030), value
        assert 0 <= left <= right <= 1072, (value, left, right)
        assert 0 <= top <= bottom <= 1448, (value, top, bottom)


def test_battery_glyph_fill_tracks_charge_level(drawn_text):
    data = build_scenario(FIXTURES, NOW, "normal")
    levels = (0, 25, 50, 75, 100)
    ink = []
    for level in levels:
        data = replace(data, meta=replace(data.meta, battery=level))
        image = Image.open(BytesIO(_render.render_dashboard(data, now=NOW)))
        label = next(call for call in drawn_text if call[1] == f"{level}%")
        glyph = image.crop((700, 20, label[4][0] - 8, 70))
        ink.append(sum(pixel == 136 for pixel in glyph.get_flattened_data()))
    assert all(a < b for a, b in pairwise(ink))
    for level, pixels in zip(levels, ink, strict=True):
        assert (pixels - ink[0]) / (ink[-1] - ink[0]) == pytest.approx(level / 100, abs=0.04)


@pytest.mark.parametrize("scenario", ["normal", "all_unavailable"])
def test_indoor_reading_groups_with_outdoor_above_dishwasher(scenario, drawn_text):
    data = build_scenario(FIXTURES, NOW, scenario)
    image = Image.open(BytesIO(_render.render_dashboard(data, now=NOW)))
    outdoor_value = "—" if data.weather.temperature is None else f"{data.weather.temperature:.1f}°"
    outdoor = next(call for call in drawn_text if call[1] == outdoor_value and call[2] > 54)
    indoor = next(call for call in drawn_text if call[2] == 54)
    assert indoor[1] == (
        "—"
        if data.weather.indoor_temperature is None
        else f"{data.weather.indoor_temperature:.1f}°"
    )
    assert not any(call[1].startswith("Inside") for call in drawn_text)
    card_top = next(y for y in range(330, 500) if image.getpixel((536, y)) == 136)
    house_area = image.crop((outdoor[4][0], outdoor[4][3], indoor[4][0], card_top))
    house_bounds = house_area.point(lambda gray: 255 if gray == 136 else 0).getbbox()
    assert house_bounds is not None
    assert house_bounds[0] == 0  # The group shares the outdoor value's left edge.
    assert 45 <= house_bounds[3] - house_bounds[1] <= 50
    house_top = outdoor[4][3] + house_bounds[1]
    house_bottom = outdoor[4][3] + house_bounds[3]
    # A missing value's dash is shorter than the normal numeric line box.
    outdoor_line_bottom = outdoor[0][1] + _render._font(outdoor[2]).getbbox("0°", anchor="lt")[3]
    reading_gap = min(house_top, indoor[4][1]) - outdoor_line_bottom
    card_gap = card_top - max(house_bottom, indoor[4][3])
    assert 0 < reading_gap <= 20
    assert card_gap >= 2 * reading_gap
    assert set(image.crop(indoor[4]).get_flattened_data()) == {0, 255}


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (0, "Start now"),
        (30, "Start now"),
        (59 * 60, "In 1 h"),
        (3600, "In 1 h"),
        (7200, "In 2 h"),
        (65 * 60, "In 1 h"),
    ],
)
def test_delay_rounds_to_nearest_hour(seconds, expected):
    assert _render.format_delay(seconds) == expected


@pytest.mark.parametrize(
    ("delay", "headline", "detail"),
    [
        (timedelta(minutes=45), "In 1 h", ("start 15:16", "ends 17:16", "12.0 c/kWh")),
        (timedelta(hours=2), "In 2 h", ("start 16:31", "ends 18:31", "12.0 c/kWh")),
        (timedelta(hours=2, minutes=10), "In 2 h", ("start 16:41", "ends 18:41", "12.0 c/kWh")),
        (timedelta(hours=13), "In 13 h", ("start 03:31 Thu", "ends 05:31", "12.0 c/kWh")),
    ],
)
def test_dishwasher_future_start_detail(delay, headline, detail):
    start = NOW + delay
    dish = Dishwasher(
        periods=(DishwasherPeriod(start, start + timedelta(hours=2), "official", 0.12),)
    )
    assert _render.dishwasher_summary(dish, NOW) == (headline, detail)


@pytest.mark.parametrize(
    ("start_delay", "expected"),
    [
        (timedelta(hours=11, minutes=40), "In 11 h"),
        (timedelta(hours=12, minutes=50), "In 13 h"),
        (timedelta(minutes=20), "Start now"),
    ],
)
def test_dishwasher_brief_e_default_wake_window(start_delay, expected):
    start = NOW + start_delay
    dish = Dishwasher(periods=(DishwasherPeriod(start, start + timedelta(hours=2), "official"),))
    assert _render.dishwasher_summary(dish, NOW)[0] == expected


@pytest.mark.parametrize(
    ("start_delay", "expected"),
    [
        (timedelta(minutes=45), "In 1 h"),  # 30-minute midpoint rounds half up.
        (timedelta(hours=2, minutes=45), "In 3 h"),
    ],
)
def test_dishwasher_brief_e_rounds_midpoint_delays_half_up(start_delay, expected):
    start = NOW + start_delay
    dish = Dishwasher(periods=(DishwasherPeriod(start, start + timedelta(hours=1), "official"),))
    assert _render.dishwasher_summary(dish, NOW)[0] == expected


def test_dishwasher_brief_e_custom_wake_windows_and_default_equivalence():
    start = NOW + timedelta(minutes=45)
    dish = Dishwasher(periods=(DishwasherPeriod(start, start + timedelta(hours=1), "official"),))
    assert _render.dishwasher_summary(dish, NOW, None) == _render.dishwasher_summary(
        dish, NOW, NOW + timedelta(minutes=30)
    )
    assert _render.dishwasher_summary(dish, NOW, NOW + timedelta(minutes=60))[0] == "Start now"
    later = replace(
        dish,
        periods=(
            DishwasherPeriod(NOW + timedelta(minutes=75), NOW + timedelta(hours=2), "official"),
        ),
    )
    assert _render.dishwasher_summary(later, NOW, NOW + timedelta(minutes=60))[0] == "In 1 h"


def test_renderer_none_wake_matches_explicit_thirty_minute_default():
    data = build_scenario(FIXTURES, NOW, "normal")
    assert _render.render_dashboard(data, now=NOW) == _render.render_dashboard(
        data, now=NOW, next_wake=NOW + timedelta(minutes=30)
    )


def test_key_text_uses_crisp_black_and_white_pixels(drawn_text):
    data = build_scenario(FIXTURES, NOW, "normal")
    image = Image.open(BytesIO(_render.render_dashboard(data, now=NOW)))
    for (_, y), value, _, _, box in drawn_text:
        gray = 136 if y < 70 and value.endswith("%") else 0
        assert set(image.crop(box).get_flattened_data()) <= {gray, 255}, value


@pytest.mark.parametrize(
    ("dish", "expected"),
    [
        (Dishwasher(enabled=False), ("Scheduling off", ())),
        (Dishwasher(status="unknown"), ("No schedule yet", ())),
        (Dishwasher(running=True), ("Run now", ())),
        (Dishwasher(running=True, remaining_minutes=41), ("Run now", ("until 15:12",))),
        (
            Dishwasher(
                periods=(
                    DishwasherPeriod(
                        NOW - timedelta(minutes=5), NOW + timedelta(minutes=41), "official"
                    ),
                )
            ),
            ("Run now", ("until 15:12",)),
        ),
    ],
)
def test_dishwasher_operational_states(dish, expected):
    assert _render.dishwasher_summary(dish, NOW) == expected


@pytest.mark.parametrize(
    "scenario",
    (
        *SCENARIOS,
        "start_now",
        "future_without_price",
        "running_without_price",
        "running_without_end",
    ),
)
def test_dishwasher_columns_fit_compact_rounded_card(scenario, drawn_text, monkeypatch):
    data = build_scenario(FIXTURES, NOW, scenario if scenario in SCENARIOS else "normal")
    expected_title = "In 12 h"
    expected_lines = ("start 03:15 Thu", "ends 06:00", "10.4 c/kWh")
    if scenario == "start_now":
        start = NOW + timedelta(minutes=20)
        data = replace(
            data,
            dishwasher=Dishwasher(
                periods=(DishwasherPeriod(start, start + timedelta(hours=2), avg_cost=0.104),)
            ),
        )
        expected_title = "Start now"
        expected_lines = ("start 14:51", "ends 16:51", "10.4 c/kWh")
    elif scenario == "future_without_price":
        data = replace(
            data,
            dishwasher=replace(
                data.dishwasher,
                periods=tuple(replace(period, avg_cost=None) for period in data.dishwasher.periods),
            ),
        )
        expected_lines = expected_lines[:2]
    elif scenario in {"running_without_price", "running_without_end"}:
        dish = Dishwasher(running=True)
        if scenario == "running_without_price":
            dish = replace(
                dish,
                periods=(
                    DishwasherPeriod(NOW - timedelta(minutes=5), NOW + timedelta(minutes=41)),
                ),
            )
        data = replace(data, dishwasher=dish)
        expected_title = "Run now"
        expected_lines = ("until 15:12",) if scenario == "running_without_price" else ()
    elif scenario == "dishwasher_running":
        expected_title, expected_lines = "Run now", ("until 16:03", "10.4 c/kWh")
    elif scenario == "dishwasher_disabled":
        expected_title, expected_lines = "Scheduling off", ()
    elif scenario in {"dishwasher_unknown", "all_unavailable"}:
        expected_title, expected_lines = "No schedule yet", ()

    cards = []
    original = ImageDraw.ImageDraw.rounded_rectangle

    def record_card(draw, xy, *args, **kwargs):
        if xy[2] - xy[0] > 900:
            cards.append((xy, kwargs))
        original(draw, xy, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "rounded_rectangle", record_card)
    image = Image.new("L", (1072, 1448), 255)
    draw = ImageDraw.Draw(image)
    draw.fontmode = "1"
    _render._dishwasher(draw, data, NOW, None)
    assert len(cards) == 1
    (left, top, right, bottom), style = cards[0]
    assert bottom - top <= 170
    assert 14 <= style["radius"] <= 18
    assert style["outline"] == 136 and style["width"] == 2
    assert image.getpixel((left, top)) == 255
    assert image.getpixel((left + style["radius"], top)) == 136
    caption, headline, *details = drawn_text
    assert caption[1] == "DISHWASHER" and caption[4][3] < headline[4][1]
    assert headline[1] == expected_title
    if expected_title in {"Scheduling off", "No schedule yet"}:
        assert 30 < headline[2] < 110
    else:
        assert headline[2] == 116
    # Long states also respect the reserved right column when its data is absent.
    assert headline[4][2] <= 732
    assert tuple(call[1] for call in details) == expected_lines
    for _, value, size, bold, bounds in drawn_text:
        assert size >= 30 and bold
        assert left < bounds[0] < bounds[2] < right, value
        assert top < bounds[1] < bounds[3] < bottom, value
        assert set(image.crop(bounds).get_flattened_data()) <= {0, 255}, value
    for _, value, size, bold, bounds in details:
        assert size >= 36 and bold
        assert bounds[2] == pytest.approx(right - 20, abs=1), value
        assert bounds[0] - headline[4][2] >= 24, value
    if details:
        detail_center = (details[0][4][1] + details[-1][4][3]) / 2
        headline_center = (headline[4][1] + headline[4][3]) / 2
        assert detail_center == pytest.approx(headline_center, abs=1)
        for previous, following in pairwise(details):
            assert previous[4][3] < following[4][1]
    # The filled appliance is 95 px tall, before the caption/headline column.
    icon = image.crop((left + 20, top + 10, caption[4][0] - 20, bottom - 10))
    ink = icon.point(lambda gray: 255 if gray != 255 else 0).getbbox()
    assert ink is not None and 80 <= ink[3] - ink[1] <= 100
    assert {85, 136, 153, 204, 221} <= set(icon.get_flattened_data())


def test_weekly_chart_shows_live_price_source_legend_and_daily_means(drawn_text):
    from custom_components.kindle_dash.data import six_day_prices

    data = build_scenario(FIXTURES, NOW, "normal")
    _render.render_dashboard(data, now=NOW)
    labels = [call[1] for call in drawn_text]
    assert [value for value in labels if value.startswith("Next 6")] == ["Next 6 days · c/kWh"]
    assert "now 46.6 c/kWh" in labels
    assert {"official", "forecast", "P10\u2013P90"} <= set(labels)
    assert [value for (_, y), value, *_ in drawn_text if y == 907] == [
        "Wed",
        "Thu",
        "Fri",
        "Sat",
        "Sun",
        "Mon",
    ]
    quarters = six_day_prices(data.prices.slots, NOW)
    expected = []
    for offset in range(6):
        day = (NOW + timedelta(days=offset)).date()
        values = [slot.buy * 100 for slot in quarters if slot.start.date() == day]
        average = sum(values) / len(values) if values else None
        expected.append(
            "—" if average is None else f"{average:.0f}" if average >= 10 else f"{average:.1f}"
        )
    assert [value for (_, y), value, *_ in drawn_text if y == 950] == expected
    assert not any(value in {"DW", "Window", "Today", "Tomorrow"} for value in labels)


def test_no_prices_message_in_weekly_chart(drawn_text):
    data = build_scenario(FIXTURES, NOW, "normal")
    data = replace(data, prices=Prices())
    _render.render_dashboard(data, now=NOW)
    labels = [call[1] for call in drawn_text]
    assert labels.count("No prices yet") == 1
    assert "now — c/kWh" in labels


def test_past_prices_remain_in_weekly_chart_without_live_price(drawn_text):
    data = build_scenario(FIXTURES, NOW, "normal")
    expired = PriceSlot(NOW.replace(hour=12, minute=0), NOW.replace(hour=13, minute=0), 0.79)
    data = replace(data, prices=Prices((expired,)))
    _render.render_dashboard(data, now=NOW)
    labels = [call[1] for call in drawn_text]
    assert "No prices yet" not in labels
    assert "now — c/kWh" in labels
    assert next(value for (_, y), value, *_ in drawn_text if y == 950) == "79"


def test_weekly_chart_renders_four_distinct_bars_in_each_official_and_forecast_hour(monkeypatch):
    data = build_scenario(FIXTURES, NOW, "normal")
    start = NOW.replace(hour=1, minute=0)
    quarter = timedelta(minutes=15)
    slots = tuple(
        PriceSlot(start + index * quarter, start + (index + 1) * quarter, buy, index >= 4)
        for index, buy in enumerate((-0.02, 0.27, 0.08, 0.18, 0.13, 0.04, 0.12, 0.07))
    )
    data = replace(data, prices=Prices(slots))
    official_bars = []
    forecast_bars = []
    original = ImageDraw.ImageDraw.rectangle

    def capture_bar(draw, rect, *args, **kwargs):
        if rect[1] >= 686 and rect[3] - rect[1] > 1:
            assert kwargs.get("outline") is None
            bars = forecast_bars if kwargs.get("fill") == 238 else official_bars
            bars.append((rect, kwargs.get("fill")))
        original(draw, rect, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "rectangle", capture_bar)
    image = Image.new("L", (1072, 1448), 255)
    _render._six_days(ImageDraw.Draw(image), data, NOW)
    for entries in (official_bars, forecast_bars):
        assert len(entries) == 4
        assert len({y0 for (_, y0, _, _), _ in entries}) == 4
        for (previous, _), (following, _) in pairwise(entries):
            assert previous[2] + 1 == following[0]
        for (x0, y0, x1, y1), fill in entries:
            assert 0 <= x1 - x0 <= 1
            for x in range(x0, x1 + 1):
                assert image.getpixel((x, (y0 + y1) // 2)) == fill
    assert [fill for _, fill in official_bars] == [204, 0, 119, 68]
    assert official_bars[0][0][3] > 836  # A visible negative price below the zero line.
    assert official_bars[1][0][1] == 701  # The adjacent 27 c/kWh quarter retains its spike.


def _weekly_ticks(drawn_text):
    return [call for call in drawn_text if 686 <= call[0][1] <= 886]


@pytest.mark.parametrize(("buy", "first_tick"), [(0.44, "0"), (-0.15, "-20"), (-10.0, "-850")])
def test_weekly_plot_widens_to_measured_tick_labels(buy, first_tick, drawn_text):
    data = build_scenario(FIXTURES, NOW, "normal")
    slot = PriceSlot(NOW, NOW + timedelta(minutes=15), buy)
    image = Image.new("L", (1072, 1448), 255)
    _render._six_days(ImageDraw.Draw(image), replace(data, prices=Prices((slot,))), NOW)
    ticks = _weekly_ticks(drawn_text)
    assert ticks[0][1] == first_tick
    label_edges = [bounds[0] for *_, bounds in ticks]
    assert min(label_edges) == pytest.approx(8, abs=1)
    left = ticks[0][0][0] + 6
    assert left < 88
    assert image.getpixel((left - 1, 891)) == 255
    assert image.getpixel((left, 891)) == 170
    assert image.getpixel((1063, 891)) == 170
    assert image.getpixel((1064, 891)) == 255


def test_forecast_ranges_show_both_halves_and_preserve_missing_bounds_and_gaps(drawn_text):
    data = build_scenario(FIXTURES, NOW, "normal")
    start = NOW.replace(hour=1, minute=0)
    quarter = timedelta(minutes=15)
    slots = (
        PriceSlot(start, start + quarter, 0.10, True, 0.05, 0.15),
        PriceSlot(start + quarter, start + 2 * quarter, -0.10, True, -0.15, -0.05),
        PriceSlot(start + 2 * quarter, start + 3 * quarter, -0.10, True, -10),
    )
    data = replace(data, prices=Prices(slots))
    image = Image.new("L", (1072, 1448), 255)
    _render._six_days(ImageDraw.Draw(image), data, NOW)
    left = _weekly_ticks(drawn_text)[0][0][0] + 6

    def column(index):
        return round(left + (1063 - left) * (4 + index) / (6 * 24 * 4))

    positive, negative, missing, gap = (column(index) for index in range(4))
    assert image.getpixel((positive, 720)) == 204  # Band above a positive center.
    assert image.getpixel((positive, 736)) == 68
    assert image.getpixel((positive, 737)) == 68
    assert image.getpixel((positive, 750)) == 170  # Band between center and zero.
    assert image.getpixel((positive, 770)) == 238  # Bar beyond the band.
    assert image.getpixel((negative, 820)) == 170
    assert image.getpixel((negative, 835)) == 68
    assert image.getpixel((negative, 836)) == 68
    assert image.getpixel((negative, 847)) == 204
    assert image.getpixel((missing, 820)) == 238
    assert image.getpixel((missing, 836)) == 68
    assert image.getpixel((missing, 847)) == 255
    assert image.getpixel((gap, 820)) == 255
    assert image.getpixel((gap, 847)) == 255


def test_forecast_ranges_need_finite_ordered_distinct_bounds():
    slot = PriceSlot(NOW, NOW + timedelta(minutes=15), 0.12, True, None, 2)
    for p10, p90 in [(None, 2), (-2, None), (2, -2), (2, 2), (-2, float("inf"))]:
        assert chart_limits((replace(slot, p10=p10, p90=p90),)) == (0, 20)


def test_weekly_chart_time_weights_partial_prices_on_both_sides_of_midnight(drawn_text):
    data = build_scenario(FIXTURES, NOW, "normal")
    start, midnight = day_bounds(NOW)
    minute = timedelta(minutes=1)
    slots = (
        PriceSlot(start - 5 * minute, start + 5 * minute, 0.40),
        PriceSlot(start + 5 * minute, start + 15 * minute, 0.10, True),
        PriceSlot(midnight - 10 * minute, midnight + 10 * minute, 0.20, True),
        PriceSlot(midnight + 10 * minute, midnight + 15 * minute, 0.50),
    )
    _render.render_dashboard(replace(data, prices=Prices(slots)), now=NOW)
    averages = [value for (_, y), value, *_ in drawn_text if y == 950]
    assert averages == ["20", "30", "—", "—", "—", "—"]


def test_weekly_chart_draws_a_narrow_now_marker(drawn_text):
    data = build_scenario(FIXTURES, NOW, "normal")
    start = NOW.replace(hour=0, minute=0)
    image = Image.new("L", (1072, 1448), 255)
    data = replace(data, prices=Prices())
    _render._six_days(ImageDraw.Draw(image), data, NOW)
    left = _weekly_ticks(drawn_text)[0][0][0] + 6
    marker = round(left + (1063 - left) * (NOW.timestamp() - start.timestamp()) / (6 * 86400))
    assert image.getpixel((marker, 675)) == 0
    assert image.getpixel((marker, 698)) == 255
    assert image.getpixel((marker, 696)) == 68
    assert image.getpixel((marker + 1, 696)) == 255


@pytest.mark.parametrize(
    ("expires", "prefix"),
    [(None, ""), (NOW + timedelta(seconds=1), ""), (NOW, "Expired · ")],
)
def test_outlook_starts_with_headline_directly_below_chart(expires, prefix, drawn_text):
    data = build_scenario(FIXTURES, NOW, "normal")
    outlook = Outlook(
        title="Wind returns after a calm start",
        reason="Demand is steady. Wind picks up late in the week.",
        issued=datetime(2026, 11, 11, 7, tzinfo=UTC),
        expires=expires,
    )
    _render.render_dashboard(replace(data, outlook=outlook), now=NOW)
    content = [call for call in drawn_text if call[0][1] > 1005]
    assert content[0][0][1] == 1030
    assert " ".join(call[1] for call in content) == f"{prefix}{outlook.title} {outlook.reason}"


def test_outlook_without_title_shows_unavailable(drawn_text):
    data = build_scenario(FIXTURES, NOW, "normal")
    outlook = Outlook(reason="An old reason without a title", issued=NOW, expires=NOW)
    _render.render_dashboard(replace(data, outlook=outlook), now=NOW)
    labels = [call[1] for call in drawn_text]
    assert "Why this week?" not in labels
    assert "Outlook unavailable" in labels
    assert outlook.reason not in labels
    assert not any(label.startswith("Wattcast") for label in labels)


def _outlook_labels(drawn_text):
    content = [call for call in drawn_text if call[0][1] >= 1030]
    assert all(not bold for _, _, _, bold, _ in content)
    assert all(
        25 <= left < right <= 1044 and bottom <= 1422 for *_, (left, _, right, bottom) in content
    )
    for previous, following in pairwise(content):
        assert previous[4][3] < following[4][1]
    return [call[1] for call in content]


@pytest.mark.parametrize("scenario", ["normal", "outlook_long"])
def test_outlook_fixture_text_fits_in_full(scenario, drawn_text):
    data = build_scenario(FIXTURES, NOW, scenario)
    _render.render_dashboard(data, now=NOW)
    assert " ".join(_outlook_labels(drawn_text)) == f"{data.outlook.title} {data.outlook.reason}"


def test_outlook_fits_a_long_finnish_market_explanation(drawn_text):
    data = build_scenario(FIXTURES, NOW, "normal")
    outlook = Outlook(
        title="Wind recovery and milder temperatures ease Finnish prices later in the week",
        reason=(
            "A cold and calm start to the week increases electricity demand while limiting "
            "wind generation in Finland and Sweden. Prices are highest during the weekday "
            "morning and evening peaks, especially while imports from neighbouring markets "
            "are constrained. As temperatures rise and stronger winds reach the region, "
            "additional generation should reduce pressure on the daily averages. "
            "Import availability and the timing of the change in wind remain the main "
            "uncertainties, and a delayed recovery could keep individual evening hours "
            "expensive even as average prices fall toward the weekend."
        ),
        issued=NOW,
    )
    _render.render_dashboard(replace(data, outlook=outlook), now=NOW)
    assert " ".join(_outlook_labels(drawn_text)) == f"{outlook.title} {outlook.reason}"


def test_outlook_draws_negative_temperatures_with_a_supported_glyph(drawn_text):
    data = build_scenario(FIXTURES, NOW, "normal")
    outlook = Outlook(title="Frost at \u22125 °C", reason="Temperatures fall to \u22125 °C.")
    _render.render_dashboard(replace(data, outlook=outlook), now=NOW)
    assert " ".join(_outlook_labels(drawn_text)) == "Frost at -5 °C Temperatures fall to -5 °C."


def test_extreme_reason_keeps_whole_sentences_with_notice(drawn_text):
    data = build_scenario(FIXTURES, NOW, "normal")
    first = "Wattcast expects “light winds.”"
    second = "Demand stays high."
    incomplete = "Falling temperatures may add to local demand and push prices higher " * 40 + "."
    outlook = Outlook(
        title="Calm weather and firm demand lift prices as the week begins",
        reason=f"{first} {second} {incomplete}",
        issued=NOW,
    )
    _render.render_dashboard(replace(data, outlook=outlook), now=NOW)
    labels = _outlook_labels(drawn_text)
    assert " ".join(labels[:-1]) == f"{outlook.title} {first} {second}"
    assert labels[-1] == "Full outlook in Home Assistant"


def test_unbroken_headline_survives_when_no_reason_sentence_can_fit(drawn_text):
    data = build_scenario(FIXTURES, NOW, "normal")
    outlook = Outlook(
        title="W" * 150,
        reason="Demand is rising across the region as colder air comes in " * 40 + ".",
        issued=NOW,
    )
    _render.render_dashboard(replace(data, outlook=outlook), now=NOW)
    labels = _outlook_labels(drawn_text)
    assert "".join(labels[:-1]) == outlook.title
    assert len(labels[:-1]) > 2
    assert labels[-1] == "Full outlook in Home Assistant"


def test_running_uses_remaining_time_instead_of_future_schedule_end():
    future = DishwasherPeriod(NOW + timedelta(hours=1), NOW + timedelta(hours=3), "official")
    dish = Dishwasher(running=True, remaining_minutes=41, periods=(future,))
    assert _render.dishwasher_summary(dish, NOW) == ("Run now", ("until 15:12",))

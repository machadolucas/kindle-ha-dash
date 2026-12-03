"""Exercise the real HA routes with an unauthenticated loopback client."""

import logging
from datetime import UTC, datetime
from io import BytesIO
from unittest.mock import patch

import pytest
from PIL import Image

BASE = "/api/kindle_dash/test-only-token"


async def test_image_contract_preview_and_full_refresh(hass, configured):
    entry, client = configured
    runtime = entry.runtime_data
    form = await hass.config_entries.options.async_init(entry.entry_id)
    preview_path = form["description_placeholders"]["preview_path"]
    snapshot = runtime.snapshot()
    deadline = runtime.cancel_deadline
    response = await client.get(f"{preview_path}&battery=83&charging=0")
    assert response.status == 200
    assert response.content_type == "image/png"
    assert response.headers["Cache-Control"] == "no-store"
    assert int(response.headers["X-Sleep-Seconds"]) >= 120
    assert response.headers["X-Full-Refresh"] == "0"
    assert runtime.snapshot() == snapshot
    assert runtime.cancel_deadline is deadline
    assert runtime.requests == 0
    image = Image.open(BytesIO(await response.read()))
    assert image.mode == "L" and image.size == (1072, 1448)
    assert not image.info.get("interlace")
    cadence = []
    for _ in range(8):
        response = await client.get(f"{BASE}/image.png?battery=82&charging=1&client=pytest")
        assert response.status == 200
        cadence.append(response.headers["X-Full-Refresh"])
        # Home Assistant previews can be opened between any two real check-ins.
        snapshot = runtime.snapshot()
        counter = runtime.requests
        preview = await client.get(preview_path)
        assert preview.status == 200 and preview.headers["X-Full-Refresh"] == "0"
        assert runtime.requests == counter and runtime.snapshot() == snapshot
    assert cadence == ["1", "0", "0", "1", "0", "0", "0", "1"]
    assert runtime.battery == 82 and runtime.charging is True
    status = await client.get(f"{BASE}/status.json")
    data = await status.json()
    assert data["battery"] == 82 and data["last_seen"] and data["next_expected"]
    assert data["schedule"] and "test-only-token" not in str(data)
    assert runtime.requests == 8
    assert (await client.get(f"{BASE}/image.png")).status == 200
    assert runtime.requests == 9


async def test_renderer_receives_runtime_wake(configured):
    entry, client = configured
    fixed_now = datetime(2026, 11, 11, 12, 0, tzinfo=UTC)
    captured = {}

    def capture(_data, **kwargs):
        captured.update(kwargs)
        return b"png"

    with (
        patch("custom_components.kindle_dash.http.dt_util.utcnow", return_value=fixed_now),
        patch("custom_components.kindle_dash.http.render_dashboard", side_effect=capture),
    ):
        response = await client.get(f"{BASE}/image.png?preview=1")
    assert response.status == 200
    assert captured["next_wake"] == entry.runtime_data.wake_at(fixed_now)


@pytest.mark.parametrize(
    "path",
    [
        "/api/kindle_dash/wrong/image.png",
        "/api/kindle_dash/wrong/status.json",
        "/api/kindle_dash/image.png",
        "/api/kindle_dash//status.json",
        "/api/kindle_dash/ä/image.png",
    ],
)
async def test_unknown_and_missing_tokens_return_404(configured, path):
    _, client = configured
    assert (await client.get(path)).status == 404


@pytest.mark.parametrize(
    "query",
    [
        "battery=-1",
        "battery=101",
        "battery=x",
        "battery=10.5",
        "charging=2",
        "preview=yes",
        "client=" + "x" * 129,
    ],
)
async def test_invalid_query_does_not_mutate_checkin(configured, query):
    entry, client = configured
    assert (await client.get(f"{BASE}/image.png?{query}")).status == 400
    assert entry.runtime_data.last_seen is None
    assert entry.runtime_data.requests == 0


async def test_render_failure_still_returns_error_png(configured, caplog):
    entry, client = configured
    with patch(
        "custom_components.kindle_dash.http.render_dashboard", side_effect=RuntimeError("test")
    ):
        response = await client.get(f"{BASE}/image.png?battery=20")
    assert response.status == 200
    assert response.headers["X-Sleep-Seconds"] == "300"
    assert entry.runtime_data.next_expected - entry.runtime_data.last_seen == __import__(
        "datetime"
    ).timedelta(minutes=5)
    image = Image.open(BytesIO(await response.read()))
    assert image.mode == "L" and image.size == (1072, 1448)
    assert image.getextrema() == (0, 255)
    assert "Unable to render" in caplog.text
    assert "test-only-token" not in caplog.text


async def test_view_debug_logging_redacts_even_wrong_tokens(configured, caplog):
    _, client = configured
    with caplog.at_level(logging.DEBUG, logger="homeassistant.helpers.http"):
        await client.get(f"{BASE}/status.json")
        await client.get("/api/kindle_dash/invalid-secret/status.json")
    assert "[redacted]" in caplog.text
    assert "test-only-token" not in caplog.text and "invalid-secret" not in caplog.text


async def test_unload_denies_token_and_reload_resets_full_refresh(hass, configured):
    entry, client = configured
    await client.get(f"{BASE}/image.png?battery=50")
    old = entry.runtime_data
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert old.cancel_deadline is None
    assert (await client.get(f"{BASE}/image.png")).status == 404
    assert await hass.config_entries.async_setup(entry.entry_id)
    response = await client.get(f"{BASE}/image.png")
    assert response.headers["X-Full-Refresh"] == "1"
    assert entry.runtime_data.battery == 50


async def test_empty_battery_is_still_a_check_in(configured):
    """A Kindle that cannot read its gauge must not look dead."""
    entry, client = configured
    response = await client.get(f"{BASE}/image.png?battery=&charging=&client=t")
    assert response.status == 200
    assert entry.runtime_data.last_seen is not None
    assert entry.runtime_data.battery is None

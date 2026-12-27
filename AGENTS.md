# Kindle Home Assistant Dashboard

The `kindle_dash` integration prepares a grayscale PNG and wake schedule. The
jailbroken Paperwhite client fetches the image and displays it. The dishwasher
recommendation is informational.

## Change the server or renderer

- Read the [integration contracts](custom_components/kindle_dash/README.md).
  Keep HA reads in `ha_data.py`, data shaping in `data.py`, and keep the
  renderer usable from offline fixtures. Preserve the 1072 × 1448 grayscale
  output, bundled font metrics, per-quarter-hour prices and priority of
  official prices over forecast rows. Check both repeated and missing hours
  when changing time or price alignment.
- Keep tokenized image and status paths out of logs, fixtures and screenshots.
  Loopback HTTP tests exercise token handling without contacting a real HA
  instance. `preview=1` must leave monitoring and full-refresh cadence alone.
  Keep check-in deadlines in Store so they survive reload and entity ordering.
- Use the [offline preview guide](tools/README.md) to check visual changes
  under fixture scenarios. Treat the live preview as a render of the installed
  integration with household data.

## Change the Kindle client

- Read the [USB and power-cycle guide](kindle/README.md). USB scriptlets are
  the supported installation and recovery path for the tested device.
  Keep client scripts POSIX `sh` and compatible with the FAT storage mount.
  Preserve local `config.sh` and the singleton lock.
- Keep the last good image when a fetch fails. Honor the sleep and full-refresh
  headers, preserve the stock frontlight/Wi-Fi settings on shutdown, and use
  the existing powerd/RTC and recovery paths. Host mocks cover shell behavior.
  Timed suspend and wake need testing on an unplugged device.

## Checks and releases

Run `uv sync --locked`, `uv run ruff check`, `uv run mypy` and `uv run pytest`
for the server. Use `sh kindle/tests/run.sh` for the mocked client. The
[Validate workflow](.github/workflows/validate.yml) checks those paths, tests
the minimum Core in `hacs.json`, runs HACS and hassfest, and uploads fixture
previews.

For an integration release, keep the manifest, `pyproject.toml` and `uv.lock`
project versions aligned. Check CI for the release commit on `origin/main`
and publish the matching GitHub release for HACS. Install client updates using
the USB procedure. Source commits and integration releases do not update a
client's files automatically.

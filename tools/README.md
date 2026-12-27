# Development and offline previews

The development environment pins CPython 3.14.10, Home Assistant 2026.12.0,
Pillow 13.0.0 (HA's core pin), and pytest-homeassistant-custom-component 0.13.375.
`uv.lock` locks the complete environment. Ruff 0.17.6 and mypy 2.4.1 validate
the tooling upgrade. The obsolete `types-Pillow` package was removed: Pillow
has shipped its own type information since 10.3.0. The integration itself does not ship
or pin a second Pillow installation.

```sh
uv sync --locked
uv run ruff check
uv run mypy
uv run pytest
sh kindle/tests/run.sh
uv run python tools/preview.py --fixtures tests/fixtures --now 2026-11-11T14:31:00+02:00 --out out/preview.png
uv run python tools/preview.py --fixtures tests/fixtures --now 2026-11-11T14:31:00+02:00 --next-wake-minutes 45 --out out/preview.png
uv run python tools/preview.py --fixtures tests/fixtures --now 2026-11-11T14:31:00+02:00 --all
```

`--next-wake-minutes` sets the viewing window used to round the dishwasher's
whole-hour delay from its midpoint. It defaults to 30; use 60 for a night refresh.

`out/` is ignored by git. All scenarios derive copies of captured fixtures;
none modify `tests/fixtures/*.json`. The preview loader imports only the pure
models, parser and renderer, so it can also run in a Pillow-only environment
without Home Assistant installed.

## Temporary test-plugin compatibility boundary

Plugin 0.13.375 targets HA 2026.10.4. The development lock uses the December Core
and its SQLAlchemy pin. For the minimum Core in `hacs.json`, CI reads the
SQLAlchemy and `habluetooth` pins from that release's `package_constraints.txt`
before resolving the test dependencies. This keeps the recorder compatible and
preserves the `recover_adapter` hook the plugin patches during setup. Both
environments run the same suite.

`tests/conftest.py` supplies two import adapters:

1. Load HA before respx so HA can install its required httpx2 aliases.
2. Expose Core’s logger test helper at the import path used by the October plugin.

There are no compatibility patches to integration behavior or mocked substitutes
for HA config flows/entities/HTTP routing. Replace the plugin pin and remove the
adapters when a compatible release is published. The old plugin's unused
Voluptuous dependency is not used by the integration, whose schemas use probatio.
Third-party HA/aiohttp/backoff deprecation warnings are visible in pytest output.

## Validation

`.github/workflows/validate.yml` runs official hassfest, HACS integration validation,
Ruff, mypy, pytest, the mocked Kindle shell tests and all preview scenarios. It
also tests the minimum Core release from `hacs.json` and uploads the rendered
PNG previews. The HA tests use local fixtures and a loopback HTTP client.
The shell tests replace Kindle hardware commands with local fakes.

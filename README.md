# Kindle dashboard for Home Assistant

Turn an old, jailbroken Kindle into a low-power e-ink dashboard for Home Assistant.

- **`custom_components/kindle_dash`** — a Home Assistant integration that draws a 1072×1448 grayscale PNG (weather, dishwasher timing, a six-day chart of 15-minute household electricity prices and Wattcast’s Finnish market outlook) and serves it to the Kindle. It also tells the Kindle how long to sleep, and exposes the Kindle's battery and a "stopped checking in" problem sensor.
- **`kindle/`** — a shell client for the Kindle (tested target: Paperwhite 3, 7th gen). Install its library scriptlets over USB. It wakes on an RTC alarm, turns on Wi-Fi to fetch the image, displays it and suspends again.

![Preview](docs/preview.png)

The price chart keeps each published quarter-hour, including short peaks and negative prices. Official bars use solid grayscale fills that darken as prices rise. A shaded band shows the 10th to 90th percentile for forecast intervals that include both estimates.

## Preview the screen

From the checkout, render a sample with the same fonts, dimensions and grayscale palette as the Kindle:

```sh
uv run python tools/preview.py --out out/preview.png
```

Open `out/preview.png` to see your edits. Use `--all` to generate the full set of scenarios, including price spikes and expired or unavailable commentary. For current household data, open **Settings → Devices & services → Kindle dashboard → Configure → Open live preview**. Each visit renders the installed version without recording a Kindle check-in.

## Requirements

- Home Assistant 2026.11 or newer.
- A jailbroken Kindle with support for [library scriptlets and USB installation](kindle/README.md).
- Entities for weather, 15-minute electricity prices (`data_today` / `data_tomorrow` lists of `{start, end, buy}`) and a [load-scheduler](https://github.com/machadolucas/ha-load-scheduler) schedule sensor for the dishwasher. For the optional market explanation below the chart, select a Wattcast outlook sensor with an English headline and explanation. The default is `sensor.wattcast_fi_outlook`. All entity IDs are configurable.

## Install the integration (HACS)

1. HACS → ⋮ → *Custom repositories* → add `https://github.com/machadolucas/kindle-ha-dash` as type *Integration*.
2. Install **Kindle dashboard**, restart Home Assistant.
3. *Settings → Devices & services → Add integration → Kindle dashboard*.
4. Open the integration's *Configure* dialog to pick entities, edit the schedule and copy the image URL path (it contains a secret token).

### Schedule

One period per line, `HH:MM-HH:MM <interval in minutes>`:

```
08:30-00:00 30
00:00-08:30 60
```

The Kindle is told to sleep until the next point on this grid, so changes take effect at its next check-in.

### Entities

| Entity | Meaning |
|---|---|
| Battery | Kindle battery level reported at each check-in |
| Charging | Whether the Kindle is charging |
| Last seen / Next expected | Check-in timestamps |
| Problem | On when the Kindle is overdue by more than the grace period (default 2 h) |

Example automation: notify when `binary_sensor.kindle_dashboard_problem` turns on or the battery sensor drops below 15 %.

## Install on the Kindle

See [kindle/README.md](kindle/README.md).

## Development

See the [contributor guide](AGENTS.md) and [offline preview instructions](tools/README.md).

## License

MIT. Bundled Noto Sans fonts are under the SIL Open Font License.

# Santa Tracker — ULS native plugin (0.1.0)

A 64×32, dependency-free seasonal screen for Universal LED Scoreboard.
Independent of and not endorsed by NORAD or Google.

## Installation and scheduling

Use Plugin Manager → Review GitHub plugin → install the
`https://github.com/mcangeli/uls-plugins/tree/feature/santa-tracker/plugins/santa-tracker`
development URL. Enable the plugin explicitly. The **scheduled-overrides host
candidate** is required for calendar scheduling, exclusive priority, and the
background provider refresh. Older hosts can render the countdown/demo but
cannot take over during live sports or refresh the data.

Defaults use the board timezone: December 1–23 countdown, December 24 exclusive
override (including live sports and score alerts), December 25 normal rotation,
and dormant after December 25. The seasonal window and priority day are
editable. Disabled plugins cannot take over. You can turn the override off.

## Providers and preview

- **NORAD (preferred):** configure a verified HTTPS route JSON URL on
  `noradsanta.org` or its subdomains. The 2026 URL has not been verified.
  No official public API or reuse terms have been confirmed. Do not enter an
  unauthorised or private endpoint.
- **Google:** optional fallback to the historically documented public route
  endpoint. It is unverified for the current year and will only accept
  correctly timestamped current-Christmas route data. Never relabel Google as
  NORAD.
- **Simulation:** fictional, locally generated route with unmistakable DEMO
  label. Set speed 0 for static hour/minute or a positive multiplier for
  accelerated playback. The local time of day drives replay automatically,
  wrapping after 25 simulated hours. Preview even outside December.

The refresh subprocess is separate from the frame publisher. It polls only
December 24–25, validates bounded responses, writes its snapshot atomically,
and retains the last good route if a provider fails. After 10 minutes without
refresh, the screen freezes at the cached observation time and marks it
CACHED; after 24 hours, it shows WAIT DATA. No simulated location is ever
silently substituted. Dates and timestamps from previous years are rejected.

Screen rotation includes last reported location, next stop, gift count,
schematic world map, and optional distance/ETA/proximity near home (configure
latitude, longitude, and radius explicitly). ETA refers to the next published
route stop within the radius, not an exact home delivery. Long names scroll;
all text and graphics fit the native 64×32 panel. Proximity appears as a
screen rather than a separate interrupting alert. Screen toggles and the
duration are editable in Plugin Manager.

## Validation

With ULS core importable as `universal_led`:

```sh
PYTHONPATH=/path/to/uls python -m unittest discover -s plugins/santa-tracker -p 'test_*.py'
```

Physical Pi 3/Pi 5 rendering and real 2026 feed verification remain release
gates. No network calls are made by the tests.

Historical route schema reference: https://gist.github.com/daniellevass/c160e778967d0dd7799e
Historical Google endpoint reference: https://blog.senx.io/santa-asset-tracking-and-delivery-service/
Official tracking site: https://www.noradsanta.org/

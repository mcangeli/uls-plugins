# Santa Tracker — ULS native plugin (0.1.1)

A 64×32, dependency-free seasonal screen for Universal LED Scoreboard.
Independent of and not endorsed by NORAD or Google.

## Installation and scheduling

In ULS Core **v0.9.7 or newer**, open Plugin Manager → Available plugins, refresh the catalog if needed, and review/install **Santa Tracker**. Alternatively use the official plugin URL:
`https://github.com/mcangeli/uls-plugins/tree/main/plugins/santa-tracker`.
Enable the plugin explicitly. Core v0.9.6 introduced calendar scheduling, exclusive priority and background provider refresh; v0.9.7 fixes idle-rotation fairness and includes the grouped settings editor. Older cores cannot provide the full tracking and scheduling behavior.

Defaults use the board timezone: December 1–23 countdown, December 24 exclusive
override (including live sports and score alerts), December 25 normal rotation,
and dormant after December 25. The seasonal window and priority day are
editable. Disabled plugins cannot take over. You can turn the override off.

## Providers and preview

- **NORAD (preferred):** uses the current official map's public CZML index at
  `https://route.noradsanta.org/Santa.js`. The 2026 index and pre-launch segment
  were verified on December 7 (local time). Only the current time segment is
  loaded; JSONP is parsed as data, never executed. A custom HTTPS JSON route
  URL on `noradsanta.org` is optional. This is an unofficial integration, not a
  documented or guaranteed API. Live Christmas Eve availability and reuse
  terms remain unconfirmed.
- **Google:** optional fallback to the historically documented public route
  endpoint. On December 7 the old endpoint still returned a 2017 route; it will only accept
  correctly timestamped current-Christmas route data. Never relabel Google as
  NORAD.
- **Simulation:** fictional, locally generated route with unmistakable DEMO
  label. Set speed 0 for static hour/minute or a positive multiplier for
  accelerated playback. The local time of day drives replay automatically,
  wrapping after 25 simulated hours. Preview even outside December.

The refresh subprocess is separate from the frame publisher. It polls tracking data only
December 24–25, validates bounded responses, writes its snapshot atomically,
and retains the last good route if a provider fails. After 10 minutes without
refresh, the screen freezes at the cached observation time and marks it
CACHED; after 24 hours, it shows WAIT DATA. No simulated location is ever
silently substituted. Dates and timestamps from previous years are rejected.

Screen rotation includes last reported location, next stop, gift count,
schematic world map, and optional distance/ETA/proximity near home (configure
a US ZIP code or latitude/longitude, and radius explicitly). Live NORAD proximity uses an approximate sampled Santa position. ETA refers to the next published
route stop with known coordinates within the radius, not an exact home delivery. Long names scroll;
all text and graphics fit the native 64×32 panel. Proximity appears as a
screen rather than a separate interrupting alert. Screen toggles and the
duration are editable in Plugin Manager.

## Configure home location by ZIP code (v0.1.1)

In **Plugin Manager → Santa Tracker → Settings**:

1. Enable **Enable home location**.
2. Enter your US ZIP code in **Home ZIP code (US)** (five digits or ZIP+4).
3. Save the settings. Leave the manual latitude and longitude fields alone.
4. Enable **Distance from home**, **Estimated arrival near home**, and
   **Proximity screen** as desired.

The background worker resolves the ZIP through
[Zippopotam.us](https://zippopotam.us/) and caches approximate postal-area
coordinates locally. Only the five-digit ZIP is sent to that service, not
your manual coordinates. A successful lookup is reused on subsequent
refreshes; a changed ZIP must resolve before home-based screens use it.
The lookup works in simulation too, while the plugin is enabled and eligible.
Usually allow up to the configured Tracking data refresh interval (60 seconds
by default), plus the host's settings discovery time. If the lookup is
unavailable, the home ZIP screen shows RETRY and the lookup retries after
ten minutes. A malformed or unrecognized ZIP shows CHECK ZIP. Other tracker
screens continue normally. Home distances/ETAs are estimates relative to the
postal area, not an exact address.

To use manual coordinates instead, clear **Home ZIP code (US)**; existing
latitude and longitude settings remain intact. The ZIP lookup requires the
scheduled-overrides host background worker and internet access for the initial
lookup; rendering and subsequent cached ZIP use are offline.

Postal-area data: [GeoNames](https://www.geonames.org/) via Zippopotam.us.

## How to enable simulation mode

Use simulation to test Santa's journey on the physical board or web Board View
without waiting for Christmas Eve or requiring an internet connection.

1. Open the ULS web configurator and select **Plugin Manager**.
2. Find **Santa Tracker**, enable it if necessary, and open its settings.
3. Change the following settings:

   | Setting | Value |
   | --- | --- |
   | Tracking provider | `simulation` |
   | Simulated Christmas Eve hour | `14` |
   | Simulated minute | `0` |
   | Simulation speed multiplier | `60` |
   | Seconds per screen | `15` |

4. Save the plugin settings.
5. Wait for Santa Tracker's next scheduled appearance, or open Board View
   to inspect the rendered display when its slot becomes active.

The fictional route runs at 60× speed and is labeled **DEMO**. Simulation
is eligible outside the normal seasonal window on the scheduled-overrides
host, but does not take exclusive priority outside the configured override
day. Live sports or scoring alerts can therefore still delay the preview.

### Force a preview during live sports

Simulation is normally part of idle rotation and can be suppressed by live
games and scoring alerts. To test immediately on the scheduled-overrides
host, temporarily enable **Take over display on priority day** and set
**Priority day of active month** to today's day of the month (in the board
timezone). Make sure today's month and day are within the configured active
window. Save and allow approximately five seconds for settings discovery.

The Dashboard rotation priority should report **Scheduled plugin override**.
If it does not, check that the plugin is enabled, settings were saved, and
the core is running v0.9.7 or newer. For idle rotation, use a preferred spacing of 1 or 3 pages (under Display & rotation) and check the settings status or Dashboard rotation sources for `plugin:santa-tracker` and its last-displayed timestamp or any retry/error.

After testing, restore the active window (December 1–25), the priority day
to 24, and the provider to `norad`.

### Freeze the simulation at a particular time

Set **Simulation speed multiplier** to `0` and adjust **Simulated Christmas
Eve hour** and **Simulated minute**. Save the settings. The route position
stays fixed while enabled information screens continue to rotate. For example,
hour `14` and minute `0` hold the fictional route at 14:00 UTC on Christmas Eve.

### Return to real tracking

1. Return to Santa Tracker settings in **Plugin Manager**.
2. Change **Tracking provider** to `norad` and save.
3. Leave the plugin enabled, with automatic seasonal activation and the
   priority-day override enabled if you want the Christmas Eve takeover.

Before December 24 the normal Christmas countdown returns. During the
tracking window the scheduled-overrides host refreshes NORAD data in the
background. If no valid tracking data is available, the plugin shows
WAIT DATA rather than silently substituting a simulation.

## Validation

With ULS core importable as `universal_led`:

```sh
PYTHONPATH=/path/to/uls python -m unittest discover -s plugins/santa-tracker -p 'test_*.py'
```

The Pi 3 operator verified simulation, scheduled override rendering, and restored idle plugin rotation with ULS Core v0.9.7. The real Christmas Eve live feed and Pi 5 rendering have not yet been verified. No network calls are made by the tests.

Historical route schema reference: https://gist.github.com/daniellevass/c160e778967d0dd7799e
Historical Google endpoint reference: https://blog.senx.io/santa-asset-tracking-and-delivery-service/
Official tracking site: https://www.noradsanta.org/

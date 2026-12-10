# Flight Tracker (v0.1.0)

An original 64×32 ULS aircraft telemetry screen inspired by the idea of
area tracking and followed flights. No relationship with TheFlightWall;
no proprietary layouts, artwork, accounts or API are used.

## Install and configure

Requires Universal LED Scoreboard **v0.9.8 or newer** for scheduler-timed
frames, grouped settings and the background refresh worker. Review/install
from the official catalog once released; enable Flight Tracker in Plugin Manager.
It is an ordinary idle screen, so live sports and scoring alerts still win.

| Setting | What it does |
| --- | --- |
| Tracking mode | `nearby`, `flight`, or `both` (a visible followed flight wins within this plugin) |
| US ZIP code | Approximate center via Zippopotam.us, including ZIP+4 support |
| Latitude / longitude | Decimal-degree search center when ZIP is blank; any location with data coverage |
| Search radius | 1–100 nautical miles; default 15 NM |
| Minimum altitude | Default 500 ft; nearby mode excludes ground and unknown-altitude aircraft |
| Flight number / identifier | Exact ADS-B callsign, e.g. DAL123, or common marketed flight number such as DL123 |
| Identifier type | Callsign or registration (e.g. N123AB) |
| Data refresh | 30–120 seconds, default 30 |
| Seconds per appearance | 16 seconds by default |
| Seconds per aircraft / page | 4 seconds by default; rotate within a slot and resume across idle slots |
| Show followed flight position | On by default; alternate telemetry with live latitude and longitude |

A US ZIP is optional. For a location outside the US, enter latitude and
longitude instead. A blank location does not automatically track your IP
or the board timezone. The aircraft provider receives the search center
and radius, or the requested flight identifier; Zippopotam.us receives
only the ZIP (if selected). No user account or API key is used.

## Screen

The top row identifies the aircraft by broadcast callsign, then registration
or hex code if unavailable. The middle rows show aircraft type, altitude
in feet, ground speed in knots and reported ground track in degrees. The footer
shows radial distance in nautical miles in nearby mode or TRACKED in flight
mode, with source attribution. Followed flights alternate with a position
page showing the last reported latitude and longitude, not a predicted fix. Altitude or speed absent from the feed is
shown as unavailable, not zero. A cached observation is explicitly marked
CACHED and expires after at most three minutes. Unavailable, empty and
unconfigured states are distinct. Rotation is independent of polling and
restarts continue from the current rotation cursor. A busy search is bounded
to the 80 nearest fresh aircraft; narrow the radius to reduce traffic.

Common marketed flight numbers translate to corresponding ICAO carrier
prefixes (e.g. DL → DAL, AA → AAL, UA → UAL, WN → SWA, BA → BAW). This does
not resolve codeshares, regional operators, alternative ATC callsigns,
scheduled departures or future flights. Enter the actual transmitted
callsign if conversion doesn't find the aircraft. The tracker does not
claim a flight landed merely because it is no longer observed. Route,
destination, arrival time, flight progress and delay are **not** provided
by the live ADS-B feed and are intentionally not estimated here.

## Data source and reliability

Aircraft data: [adsb.fi](https://adsb.fi), [open data API documentation
and terms](https://github.com/adsbfi/opendata).
**Personal, non-commercial use only** under the provider's terms.
For commercial access, contact adsb.fi. Please support their receiver
network when possible. The service is best effort, not for navigation
or operational decisions. Coverage and completeness vary by location.

Uses the documented v3 radius and v2 callsign/registration endpoints.
The host's background-only refresh subprocess performs at most two ADS-B
requests per cycle, spaced at least 1.1 seconds apart, with a bounded
response size and timeout. Invalid and rate-limited responses trigger
persistent backoff. ZIP lookups are cached. Cache publication is atomic,
and a settings change invalidates old observations. The frame publisher
performs no network requests. If the feed becomes unavailable, the
last good observation is retained briefly and flagged, then expires.

ZIP lookup: [Zippopotam.us](https://www.zippopotam.us/), with approximate
postal-area coordinates from GeoNames.

## Validation

With ULS core importable:
```sh
PYTHONPATH=/path/to/universal-led-scoreboard python -m unittest discover -s plugins/flight-tracker -p 'test_*.py' -v
python -m unittest discover -s tests -v
```

The tests use deterministic clocks and synthetic ADS-B observations; they
make no network requests. The live adsb.fi radius and callsign endpoints
were checked separately on December 9, 2026 (US Eastern time). Physical Pi
validation is pending.

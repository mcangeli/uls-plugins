# Future ULS plugins

This is a planning backlog, not the official installable catalog. The entries are proposals, not promised features or provider support. Implement new plugins in independent packages in this repository after agreeing scope; only publish installable, versioned and tested packages to `catalog.json` / `catalog-v2.json`.

## Candidate queue

| Priority | Proposed plugin | Initial 64×32 experience | Likely integration / discovery path | Complexity |
| --- | --- | --- | --- | --- |
| 1 | Rocket Launches (`rocket-launches`) | Upcoming launches, provider/mission, T-minus, date/status; scroll long names, let users filter providers and launch sites | [The Space Devs Launch Library 2](https://thespacedevs.com/llapi); cached fetch, low polling rate, explicit time TBD/hold/delay | Medium |
| 2 | Moon Phases (`moon-phases`) | Moon phase pixel art, illuminated fraction, next full/new moon, optional sunrise/moonrise context later | Prefer a tested offline astronomical approximation; validate against [US Naval Observatory primary phases](https://aa.usno.navy.mil/data/MoonPhases), disclose approximation accuracy | Low |
| 3 | Pomodoro / Focus Timer (`focus-timer`) | Focus/break countdowns, progress bar, short/long break cycles | Offline; explicit dashboard start/pause/reset, durable timing state; do not depend on screen appearances | Low–medium |
| 4 | Transit Arrivals (`transit-arrivals`) | Chosen stations/stops, route labels, next departures in minutes and delays; multiple selected routes | [GTFS Schedule and Realtime](https://gtfs.org/documentation/realtime/feed-entities/overview/) with agency-specific access and optional key; begin with one pilot agency, then adapter-based expansion | Medium–high |
| 5 | Home Assistant (`home-assistant`) | Read-only selection of indoor temperature, humidity, energy use, occupancy or other explicitly chosen entity states | [Home Assistant REST API](https://developers.home-assistant.io/docs/api/rest/); local endpoint, token stored privately; never implement remote device control in initial version | Medium–high |
| 6 | Local Weather Radar (`weather-radar`) | Small time-stamped precipitation intensity map and optional recent-frame animation around a configured location | Reuse board weather ZIP/location when allowed; [NWS API documentation](https://www.weather.gov/documentation/services-web-api) identifies RIDGE2/OGC or MRMS radar sources (the ordinary forecast API is not an imagery endpoint). Validate coverage, licensing and raster cache size | High |
| 7 | Stock Watchlist (`stock-watchlist`) | User-selected symbols, last available quotes, daily percentage change and clear delay/as-of labels; rotate symbols | Investigate licensed providers such as [Alpha Vantage](https://www.alphavantage.co/support/); key and allowance dependent, market data may be delayed/end-of-day, no trading functionality | Medium–high |
| 8 | Now Playing (`now-playing`) | Track/artist scroll, playback progress, play/pause status; no audio playback or control initially | Prefer local Home Assistant media_player or a local media server; investigate [Spotify playback API](https://developer.spotify.com/documentation/web-api/reference/get-the-users-currently-playing-track) separately only after reviewing current account access, attribution/links, artwork and developer policy | High |

Order is provisional; Rocket Launches is the first suggested network-backed project, Moon Phases and Focus Timer can be developed offline in parallel with Core design work. These are ideas, not code changes.

## Provider and feature investigations

- **Rocket launches:** distinguish launch time windows from confirmed times, stale schedule data, delays and scrubs. LL2 documentation currently describes 15 unauthenticated requests per hour; use a conservative cache, backoff on errors and adjust polling only within provider terms. Never display a false countdown when time is unknown. Start with text and simple original rocket graphics; maps/trajectories only with supported data.
- **Moon phases:** use UTC instants and local display dates; calculate approximate phase, fraction illumination and next principal phases offline. Test date boundaries, leap years and reference dates. Location-based rise/set is a separate optional enhancement.
- **Pomodoro:** timer is user-driven, not started by scheduler appearance. Provide duration presets and an optional completion indicator; default to idle rotation with no forced sports interruption. Confirm whether persistent runtime/timer control needs Core support before selecting an API.
- **Transit:** use schedule fallback only if explicitly labeled; never invent live predictions. Verify stop IDs, timezone, overnight service days, cancelled trips, feeds and terms for each operator. Prefer configurable routes/stops rather than a single city hardcoded in the plugin.
- **Home Assistant:** fetch only selected entities using appropriate access permissions; no tokens in settings backup, preview, logs or URLs. Handle unavailable/unknown entities; keep local connectivity opt-in and validate endpoint handling before use.
- **Radar:** render original simplified map/intensity visualization from a permitted data source; distinguish no precipitation from stale/unavailable data. Weather display is informational only, not a replacement for official emergency alerts. No weather-alert interruption or priority changes without Core/design approval.
- **Stocks:** confirm provider redistribution/display permissions and rate limits (including per-user keys), market-open/closed behavior and quote ages. Show last known update rather than imply real-time. No trades, advice or credential sharing.
- **Now playing:** local media metadata is the preferred starting point. Direct streaming-service authentication and artwork display need separate policy review; do not assume a standalone LED display meets Spotify's metadata/link requirements. Hide inactive or stale content and protect credentials.

## Shared acceptance criteria for future plugins

- Independent plugin package and version; manifest, settings schema where applicable, README, synthetic `preview.png` and matching `preview.json`. Update both catalogs via the existing builder and run consistency tests before publication.
- Use existing plugin API v1 and 64×32 baseline unless a reviewed resolution-aware API is available. Use common layout/measurement primitives where possible so wider/taller profiles can later add detail. Never depend on physical device dimensions for logic or break older boards.
- Ensure normal fair idle rotation; preserve live sports/scoring-alert priority. Any exceptional override must be separately user-configurable and approved, not implied by a plugin's category.
- Cache network data in the background or existing bounded plugin cache path; timeout, backoff, last-good data with explicit age, graceful offline state, deterministic clock and synthetic fixtures. No remote calls in a frame renderer.
- No unreviewed provider terms or unverifiable real-time claims. Secure credential storage must be established before any credential-based integration. Never include keys, user data or device-specific information in images, logs or shared cache.
- Test 64×32 frames and long labels, failure/empty/stale paths, installation/update, settings migration and rotation. Add emulator coverage for responsive profiles once Core supports them. Physical validation as appropriate, then commit plugin assets and catalog together.
- Update the website's plugin list once a plugin is actually available. New plugins can ship independently of Core; the [Core roadmap](https://github.com/mcangeli/universal-led-scoreboard/blob/main/docs/ROADMAP.md) defines the resolution-independent foundation.

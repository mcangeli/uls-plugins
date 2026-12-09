# Theme Park Wait Times for Universal LED Scoreboard (0.3.1)

Worldwide attraction standby waits via the ThemeParks Wiki REST API. No API
key required. The plugin ID remains `disney-wait-times` so existing installs,
enabled state and legacy single-park settings are preserved.

**Requires the companion ULS core feature/theme-park-multi-select branch**
for searchable multi-park settings and scheduler appearance timing. Do not
install on an unmodified release: the new schema is not supported there.

1. Install/review this plugin from the dedicated feature branch through Plugin
   Manager after updating a test board to the companion core branch.
2. Enable it, then wait for the first background refresh and reopen settings.
3. Search by theme park or resort name, select one or more, and save.
   The original four Disney parks are available before discovery completes.
4. Set the display duration, refresh interval and maximum wait (0 = all).

The enabled plugin discovers the provider's destinations and parks hourly,
retaining the last successful catalog. Each park is refreshed independently;
up to three due parks are fetched concurrently per background pass, with
oldest attempts first. Large selections may take longer than the configured
refresh interval to cycle. Failed requests retain last-good waits for at most
one hour and show a red corner pixel. Closed rides and paid queue estimates
are excluded. The host's existing live-sports priority, alerts and idle fair
rotation are unchanged.

One attraction appears per plugin appearance, alternating selected parks and
advancing each park's independent attraction cursor. The numeric wait remains stationary; long park and attraction names scroll
independently on their own lines, and short names are centered. The scroll duration follows the host's
configured display duration. The plugin does no network work in the frame
publisher; its cache and rotation state survive one-shot render subprocesses.

Run regression tests from the plugin repository with a companion ULS checkout:
`PYTHONPATH=../universal-led-scoreboard python3 -m unittest discover -s plugins/disney-wait-times -v`.

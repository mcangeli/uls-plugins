# MLB Lockout Timer (v0.1.0)

A native, dependency-free 64×32 ULS screen that counts **up** from December 2,
2026 at 12:01 a.m. Eastern Standard Time (05:01 UTC), the start reported by
[MLB](https://www.mlb.com/news/mlb-lockout-begins-december-2-2026).

The display has a red MLB LOCKOUT header, large gold elapsed days, and a white
HH:MM:SS clock (hours are the remainder after whole 24-hour days).
It recalculates the elapsed duration on each frame from the current UTC clock,
so a restart does not reset the timer and time zones/daylight saving changes
do not affect elapsed time. It requires an accurate system clock but no news
feed, network provider, cache, or background refresh.

## Installation and settings

Compatible with ULS v0.9.8; no core-code changes are required. In Plugin
Manager, review/install MLB Lockout Timer from the official catalog after
release, or use the branch-specific GitHub URL during testing. Enable the
plugin. It participates in ordinary fair idle rotation alongside other
eligible idle content; live games and scoring alerts retain priority.

- **Seconds per screen:** 12 by default (5–60).
- **Preferred spacing (other pages):** host-owned rotation preference.
- **Lockout end time (optional):** leave blank while the lockout is ongoing.
  When a verified end is announced, enter the actual timestamp in ISO 8601
  format with an explicit timezone offset (e.g. `YYYY-MM-DDTHH:MM:SS-05:00`
  or a UTC timestamp ending in `Z`). At that instant the count freezes and
  the header becomes green LOCKOUT END. Invalid entries or timestamps before
  the lockout began display CHECK END SETTINGS. Alternatively disable the
  plugin to remove it from rotation.

The plugin does not infer whether a labor agreement has been reached from
headlines or automatically stop; the owner must record the verified end
time or disable it.

## Tests

With the ULS core importable:

```sh
PYTHONPATH=/path/to/universal-led-scoreboard python -m unittest discover -s plugins/mlb-lockout-timer -p 'test_*.py' -v
python -m unittest discover -s tests -v
```

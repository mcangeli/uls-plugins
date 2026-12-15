# Countdowns

Show manually entered events in the normal ULS idle rotation. This plugin runs offline and uses the board's configured time zone.

In Plugin Manager, open **Countdowns → Settings** and enter each title and target in **Countdown list**. Separate entries with a vertical bar.

```text
Summer trip @ 2027-06-18 09:00 | Opening Day @ 2027-04-01
```

Use 24-hour time. A date without a time means midnight at the start of that date. During a repeated daylight-saving hour, the first occurrence is used. Times that fall in a skipped hour are treated as invalid.

The first appearance shows the soonest future event. Later appearances cycle through the list. Past entries stay in settings and drop out of the rotation. Malformed entries are skipped, and the screen says **CHECK LIST** if no valid upcoming targets remain and the list has a malformed entry.

The dashboard's current string setting stores the list as one field. Edit or remove entries directly in that field. There are no fixed slots, and the usual ULS settings request size applies. The plugin needs a writable ULS plugin cache to advance between scheduled appearances.

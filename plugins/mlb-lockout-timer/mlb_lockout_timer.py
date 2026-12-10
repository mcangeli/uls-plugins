"""Offline 64x32 elapsed-time screen for the 2026 MLB lockout."""
from datetime import datetime, timedelta, timezone

from universal_led.display import Framebuffer

# MLB announced the lockout began December 2, 2026 at 12:01 AM ET.
# https://www.mlb.com/news/mlb-lockout-begins-december-2-2026
LOCKOUT_START = datetime(2026, 12, 2, 5, 1, tzinfo=timezone.utc)
RED = (240, 70, 60)
GOLD = (255, 195, 65)
WHITE = (235, 240, 248)
GREEN = (65, 220, 115)
DIVIDER = (45, 45, 55)


def parse_end(value):
    """Require an explicit timezone so the duration is independent of board TZ."""
    if not isinstance(value, str):
        raise ValueError("Invalid end timestamp")
    value = value.strip()
    if not value:
        return None
    try:
        end = datetime.fromisoformat(value)
        if end.tzinfo is None or end.utcoffset() is None:
            raise ValueError("End timestamp requires a timezone offset")
        end = end.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ValueError("Invalid end timestamp") from exc
    if end < LOCKOUT_START:
        raise ValueError("End timestamp precedes lockout")
    return end


def elapsed_parts(now, end=None):
    """Use UTC wall time, not process uptime or local calendar days (DST-safe)."""
    now = now.astimezone(timezone.utc)
    finished = end is not None and now >= end
    until = end if finished else now
    seconds = max(0, (until - LOCKOUT_START) // timedelta(seconds=1))
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    return days, hours, minutes, seconds, finished


def text_width(value, scale=1):
    return (len(value) * 6 - 1) * scale


def centered(frame, value, y, color, scale=1):
    frame.text(value, (frame.width - text_width(value, scale)) // 2, y, color, scale)


def title(frame, left, right, color):
    # A 3-pixel word gap keeps the full 11-character header within 64 pixels.
    width = text_width(left) + 3 + text_width(right)
    x = (64 - width) // 2
    frame.text(left, x, 0, color)
    frame.text(right, x + text_width(left) + 3, 0, color)


def day_count(frame, days):
    digits = str(days)
    label = "DAY" if days == 1 else "DAYS"
    scale = 2 if text_width(digits, 2) + 3 + text_width(label) <= 64 else 1
    # Extremely long durations can use a single-letter unit rather than clip.
    if text_width(digits, scale) + 3 + text_width(label) > 64:
        label = "D"
    width = text_width(digits, scale) + 3 + text_width(label)
    x = (64 - width) // 2
    frame.text(digits, x, 9 if scale == 2 else 12, GOLD, scale)
    frame.text(label, x + text_width(digits, scale) + 3, 12, GOLD)


class MLBLockoutTimerScreen:
    def __init__(self, clock=None):
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.end = None
        self.invalid_end = False

    def configure(self, settings):
        try:
            self.end = parse_end(settings.get("lockout_ended_at", ""))
            self.invalid_end = False
        except ValueError:
            self.end = None
            self.invalid_end = True

    def render(self):
        frame = Framebuffer(64, 32)
        if self.invalid_end:
            title(frame, "MLB", "LOCKOUT", RED)
            centered(frame, "CHECK END", 13, GOLD)
            centered(frame, "SETTINGS", 25, WHITE)
            return frame
        days, hours, minutes, seconds, finished = elapsed_parts(self.clock(), self.end)
        if finished:
            title(frame, "LOCKOUT", "END", GREEN)
        else:
            title(frame, "MLB", "LOCKOUT", RED)
        for x in range(2, 62):
            frame.pixel(x, 8, DIVIDER)
            frame.pixel(x, 23, DIVIDER)
        day_count(frame, days)
        centered(frame, f"{hours:02}:{minutes:02}:{seconds:02}", 25, WHITE)
        return frame

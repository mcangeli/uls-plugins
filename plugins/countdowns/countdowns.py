"""Offline countdowns for the 64×32 ULS board."""
import json
import math
import os
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo


def parse_countdowns(value, zone):
    """Return valid targets in time order and count malformed entries."""
    entries = []
    invalid = 0
    for raw in value.split("|"):
        if not raw.strip():
            continue
        title, separator, target = raw.rpartition("@")
        try:
            if not separator or not title.strip():
                raise ValueError("Title and target required")
            value = target.strip()
            fmt = "%Y-%m-%d %H:%M" if " " in value else "%Y-%m-%d"
            local = datetime.strptime(value, fmt)
            instant = local.replace(tzinfo=zone).astimezone(timezone.utc)
            if instant.astimezone(zone).replace(tzinfo=None) != local:
                raise ValueError("Nonexistent local time")
            entries.append((instant, title.strip()))
        except (ValueError, OverflowError):
            invalid += 1
    return sorted(entries, key=lambda entry: entry[0]), invalid


def choose_index(path, appearance, count):
    """Keep one entry per appearance across fresh render processes."""
    if path is None or not appearance or count == 1:
        return 0
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        index = state["index"]
        if type(index) is not int or index < 0:
            raise ValueError("Invalid cursor")
        if state["appearance"] == appearance:
            return index % count
        index = (index + 1) % count
    except (OSError, ValueError, TypeError, KeyError):
        index = 0
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         prefix=".countdowns-", delete=False) as handle:
            temporary = Path(handle.name)
            json.dump({"appearance": appearance, "index": index}, handle)
        os.replace(temporary, path)
    except OSError:
        pass
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
    return index


class CountdownsScreen:
    name = "countdowns"

    def __init__(self):
        self.entries = ""
        self.zone = timezone.utc
        self.cache_path = None
        self.appearance = None
        self.elapsed = 0

    def configure(self, settings):
        self.entries = settings.get("countdowns", "")

    def configure_runtime(self, context):
        zone_name = context.get("timezone")
        self.zone = ZoneInfo(zone_name) if zone_name else timezone.utc
        path = context.get("cache_path")
        self.cache_path = Path(path) if path else None
        self.appearance = context.get("appearance")
        self.elapsed = max(0, context.get("elapsed") or 0)

    def render(self):
        from universal_led.display import Framebuffer

        frame = Framebuffer(64, 32)
        white, gold = (232, 236, 245), (244, 186, 72)
        frame.text("COUNTDOWN", 1, 1, gold)
        now = datetime.fromtimestamp(time.time(), timezone.utc)
        entries, invalid = parse_countdowns(self.entries, self.zone)
        upcoming = [entry for entry in entries if entry[0] > now]
        if not upcoming:
            frame.text("CHECK LIST" if invalid else "NO EVENTS", 1, 15, white)
            return frame

        index = choose_index(self.cache_path, self.appearance, len(upcoming))
        target, title = upcoming[index]
        title = "".join(char if char in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -:'" else " "
                        for char in title.upper()).strip() or "EVENT"
        if len(title) > 10:
            tape = title + "   "
            offset = int(self.elapsed * 3) % len(tape)
            title = (tape + tape)[offset:offset + 10]
        frame.text(title, 1, 12, white)
        seconds = (target - now).total_seconds()
        minutes = math.ceil(seconds / 60)
        hours, minutes = divmod(minutes, 60)
        days, hours = divmod(hours, 24)
        label = f"{days}D {hours}H" if days else f"{hours}H {minutes:02}M" if hours else f"{max(1, minutes)} MIN"
        frame.text(label, 1, 23, gold)
        return frame

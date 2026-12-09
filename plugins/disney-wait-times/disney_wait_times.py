"""Dependency-free ThemeParks Wiki REST wait-time screen for ULS."""
import json
import time
import os
import tempfile
import unicodedata
from pathlib import Path
from uuid import UUID
from concurrent.futures import ThreadPoolExecutor
from urllib.request import Request, urlopen
from universal_led.display import Framebuffer

PARKS = {
    "Magic Kingdom": "75ea578a-adc8-4116-a54d-dccb60765ef9",
    "EPCOT": "47f90d2c-e191-4239-a466-5892ef59a88b",
    "Hollywood Studios": "288747d1-8b4f-4a64-867e-ea7c9b27bad8",
    "Animal Kingdom": "1c84a229-8862-4648-9c71-378ddd2c7693",
}
LABELS = {"Magic Kingdom": "MAGIC KINGDOM", "EPCOT": "EPCOT",
          "Hollywood Studios": "HOLLYWOOD", "Animal Kingdom": "ANIMAL KINGDOM"}
WHITE = (230, 235, 240)
GOLD = (255, 190, 65)
GREEN = (100, 220, 145)
DIM = (100, 120, 145)

def parse_live(payload, max_wait=180):
    """Only open attractions with a numeric standby wait; ignore paid queue estimates."""
    rows = []
    for entity in payload.get("liveData", []):
        if not isinstance(entity, dict) or entity.get("entityType") != "ATTRACTION":
            continue
        if entity.get("status") != "OPERATING":
            continue
        standby = (entity.get("queue") or {}).get("STANDBY") or {}
        wait = standby.get("waitTime")
        if isinstance(wait, bool) or not isinstance(wait, int) or wait < 0:
            continue
        if max_wait and wait > max_wait:
            continue
        name = entity.get("name")
        if isinstance(name, str) and name.strip():
            rows.append((name.strip(), wait))
    return sorted(rows, key=lambda item: (item[1], item[0]))

API = "https://api.themeparks.wiki/v1"
MAX_CACHE = 4 * 1024 * 1024
MAX_AGE = 3600
BASE_CATALOG = {name: {"id": identifier, "label": name, "name": name}
                for name, identifier in PARKS.items()}


def get_json(path):
    request = Request(API + path, headers={"User-Agent": "ULS-Theme-Park-Waits/0.3"})
    with urlopen(request, timeout=4) as response:
        raw = response.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024:
        raise ValueError("Theme park response too large")
    return json.loads(raw)


def discover_catalog(payload):
    """ThemeParks Wiki destinations contain parks with stable entity UUIDs."""
    result = dict(BASE_CATALOG)
    aliases = {v: k for k, v in PARKS.items()}
    for destination in payload["destinations"]:
        for park in destination.get("parks", []):
            identifier = str(UUID(park["id"]))
            name = park["name"].strip()
            if not name:
                continue
            key = aliases.get(identifier, identifier)
            result[key] = {"id": identifier, "name": name[:200],
                           "label": (destination["name"] + " / " + name)[:300]}
    return result


def load_cache(path):
    try:
        if path is not None and not path.is_symlink() and path.stat().st_size <= MAX_CACHE:
            value = json.loads(path.read_text())
            if isinstance(value, dict):
                return value
    except (OSError, ValueError):
        pass
    return {}


def save_cache(path, value):
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(value, handle)
        if os.stat(temporary).st_size > MAX_CACHE:
            raise ValueError("Theme park cache too large")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def clean_text(value):
    return "".join(c if c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 '" else " "
                   for c in unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().upper()).strip()


def marquee(frame, name, y, elapsed, duration, color):
    label = clean_text(name) or "RIDE"
    width = len(label) * 6 - 1
    if width <= 64:
        x = (64 - width) // 2
    else:
        # Finish the full traverse inside the host-owned appearance. No end pause.
        x = -min(width - 64, int((width - 64) * max(0, elapsed) / max(0.1, duration - 0.3)))
    frame.text(label, x, y, color)


class DisneyWaitTimesScreen:
    name = "disney-wait-times"

    def __init__(self, clock=None, fetch=None, discover=None):
        self.clock = clock or time.time
        self.fetch = fetch or self._fetch
        self.discover = discover or (lambda: get_json("/destinations"))
        self.selected = ["Magic Kingdom"]
        self.refresh_minutes = 5
        self.max_wait_minutes = 180
        self.duration = 12
        self.cache = None
        self.elapsed = 0
        self.appearance = None

    def configure(self, settings):
        # Preserve the existing field and legacy names: no stored-settings rewrite.
        self.selected = list(dict.fromkeys(x.strip() for x in settings.get("park", "Magic Kingdom").split(",") if x.strip()))[:100] or ["Magic Kingdom"]
        self.refresh_minutes = max(2, min(60, int(settings.get("refresh_minutes", 5))))
        self.max_wait_minutes = max(0, min(300, int(settings.get("max_wait_minutes", 180))))
        self.duration = max(3, int(settings.get("display_seconds", 12)))

    def configure_runtime(self, context):
        self.cache = Path(context["cache_path"])
        self.elapsed = context.get("elapsed") or 0
        self.appearance = context.get("appearance")

    @staticmethod
    def _fetch(identifier):
        return get_json("/entity/" + str(UUID(identifier)) + "/live")

    def refresh(self):
        """Bounded background-only network work; never fetch from render."""
        now = self.clock()
        snapshot = load_cache(self.cache)
        catalog = snapshot.get("catalog", dict(BASE_CATALOG))
        if now - snapshot.get("discovery_attempt", -float("inf")) >= 3600:
            snapshot["discovery_attempt"] = now - 3300
            try:
                catalog = discover_catalog(self.discover())
                snapshot["discovery_attempt"] = now
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                pass
        snapshot["catalog"] = catalog
        snapshot["settings_choices"] = {"park": [
            {"value": key, "label": park["label"]} for key, park in catalog.items()]}
        entries = snapshot.get("parks", {})
        entries = {key: entries[key] for key in self.selected if key in entries}
        due = sorted((key for key in self.selected if key in catalog and
                      now - entries.get(key, {}).get("attempt", -float("inf")) >= self.refresh_minutes * 60),
                     key=lambda key: entries.get(key, {}).get("attempt", -float("inf")))[:3]

        def update(key):
            previous = dict(entries.get(key, {}), attempt=now)
            try:
                payload = self.fetch(catalog[key]["id"])
                if not isinstance(payload.get("liveData"), list):
                    raise ValueError("invalid live payload")
                return key, dict(attempt=now, fetched=now, rows=parse_live(payload, 0), error=False)
            except (OSError, ValueError, KeyError, TypeError, AttributeError):
                return key, dict(previous, error=True)

        with ThreadPoolExecutor(max_workers=3) as pool:
            entries.update(pool.map(update, due))
        snapshot["parks"] = entries
        save_cache(self.cache, snapshot)

    def render(self):
        snapshot = load_cache(self.cache)
        catalog = snapshot.get("catalog", BASE_CATALOG)
        entries = snapshot.get("parks", {})
        state_path = self.cache.with_suffix(".rotation.json") if self.cache else None
        state = load_cache(state_path)
        if state.get("selected") != self.selected:
            state = {"selected": self.selected, "index": -1, "rides": {}}
        # One attraction per scheduler appearance. Independent per-park cursors
        # survive subprocess exits and live sports interruptions.
        if state.get("appearance") != self.appearance or state.get("index", -1) < 0:
            index = (state.get("index", -1) + 1) % len(self.selected)
            key = self.selected[index]
            rides = state["rides"]
            rides[key] = rides.get(key, -1) + 1
            entry = entries.get(key, {})
            rows = [row for row in entry.get("rows", []) if not self.max_wait_minutes or row[1] <= self.max_wait_minutes]
            if self.clock() - entry.get("fetched", -float("inf")) > MAX_AGE:
                rows = []
            ride = rows[rides[key] % len(rows)] if rows else None
            state.update(index=index, appearance=self.appearance, ride=ride)
            save_cache(state_path, state)
        key = self.selected[state["index"]]
        entry = entries.get(key, {})
        frame = Framebuffer(64, 32)
        name = catalog.get(key, {}).get("name", key)
        short = {"Universal Studios Florida": "UNIV FL", "Universal Epic Universe": "EPIC UNIV",
                 "Universal Islands of Adventure": "ISLANDS", "Universal Studios Hollywood": "UNIV CA",
                 "Disney California Adventure Park": "DCA", "Disneyland Park": "DISNEYLAND"}
        label = LABELS.get(key, short.get(name, clean_text(name)))
        # Park header is fixed; ride name alone scrolls.
        frame.text(label[:10], 1, 1, GOLD)
        ride = state.get("ride")
        if ride is None:
            message = "OFFLINE" if entry.get("error") else "NO WAITS" if "fetched" in entry else "LOADING"
            frame.text(message, (64 - (len(message)*6-1))//2, 13, DIM)
        else:
            name, minutes = ride
            marquee(frame, name, 12, self.elapsed, self.duration, WHITE)
            wait = str(minutes) + " MIN"
            frame.text(wait, (64 - (len(wait)*6-1))//2, 24, GREEN)
        if entry.get("error") or ("fetched" in entry and self.clock() - entry["fetched"] > MAX_AGE):
            frame.pixel(63, 0, (240, 80, 80))
        return frame

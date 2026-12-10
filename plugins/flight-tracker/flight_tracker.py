"""ULS flight telemetry screen — independent 64x32 design; no network in render."""
import bisect
import json
import math
import os
import re
import tempfile
import time
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, build_opener, HTTPRedirectHandler

from universal_led.display import Framebuffer
from universal_led.mlb_classic import small

API = "https://opendata.adsb.fi/api"
ZIP_API = "https://api.zippopotam.us/us/"
MAX_BYTES = 1024 * 1024
MAX_AGE = 180
MAX_ROWS = 80
CYAN = (75, 205, 245)
GOLD = (245, 188, 70)
WHITE = (235, 240, 245)
GREEN = (110, 225, 135)
DIM = (95, 120, 145)
RED = (245, 90, 65)
LINE = (30, 45, 62)

# 64x20 equirectangular land mask, rasterized from Natural Earth's
# public-domain 1:110m land polygons (ne_110m_land.geojson).
# Source: https://github.com/nvkelso/natural-earth-vector/blob/master/geojson/ne_110m_land.geojson
# Sample 3x3 points per pixel; land if >=4 are inside the polygon.
LAND = (39, 77, 66)
OCEAN = (3, 12, 22)
RADAR_GRID = (30, 83, 63)
WORLD_TOP = 6
WORLD_MAP = (
    "0000000000000000000000000000000000000000000000000000000000000000",
    "0000000000100011111011111111100000000000000000001111000000000000",
    "0001111111111111111100111100000000111111111111111111111111111111",
    "0001100111111111001110000000000001101111111111111111111110011000",
    "0000000000111111111111000000000011111111111111111111111110000000",
    "0000000000111111111000000000001100011111111111111111111001000000",
    "0000000000011111110000000000001111111111111111111111110000000000",
    "0000000000000110000000000000011111111111111011111111100000000000",
    "0000000000000000100000000000011111111111100001100110000000000000",
    "0000000000000000001111100000000001111111100000000000100000000000",
    "0000000000000000001111111000000000111110000000000001000011000000",
    "0000000000000000001111111000000000111110100000000000000101000000",
    "0000000000000000000111111000000000111100100000000000111111100000",
    "0000000000000000000111100000000000011000000000000000111111100000",
    "0000000000000000000110000000000000000000000000000000000000000000",
    "0000000000000000000100000000000000000000000000000000000000000000",
    "0000000000000000000000000000000000000000000000000000000000000000",
    "0000000000000000000010000000000000000000111000111111111111000000",
    "0000001111111111111100000001111111111111111111111111111111111000",
    "1111111111111111111111111111111111111111111111111111111111111111",
)


# Common marketed flight numbers; actual ATC callsigns can differ (codeshares,
# regional operators, alphanumeric callsigns). Never guess an unknown prefix.
IATA = {
    "AA": "AAL", "DL": "DAL", "UA": "UAL", "WN": "SWA",
    "B6": "JBU", "AS": "ASA", "NK": "NKS", "F9": "FFT",
    "HA": "HAL", "G4": "AAY", "SY": "SCX", "MX": "MXY",
    "AC": "ACA", "WS": "WJA", "BA": "BAW", "VS": "VIR",
    "AF": "AFR", "KL": "KLM", "LH": "DLH", "LX": "SWR",
    "IB": "IBE", "EI": "EIN", "FR": "RYR", "U2": "EZY",
    "EK": "UAE", "QR": "QTR", "EY": "ETD", "TK": "THY",
    "QF": "QFA", "NZ": "ANZ", "SQ": "SIA", "CX": "CPA",
    "NH": "ANA", "JL": "JAL", "KE": "KAL", "AM": "AMX",
}


def identifier(value, kind="callsign"):
    if not isinstance(value, str) or len(value) > 32:
        raise ValueError("Invalid identifier")
    value = re.sub(r"\s+", "", value).upper()
    if kind == "registration":
        if not re.fullmatch(r"[A-Z0-9-]{2,12}", value) or not re.search(r"[A-Z0-9]", value):
            raise ValueError("Invalid registration")
        return value
    if kind != "callsign":
        raise ValueError("Invalid identifier type")
    marketed = re.fullmatch(r"([A-Z0-9]{2})(0*[0-9]{1,4})", value)
    if marketed:
        prefix, number = marketed.groups()
        if prefix not in IATA:
            raise ValueError("Use the actual ICAO callsign")
        value = IATA[prefix] + str(int(number))
    if not re.fullmatch(r"[A-Z0-9]{2,8}", value):
        raise ValueError("Invalid callsign")
    return value


def num(value, low, high):
    if type(value) not in (int, float) or not low <= value <= high or not math.isfinite(value):
        return None
    return float(value)


def coords(lat, lon):
    try:
        lat, lon = float(lat), float(lon)
    except (ValueError, TypeError, OverflowError) as exc:
        raise ValueError("Invalid coordinates") from exc
    if num(lat, -90, 90) is None or num(lon, -180, 180) is None:
        raise ValueError("Invalid coordinates")
    return lat, lon


def zip_code(value):
    if not isinstance(value, str):
        raise ValueError("Invalid ZIP")
    match = re.fullmatch(r"([0-9]{5})(?:-[0-9]{4})?", value.strip())
    if not match:
        raise ValueError("Invalid US ZIP code")
    return match.group(1)


def distance_nm(a, b):
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = math.sin((lat2-lat1)/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2
    return 3440.065 * 2 * math.asin(math.sqrt(min(1, max(0, h))))


def token(value, limit):
    if not isinstance(value, str):
        return ""
    return re.sub(r"[^A-Z0-9-]", "", value.strip().upper())[:limit]


def parse_aircraft(payload, now, *, center=None, radius=15, min_alt=500, target=None, kind="callsign"):
    """Validate a recent provider snapshot; reject malformed/error responses."""
    if not isinstance(payload, dict) or not isinstance(payload.get("ac"), list):
        raise ValueError("Invalid ADS-B response")
    if payload.get("msg") != "No error":
        raise ValueError("ADS-B provider error")
    stamp = num(payload.get("now"), 0, 40000000000000)
    if stamp is None or not -60 <= now - stamp/1000 <= 90:
        raise ValueError("Stale or invalid ADS-B timestamp")
    rows = {}
    for raw in payload["ac"]:
        if not isinstance(raw, dict):
            continue
        hex_id = str(raw.get("hex", "")).lower()
        if not re.fullmatch(r"~?[0-9a-f]{6}", hex_id):
            continue
        flight, registration = token(raw.get("flight"), 8), token(raw.get("r"), 12)
        if target:
            raw_identity = raw.get("flight" if kind == "callsign" else "r")
            if not isinstance(raw_identity, str) or raw_identity.strip().upper() != target:
                continue
        lat, lon = num(raw.get("lat"), -90, 90), num(raw.get("lon"), -180, 180)
        seen, seen_pos = num(raw.get("seen"), 0, 60), num(raw.get("seen_pos"), 0, 60)
        if lat is None or lon is None or seen is None or seen_pos is None:
            continue
        ground = raw.get("alt_baro") == "ground"
        altitude = num(raw.get("alt_baro"), -1500, 100000)
        distance = distance_nm(center, (lat, lon)) if center is not None else None
        if center is not None and (ground or altitude is None or altitude < min_alt or distance > radius):
            continue
        row = dict(key=hex_id, flight=flight, registration=registration,
                   aircraft_type=token(raw.get("t"), 4), altitude=altitude, ground=ground,
                   lat=lat, lon=lon,
                   speed=num(raw.get("gs"), 0, 2000), heading=num(raw.get("track"), 0, 360),
                   distance=distance, observed=min(now, stamp/1000) - max(seen, seen_pos))
        if hex_id not in rows or row["observed"] > rows[hex_id]["observed"]:
            rows[hex_id] = row
    ordered = sorted(rows.values(), key=lambda r: (r["distance"] if r["distance"] is not None else 0, r["key"]))
    return ordered[:MAX_ROWS]


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def get_json(url):
    request = Request(url, headers={"User-Agent": "ULS-Flight-Tracker/0.2.0", "Accept": "application/json"})
    with build_opener(NoRedirect()).open(request, timeout=4) as response:
        raw = response.read(MAX_BYTES+1)
    if len(raw) > MAX_BYTES:
        raise ValueError("Oversize response")
    return json.loads(raw)


def lookup_zip(value, fetch):
    payload = fetch(ZIP_API + zip_code(value))
    if payload.get("country abbreviation") != "US" or payload.get("post code") != value:
        raise ValueError("ZIP response mismatch")
    place = payload["places"][0]
    return coords(place["latitude"], place["longitude"])


def load(path):
    try:
        if path is not None and not path.is_symlink() and path.is_file() and path.stat().st_size <= MAX_BYTES:
            result = json.loads(path.read_text())
            if isinstance(result, dict):
                return result
    except (OSError, ValueError, TypeError):
        pass
    return {}


def save(path, value):
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w") as file:
            json.dump(value, file, allow_nan=False)
        if os.stat(name).st_size > MAX_BYTES:
            raise ValueError("Oversize cache")
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def retry_seconds(error, now):
    raw = (error.headers or {}).get("Retry-After", "")
    try:
        delay = int(raw)
    except (ValueError, TypeError):
        try:
            delay = parsedate_to_datetime(raw).timestamp() - now
        except (ValueError, TypeError, OverflowError, AttributeError):
            delay = 600
    return max(60, min(86400, delay))


def big_center(frame, label, y, color):
    label = re.sub(r"[^A-Z0-9 ']", " ", label.upper())[:10]
    frame.text(label, (64-(len(label)*6-1))//2, y, color)


def tiny(frame, label, x, y, color):
    label = re.sub(r"[^A-Z0-9 .:'-]", " ", label.upper())
    small(frame, label, x, y, color)


def tiny_center(frame, label, y, color):
    label = label[:15]
    tiny(frame, label, (64-(len(label)*4-1))//2, y, color)


def footer(frame, status, color=DIM):
    tiny(frame, status[:7], 1, 26, color)
    tiny(frame, "ADSB.FI", 36, 26, DIM)


def rule(frame, y):
    for x in range(1, 63):
        frame.pixel(x, y, LINE)


def plane(frame, color):
    for y, row in enumerate(("0001000", "0001000", "0011100", "1111111", "0001000", "0011100", "0101010")):
        for x, bit in enumerate(row):
            if bit == "1":
                frame.pixel(x+2, y+1, color)


def message(status, detail=""):
    frame = Framebuffer(64, 32)
    big_center(frame, "FLIGHTS", 1, CYAN)
    rule(frame, 9)
    big_center(frame, status, 12, GOLD)
    if detail:
        tiny_center(frame, detail, 20, WHITE)
    footer(frame, "TRACKER")
    return frame


def aircraft_header(frame, row):
    plane(frame, CYAN)
    label = row["flight"] or row["registration"] or row["key"].replace("~", "")
    # Long registrations use the 3x5 font rather than being truncated.
    if len(label) <= 8 and "-" not in label:
        frame.text(re.sub(r"[^A-Z0-9]", " ", label.upper()), 12, 1, WHITE)
    else:
        tiny(frame, label[:12], 12, 2, WHITE)
    rule(frame, 9)


def draw_aircraft(row, channel, stale=False, position=False):
    frame = Framebuffer(64, 32)
    aircraft_header(frame, row)
    if position:
        lat, lon = row["lat"], row["lon"]
        tiny_center(frame, f"LAT {abs(lat):.3f}{'N' if lat >= 0 else 'S'}", 11, GOLD)
        tiny_center(frame, f"LON {abs(lon):.3f}{'E' if lon >= 0 else 'W'}", 18, WHITE)
        rule(frame, 24)
        footer(frame, "CACHED" if stale else "POS", GOLD if stale else GREEN)
        return frame
    aircraft_type = row["aircraft_type"] or "TYPE"
    altitude = ("GROUND" if row["ground"] else
                f"{round(row['altitude'])}FT" if row["altitude"] is not None else "ALT N A")
    tiny(frame, aircraft_type, 1, 11, CYAN)
    tiny(frame, altitude, 64-(len(altitude)*4), 11, GOLD)
    speed = f"{round(row['speed'])}KT" if row["speed"] is not None else "SPD N A"
    heading = f"TRK {round(row['heading'])%360:03}" if row["heading"] is not None else "TRK N A"
    tiny(frame, speed, 1, 18, GREEN)
    tiny(frame, heading, 64-len(heading)*4, 18, WHITE)
    rule(frame, 24)
    if stale:
        footer(frame, "CACHED", GOLD)
    elif channel == "nearby":
        footer(frame, f"{row['distance']:.1f}NM")
    else:
        footer(frame, "TRACKED", GREEN)
    return frame


def bearing_degrees(center, position):
    """Initial great-circle bearing, north=0 east=90, dateline-safe."""
    lat1, lon1 = map(math.radians, center)
    lat2, lon2 = map(math.radians, position)
    delta = lon2 - lon1
    return math.degrees(math.atan2(
        math.sin(delta) * math.cos(lat2),
        math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(delta)
    )) % 360


def radar_point(center, position, radius):
    """Azimuthal equidistant projection onto a north-up 27-pixel radar."""
    distance = distance_nm(center, position)
    if not 0 < radius or distance > radius + 1e-6:
        return None
    angle = math.radians(bearing_degrees(center, position))
    scale = 13 * distance / radius
    return 15 + round(scale * math.sin(angle)), 16 - round(scale * math.cos(angle))


def world_point(position):
    """Same equirectangular projection and bounds as the offline land mask."""
    lat, lon = coords(*position)
    x = max(0, min(63, int((lon + 180) * 64 / 360)))
    y = max(0, min(19, int((90 - lat) * 20 / 180)))
    return x, y + WORLD_TOP


def short_label(row, limit=8):
    return (row["flight"] or row["registration"] or row["key"].replace("~", ""))[:limit]


def draw_radar(rows, selected, center, radius, now, freshness, stale=False):
    """Show all valid nearby observations and highlight the current aircraft."""
    frame = Framebuffer(64, 32)
    for y in range(3, 30):
        for x in range(2, 29):
            distance = math.hypot(x - 15, y - 16)
            if abs(distance - 13) <= .55 or abs(distance - 6.5) <= .55:
                frame.pixel(x, y, RADAR_GRID)
            elif distance < 13 and (x == 15 or y == 16):
                frame.pixel(x, y, LINE)
    tiny(frame, "N", 1, 0, DIM)
    frame.pixel(15, 16, GREEN)
    projected = radar_point(center, (selected["lat"], selected["lon"]), radius)
    for row in rows:
        if row["key"] == selected["key"]:
            continue
        point = radar_point(center, (row["lat"], row["lon"]), radius)
        if point is not None:
            frame.pixel(*point, DIM if stale or now - row["observed"] > freshness else CYAN)
    if projected is not None:
        x, y = projected
        # Highlight the same aircraft as its detail page; the short line points
        # along the reported ground track, not an extrapolated flight path.
        for dx, dy in ((0, 0), (-1, 0), (1, 0), (0, -1), (0, 1)):
            frame.pixel(x + dx, y + dy, GOLD)
        if selected["heading"] is not None:
            angle = math.radians(selected["heading"])
            for length in (2, 3):
                px = x + round(length * math.sin(angle))
                py = y - round(length * math.cos(angle))
                if 0 <= px < 31 and 0 <= py < 32:
                    frame.pixel(px, py, GOLD)
    for y in range(32):
        frame.pixel(31, y, LINE)
    tiny(frame, "CACHED" if stale else "RADAR", 33, 0, GOLD if stale else CYAN)
    tiny(frame, short_label(selected, 7), 33, 7, WHITE)
    distance = distance_nm(center, (selected["lat"], selected["lon"]))
    tiny(frame, f"{distance:.1f}NM", 33, 14, GOLD)
    tiny(frame, f"R{radius}NM", 33, 20, DIM)
    tiny(frame, "ADSB.FI", 33, 27, DIM)
    return frame


def draw_world(row, stale=False):
    """Offline, coarse world overview of one actual reported fix."""
    frame = Framebuffer(64, 32)
    tiny(frame, short_label(row, 12), 1, 0, WHITE)
    tiny(frame, "MAP", 52, 0, CYAN)
    for y, bits in enumerate(WORLD_MAP):
        for x, bit in enumerate(bits):
            frame.pixel(x, y + WORLD_TOP, LAND if bit == "1" else OCEAN)
    x, y = world_point((row["lat"], row["lon"]))
    # Wrap horizontally at the date line; clip at the map's polar bounds.
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        if WORLD_TOP <= y + dy < WORLD_TOP + len(WORLD_MAP):
            frame.pixel((x + dx) % 64, y + dy, GOLD)
    frame.pixel(x, y, WHITE)
    footer(frame, "CACHED" if stale else "WORLD", GOLD if stale else GREEN)
    return frame


class FlightTrackerScreen:
    def __init__(self, clock=None, fetch=None, sleeper=None):
        self.clock = clock or time.time
        self.fetch = fetch or get_json
        self.sleep = sleeper or time.sleep
        self.cache = None
        self.appearance = None
        self.elapsed = 0
        self.configure({})

    def configure(self, settings):
        self.mode = settings.get("mode", "nearby")
        self.zip = str(settings.get("location_zip", "")).strip()
        self.latitude = settings.get("latitude", "")
        self.longitude = settings.get("longitude", "")
        self.radius = max(1, min(100, int(settings.get("radius_nm", 15))))
        self.min_alt = max(0, min(60000, int(settings.get("min_altitude_ft", 500))))
        self.kind = settings.get("identifier_type", "callsign")
        self.flight = settings.get("flight_identifier", "")
        self.refresh_seconds = max(30, min(120, int(settings.get("background_refresh_seconds", 30))))
        self.aircraft_seconds = max(3, min(30, int(settings.get("aircraft_seconds", 4))))
        self.show_position = settings.get("show_position", True) is True
        self.show_map = settings.get("show_map", True) is True
        self.display_seconds = max(5, min(60, int(settings.get("display_seconds", 16))))
        self.signature = [self.mode, self.zip, self.latitude, self.longitude,
                          self.radius, self.min_alt, self.kind, self.flight]

    def configure_runtime(self, context):
        self.cache = Path(context["cache_path"])
        self.appearance = context.get("appearance")
        self.elapsed = max(0, context.get("elapsed") or 0)

    def center(self, snapshot, now):
        if not self.zip:
            return coords(self.latitude, self.longitude)
        code = zip_code(self.zip)
        cached = snapshot.get("zip", {})
        if cached.get("code") == code:
            if "lat" in cached and "lon" in cached:
                return coords(cached["lat"], cached["lon"])
            if now < cached.get("retry", 0):
                raise ValueError("ZIP lookup pending")
        snapshot["zip"] = {"code": code, "retry": now+600}
        lat, lon = lookup_zip(code, self.fetch)
        snapshot["zip"] = {"code": code, "lat": lat, "lon": lon}
        return lat, lon

    def refresh(self):
        """Only called by the host background worker; max two ADS-B queries."""
        now = self.clock()
        previous = load(self.cache)
        if previous.get("signature") == self.signature:
            snapshot = previous
        else:
            snapshot = {"signature": self.signature, "entries": {},
                        "zip": previous.get("zip", {}), "retry": previous.get("retry", 0)}
        if now < snapshot.get("retry", 0):
            save(self.cache, snapshot)
            return
        entries = snapshot.setdefault("entries", {})
        queried = False
        for channel in ("flight", "nearby"):
            if self.mode not in (channel, "both"):
                continue
            entry = entries.get(channel, {})
            if now - entry.get("attempt", -float("inf")) < self.refresh_seconds:
                continue
            entry = dict(entry, attempt=now)
            entries[channel] = entry
            try:
                if channel == "flight":
                    target = identifier(self.flight, self.kind)
                    path = "/v2/" + self.kind + "/" + target
                    kwargs = dict(target=target, kind=self.kind)
                else:
                    center = self.center(snapshot, now)
                    path = f"/v3/lat/{center[0]:.6f}/lon/{center[1]:.6f}/dist/{self.radius}"
                    kwargs = dict(center=center, radius=self.radius, min_alt=self.min_alt)
            except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
                entries[channel] = dict(attempt=now, status="SET FLIGHT" if channel == "flight" else "CHECK LOC")
                continue
            try:
                if queried:
                    self.sleep(1.1)
                queried = True
                data = self.fetch(API + path)
                rows = parse_aircraft(data, self.clock(), **kwargs)
                entries[channel] = dict(attempt=now, fetched=self.clock(), rows=rows, status="OK")
                if channel == "nearby":
                    # Preserve the exact search center with its observation.
                    entries[channel]["center"] = list(center)
            except HTTPError as exc:
                entry["status"] = "RATE LIMIT" if exc.code == 429 else "OFFLINE"
                if exc.code in (400, 401, 403, 404, 429):
                    snapshot["retry"] = now + retry_seconds(exc, now)
                    break
            except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError):
                entry["status"] = "OFFLINE"
        save(self.cache, snapshot)

    def valid_rows(self, entry, now):
        try:
            if not 0 <= now - entry["fetched"] <= MAX_AGE:
                return []
            return [row for row in entry["rows"] if 0 <= now - row["observed"] <= MAX_AGE]
        except (KeyError, TypeError, ValueError):
            return []

    def cached_center(self, snapshot, entry):
        """Upgrade-compatible center lookup; never call the ZIP provider in render."""
        try:
            if "center" in entry:
                return coords(*entry["center"])
            if not self.zip:
                return coords(self.latitude, self.longitude)
            cached = snapshot.get("zip", {})
            if cached.get("code") == zip_code(self.zip):
                return coords(cached["lat"], cached["lon"])
        except (TypeError, ValueError, KeyError):
            pass
        return None

    def page_plan(self, channel, has_center=False):
        pages = ["telemetry"]
        if channel == "flight" and self.show_position:
            pages.append("position")
        if self.show_map and (channel == "flight" or has_center):
            pages.append("map")
        # Even short configured appearances can reach each enabled page.
        seconds = min(self.aircraft_seconds, self.display_seconds / len(pages))
        page_index = int(self.elapsed // seconds)
        return pages[page_index % len(pages)], page_index // len(pages)

    def rotate(self, rows, channel, step):
        """Stable selection within a time slice; fair continuation across slots."""
        rows = sorted(rows, key=lambda row: row["key"])
        keys = [row["key"] for row in rows]
        path = self.cache.with_suffix(".rotation.json") if self.cache else None
        state = load(path)
        if state.get("signature") != self.signature:
            state = {"signature": self.signature}
        cursor = state.get(channel, {})
        last = cursor.get("key", "")
        if not isinstance(last, str):
            last = ""
        if cursor.get("appearance") == self.appearance and cursor.get("step") == step and last in keys:
            return rows[keys.index(last)]
        index = bisect.bisect_right(keys, last) % len(keys)
        selected = rows[index]
        state[channel] = dict(appearance=self.appearance, step=step, key=selected["key"])
        save(path, state)
        return selected

    def render(self):
        now = self.clock()
        snapshot = load(self.cache)
        if snapshot.get("signature") != self.signature:
            snapshot = {}
        entries = snapshot.get("entries", {})
        channels = ("flight", "nearby") if self.mode == "both" else (self.mode,)
        for channel in channels:
            entry = entries.get(channel, {})
            rows = self.valid_rows(entry, now)
            if rows:
                center = self.cached_center(snapshot, entry) if channel == "nearby" else None
                page, step = self.page_plan(channel, center is not None)
                selected = self.rotate(rows, channel, step)
                freshness = self.refresh_seconds + 30
                stale = entry.get("status") != "OK" or now-selected["observed"] > freshness
                if page == "map":
                    if channel == "nearby":
                        return draw_radar(rows, selected, center, self.radius, now, freshness, stale)
                    return draw_world(selected, stale)
                return draw_aircraft(selected, channel, stale, position=page == "position")
        # No fabricated aircraft or landing status. Distinguish empty from unavailable.
        if now < snapshot.get("retry", 0):
            limited = any(entries.get(channel, {}).get("status") == "RATE LIMIT" for channel in channels)
            return message("RATE LIMIT" if limited else "OFFLINE", "RETRY LATER")
        for channel in channels:
            entry = entries.get(channel, {})
            status = entry.get("status")
            if status in ("SET FLIGHT", "CHECK LOC"):
                return message(status, "PLUGIN SETTINGS")
            if status not in (None, "OK") or (entry.get("fetched") is not None and
                    (now-entry["fetched"] > MAX_AGE or entry.get("rows"))):
                return message("OFFLINE", "NO FRESH DATA")
        if not entries:
            return message("LOADING", "WAIT FOR DATA")
        if self.mode == "flight":
            return message("NOT SEEN", token(self.flight, 12))
        return message("NO FLIGHTS", "IN SEARCH AREA")

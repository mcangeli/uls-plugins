"""Native 64x32 seasonal tracker. Rendering is offline; refresh is host scheduled."""
import gzip
import io
import re
import json
import math
import os
import tempfile
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit
from urllib.error import HTTPError
from urllib.request import Request, build_opener, HTTPRedirectHandler
from zoneinfo import ZoneInfo

from universal_led.display import Framebuffer

RED = (245, 65, 60)
GREEN = (62, 220, 103)
GOLD = (250, 196, 60)
WHITE = (228, 235, 245)
BLUE = (70, 155, 220)
NORAD = 'https://route.noradsanta.org/Santa.js'
GOOGLE = 'https://storage.googleapis.com/santa/route-v1/santa_en.json'
MAX_BYTES = 4 * 1024 * 1024
MAX_AGE = 600
ZIP_API = 'https://api.zippopotam.us/us/'
ZIP_CACHE_BYTES = 8192
DEMO = [
    (0, 'North Pole', 'Arctic', 84.6, 168, 0),
    (2, 'Auckland', 'New Zealand', -36.85, 174.76, 120000000),
    (5, 'Tokyo', 'Japan', 35.68, 139.69, 950000000),
    (8, 'Singapore', 'Singapore', 1.35, 103.82, 1900000000),
    (11, 'Dubai', 'UAE', 25.2, 55.27, 2800000000),
    (14, 'London', 'UK', 51.51, -.13, 3700000000),
    (17, 'New York', 'USA', 40.71, -74.01, 4800000000),
    (19, 'Atlanta', 'USA', 33.75, -84.39, 5300000000),
    (21, 'Los Angeles', 'USA', 34.05, -118.24, 5800000000),
    (24, 'North Pole', 'Arctic', 84.6, 168, 6200000000),
]


def allowed_url(url, source):
    parsed = urlsplit(url)
    host = parsed.hostname or ''
    return (parsed.scheme == 'https' and parsed.username is None and parsed.password is None
            and parsed.port in (None, 443) and
            (host == 'noradsanta.org' or host.endswith('.noradsanta.org')
             if source == 'norad' else url == GOOGLE))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def fetch_bytes(url, source):
    if not allowed_url(url, source):
        raise ValueError('Unverified provider host')
    request = Request(url, headers={'User-Agent': 'ULS-Santa-Tracker/0.1'})
    with build_opener(NoRedirect()).open(request, timeout=5) as response:
        raw = response.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError('Oversize route')
    if raw.startswith(b'\x1f\x8b'):
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as compressed:
            raw = compressed.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError('Oversize decompressed route')
    return raw


def fetch_route(url, source):
    return json.loads(fetch_bytes(url, source))



def normalize_zip(value):
    """US postal codes are strings: preserve leading zeroes and trim ZIP+4."""
    if not isinstance(value, str):
        raise ValueError('ZIP must be a string')
    match = re.fullmatch(r'([0-9]{5})(?:-[0-9]{4})?', value.strip())
    if not match:
        raise ValueError('Invalid US ZIP code')
    return match.group(1)


def valid_coordinates(lat, lon):
    if isinstance(lat, bool) or isinstance(lon, bool):
        raise ValueError('Invalid coordinates')
    lat, lon = float(lat), float(lon)
    if not -90 <= lat <= 90 or not -180 <= lon <= 180:
        raise ValueError('Invalid coordinates')
    return lat, lon


def lookup_zip(zip_code):
    """Resolve only a validated ZIP using the public US postal-code endpoint."""
    zip_code = normalize_zip(zip_code)
    request = Request(ZIP_API + zip_code, headers={'User-Agent': 'ULS-Santa-Tracker/0.1.1'})
    with build_opener(NoRedirect()).open(request, timeout=5) as response:
        raw = response.read(65537)
    if len(raw) > 65536:
        raise ValueError('Oversize ZIP response')
    payload = json.loads(raw)
    if payload.get('country abbreviation') != 'US' or payload.get('post code') != zip_code:
        raise ValueError('Mismatched ZIP response')
    place = payload['places'][0]
    return valid_coordinates(place['latitude'], place['longitude'])


def write_json_cache(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile('w', dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            json.dump(value, f)
            f.flush()
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def jsonp(raw, callback):
    # JSONP is parsed as data, never executed.
    text = raw.decode('utf-8').strip()
    match = re.fullmatch(re.escape(callback) + r'\s*\((.*)\)\s*;?', text, re.S)
    if not match:
        raise ValueError('Unexpected CZML callback')
    packets = json.loads(match.group(1))
    if not isinstance(packets, list) or len(packets) > 10000:
        raise ValueError('Invalid CZML packet list')
    return packets


def iso_stamp(value):
    if value.startswith('0000-'):
        return -float('inf')
    if value.startswith('9999-'):
        return float('inf')
    return datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()


def interval_at(values, now):
    for value in reversed(values or []):
        a, b = value['interval'].split('/')
        if iso_stamp(a) <= now < iso_stamp(b):
            return value
    return {}


def czml_value(values, key, now):
    entry = interval_at(values, now)
    value = entry.get(key)
    if key == 'number' and isinstance(value, list):
        elapsed = now - iso_stamp(entry['epoch'])
        samples = list(zip(value[::2], value[1::2]))
        for (t, v), (t2, v2) in zip(samples, samples[1:]):
            if t <= elapsed <= t2 and t2 > t:
                return max(0, round(v + (v2-v)*(elapsed-t)/(t2-t)))
        if samples and elapsed == samples[-1][0]:
            return round(samples[-1][1])
        return None
    return value


def position_at(packet, now):
    """Approximate lat/lon from the public sampled ECEF position."""
    positions = packet.get('position', {})
    if isinstance(positions, list):
        positions = interval_at(positions, now)
    cart = positions.get('cartographicDegrees')
    if isinstance(cart, list) and len(cart) == 3:
        lon, lat, _ = cart
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            return lat, lon
    values = positions.get('cartesianVelocity') or positions.get('cartesian')
    if not isinstance(values, list):
        return None
    stride = 7 if 'cartesianVelocity' in positions else 4
    if len(values) == 3:
        xyz = values
    else:
        elapsed = now - iso_stamp(positions['epoch'])
        samples = [values[i:i+stride] for i in range(0, len(values), stride)]
        xyz = None
        for a, b in zip(samples, samples[1:]):
            if a[0] <= elapsed <= b[0] and b[0] > a[0]:
                fraction = (elapsed-a[0])/(b[0]-a[0])
                xyz = [a[i]+(b[i]-a[i])*fraction for i in (1,2,3)]
                break
        if xyz is None:
            return None
    x,y,z = xyz
    if not all(math.isfinite(v) for v in xyz) or math.hypot(math.hypot(x,y),z) < 1000000:
        return None
    return math.degrees(math.atan2(z, math.hypot(x,y))), math.degrees(math.atan2(y,x))


def split_place(name):
    if not isinstance(name, str) or not name.strip():
        return None
    city, _, region = name.partition(',')
    return dict(city=city.strip()[:150], region=region.strip()[:150])


def parse_norad(packets, now):
    route = next(p for p in packets if p.get('id') == 'route')
    status = czml_value(route.get('status'), 'string', now)
    if status not in ('notstarted','preparing','flying','delivering','stopped','finished','complete','completed'):
        raise ValueError('Unknown NORAD status')
    last = split_place(czml_value(route.get('previous'), 'string', now))
    upcoming = split_place(czml_value(route.get('next'), 'string', now))
    gifts = czml_value(route.get('presents'), 'number', now)
    remaining = czml_value(route.get('remainingTime'), 'number', now)
    santa = next((p for p in packets if p.get('id') == 'Santa'), {})
    try:
        pos = position_at(santa, now)
    except (KeyError, TypeError, ValueError, IndexError):
        pos = None
    if last is None and status in ('stopped','finished','complete','completed'):
        last = {'city':'North Pole','region':'Arctic'}
    if last is None and status in ('flying','delivering'):
        last = {'city':'In Flight','region':''}
    if last is not None:
        last['gifts'] = gifts if type(gifts) is int and gifts >= 0 else None
        if pos:
            last['lat'],last['lon'] = pos
    if upcoming and type(remaining) is int and remaining >= 0:
        upcoming['arrival'] = now + remaining
        # Only estimate nearby arrival when the feed actually identifies the
        # destination coordinates, not by guessing from its name.
        label = next((p for p in packets if p.get('name') == ', '.join(filter(None,[upcoming['city'],upcoming['region']]))), None)
        if label:
            try:
                coord = position_at(label, now)
                if coord:
                    upcoming['lat'],upcoming['lon'] = coord
            except (KeyError, TypeError, ValueError, IndexError):
                pass
    return {'status':status, 'last':last, 'upcoming':upcoming}


def fetch_norad(now, fetch=fetch_bytes):
    root = jsonp(fetch(NORAD, 'norad'), 'addRootCZMLData')
    index = next(p['document'] for p in root if p.get('id') == 'document' and 'document' in p)
    # Reject obsolete indexes; the official root has current-year intervals.
    year = datetime.fromtimestamp(now, timezone.utc).year
    if not any(str(year)+'-12-24' in v.get('interval','') for v in index):
        raise ValueError('NORAD route is not from current Christmas')
    name = interval_at(index, now).get('string')
    if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9_-]+\.js', name):
        raise ValueError('Invalid NORAD segment')
    return parse_norad(jsonp(fetch('https://route.noradsanta.org/'+name,'norad'), 'addCZMLData'), now)


def parse_route(payload, year):
    """Validate the historical route schema without treating old data as live."""
    if not isinstance(payload, dict) or payload.get('switchOff') is True:
        raise ValueError('Tracker unavailable')
    destinations = payload.get('destinations')
    if not isinstance(destinations, list) or not 2 <= len(destinations) <= 10000:
        raise ValueError('Invalid route')
    rows = []
    for row in destinations:
        arrival = row['arrival']
        departure = row.get('departure', arrival)
        if type(arrival) not in (int, float) or type(departure) not in (int, float):
            raise ValueError('Invalid time')
        # Some historical feeds use arrival=0 for the initial village.
        if arrival == 0:
            arrival = departure
        if departure == 0:
            departure = arrival
        start = datetime.fromtimestamp(arrival / 1000, timezone.utc)
        stop = datetime.fromtimestamp(departure / 1000, timezone.utc)
        if (start.year != year or stop.year != year or start.month != 12 or stop.month != 12
                or not 23 <= start.day <= 26 or not 23 <= stop.day <= 26
                or stop < start):
            raise ValueError('Route is not from the current Christmas')
        lat, lon = row['location']['lat'], row['location']['lng']
        if (type(lat) not in (int, float) or type(lon) not in (int, float)
                or not -90 <= lat <= 90 or not -180 <= lon <= 180):
            raise ValueError('Invalid coordinates')
        city, region = row['city'], row.get('region', '')
        gifts = row.get('presentsDelivered')
        if not isinstance(city, str) or not city.strip() or not isinstance(region, str):
            raise ValueError('Invalid place')
        if gifts is not None and (type(gifts) is not int or gifts < 0):
            raise ValueError('Invalid gift count')
        rows.append(dict(city=city[:150], region=region[:150], lat=lat, lon=lon,
                         arrival=arrival/1000, departure=departure/1000, gifts=gifts))
    if any(b['arrival'] < a['departure'] for a, b in zip(rows, rows[1:])):
        raise ValueError('Overlapping route')
    return rows


def simulation(year):
    start = datetime(year, 12, 24, tzinfo=timezone.utc).timestamp()
    return [dict(city=city, region=region, lat=lat, lon=lon, arrival=start+hour*3600,
                 departure=start+hour*3600, gifts=gifts)
            for hour, city, region, lat, lon, gifts in DEMO]


def route_state(rows, now):
    previous = None
    for row in rows:
        if now < row['arrival']:
            return previous, row, False
        previous = row
    return previous, None, now >= previous['departure']


def distance(lat, lon, stop):
    a, b = math.radians(lat), math.radians(stop['lat'])
    dlat, dlon = b-a, math.radians(stop['lon']-lon)
    h = math.sin(dlat/2)**2 + math.cos(a)*math.cos(b)*math.sin(dlon/2)**2
    return 6371 * 2 * math.asin(math.sqrt(min(1, max(0, h))))


def clean(text):
    text = unicodedata.normalize('NFKD', str(text)).encode('ascii', 'ignore').decode().upper()
    return ''.join(c if c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 ':" else ' ' for c in text)


def line(frame, value, y, color=WHITE, elapsed=0):
    value = clean(value)
    if len(value) <= 10:
        frame.text(value, (64 - max(0, len(value)*6-1))//2, y, color)
    else:
        # Smoothly scroll long names with a brief hold and repeat.
        width = len(value)*6-1
        x = -min(width-64, max(0, int(elapsed*8)% (width-64+32)-16))
        frame.text(value, x, y, color)


def compact(value):
    if value >= 1000000000:
        return f'{value/1000000000:.2f}B'
    if value >= 1000000:
        return f'{value/1000000:.1f}M'
    return str(value)


def number_line(frame, text, y, color=WHITE):
    """The host's font has no decimal point; draw it at the correct baseline."""
    text = str(text)
    x = (64 - (len(text)*6-1))//2
    for i, c in enumerate(text):
        if c == '.':
            frame.pixel(x+i*6+2, y+6, color)
        else:
            frame.text(c, x+i*6, y, color)


def clock_text(seconds):
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f'{h:02}:{m:02}:{s:02}'


# Coarse, original pixel silhouette for a 64x17 world map, not a navigation chart.
LAND = [
    (4, 6, 15), (5, 5, 17), (6, 7, 18), (7, 9, 16), (8, 12, 17),
    (9, 15, 18), (10, 17, 21), (11, 18, 23), (12, 18, 22),
    (13, 19, 21), (14, 19, 20), (3, 17, 21),
    (4, 29, 48), (5, 27, 54), (6, 27, 56), (7, 29, 53),
    (8, 28, 34), (8, 40, 50), (9, 29, 36), (9, 43, 47),
    (10, 30, 35), (11, 31, 34), (12, 32, 33),
    (12, 49, 54), (13, 48, 55), (14, 49, 54),
]


class SantaTrackerScreen:
    def __init__(self):
        self.settings = {}
        self.zone = timezone.utc
        self.cache = None

    def configure(self, settings):
        self.settings = settings

    def configure_runtime(self, context):
        self.zone = ZoneInfo(context.get('timezone', 'UTC'))
        self.cache = Path(context['cache_path'])

    def home_zip_snapshot(self, zip_code):
        if self.cache is None:
            return {}
        try:
            path = self.cache.with_suffix('.home.json')
            if path.is_symlink() or path.stat().st_size > ZIP_CACHE_BYTES:
                return {}
            snap = json.loads(path.read_text())
            if isinstance(snap, dict) and snap.get('zip') == zip_code:
                return snap
        except (OSError, ValueError, TypeError):
            pass
        return {}

    def home_coordinates(self):
        """Never use old ZIP coordinates or perform network I/O while rendering."""
        if not self.settings.get('home_enabled', False):
            return None
        raw_zip = self.settings.get('home_zip', '')
        try:
            if not raw_zip.strip():
                return valid_coordinates(self.settings.get('home_latitude', 0),
                                         self.settings.get('home_longitude', 0))
            snap = self.home_zip_snapshot(normalize_zip(raw_zip))
            return valid_coordinates(snap['lat'], snap['lon'])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def home_zip_status(self):
        try:
            zip_code = normalize_zip(self.settings.get('home_zip', ''))
        except ValueError:
            return 'CHECK ZIP'
        status = self.home_zip_snapshot(zip_code).get('status')
        return {'not_found':'CHECK ZIP', 'unavailable':'RETRY'}.get(status, 'LOOKUP')

    def refresh_home(self):
        """Resolve a newly configured ZIP once, independently of tracker mode/date."""
        if self.cache is None or not self.settings.get('home_enabled', False):
            return
        try:
            raw_zip = self.settings.get('home_zip', '')
            if not raw_zip.strip():
                return
            zip_code = normalize_zip(raw_zip)
        except (ValueError, AttributeError):
            return
        if self.home_coordinates() is not None:
            return
        snap = self.home_zip_snapshot(zip_code)
        if isinstance(snap.get('retry_after'), (int, float)) and time.time() < snap['retry_after']:
            return
        try:
            lat, lon = lookup_zip(zip_code)
            result = {'zip': zip_code, 'lat': lat, 'lon': lon}
        except HTTPError as exc:
            result = {'zip': zip_code, 'status': 'not_found' if exc.code == 404 else 'unavailable',
                      'retry_after': time.time() + 600}
        except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError):
            result = {'zip': zip_code, 'status': 'unavailable', 'retry_after': time.time() + 600}
        try:
            write_json_cache(self.cache.with_suffix('.home.json'), result)
        except OSError:
            pass

    def refresh(self):
        """Only called by the independent host poller. Atomic last-good cache."""
        self.refresh_home()
        now = datetime.now(self.zone)
        if not (now.month == 12 and 24 <= now.day <= 25) or self.cache is None:
            return
        provider = self.settings.get('provider', 'norad')
        if provider == 'simulation':
            return
        choices = []
        if provider == 'norad':
            choices.append(('norad', self.settings.get('norad_url') or NORAD))
            if self.settings.get('google_fallback', True):
                choices.append(('google', GOOGLE))
        elif provider == 'google':
            choices.append(('google', GOOGLE))
        for source, url in choices:
            try:
                if source == 'norad' and url == NORAD:
                    live = fetch_norad(now.timestamp())
                    data = {'live':live}
                else:
                    payload = fetch_route(url, source)
                    data = {'rows':parse_route(payload, now.year)}
                write_json_cache(self.cache, dict(source=source, url=url, fetched=time.time(),
                                                  year=now.year, **data))
                return
            except (OSError, ValueError, KeyError, TypeError, OverflowError, AttributeError, StopIteration):
                continue

    def snapshot(self, now):
        if self.cache is None:
            return None
        try:
            if self.cache.stat().st_size > MAX_BYTES:
                return None
            snap = json.loads(self.cache.read_text())
            if snap['year'] != now.year or not 0 <= now.timestamp()-snap['fetched'] <= 86400:
                return None
            provider = self.settings.get('provider', 'norad')
            source = snap['source']
            if source == 'norad':
                if provider != 'norad' or snap['url'] != (self.settings.get('norad_url') or NORAD):
                    return None
            elif source == 'google':
                if provider != 'google' and not (provider == 'norad' and self.settings.get('google_fallback', True)):
                    return None
            else:
                return None
            return snap
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def render(self, now=None):
        now = now or datetime.now(self.zone)
        f = Framebuffer(64, 32)
        opts = self.settings
        seconds = max(5, opts.get('display_seconds', 15))
        elapsed = int(now.timestamp()) % seconds
        mode = opts.get('provider', 'norad')
        demo = mode == 'simulation'
        if not demo and (now.month != 12 or now.day < 24):
            year = now.year + int(now.month == 12 and now.day > 25)
            christmas = datetime(year, 12, 25, tzinfo=now.tzinfo)
            remaining = max(0, int((christmas-now).total_seconds()))
            if not opts.get('show_countdown', True):
                return self.message('SANTA', 'GET READY', 'CHRISTMAS')
            line(f, 'CHRISTMAS', 1, RED)
            days, rem = divmod(remaining, 86400)
            line(f, f'{days} DAYS', 11, WHITE)
            line(f, clock_text(rem), 22, GREEN)
            return f
        if not demo and now.day > 25:
            return self.message('SANTA', 'SEE YOU', 'NEXT YEAR')
        if demo:
            rows = simulation(now.year)
            # Accelerated, repeatable demo anchored to the local midnight.
            passed = now.hour*3600 + now.minute*60 + now.second
            offset = (opts.get('simulation_hour', 14)*3600 + opts.get('simulation_minute', 0)*60
                      + passed*opts.get('simulation_speed', 60)) % (25*3600)
            timestamp = rows[0]['arrival'] + offset
            source = 'DEMO'
        else:
            snap = self.snapshot(now)
            if snap is None:
                return self.message('SANTA', 'TRACKER', 'WAIT DATA')
            rows = snap.get('rows', [])
            age = now.timestamp()-snap['fetched']
            if age > MAX_AGE:
                timestamp = snap['fetched']
                source = 'CACHED'
            else:
                timestamp = now.timestamp()
                source = snap['source'].upper()
        if not demo and 'live' in snap:
            live = snap['live']
            if live['status'] in ('notstarted','preparing'):
                return self.message(source, 'SANTA', 'PREPARING')
            last, upcoming = live['last'], live['upcoming']
            complete = live['status'] in ('stopped','finished','complete','completed')
        else:
            last, upcoming, complete = route_state(rows, timestamp)
        if last is None or (rows and last is rows[0] and timestamp < last['departure']):
            return self.message(source, 'SANTA', 'PREPARING')
        if complete and opts.get('show_complete', True):
            if int(now.timestamp())//seconds % 2 or last.get('gifts') is None or not opts.get('show_gifts', True):
                return self.message(source, 'MERRY', 'CHRISTMAS')
        screens = []
        if opts.get('show_location', True):
            screens.append(('LAST SEEN', last['city'], last['region']))
        if upcoming and opts.get('show_next', True):
            screens.append(('NEXT STOP', upcoming['city'], upcoming['region']))
        if last.get('gifts') is not None and opts.get('show_gifts', True):
            screens.append(('GIFTS', compact(last['gifts']), 'DELIVERED'))
        if opts.get('show_map', True) and 'lat' in last and 'lon' in last:
            screens.append(('MAP', '', ''))
        home = self.home_coordinates()
        if (home is None and opts.get('home_enabled', False) and opts.get('home_zip', '').strip()
                and any(opts.get(k, True) for k in ('show_distance','show_alerts','show_arrival'))):
            screens.append(('HOME ZIP', self.home_zip_status(), 'NO COORDS'))
        if home is not None and 'lat' in last and 'lon' in last:
            lat, lon = home
            km = distance(lat, lon, last)
            unit = opts.get('distance_unit', 'mi')
            if opts.get('show_distance', True):
                screens.append(('FROM HOME', str(round(km if unit == 'km' else km/1.609344)), unit.upper()))
            if opts.get('show_alerts', True) and km <= opts.get('proximity_km', 500):
                screens.append(('SANTA NEAR', 'HOME', 'LAST SEEN'))
            future = [row for row in (rows or ([upcoming] if upcoming else [])) if 'arrival' in row and 'lat' in row and 'lon' in row and row['arrival'] > timestamp and distance(lat, lon, row) <= opts.get('proximity_km', 500)]
            if future and source != 'CACHED' and opts.get('show_arrival', True):
                screens.append(('EST NEAR', clock_text(future[0]['arrival']-timestamp), 'HOME'))
        if not screens:
            return self.message(source, 'SANTA', 'TRACKER')
        header, middle, bottom = screens[int(now.timestamp())//seconds % len(screens)]
        if header == 'MAP':
            line(f, source, 0, GOLD)
            for y, x1, x2 in LAND:
                for x in range(x1, x2+1):
                    f.pixel(x, y+7, (20, 108, 58))
            x = round((last['lon']+180)/360*60)+1
            y = round((90-last['lat'])/180*14)+8
            for dx, dy in ((0,0),(-1,0),(1,0),(0,-1),(0,1)):
                f.pixel(x+dx,y+dy,RED)
            line(f, last['city'], 24, WHITE, elapsed)
            return f
        line(f, header, 0, RED, elapsed)
        if header == 'GIFTS':
            number_line(f, middle, 8, WHITE)
        else:
            line(f, middle, 8, WHITE, elapsed)
        line(f, bottom, 16, GREEN, elapsed)
        line(f, source, 24, GOLD)
        return f

    @staticmethod
    def message(a, b, c):
        f = Framebuffer(64, 32)
        line(f, a, 1, GOLD)
        line(f, b, 12, RED)
        line(f, c, 23, GREEN)
        return f

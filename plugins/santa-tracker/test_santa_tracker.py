import json
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import santa_tracker as santa


def date(day, hour=12):
    return datetime(2026,12,day,hour,tzinfo=timezone.utc)


def raw(year=2026):
    start = datetime(year,12,24,tzinfo=timezone.utc).timestamp()*1000
    return {'destinations': [
        {'arrival': 0, 'departure': start, 'city': 'North Pole', 'region': 'Arctic',
         'location': {'lat': 84, 'lng': 168}, 'presentsDelivered': 0},
        {'arrival': start+3600000, 'departure': start+3600000, 'city': 'Tōkyō',
         'region': 'Japan', 'location': {'lat': 35, 'lng': 139}, 'presentsDelivered': 1000000},
        {'arrival': start+86400000, 'departure': start+86400000, 'city': 'North Pole',
         'region': 'Arctic', 'location': {'lat': 84, 'lng': 168}, 'presentsDelivered': 6000000000}]}


class SantaTests(unittest.TestCase):
    def test_route_validates_year_and_shape(self):
        rows = santa.parse_route(raw(), 2026)
        self.assertEqual(len(rows), 3)
        self.assertEqual(santa.route_state(rows, date(24).timestamp())[0]['city'], 'Tōkyō')
        with self.assertRaises(ValueError):
            santa.parse_route(raw(2025), 2026)
        bad = raw()
        bad['destinations'][1]['location']['lat'] = 100
        with self.assertRaises(ValueError):
            santa.parse_route(bad, 2026)

    def test_allowlist(self):
        self.assertTrue(santa.allowed_url('https://www.noradsanta.org/route.json','norad'))
        self.assertFalse(santa.allowed_url('https://noradsanta.org.invalid/route.json','norad'))
        self.assertFalse(santa.allowed_url('http://noradsanta.org/route.json','norad'))
        self.assertFalse(santa.allowed_url('https://localhost/route.json','norad'))

    def test_render_offline_and_demo(self):
        screen = santa.SantaTrackerScreen()
        with patch.object(santa, 'fetch_route', side_effect=AssertionError('render fetched')):
            countdown = screen.render(date(7))
            waiting = screen.render(date(24))
            self.assertNotEqual(countdown.ppm(), waiting.ppm())
            screen.configure({'provider':'simulation','simulation_speed':0,'home_enabled':True,
                              'home_latitude':51.5,'show_alerts':True})
            frames = [screen.render(date(24).replace(minute=i)) for i in range(60)]
            self.assertGreater(len({frame.ppm() for frame in frames}), 2)
            self.assertTrue(all(len(frame.ppm())==6157 for frame in frames))

    def test_cache_source_and_staleness(self):
        screen = santa.SantaTrackerScreen()
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)/'cache.json'
            screen.configure_runtime({'timezone':'UTC', 'cache_path':str(cache)})
            rows = santa.parse_route(raw(), 2026)
            snap = dict(rows=rows, source='google', url=santa.GOOGLE, year=2026,
                        fetched=date(24).timestamp())
            cache.write_text(json.dumps(snap))
            self.assertIsNotNone(screen.snapshot(date(24)))
            screen.configure({'provider':'norad','google_fallback':False})
            self.assertIsNone(screen.snapshot(date(24)))
            screen.configure({'provider':'google'})
            self.assertIsNone(screen.snapshot(date(25, 13)))
            self.assertIsNotNone(screen.snapshot(date(24,13)))

    def test_distance(self):
        self.assertAlmostEqual(santa.distance(0,0,{'lat':0,'lon':0}),0)
        self.assertAlmostEqual(santa.distance(0,0,{'lat':0,'lon':1}),111.2,places=1)

    def test_schema_and_manifest(self):
        from universal_led.plugin_manifest import load_plugin_manifest
        from universal_led.plugin_settings_schema import load_settings_schema, validated_settings
        path = Path(__file__).parent
        manifest = load_plugin_manifest(path)
        settings = validated_settings(load_settings_schema(path), {})
        self.assertEqual(manifest.plugin_id,'santa-tracker')
        self.assertEqual(settings['override_day'],24)
        self.assertTrue(settings['override_enabled'])

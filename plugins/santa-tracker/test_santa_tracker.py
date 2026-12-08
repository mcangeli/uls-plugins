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

class NoradCZMLTests(unittest.TestCase):
    def setUp(self):
        self.start = '2026-12-24T11:00:00Z'
        self.stop = '2026-12-24T12:00:00Z'
        self.interval = self.start + '/' + self.stop
        self.now = santa.iso_stamp(self.start) + 1800
        self.root = [{'id':'document','document':[{'interval':self.interval, 'string':'sample.js'}]}]
        self.route = [{'id':'route','status':[{'interval':self.interval,'string':'flying'}],
                       'previous':[{'interval':self.interval,'string':'Tokyo, Japan'}],
                       'next':[{'interval':self.interval,'string':'Seoul, Korea'}],
                       'presents':[{'interval':self.interval,'epoch':self.start,'number':[0,0,3600,1000]}],
                       'remainingTime':[{'interval':self.interval,'epoch':self.start,'number':[0,3600,3600,0]}]},
                      {'id':'Santa','position':{'cartographicDegrees':[139,35,1000]}},
                      {'id':'1','name':'Seoul, Korea','position':{'cartographicDegrees':[127,37,0]}}]

    def test_official_index_selects_current_segment(self):
        def get(url, source):
            self.assertEqual(source,'norad')
            if url == santa.NORAD:
                return ('addRootCZMLData('+json.dumps(self.root)+');').encode()
            self.assertEqual(url,'https://route.noradsanta.org/sample.js')
            return ('addCZMLData('+json.dumps(self.route)+');').encode()
        snap = santa.fetch_norad(self.now, get)
        self.assertEqual(snap['last']['city'],'Tokyo')
        self.assertEqual(snap['last']['gifts'],500)
        self.assertEqual(snap['upcoming']['arrival'],self.now+1800)
        self.assertEqual(snap['last']['lat'],35)

    def test_jsonp_rejects_code(self):
        with self.assertRaises(ValueError):
            santa.jsonp(b'addCZMLData([]);alert(1)', 'addCZMLData')

    def test_prelaunch_and_complete(self):
        for status in ['notstarted','preparing','stopped']:
            route = [{'id':'route','status':[{'interval':self.interval,'string':status}]}]
            self.assertEqual(santa.parse_norad(route,self.now)['status'],status)

class HomeZipTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cache = Path(directory.name)/'tracker.json'
        self.screen = santa.SantaTrackerScreen()
        self.screen.configure_runtime({'timezone':'UTC', 'cache_path':str(self.cache)})
        self.screen.configure({'provider':'simulation','simulation_speed':0,'home_enabled':True,
                               'home_zip':'02108','home_latitude':1,'home_longitude':2})

    def test_zip_normalization(self):
        self.assertEqual(santa.normalize_zip(' 02108-1234 '), '02108')
        for bad in ['1234','123456','12345/path','12345-abc1','１２３４５','',None]:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                santa.normalize_zip(bad)

    def test_refresh_resolves_once_in_simulation(self):
        self.assertIsNone(self.screen.home_coordinates())
        with patch.object(santa,'lookup_zip',return_value=(42.36,-71.06)) as lookup:
            self.screen.refresh()
            self.screen.refresh()
            lookup.assert_called_once_with('02108')
        self.assertEqual(self.screen.home_coordinates(), (42.36,-71.06))
        with patch.object(santa,'lookup_zip',side_effect=AssertionError('network in render')):
            frames = [self.screen.render(date(7).replace(second=i)) for i in range(60)]
            self.assertTrue(all(len(frame.ppm())==6157 for frame in frames))

    def test_changed_invalid_or_disabled_zip_never_uses_previous_coords(self):
        with patch.object(santa,'lookup_zip',return_value=(42.36,-71.06)):
            self.screen.refresh_home()
        self.screen.settings['home_zip']='90210'
        self.assertIsNone(self.screen.home_coordinates())
        self.screen.settings['home_zip']='invalid'
        self.assertIsNone(self.screen.home_coordinates())
        self.assertEqual(self.screen.home_zip_status(),'CHECK ZIP')
        with patch.object(santa,'lookup_zip') as lookup:
            self.screen.refresh_home()
            lookup.assert_not_called()
        self.screen.settings['home_zip']=''
        self.assertEqual(self.screen.home_coordinates(),(1,2))
        self.screen.settings['home_enabled']=False
        self.assertIsNone(self.screen.home_coordinates())

    def test_retry_on_network_failure_is_bounded(self):
        with patch.object(santa,'lookup_zip',side_effect=OSError('offline')) as lookup:
            self.screen.refresh_home()
            self.screen.refresh_home()
            lookup.assert_called_once_with('02108')
        self.assertIsNone(self.screen.home_coordinates())
        self.assertEqual(self.screen.home_zip_status(),'RETRY')

    def test_no_network_when_disabled_or_manual(self):
        with patch.object(santa,'lookup_zip') as lookup:
            self.screen.settings['home_enabled']=False
            self.screen.refresh_home()
            self.screen.settings.update(home_enabled=True,home_zip='')
            self.screen.refresh_home()
            lookup.assert_not_called()

    def test_schema_preserves_old_coordinates(self):
        from universal_led.plugin_settings_schema import load_settings_schema, validated_settings
        values = validated_settings(load_settings_schema(Path(__file__).parent),
                                    {'home_enabled':True,'home_latitude':42,'home_longitude':-71})
        self.assertEqual(values['home_zip'],'')
        self.assertEqual(values['home_latitude'],42)
        self.assertEqual(values['home_longitude'],-71)

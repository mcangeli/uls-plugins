"""Offline deterministic tests for the Flight Tracker native ULS plugin."""
from datetime import datetime, timezone
from email.message import Message
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.error import HTTPError
import json
import unittest

from universal_led.display import Framebuffer
from universal_led.native_plugin_runtime import NativePluginSlot
from universal_led.plugin_settings_schema import load_settings_schema, validated_settings
from universal_led.plugin_settings_store import save_plugin_settings

import flight_tracker as ft

NOW = datetime(2026, 12, 9, 20, tzinfo=timezone.utc).timestamp()


def raw(key="aabbcc", **changes):
    return dict(hex=key, flight="DAL1848 ", r="N946DZ", t="B739",
                lat=33.65, lon=-84.43, alt_baro=35000, gs=450,
                track=89, seen=1, seen_pos=2) | changes


def payload(*rows, now=NOW):
    return dict(ac=list(rows), msg="No error", now=int(now*1000))


class ParserTests(unittest.TestCase):
    def test_icao_and_common_iata_match_exact(self):
        self.assertEqual(ft.identifier("dl 01848"), "DAL1848")
        self.assertEqual(ft.identifier("BAW49"), "BAW49")
        self.assertEqual(ft.identifier("B6 12"), "JBU12")
        self.assertEqual(ft.identifier("n946dz", "registration"), "N946DZ")
        for x in ("", "DL/123", "ZZ123", "DAL123456789"):
            with self.assertRaises(ValueError):
                ft.identifier(x)
        rows = ft.parse_aircraft(payload(raw(), raw("aabbcd", flight="DAL18480"),
                                        raw("aabbce", flight="DAL1848X")),
                                 NOW, target="DAL1848")
        self.assertEqual([r["key"] for r in rows], ["aabbcc"])
        self.assertEqual(ft.parse_aircraft(payload(raw()), NOW,
                         target="N946DZ", kind="registration")[0]["registration"], "N946DZ")

    def test_nearby_filters_ground_altitude_range_and_stale_positions(self):
        rows = ft.parse_aircraft(payload(
            raw(), raw("aabbcd", lat=35), raw("aabbce", alt_baro="ground"),
            raw("aabbcf", alt_baro=100), raw("aabbd0", seen_pos=90),
            raw("aabbd1", lat=None), raw("aabbd2", alt_baro=None),
            raw("aabbd3", gs=None, track=None)), NOW,
            center=(33.64, -84.43), radius=15)
        self.assertEqual({r["key"] for r in rows}, {"aabbcc", "aabbd3"})
        self.assertAlmostEqual(rows[0]["distance"], 0.6, places=1)
        self.assertIsNone(rows[1]["speed"])
        self.assertEqual(ft.parse_aircraft(payload(raw(alt_baro="ground")), NOW,
                                         target="DAL1848")[0]["ground"], True)

    def test_distance_and_coordinates(self):
        self.assertEqual(ft.coords("0", "0"), (0, 0))
        for a,b in (("", "0"), ("NaN","1"), ("91", "0"), ("0", "-181")):
            with self.assertRaises(ValueError):
                ft.coords(a,b)
        self.assertAlmostEqual(ft.distance_nm((0, 179.9),(0, -179.9)), 12, places=0)
        self.assertEqual(ft.zip_code("01234-5678"), "01234")
        with self.assertRaises(ValueError):
            ft.zip_code("abcde")

    def test_provider_errors_not_empty_airspace(self):
        self.assertEqual(ft.parse_aircraft(payload(), NOW), [])
        for data in ({}, {"ac": [], "msg": "Error", "now": int(NOW*1000)},
                     payload(raw(), now=NOW-1000), payload(raw(), now=NOW+1000)):
            with self.assertRaises(ValueError):
                ft.parse_aircraft(data, NOW)

    def test_deduplication_and_bounded_rows(self):
        rows = ft.parse_aircraft(payload(raw(seen_pos=10), raw(seen_pos=1)), NOW)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["observed"], NOW-1)
        data = payload(*(raw(f"{i:06x}") for i in range(100)))
        self.assertEqual(len(ft.parse_aircraft(data, NOW)), ft.MAX_ROWS)


class MapTests(unittest.TestCase):
    def test_radar_cardinal_directions_and_dateline(self):
        self.assertEqual(ft.radar_point((0,0),(0,0),15), (15,16))
        self.assertEqual(ft.radar_point((0,0),(.1,0),15), (15,11))
        self.assertEqual(ft.radar_point((0,0),(-.1,0),15), (15,21))
        self.assertEqual(ft.radar_point((0,0),(0,.1),15), (20,16))
        self.assertEqual(ft.radar_point((0,0),(0,-.1),15), (10,16))
        self.assertEqual(ft.radar_point((0,179.9),(0,-179.9),15), (25,16))
        self.assertIsNone(ft.radar_point((0,0),(0,1),15))

    def test_world_projection_and_mask_geometry(self):
        self.assertEqual(len(ft.WORLD_MAP),20)
        self.assertTrue(all(len(line)==64 and set(line)<=set("01") for line in ft.WORLD_MAP))
        self.assertEqual(ft.world_point((90,-180)), (0,6))
        self.assertEqual(ft.world_point((-90,180)), (63,25))
        self.assertEqual(ft.world_point((0,0)), (32,16))
        for position, land in [((40,-100),True), ((0,-130),False), ((-25,135),True)]:
            x,y = ft.world_point(position)
            self.assertEqual(ft.WORLD_MAP[y-ft.WORLD_TOP][x] == "1",land)

    def test_maps_never_clip_pixels_or_draw_predicted_positions(self):
        class StrictFrame(Framebuffer):
            def pixel(self, x, y, color):
                if not 0 <= x < self.width or not 0 <= y < self.height:
                    raise AssertionError((x,y))
                super().pixel(x,y,color)
        with patch.object(ft, "Framebuffer", StrictFrame):
            for lat,lon in ((90,180),(-90,-180),(0,0),(45,-179.99)):
                row = ft.parse_aircraft(payload(raw(lat=lat, lon=lon, flight="",r="ABCDEFGHIJKL")),NOW)[0]
                for stale in (False,True):
                    frame=ft.draw_world(row,stale)
                    x,y=ft.world_point((lat,lon))
                    self.assertEqual(frame.pixels[y][x],ft.WHITE)
            row = ft.parse_aircraft(payload(raw(lat=0,lon=.24,track=90)),NOW,center=(0,0),radius=15)[0]
            frame=ft.draw_radar([row],row,(0,0),15,NOW,60)
            x,y=ft.radar_point((0,0),(0,.24),15)
            self.assertEqual(frame.pixels[y][x],ft.GOLD)


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "flight-tracker.json"
        self.now = NOW
        self.calls = []
        self.sleeps = []

    def screen(self, settings, fetch, appearance="test:1", elapsed=0):
        screen = ft.FlightTrackerScreen(clock=lambda: self.now, fetch=fetch, sleeper=self.sleeps.append)
        screen.configure(settings)
        screen.configure_runtime(dict(cache_path=str(self.path), appearance=appearance, elapsed=elapsed))
        return screen

    def near_settings(self):
        return dict(mode="nearby", latitude="33.64", longitude="-84.43")

    def fake_fetch(self, url):
        self.calls.append(url)
        return payload(raw(), raw("aabbcd", flight="UAL25"), raw("aabbce", flight="AAL7"), now=self.now)

    def test_background_refresh_and_offline_render(self):
        screen = self.screen(self.near_settings(), self.fake_fetch)
        screen.refresh()
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(self.calls[0].endswith("/v3/lat/33.640000/lon/-84.430000/dist/15"))
        screen.refresh()
        self.assertEqual(len(self.calls), 1)
        with patch.object(screen, "fetch", side_effect=AssertionError("No networking in render")):
            frame = screen.render()
            self.assertEqual((frame.width, frame.height), (64,32))
        self.assertEqual(len(self.calls), 1)

    def test_slices_resume_between_worker_instances_and_appearances(self):
        settings = self.near_settings() | dict(show_map=False)
        first = self.screen(settings, self.fake_fetch)
        first.refresh()
        f1 = first.render()
        same = self.screen(settings, self.fake_fetch, elapsed=1).render()
        f2 = self.screen(settings, self.fake_fetch, elapsed=4).render()
        f3 = self.screen(settings, self.fake_fetch, appearance="test:2").render()
        f4 = self.screen(settings, self.fake_fetch, appearance="test:2", elapsed=4).render()
        self.assertEqual(f1.pixels, same.pixels)
        self.assertNotEqual(f1.pixels, f2.pixels)
        self.assertNotEqual(f2.pixels, f3.pixels)
        self.assertEqual(f1.pixels, f4.pixels)

    def test_followed_priority_then_nearby_fallback(self):
        settings = self.near_settings() | dict(mode="both", flight_identifier="DL1848")
        found = True
        def fetch(url):
            self.calls.append(url)
            if "/callsign/" in url:
                return payload(raw(), now=self.now) if found else payload(now=self.now)
            return payload(raw("aabbcd", flight="UAL25"), now=self.now)
        screen = self.screen(settings, fetch)
        screen.refresh()
        self.assertIn("/callsign/DAL1848", self.calls[0])
        self.assertEqual(self.sleeps, [1.1])
        tracked = ft.load(self.path)["entries"]["flight"]["rows"][0]
        self.assertEqual(screen.render().pixels, ft.draw_aircraft(tracked, "flight").pixels)
        found = False
        self.now += 30
        screen.refresh()
        local = ft.load(self.path)["entries"]["nearby"]["rows"][0]
        self.assertEqual(screen.render().pixels, ft.draw_aircraft(local, "nearby").pixels)

    def test_followed_position_page_same_aircraft_no_network(self):
        settings = dict(mode="flight", flight_identifier="DL1848")
        screen = self.screen(settings, self.fake_fetch)
        screen.refresh()
        row = ft.load(self.path)["entries"]["flight"]["rows"][0]
        self.assertAlmostEqual(row["lat"], 33.65)
        self.assertAlmostEqual(row["lon"], -84.43)
        self.assertEqual(screen.render().pixels, ft.draw_aircraft(row, "flight").pixels)
        pos = self.screen(settings, self.fake_fetch, elapsed=4).render()
        self.assertEqual(pos.pixels, ft.draw_aircraft(row, "flight", position=True).pixels)
        self.assertNotEqual(screen.render().pixels, pos.pixels)
        self.assertEqual(len(self.calls), 1)
        disabled = self.screen(settings | dict(show_position=False, show_map=False), self.fake_fetch, elapsed=4)
        self.assertEqual(disabled.render().pixels, ft.draw_aircraft(row, "flight").pixels)

    def test_nearby_map_highlights_same_aircraft_then_advances(self):
        settings = self.near_settings()
        screen = self.screen(settings, self.fake_fetch)
        screen.refresh()
        entry = ft.load(self.path)["entries"]["nearby"]
        self.assertEqual(entry["center"], [33.64, -84.43])
        rows = sorted(entry["rows"], key=lambda r: r["key"])
        first, second, third = rows

        def render(elapsed, appearance="test:1"):
            with patch.object(ft, "get_json", side_effect=AssertionError("Network during render")):
                return self.screen(settings, self.fake_fetch, appearance, elapsed).render().pixels

        self.assertEqual(render(0), ft.draw_aircraft(first, "nearby").pixels)
        self.assertEqual(render(4), ft.draw_radar(rows, first, (33.64,-84.43), 15, self.now, 60).pixels)
        self.assertEqual(render(5), render(4))
        self.assertEqual(render(8), ft.draw_aircraft(second, "nearby").pixels)
        self.assertEqual(render(12), ft.draw_radar(rows, second, (33.64,-84.43), 15, self.now, 60).pixels)
        self.assertEqual(render(0, "test:2"), ft.draw_aircraft(third, "nearby").pixels)
        self.assertEqual(len(self.calls), 1)

    def test_followed_world_map_and_short_appearance(self):
        settings = dict(mode="flight", flight_identifier="DL1848")
        screen = self.screen(settings, self.fake_fetch)
        screen.refresh()
        row = ft.load(self.path)["entries"]["flight"]["rows"][0]
        self.assertEqual(screen.render().pixels, ft.draw_aircraft(row, "flight").pixels)
        position = self.screen(settings, self.fake_fetch, elapsed=4).render()
        world = self.screen(settings, self.fake_fetch, elapsed=8).render()
        self.assertEqual(position.pixels, ft.draw_aircraft(row, "flight", position=True).pixels)
        self.assertEqual(world.pixels, ft.draw_world(row).pixels)
        short = self.screen(settings | dict(display_seconds=5), self.fake_fetch,
                            appearance="test:short", elapsed=4)
        self.assertEqual(short.render().pixels, ft.draw_world(row).pixels)
        no_position = self.screen(settings | dict(show_position=False), self.fake_fetch,
                                  appearance="test:no-position", elapsed=4)
        self.assertEqual(no_position.render().pixels, ft.draw_world(row).pixels)
        self.assertEqual(len(self.calls), 1)

    def test_v01_zip_cache_can_render_radar_without_geocoding(self):
        def fetch(url):
            if url.startswith(ft.ZIP_API):
                self.calls.append(url)
                return {"country abbreviation":"US", "post code":"01234",
                        "places":[{"latitude":"33.64","longitude":"-84.43"}]}
            return self.fake_fetch(url)
        settings = dict(mode="nearby", location_zip="01234")
        screen = self.screen(settings, fetch)
        screen.refresh()
        original = ft.load(self.path)
        entry = original["entries"]["nearby"]
        entry.pop("center")  # v0.1.0 snapshot format
        ft.save(self.path, original)
        rows = sorted(entry["rows"], key=lambda row: row["key"])
        screen.elapsed = 4
        with patch.object(screen, "fetch", side_effect=AssertionError("Network in render")):
            self.assertEqual(screen.render().pixels,
                             ft.draw_radar(rows, rows[0], (33.64,-84.43), 15, self.now,60).pixels)
        self.assertEqual(len(self.calls),2)

    def test_map_cache_stale_and_expires(self):
        screen = self.screen(self.near_settings(), self.fake_fetch)
        screen.refresh()
        self.now += 30
        screen.fetch = lambda url: (_ for _ in ()).throw(OSError("offline"))
        screen.refresh()
        screen.elapsed = 4
        rows = ft.load(self.path)["entries"]["nearby"]["rows"]
        selected = min(rows, key=lambda row: row["key"])
        self.assertEqual(screen.render().pixels,
                         ft.draw_radar(rows, selected, (33.64,-84.43), 15, self.now,60,True).pixels)
        self.now += 181
        self.assertEqual(screen.render().pixels, ft.message("OFFLINE", "NO FRESH DATA").pixels)

    def test_no_matching_flight_distinct_from_offline(self):
        screen = self.screen(dict(mode="flight", flight_identifier="DL123"),
                             lambda url: payload(now=self.now))
        screen.refresh()
        self.assertEqual(screen.render().pixels, ft.message("NOT SEEN", "DL123").pixels)
        self.now += 30
        screen.fetch = lambda url: (_ for _ in ()).throw(OSError("offline"))
        screen.refresh()
        self.assertEqual(screen.render().pixels, ft.message("OFFLINE", "NO FRESH DATA").pixels)

    def test_zip_lookup_cached_and_changes_invalidate_old_results(self):
        def fetch(url):
            if url.startswith(ft.ZIP_API):
                self.calls.append(url)
                return {"country abbreviation":"US", "post code":"01234",
                        "places":[{"latitude":"33.64","longitude":"-84.43"}]}
            return self.fake_fetch(url)
        settings = dict(mode="nearby", location_zip="01234-5678")
        screen = self.screen(settings, fetch)
        screen.refresh()
        self.now += 30
        screen.refresh()
        self.assertEqual(sum(url.startswith(ft.ZIP_API) for url in self.calls), 1)
        changed = self.screen(dict(mode="nearby", location_zip="99999"), fetch)
        self.assertEqual(changed.render().pixels, ft.message("LOADING", "WAIT FOR DATA").pixels)

    def test_failed_zip_retries_slowly_and_never_defaults_to_zero_zero(self):
        def fetch(url):
            self.calls.append(url)
            raise OSError("ZIP offline")
        screen = self.screen(dict(mode="nearby", location_zip="01234"), fetch)
        screen.refresh()
        self.now += 30
        screen.refresh()
        self.assertEqual(self.calls, [ft.ZIP_API + "01234"])
        self.assertEqual(screen.render().pixels, ft.message("CHECK LOC", "PLUGIN SETTINGS").pixels)

    def test_last_good_cached_then_expired(self):
        screen = self.screen(self.near_settings(), self.fake_fetch)
        screen.refresh()
        fresh = screen.render()
        self.now += 30
        screen.fetch = lambda url: (_ for _ in ()).throw(OSError("offline"))
        screen.refresh()
        cached = screen.render()
        self.assertEqual(fresh.pixels[:25], cached.pixels[:25])
        self.assertNotEqual(fresh.pixels[25:], cached.pixels[25:])
        self.now += 181
        self.assertEqual(screen.render().pixels, ft.message("OFFLINE", "NO FRESH DATA").pixels)

    def test_rate_limit_persists_across_workers(self):
        headers = Message()
        headers["Retry-After"] = "120"
        def fetch(url):
            self.calls.append(url)
            raise HTTPError(url, 429, "Too many requests", headers, None)
        settings = self.near_settings() | dict(mode="both", flight_identifier="DL1848")
        self.screen(settings, fetch).refresh()
        self.assertEqual(len(self.calls), 1)
        self.now += 30
        second = self.screen(settings, fetch)
        second.refresh()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(second.render().pixels, ft.message("RATE LIMIT", "RETRY LATER").pixels)
        self.now += 90
        second.refresh()
        self.assertEqual(len(self.calls), 2)

    def test_invalid_parameters_do_not_query_provider(self):
        cases = (dict(mode="nearby"), dict(mode="flight", flight_identifier="DL/123"),
                 dict(mode="nearby", latitude="100", longitude="0"))
        for settings in cases:
            self.screen(settings, self.fake_fetch).refresh()
        self.assertEqual(self.calls, [])

    def test_pixels_fit_for_long_registrations_and_extreme_metrics(self):
        class StrictFrame(Framebuffer):
            def pixel(self, x, y, color):
                if not 0 <= x < self.width or not 0 <= y < self.height:
                    raise AssertionError((x,y))
                super().pixel(x,y,color)
        with patch.object(ft, "Framebuffer", StrictFrame):
            for changes in (dict(), dict(flight="", r="ABCDEFGHIJKL", alt_baro=100000,
                                         gs=2000, track=360),
                            dict(flight="", r="G-KELS", alt_baro="ground", gs=None, track=None)):
                row = ft.parse_aircraft(payload(raw(**changes)), NOW)[0]
                for stale in (False, True):
                    ft.draw_aircraft(row, "flight", stale)
                    ft.draw_aircraft(row, "flight", stale, position=True)
            ft.message("NO FLIGHTS", "IN SEARCH AREA")

    def test_actual_native_worker_renders_radar_and_world_pages(self):
        import shutil
        import time
        root = Path(self.tmp.name) / "plugins"
        package = root / "flight-tracker"
        shutil.copytree(Path(__file__).resolve().parent, package,
                        ignore=shutil.ignore_patterns("__pycache__"))
        settings_dir = root.parent / "plugin-settings"
        cache_path = root.parent / "plugin-cache" / "flight-tracker.json"
        now = time.time()
        for settings, elapsed, channel in (
            (self.near_settings(), 4, "nearby"),
            (dict(mode="flight", flight_identifier="DL1848"), 8, "flight"),
        ):
            with self.subTest(channel=channel):
                save_plugin_settings(package, settings_dir, "flight-tracker", settings)
                screen = ft.FlightTrackerScreen(clock=lambda:now,
                    fetch=lambda url:payload(raw(),now=now))
                screen.configure(settings)
                screen.configure_runtime(dict(cache_path=str(cache_path),
                                               appearance="seed",elapsed=elapsed))
                screen.refresh()
                slot = NativePluginSlot("flight-tracker", root, timeout=5)
                frame = slot.scheduled_frame(elapsed, ("idle",1))
                row = ft.load(cache_path)["entries"][channel]["rows"][0]
                expected = (ft.draw_radar([row],row,(33.64,-84.43),15,now,60)
                            if channel=="nearby" else ft.draw_world(row))
                self.assertEqual(frame.pixels,expected.pixels)
                self.assertIsNone(slot.frame(live_games=True))

    def test_native_plugin_worker_and_settings_contract(self):
        import shutil
        root = Path(self.tmp.name) / "plugins"
        package = Path(__file__).resolve().parent
        shutil.copytree(package, root/"flight-tracker", ignore=shutil.ignore_patterns("__pycache__"))
        fields = load_settings_schema(root/"flight-tracker")
        defaults = validated_settings(fields, {})
        self.assertEqual(defaults["display_seconds"], 16)
        self.assertEqual(defaults["background_refresh_seconds"], 30)
        self.assertTrue(defaults["show_map"])
        save_plugin_settings(root/"flight-tracker", root.parent/"plugin-settings", "flight-tracker",
                             dict(mode="flight", flight_identifier="DL123"))
        slot = NativePluginSlot("flight-tracker", root, timeout=5)
        self.assertEqual(slot.scheduling(NOW), (True, False))
        frame = slot.scheduled_frame(0, ("idle",1))
        self.assertEqual((frame.width,frame.height), (64,32))
        self.assertIsNone(slot.frame(live_games=True))
        self.assertIsNone(slot.frame(selected=False))
        # Invalid location executes the real background worker without network.
        save_plugin_settings(root/"flight-tracker", root.parent/"plugin-settings", "flight-tracker", {})
        slot = NativePluginSlot("flight-tracker", root, timeout=5)
        self.assertEqual(slot.refresh(), 0)
        self.assertEqual(slot.frame().pixels, ft.message("CHECK LOC","PLUGIN SETTINGS").pixels)


if __name__ == "__main__":
    unittest.main()

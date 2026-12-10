"""Deterministic timer, 64x32 geometry and real ULS worker contract tests."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo
import unittest

from universal_led.display import Framebuffer
from universal_led.native_plugin_runtime import NativePluginSlot
from universal_led.plugin_settings_schema import load_settings_schema, validated_settings

from mlb_lockout_timer import (
    GOLD, GREEN, RED, WHITE, LOCKOUT_START, MLBLockoutTimerScreen,
    elapsed_parts, parse_end,
)


class TimerTests(unittest.TestCase):
    def test_official_start_has_exact_utc_offset(self):
        self.assertEqual(LOCKOUT_START, datetime(2026, 12, 2, 0, 1,
                         tzinfo=ZoneInfo("America/New_York")))

    def test_seconds_and_carry_boundaries(self):
        for offset, expected in [
            (-1, (0, 0, 0, 0)), (0, (0, 0, 0, 0)),
            (59, (0, 0, 0, 59)), (60, (0, 0, 1, 0)),
            (3600, (0, 1, 0, 0)), (86399, (0, 23, 59, 59)),
            (86400, (1, 0, 0, 0)), (7 * 86400 + 3661, (7, 1, 1, 1)),
        ]:
            with self.subTest(offset=offset):
                self.assertEqual(elapsed_parts(LOCKOUT_START + timedelta(seconds=offset)),
                                 (*expected, False))

    def test_equivalent_instants_and_dst(self):
        instant = datetime(2027, 3, 14, 12, tzinfo=timezone.utc)
        for tz in ("America/New_York", "America/Los_Angeles", "Europe/London", "Asia/Tokyo"):
            self.assertEqual(elapsed_parts(instant.astimezone(ZoneInfo(tz))), elapsed_parts(instant))

    def test_end_is_explicit_and_freezes_at_instant(self):
        end = parse_end("2026-12-10T12:01:00-05:00")
        self.assertEqual(end, parse_end("2026-12-10T17:01:00Z"))
        self.assertEqual(elapsed_parts(end - timedelta(seconds=1), end), (8, 11, 59, 59, False))
        self.assertEqual(elapsed_parts(end, end), (8, 12, 0, 0, True))
        self.assertEqual(elapsed_parts(end + timedelta(days=90), end), (8, 12, 0, 0, True))
        self.assertIsNone(parse_end(""))
        self.assertIsNone(parse_end("  "))

    def test_invalid_or_prestart_end(self):
        for value in ("2026-12-10", "2026-12-10T12:01:00", "not a date",
                      "2026-12-01T12:01:00Z", None):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    parse_end(value)


class ScreenTests(unittest.TestCase):
    def test_every_pixel_fits_even_for_very_long_durations(self):
        class StrictFrame(Framebuffer):
            def pixel(self, x, y, color):
                if not 0 <= x < self.width or not 0 <= y < self.height:
                    raise AssertionError(f"Clipped pixel at {x}, {y}")
                super().pixel(x, y, color)

        with patch("mlb_lockout_timer.Framebuffer", StrictFrame):
            for days in (0, 1, 7, 99, 365, 999, 1000, 99999, 999999):
                with self.subTest(days=days):
                    frame = MLBLockoutTimerScreen(lambda: LOCKOUT_START + timedelta(days=days)).render()
                    self.assertEqual((frame.width, frame.height), (64, 32))
                    self.assertTrue(any(RED in row for row in frame.pixels[:7]))
                    self.assertTrue(any(GOLD in row for row in frame.pixels[9:23]))
                    self.assertTrue(any(WHITE in row for row in frame.pixels[25:]))

    def test_clock_changes_only_the_time_row_between_seconds(self):
        before = LOCKOUT_START + timedelta(days=7, hours=3, seconds=1)
        screen = MLBLockoutTimerScreen(lambda: before)
        first = screen.render()
        screen.clock = lambda: before + timedelta(seconds=1)
        second = screen.render()
        self.assertEqual(first.pixels[:25], second.pixels[:25])
        self.assertNotEqual(first.pixels[25:], second.pixels[25:])

    def test_ended_screen_freezes_and_is_distinct(self):
        end = LOCKOUT_START + timedelta(days=8)
        screen = MLBLockoutTimerScreen(lambda: end)
        screen.configure({"lockout_ended_at": end.isoformat()})
        first = screen.render()
        self.assertTrue(any(GREEN in row for row in first.pixels[:7]))
        screen.clock = lambda: end + timedelta(days=1)
        self.assertEqual(first.pixels, screen.render().pixels)
        screen.configure({"lockout_ended_at": ""})
        self.assertNotEqual(first.pixels, screen.render().pixels)

    def test_invalid_setting_is_visible_and_can_recover(self):
        screen = MLBLockoutTimerScreen(lambda: LOCKOUT_START)
        normal = screen.render().pixels
        screen.configure({"lockout_ended_at": "bad"})
        self.assertNotEqual(normal, screen.render().pixels)
        screen.configure({})
        self.assertEqual(normal, screen.render().pixels)

    def test_schema_and_actual_subprocess(self):
        package = Path(__file__).resolve().parent
        fields = load_settings_schema(package)
        settings = validated_settings(fields, {})
        self.assertEqual(settings["display_seconds"], 12)
        self.assertEqual(settings["appearance_every_pages"], 1)
        self.assertEqual(settings["lockout_ended_at"], "")
        slot = NativePluginSlot("mlb-lockout-timer", package.parent, timeout=5)
        self.assertEqual(slot.display_seconds, 12)
        self.assertEqual(slot.scheduling(LOCKOUT_START.timestamp()), (True, False))
        frame = slot.scheduled_frame(0, ("idle", 1))
        self.assertEqual((frame.width, frame.height), (64, 32))
        self.assertTrue(any(RED in row for row in frame.pixels[:7]))
        self.assertIsNone(slot.frame(live_games=True))
        self.assertIsNone(slot.frame(selected=False))


if __name__ == "__main__":
    unittest.main()

"""The shared modules work on their own, as any app will use them."""

import unittest
from dataclasses import dataclass

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor

from tests import APP, settle
from mpc import serialports
from mpc.settings_base import SettingsBase
from mpc.style import BAD_COLOR, Hud, PillButton
from mpc.theme import THEMES, ThemeManager, dark_palette, is_dark, scheme_from_settings


@dataclass
class DemoSettings(SettingsBase):
    APP = "mp-common-test"
    host: str = "localhost"
    port: int = 4532
    on_top: bool = False
    ratio: float = 1.5


class SettingsTests(unittest.TestCase):
    def setUp(self):
        q = DemoSettings.qsettings()
        q.clear()
        q.sync()

    def test_defaults_when_nothing_saved(self):
        self.assertEqual(DemoSettings.load(), DemoSettings())

    def test_round_trip(self):
        DemoSettings(host="shack", port=4999, on_top=True, ratio=2.25).save()
        self.assertEqual(DemoSettings.load(), DemoSettings("shack", 4999, True, 2.25))

    def test_bool_spellings_and_bad_values(self):
        q = DemoSettings.qsettings()
        q.setValue("on_top", "yes")
        q.setValue("port", "not a number")
        q.sync()
        s = DemoSettings.load()
        self.assertIs(s.on_top, True)
        self.assertEqual(s.port, 4532)            # bad value: default kept

    def test_app_is_not_a_field(self):
        self.assertNotIn("APP", DemoSettings.__dataclass_fields__)

    def test_app_must_be_set(self):
        @dataclass
        class NoName(SettingsBase):
            x: int = 1
        with self.assertRaises(TypeError):
            NoName.load()


class PillButtonTests(unittest.TestCase):
    def test_compact_is_smaller(self):
        b = PillButton("USB")
        full = b.sizeHint()
        b.set_compact(True)
        small = b.sizeHint()
        self.assertLess(small.height(), full.height())
        self.assertLessEqual(small.width(), full.width())

    def test_cursor_follows_enabled(self):
        b = PillButton("ATU")
        b.setEnabled(False)
        self.assertEqual(b.cursor().shape(), Qt.CursorShape.ArrowCursor)
        b.setEnabled(True)
        self.assertEqual(b.cursor().shape(), Qt.CursorShape.PointingHandCursor)

    def test_highlight_paints(self):
        b = PillButton("Alarm")
        b.set_highlight(BAD_COLOR)
        b.resize(b.sizeHint())
        self.assertFalse(b.grab().isNull())


class HudTests(unittest.TestCase):
    def test_warning_dot_and_tooltip(self):
        h = Hud([("fwd", "Forward", 1.0)])
        h.set_status(QColor("green"), "Connected")
        h.set_show_dot(True)
        plain = h.sizeHint().width()
        h.set_warning("Red dot: something is off")
        self.assertIn("something is off", h.toolTip())
        self.assertEqual(h.sizeHint().width(), plain)    # room is kept, layout doesn't jump
        h.set_warning("")
        self.assertEqual(h.toolTip(), "Connected")

    def test_warning_tip_only_with_dot(self):
        h = Hud([("fwd", "Forward", 1.0)])
        h.set_status(QColor("green"), "Connected")
        h.set_warning("Red dot: x")
        self.assertEqual(h.toolTip(), "Connected")


class ThemeTests(unittest.TestCase):
    def test_menu_order(self):
        self.assertEqual([k for k, _ in THEMES], ["system", "light", "dark"])

    def test_dark_palette_is_dark(self):
        self.assertTrue(is_dark(dark_palette()))

    def test_scheme_detection(self):
        self.assertEqual(scheme_from_settings(1, "prefer-light", "Adwaita"), "dark")
        self.assertEqual(scheme_from_settings(0, "default", "Mint-Y-Dark-Aqua"), "dark")
        self.assertIsNone(scheme_from_settings(None, None, None))

    def test_switching(self):
        t = ThemeManager(APP)
        t.set_mode("dark")
        settle()
        self.assertTrue(is_dark(APP.palette()))
        t.set_mode("light")
        settle()
        self.assertFalse(is_dark(APP.palette()))


class SerialPortTests(unittest.TestCase):
    def test_lists_without_error(self):
        for p in serialports.list_serial_ports():
            self.assertTrue(p.device.startswith("/dev/"))


if __name__ == "__main__":
    unittest.main()

"""The shared modules work on their own, as any app will use them."""

import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QTextBrowser, QWidget
from PyQt6 import sip

from tests import APP, settle
from mpc import serialports
from mpc.helpmenu import about_html, show_user_guide
from mpc import settings_base
from mpc.settings_base import SettingsBase, check_profile, set_profile, with_profile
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


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(set_profile, "")
        for name in ("", "ft991"):
            set_profile(name)
            q = DemoSettings.qsettings()
            q.clear()
            q.sync()
        set_profile("")

    def test_a_profile_keeps_its_own_settings(self):
        DemoSettings(host="main-shack").save()
        set_profile("ft991")
        self.assertEqual(DemoSettings.load().host, "localhost")    # starts from the defaults
        DemoSettings(host="ft991-pi").save()
        self.assertTrue(DemoSettings.qsettings().fileName().endswith(
            "/mp-common-test/mp-common-test-ft991.conf"))
        set_profile("")
        self.assertEqual(DemoSettings.load().host, "main-shack")
        set_profile("ft991")
        self.assertEqual(DemoSettings.load().host, "ft991-pi")

    def test_data_files_and_titles(self):
        plain = DemoSettings.data_file("heard.json")
        self.assertEqual(plain.name, "heard.json")
        self.assertEqual(plain.parent.name, "mp-common-test")
        self.assertEqual(with_profile("MP Demo — K3"), "MP Demo — K3")
        set_profile("ft991")
        self.assertEqual(DemoSettings.data_file("heard.json"), plain.with_name("heard-ft991.json"))
        self.assertEqual(with_profile("MP Demo — K3"), "MP Demo — K3 [ft991]")
        self.assertEqual(settings_base.profile_suffix(), "-ft991")

    def test_names(self):
        for good in ("ft991", "K3-remote", "shack_2", "v1.0"):
            self.assertEqual(check_profile(good), good)
        for bad in ("", "-x", "../etc", "a b", "x" * 33, "ü"):
            with self.assertRaises(ValueError, msg=bad):
                check_profile(bad)
        set_profile(None)
        self.assertEqual(settings_base.profile(), "")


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

    def test_title_bar_follows_a_replaced_window(self):
        """Turning on stays-on-top re-shows the window, and on X11 Qt gives it a new X
        window after the Show event: the title bar is marked again once that's done,
        through the QWindow's id (QWidget.winId() keeps the old one)."""
        class FakeX11:
            def __init__(self):
                self.calls = []

            def set_dark(self, wid, dark):
                self.calls.append((wid, dark))

        t = ThemeManager(APP)
        t._x11 = FakeX11()
        APP.installEventFilter(t)
        try:
            t.set_mode("dark")
            w = QWidget()
            w.show()
            settle()
            t._x11.calls.clear()
            w.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
            w.show()
            self.assertEqual(len(t._x11.calls), 1)          # at the Show event
            settle()
            self.assertEqual(t._x11.calls[-1], (int(w.windowHandle().winId()), True))
            self.assertEqual(len(t._x11.calls), 2)          # and again just after
            w.hide()
            w.show()
            sip.delete(w)                   # gone before the second marking: skipped
            settle()
            self.assertEqual(len(t._x11.calls), 3)
        finally:
            APP.removeEventFilter(t)
            t.set_mode("light")


class SerialPortTests(unittest.TestCase):
    def test_lists_without_error(self):
        for p in serialports.list_serial_ports():
            self.assertTrue(p.device.startswith("/dev/"))



class HelpMenuTests(unittest.TestCase):
    def test_about_follows_the_template(self):
        html = about_html("MP Demo", "1.2.3", "Does a thing.", "Steve Meuse, N1JFU",
                          "https://github.com/stevemeuse/mp-demo", ["Hamlib: 4.5.5"], ["Maps: NASA."])
        order = ["<h3>MP Demo 1.2.3</h3>", "Meat Proxy", "Does a thing.", "By Steve Meuse, N1JFU",
                 'href="https://github.com/stevemeuse/mp-demo"', "/issues", "<p>Hamlib: 4.5.5</p>",
                 "GPL v3 or later.<br>Maps: NASA.</p>"]
        at = [html.index(part) for part in order]
        self.assertEqual(at, sorted(at))

    def test_user_guide_window_is_reused(self):
        with tempfile.TemporaryDirectory() as d:
            guide = Path(d) / "USER_GUIDE.md"
            guide.write_text("# Guide\n\nHello **there**.\n")
            parent = QWidget()
            first = show_user_guide(parent, guide, "Guide")
            self.assertIn("Hello", first.findChild(QTextBrowser).toPlainText())
            self.assertIs(show_user_guide(parent, guide, "Guide"), first)
            first.close()
            self.assertIsNot(show_user_guide(parent, guide, "Guide"), first)

    def test_missing_guide_says_so(self):
        parent = QWidget()                 # kept alive: Qt deletes the dialog with its parent
        dlg = show_user_guide(parent, Path("/nonexistent/USER_GUIDE.md"), "Guide")
        self.assertIn("not found", dlg.findChild(QTextBrowser).toPlainText())


if __name__ == "__main__":
    unittest.main()

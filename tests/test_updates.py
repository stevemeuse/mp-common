"""updates.py: version comparison, choosing the download, and what the user sees."""

import json
import time
import unittest
from dataclasses import dataclass
from unittest import mock

from PyQt6.QtWidgets import QMessageBox, QWidget

from tests import settle
from mpc import updates
from mpc.settings_base import SettingsBase
from mpc.updates import (Release, UpdateDialog, Updates, api_url, download_url, install_kind,
                         is_newer, parse_release, parse_version)


@dataclass
class UpdSettings(SettingsBase):
    APP = "mp-common-test-updates"
    check_updates: bool = True
    skipped_version: str = ""
    last_update_check: int = 0


ASSETS = {
    "mp-demo-1.3.0-1.fc45.noarch.rpm": "https://x/rpm",
    "mp-demo-1.3.0-macos-arm64.dmg": "https://x/dmg",
    "mp-demo-1.3.0-windows.zip": "https://x/zip",
    "mp-demo_1.3.0_all.deb": "https://x/deb",
}
RELEASE = Release("1.3.0", "- New thing", "https://github.com/stevemeuse/mp-demo/releases/tag/v1.3.0",
                  ASSETS)


class VersionTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_version("v1.12.1"), (1, 12, 1))
        self.assertEqual(parse_version("0.0.14"), (0, 0, 14))
        self.assertIsNone(parse_version("v1.2.3-rc1"))
        self.assertIsNone(parse_version("nightly"))

    def test_newer(self):
        self.assertTrue(is_newer("1.12.1", "1.9.9"))         # numbers, not strings
        self.assertTrue(is_newer("v0.0.15", "0.0.14"))
        self.assertFalse(is_newer("1.2.0", "1.2"))            # same version
        self.assertTrue(is_newer("1.2.1", "1.2"))
        self.assertFalse(is_newer("1.2.3", "1.2.3"))
        self.assertFalse(is_newer("1.2.2", "1.2.3"))
        self.assertFalse(is_newer("junk", "1.0.0"))

    def test_api_url(self):
        self.assertEqual(api_url("https://github.com/stevemeuse/mp-rig-display"),
                         "https://api.github.com/repos/stevemeuse/mp-rig-display/releases/latest")
        self.assertEqual(api_url("https://github.com/stevemeuse/mp-chat/"),
                         "https://api.github.com/repos/stevemeuse/mp-chat/releases/latest")
        with self.assertRaises(ValueError):
            api_url("https://example.com/mp-chat")


class ReleaseTests(unittest.TestCase):
    def test_parse_release(self):
        doc = {"tag_name": "v1.3.0", "body": "- New thing", "html_url": RELEASE.page,
               "assets": [{"name": n, "browser_download_url": u} for n, u in ASSETS.items()]}
        self.assertEqual(parse_release(json.dumps(doc).encode()), RELEASE)

    def test_not_a_release(self):
        self.assertIsNone(parse_release(b"<html>"))
        self.assertIsNone(parse_release(b'{"message": "Not Found"}'))
        self.assertIsNone(parse_release(b'{"tag_name": "latest"}'))

    def test_install_kind(self):
        self.assertEqual(install_kind(frozen=True, system="win32", app="mp-demo"), "windows")
        self.assertEqual(install_kind(frozen=True, system="darwin", machine="arm64"), "macos")
        self.assertEqual(install_kind(frozen=True, system="darwin", machine="x86_64"), "source")
        self.assertEqual(install_kind("/home/me/mp-demo/demo/updates.py", frozen=False,
                                      system="linux", app="mp-demo"), "source")
        self.assertEqual(install_kind("/usr/local/share/mp-demo/demo/updates.py", frozen=False,
                                      system="linux", app="mp-demo"), "source")
        packaged = install_kind("/usr/share/mp-demo/demo/updates.py", frozen=False, system="linux",
                                app="mp-demo")
        self.assertEqual(packaged, "rpm")                 # no dpkg record for mp-demo here

    def test_download_url(self):
        for kind, url in [("deb", "https://x/deb"), ("rpm", "https://x/rpm"),
                          ("windows", "https://x/zip"), ("macos", "https://x/dmg"),
                          ("source", RELEASE.page)]:
            self.assertEqual(download_url(RELEASE, kind), url, kind)
        bare = Release("1.3.0", "", RELEASE.page, {})
        self.assertEqual(download_url(bare, "deb"), RELEASE.page)   # file missing: the page


class UpdatesTests(unittest.TestCase):
    def setUp(self):
        q = UpdSettings.qsettings()
        q.clear()
        q.sync()
        self.settings = UpdSettings()
        self.window = QWidget()
        self.up = Updates(self.window, lambda: self.settings, "MP Demo", "1.2.0",
                          "https://github.com/stevemeuse/mp-demo")
        self.up.check = mock.Mock()          # never touch the network
        self.boxes = mock.patch.multiple(QMessageBox, information=mock.DEFAULT, warning=mock.DEFAULT)
        self.box = self.boxes.start()
        self.addCleanup(self.boxes.stop)

    def tearDown(self):
        if self.up.dialog is not None:
            self.up.dialog.close()
        settle()

    def test_due_once_a_day(self):
        now = time.time()
        self.assertTrue(self.up.due(now))                      # never checked
        self.settings.last_update_check = int(now) - 3600
        self.assertFalse(self.up.due(now))
        self.settings.last_update_check = int(now) - updates.DAY - 1
        self.assertTrue(self.up.due(now))
        self.settings.check_updates = False
        self.assertFalse(self.up.due(now))

    def test_automatic_check_records_the_time(self):
        self.up._automatic()
        self.up.check.assert_called_once_with(manual=False)
        self.assertGreater(UpdSettings.load().last_update_check, 0)
        self.up._automatic()                                    # not again today
        self.assertEqual(self.up.check.call_count, 1)

    def test_start_twice_is_once(self):
        self.up.start()
        self.up.start()
        self.assertTrue(self.up.timer.isActive())
        self.up.timer.stop()

    def test_newer_release_is_offered(self):
        self.up.handle(RELEASE)
        self.assertIsInstance(self.up.dialog, UpdateDialog)
        self.assertIn("1.3.0", self.up.dialog.windowTitle() + self.up.dialog.findChild(
            updates.QLabel).text())

    def test_download_opens_the_file(self):
        self.up.kind = "deb"
        self.up.handle(RELEASE)
        with mock.patch.object(updates.QDesktopServices, "openUrl") as open_url:
            self.up.dialog.download_button.click()
        open_url.assert_called_once()
        self.assertEqual(open_url.call_args[0][0].toString(), "https://x/deb")
        self.assertIsNone(self.up.dialog)

    def test_skip_is_remembered(self):
        self.up.handle(RELEASE)
        self.up.dialog.skip_button.click()
        self.assertEqual(self.settings.skipped_version, "1.3.0")
        self.assertEqual(UpdSettings.load().skipped_version, "1.3.0")
        self.up.handle(RELEASE)                                 # automatic: stays quiet
        self.assertIsNone(self.up.dialog)
        self.up.manual = True                                   # asked for: shown anyway
        self.up.handle(RELEASE)
        self.assertIsNotNone(self.up.dialog)

    def test_later_asks_again(self):
        self.up.handle(RELEASE)
        self.up.dialog.later_button.click()
        self.assertEqual(self.settings.skipped_version, "")
        self.up.handle(RELEASE)
        self.assertIsNotNone(self.up.dialog)

    def test_up_to_date(self):
        same = Release("1.2.0", "", RELEASE.page, ASSETS)
        self.up.handle(same)                                    # automatic: silent
        self.assertIsNone(self.up.dialog)
        self.box["information"].assert_not_called()
        self.up.manual = True
        self.up.handle(same)
        self.assertIn("latest version", self.box["information"].call_args[0][2])

    def test_failure_is_silent_unless_asked(self):
        self.up.handle(None, "no network")
        self.box["warning"].assert_not_called()
        self.up.manual = True
        self.up.handle(None, "no network")
        self.assertIn("no network", self.box["warning"].call_args[0][2])


if __name__ == "__main__":
    unittest.main()

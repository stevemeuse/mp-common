"""bump.py: every version location, the changelogs, and refusing bad input."""

import re
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import bump  # noqa: E402

MAINT = "Steve Meuse (N1JFU) <stevemeuse@users.noreply.github.com>"
FILES = {
    "demo_app/__init__.py": '"""Demo."""\n\n__version__ = "0.1.9"\n',
    "mp-demo.spec": "Name: mp-demo\nVersion:        0.1.9\nRelease: 1\n\n%changelog\n"
                    f"* Tue Dec 15 2026 {MAINT} - 0.1.9-1\n- Old change.\n",
    "debian/changelog": "mp-demo (0.1.9) unstable; urgency=medium\n\n  * Old change.\n\n"
                        f" -- {MAINT}  Tue, 15 Dec 2026 10:00:00 -0500\n",
    "data/mp-demo.metainfo.xml": ('<component>\n  <releases>\n'
                                  '    <release version="0.1.9" date="2026-12-15"/>\n'
                                  "  </releases>\n</component>\n"),
    "data/mp-demo.1": '.TH MP-DEMO 1 "November 2026" "mp-demo 0.1.9" "User Commands"\n.SH NAME\n',
    "data/mp-demod.8": '.TH MP-DEMOD 8 "November 2026" "mp-demo 0.1.9" "System Administration"\n',
}
NOW = datetime(2026, 12, 16, 16, 30, tzinfo=timezone.utc)


class BumpTests(unittest.TestCase):
    def setUp(self):
        self.app = Path(tempfile.mkdtemp(prefix="mp-bump-"))
        self.addCleanup(shutil.rmtree, self.app, True)
        for rel, text in FILES.items():
            (self.app / rel).parent.mkdir(parents=True, exist_ok=True)
            (self.app / rel).write_text(text)

    def apply(self, version="0.2.0",
              notes=("New View > Theme: System, Light or Dark.", "Fixed <things> & stuff.")):
        for path, text in bump.plan(self.app, "demo_app", version, list(notes), NOW).items():
            path.write_text(text)

    def read(self, rel):
        return (self.app / rel).read_text()

    def test_every_location_agrees_as_ci_checks_it(self):
        self.apply()
        app = re.search(r'^__version__ = "(.*)"', self.read("demo_app/__init__.py"), re.M).group(1)
        spec = re.search(r"^Version: *(\S+)", self.read("mp-demo.spec"), re.M).group(1)
        deb = re.match(r"[^(]*\(([^)-]*)", self.read("debian/changelog")).group(1)
        meta = re.search(r'<release version="([^"]*)"', self.read("data/mp-demo.metainfo.xml")).group(1)
        man1 = re.search(r"mp-demo ([0-9.]+)", self.read("data/mp-demo.1").splitlines()[0]).group(1)
        man8 = re.search(r"mp-demo ([0-9.]+)", self.read("data/mp-demod.8").splitlines()[0]).group(1)
        self.assertEqual({app, spec, deb, meta, man1, man8}, {"0.2.0"})

    def test_changelog_entries(self):
        self.apply()
        deb = self.read("debian/changelog")
        self.assertTrue(deb.startswith("mp-demo (0.2.0) unstable; urgency=medium\n\n  * New View > Theme"))
        self.assertIn(f" -- {MAINT}  Wed, 16 Dec 2026 16:30:00 +0000\n\nmp-demo (0.1.9)", deb)
        spec = self.read("mp-demo.spec")
        self.assertIn(f"%changelog\n* Wed Dec 16 2026 {MAINT} - 0.2.0-1\n- New View > Theme", spec)
        self.assertIn("- Fixed <things> & stuff.\n\n* Tue Dec 15", spec)
        meta = self.read("data/mp-demo.metainfo.xml")
        self.assertIn('<release version="0.2.0" date="2026-12-16">', meta)
        self.assertIn("<li>Fixed &lt;things&gt; &amp; stuff.</li>", meta)
        man = self.read("data/mp-demo.1")
        self.assertTrue(man.startswith('.TH MP-DEMO 1 "December 2026" "mp-demo 0.2.0"'))

    def test_long_notes_wrap_in_debian_changelog(self):
        self.apply(notes=["word " * 40])
        entry = self.read("debian/changelog").split("\n\n")[1].splitlines()     # the bullet
        self.assertGreater(len(entry), 1)
        self.assertTrue(all(len(ln) <= 76 for ln in entry))
        self.assertTrue(entry[0].startswith("  * word") and entry[1].startswith("    word"))

    def test_refusals_write_nothing(self):
        before = {rel: self.read(rel) for rel in FILES}
        for version, notes in (("0.1.9", ["x"]), ("0.1.8", ["x"]), ("1.0", ["x"]), ("0.2.0", [])):
            with self.subTest(version=version, notes=notes), self.assertRaises(SystemExit):
                bump.plan(self.app, "demo_app", version, notes, NOW)
        self.assertEqual({rel: self.read(rel) for rel in FILES}, before)

    def test_refuses_an_older_date_than_the_last_entry(self):
        with self.assertRaises(SystemExit):
            earlier = datetime(2026, 12, 15, 14, 0, tzinfo=timezone.utc)
            bump.plan(self.app, "demo_app", "0.2.0", ["x"], earlier)


if __name__ == "__main__":
    unittest.main()

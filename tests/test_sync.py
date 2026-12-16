"""sync.py: copying into an app, the headers, --check, and the vendored test."""

import io
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import sync  # noqa: E402


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.app = Path(tempfile.mkdtemp(prefix="mp-app-"))
        self.addCleanup(shutil.rmtree, self.app, True)
        (self.app / "demo_app").mkdir()
        (self.app / "demo_app" / "__init__.py").write_text('__version__ = "0"\n')
        (self.app / "tests").mkdir()
        (self.app / "tests" / "__init__.py").write_text("")

    def run_sync(self, *args) -> tuple[int, str]:
        out = io.StringIO()
        with redirect_stdout(out):
            code = sync.main([*args])
        return code, out.getvalue()

    def app_tests(self) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, "-m", "unittest", "tests.test_vendored"],
                              cwd=self.app, capture_output=True, text=True)

    def test_first_sync_names_modules_later_ones_dont(self):
        code, out = self.run_sync(str(self.app), "demo_app", "theme", "style.py")
        self.assertEqual(code, 0)
        for rel in ("demo_app/theme.py", "demo_app/style.py", "docs/MP-STYLE.md", "ruff.toml",
                    "tests/test_vendored.py"):
            self.assertIn(f"added: {rel}", out)
        self.assertFalse((self.app / "demo_app" / "serialports.py").exists())
        code, out = self.run_sync(str(self.app), "demo_app")
        self.assertIn("up to date", out)

    def test_headers(self):
        self.run_sync(str(self.app), "demo_app", "style")
        first = (self.app / "demo_app" / "style.py").read_text().splitlines()[0]
        self.assertRegex(first, r"^# Vendored from mp-common \S+ \(sha256 [0-9a-f]{16}\): edit it there")
        md = (self.app / "docs" / "MP-STYLE.md").read_text().splitlines()[0]
        self.assertTrue(md.startswith("<!-- Vendored from mp-common") and md.endswith("-->"))
        body = (self.app / "demo_app" / "style.py").read_text().partition("\n")[2]
        self.assertEqual(body, (HERE / "common" / "style.py").read_text())

    def test_naming_a_new_module_still_refreshes_the_others(self):
        self.run_sync(str(self.app), "demo_app", "style")
        p = self.app / "demo_app" / "style.py"
        p.write_text(p.read_text().replace("Enumerate", "x") + "# old copy\n")
        code, out = self.run_sync(str(self.app), "demo_app", "theme")
        self.assertIn("added: demo_app/theme.py", out)
        self.assertIn("updated: demo_app/style.py", out)
        self.assertNotIn("old copy", p.read_text())

    def test_check_reports_and_fails(self):
        self.run_sync(str(self.app), "demo_app", "theme")
        code, _ = self.run_sync("--check", str(self.app), "demo_app")
        self.assertEqual(code, 0)
        p = self.app / "demo_app" / "theme.py"
        p.write_text(p.read_text() + "# local change\n")
        code, out = self.run_sync("--check", str(self.app), "demo_app")
        self.assertEqual(code, 1)
        self.assertIn("differs: demo_app/theme.py", out)
        self.assertIn("local change", p.read_text())       # --check writes nothing

    def test_vendored_test_catches_an_edited_ruff_toml(self):
        self.run_sync(str(self.app), "demo_app", "style")
        p = self.app / "ruff.toml"
        p.write_text(p.read_text().replace("110", "200"))
        r = self.app_tests()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("ruff.toml was edited here", r.stderr)

    def test_vendored_test_catches_an_edit(self):
        self.run_sync(str(self.app), "demo_app", "style", "serialports")
        r = self.app_tests()
        self.assertEqual(r.returncode, 0, r.stderr)
        p = self.app / "demo_app" / "serialports.py"
        p.write_text(p.read_text().replace("Enumerate", "List"))
        r = self.app_tests()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("serialports.py was edited here", r.stderr)

    def test_unknown_module(self):
        with self.assertRaises(SystemExit):
            self.run_sync(str(self.app), "demo_app", "nonesuch")


if __name__ == "__main__":
    unittest.main()

"""Offscreen Qt, a throwaway config folder, and common/ importable as one package.

common/'s modules use relative imports (theme.py imports .style), as they do once
vendored into an app, so the tests put them into a temporary package ``mpc``.
"""

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="mp-common-test-")
atexit.register(shutil.rmtree, os.environ["XDG_CONFIG_HOME"], True)

_PKG_ROOT = Path(tempfile.mkdtemp(prefix="mp-common-pkg-"))
atexit.register(shutil.rmtree, _PKG_ROOT, True)
_pkg = _PKG_ROOT / "mpc"
_pkg.mkdir()
(_pkg / "__init__.py").write_text("")
for _src in (Path(__file__).resolve().parent.parent / "common").glob("*.py"):
    shutil.copy(_src, _pkg / _src.name)
sys.path.insert(0, str(_PKG_ROOT))

from PyQt6.QtWidgets import QApplication  # noqa: E402

APP = QApplication.instance() or QApplication([])


def settle(rounds: int = 5) -> None:
    for _ in range(rounds):
        APP.processEvents()

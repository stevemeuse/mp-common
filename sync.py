#!/usr/bin/env python3
"""Copy mp-common's shared files into an MP app, or check that the app's copies are current.

    python3 ../mp-common/sync.py APP_DIR PACKAGE [MODULE ...]
    python3 ../mp-common/sync.py --check APP_DIR PACKAGE

MODULEs are names from common/ (theme, style, serialports, settings_base, ...) to add.
The modules the app already vendors are always refreshed, so a module is named once, the
first time, and later syncs need no names. Every sync also refreshes docs/MP-STYLE.md, ruff.toml and
tests/test_vendored.py.

Each copy starts with a header giving mp-common's version and a hash of the rest of the
file. The app's tests/test_vendored.py checks the hash, so a copy edited in place fails
the app's own tests (and CI) without needing mp-common; --check compares the copies with
this mp-common, to see whether a sync is due.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
COMMON = HERE / "common"
HEADER = re.compile(r"^(?:# |<!-- )Vendored from mp-common (\S+) \(sha256 ([0-9a-f]{16})\)")


def version() -> str:
    return (HERE / "VERSION").read_text().strip()


def digest(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


def vendored(body: str, markdown: bool = False) -> str:
    """The file as it goes into an app: header line, then the body unchanged."""
    note = (f"Vendored from mp-common {version()} (sha256 {digest(body)}): "
            "edit it there, then run `make sync-common`.")
    return (f"<!-- {note} -->\n" if markdown else f"# {note}\n") + body


def is_vendored(path: Path) -> bool:
    try:
        with path.open(encoding="utf-8") as f:
            return bool(HEADER.match(f.readline()))
    except OSError:
        return False


def plan(app: Path, package: str, modules: list[str]) -> dict[Path, str]:
    """{destination: wanted text} for this app."""
    pkg = app / package
    if not pkg.is_dir():
        sys.exit(f"{pkg} is not a directory")
    have = [p.stem for p in sorted(pkg.glob("*.py")) if is_vendored(p)]
    names = have + [n for n in (m.removesuffix(".py") for m in modules) if n not in have]
    known = {p.stem for p in COMMON.glob("*.py")}
    unknown = sorted(set(names) - known)
    if unknown:
        sys.exit(f"not in mp-common: {', '.join(unknown)} (have: {', '.join(sorted(known))})")
    out = {pkg / f"{n}.py": vendored((COMMON / f"{n}.py").read_text(encoding="utf-8"))
           for n in names}
    out[app / "docs" / "MP-STYLE.md"] = vendored((HERE / "MP-STYLE.md").read_text(encoding="utf-8"),
                                                 markdown=True)
    out[app / "ruff.toml"] = vendored((HERE / "ruff.toml").read_text(encoding="utf-8"))
    out[app / "tests" / "test_vendored.py"] = vendored(
        (HERE / "app_tests" / "test_vendored.py").read_text(encoding="utf-8"))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="sync.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true",
                    help="only report copies that differ from this mp-common; exit 1 if any do")
    ap.add_argument("app", type=Path, help="the app's source tree")
    ap.add_argument("package", help="its Python package, e.g. rig_display")
    ap.add_argument("modules", nargs="*", help="modules from common/ to add or refresh")
    args = ap.parse_args(argv)

    stale = 0
    for dest, text in plan(args.app.resolve(), args.package, args.modules).items():
        rel = dest.relative_to(args.app.resolve())
        old = dest.read_text(encoding="utf-8") if dest.exists() else None
        if old == text:
            continue
        stale += 1
        if args.check:
            print(f"differs: {rel}" if old is not None else f"missing: {rel}")
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
        print(f"{'updated' if old is not None else 'added'}: {rel}")
    if not stale:
        print(f"up to date with mp-common {version()}")
    return 1 if args.check and stale else 0


if __name__ == "__main__":
    raise SystemExit(main())

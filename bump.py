#!/usr/bin/env python3
"""Set an MP app's version everywhere it is written, with one changelog entry.

    python3 ../mp-common/bump.py APP_DIR PACKAGE X.Y.Z -m "One change" -m "Another change"
    python3 ../mp-common/bump.py APP_DIR PACKAGE X.Y.Z --notes notes.txt   (one change a line)

(``make bump V=X.Y.Z NOTES=notes.txt`` in an app runs it.)

Updates the five places MP-STYLE.md section 10 lists, which CI checks agree:

1. PACKAGE/__init__.py  ``__version__``
2. <name>.spec          ``Version:`` and a new ``%changelog`` entry
3. debian/changelog     a new entry at the top
4. data/<name>.metainfo.xml  a new ``<release>`` first
5. data/<name>.[1-8]    every man page's ``.TH`` line

The changes are written for users ("New View > Theme: ...") and go into all three
changelogs word for word. The maintainer line is copied from the newest debian/changelog
entry. Nothing is committed or tagged.
"""

from __future__ import annotations

import argparse
import re
import sys
import textwrap
from datetime import datetime
from email.utils import format_datetime, parsedate_to_datetime
from html import escape
from pathlib import Path

VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")


def fail(msg: str) -> None:
    sys.exit(f"bump: {msg}")


def read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def plan(app: Path, package: str, version: str, notes: list[str], now: datetime) -> dict[Path, str]:
    """{file: new text}. Raises SystemExit, writing nothing, if anything is off."""
    if not VERSION_RE.match(version):
        fail(f"version must be X.Y.Z, not {version!r}")
    notes = [" ".join(n.split()) for n in notes if n.strip()]
    if not notes:
        fail("give at least one change (-m or --notes)")
    init = app / package / "__init__.py"
    m = re.search(r'^__version__ = "([^"]+)"', read(init), re.M)
    if not m:
        fail(f"no __version__ in {init}")
    old = m.group(1)
    if tuple(map(int, version.split("."))) <= tuple(map(int, old.split("."))):
        fail(f"{version} is not newer than {old}")
    specs = list(app.glob("*.spec"))
    if len(specs) != 1:
        fail(f"expected one .spec in {app}, found {len(specs)}")
    spec = specs[0]
    name = spec.stem
    out: dict[Path, str] = {}

    out[init] = read(init).replace(m.group(0), f'__version__ = "{version}"', 1)

    # debian/changelog
    deb = app / "debian" / "changelog"
    text = read(deb)
    trailer = re.search(r"^ -- (.+?)  (.+)$", text, re.M)
    if not trailer:
        fail("no maintainer line in debian/changelog")
    maintainer, last_date = trailer.group(1), parsedate_to_datetime(trailer.group(2))
    if now <= last_date:
        fail(f"the newest debian/changelog entry is dated {trailer.group(2)}, not before now; "
             "lintian rejects an entry that isn't newer")
    items = "\n".join(textwrap.fill(n, 76, initial_indent="  * ", subsequent_indent="    ") for n in notes)
    out[deb] = (f"{name} ({version}) unstable; urgency=medium\n\n{items}\n\n"
                f" -- {maintainer}  {format_datetime(now)}\n\n" + text)

    # spec
    text = read(spec)
    text, n = re.subn(r"^(Version:\s*)\S+$", rf"\g<1>{version}", text, count=1, flags=re.M)
    if not n or "%changelog\n" not in text:
        fail(f"no Version: line or %changelog in {spec.name}")
    entry = (f"* {now.strftime('%a %b %d %Y')} {maintainer} - {version}-1\n"
             + "".join(f"- {n}\n" for n in notes) + "\n")
    out[spec] = text.replace("%changelog\n", "%changelog\n" + entry, 1)

    # metainfo
    meta = app / "data" / f"{name}.metainfo.xml"
    text = read(meta)
    if "  <releases>\n" not in text:
        fail(f"no <releases> in {meta.name}")
    rel = (f'    <release version="{version}" date="{now.date().isoformat()}">\n'
           "      <description>\n        <ul>\n"
           + "".join(f"          <li>{escape(n, quote=False)}</li>\n" for n in notes)
           + "        </ul>\n      </description>\n    </release>\n")
    out[meta] = text.replace("  <releases>\n", "  <releases>\n" + rel, 1)

    # man pages
    month = now.strftime("%B %Y")
    pages = sorted(p for p in (app / "data").glob("*.[1-8]"))
    if not pages:
        fail("no man pages in data/")
    for page in pages:
        text = read(page)
        first, _, rest = text.partition("\n")
        if not first.startswith(".TH "):
            fail(f"{page.name} doesn't start with .TH")
        new, n = re.subn(rf'"{re.escape(name)} [0-9.]+"', f'"{name} {version}"', first)
        if not n:
            fail(f'{page.name}: no "{name} X.Y.Z" on the .TH line')
        new = re.sub(r'^(\.TH \S+ \d+ )"[^"]*"', rf'\g<1>"{month}"', new)
        out[page] = new + "\n" + rest
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="bump.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("app", type=Path)
    ap.add_argument("package")
    ap.add_argument("version")
    ap.add_argument("-m", dest="notes", action="append", default=[], help="one change (repeat)")
    ap.add_argument("--notes", dest="notes_file", type=Path, help="a file of changes, one a line")
    args = ap.parse_args(argv)
    notes = list(args.notes)
    if args.notes_file:
        notes += read(args.notes_file).splitlines()
    now = datetime.now().astimezone().replace(microsecond=0)
    for path, text in plan(args.app.resolve(), args.package, args.version, notes, now).items():
        path.write_text(text, encoding="utf-8")
        print(f"updated: {path.relative_to(args.app.resolve())}")
    print(f"Version {args.version}. Check with git diff, run make test, then commit and tag v{args.version}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

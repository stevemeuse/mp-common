# mp-common

Shared code and the house style for the MP series of amateur-radio programs:
[MP Rotor Control](https://github.com/stevemeuse/mp-rotor-control),
[MP Power Meter](https://github.com/stevemeuse/mp-power-meter),
[MP Rig Display](https://github.com/stevemeuse/mp-rig-display) and
[MP Chat](https://github.com/stevemeuse/mp-chat).

Nothing here is packaged or installed. Each app carries its own copy of the files it
uses ("vendored"), so every app still builds, packages and releases on its own.

## What's here

| Path | What it is |
|---|---|
| `MP-STYLE.md` | The style guide: look, menus, shortcuts, settings, tests, packaging, release |
| `common/style.py` | Palette, `paint_panel`, `big_font`, `ReadoutBox`, `PillButton`, `Hud` |
| `common/theme.py` | System / Light / Dark for menus, dialogs and the title bar (`ThemeManager`) |
| `common/serialports.py` | Serial-port listing, with the stable `/dev/serial/by-id` names |
| `common/settings_base.py` | `SettingsBase`: load and save a settings dataclass with QSettings; `--profile` |
| `common/hamlib_client.py` | `HamlibClient`: the shared part of a rigctld / rotctld client |
| `common/helpmenu.py` | Help ▸ User guide window and the About box |
| `common/credentials.py` | `Credentials`: passwords in the system keyring |
| `common/updates.py` | `Updates`: daily check for a newer GitHub release, Help ▸ Check for updates… |
| `common/wsjtx.py` | `WsjtxListener`: WSJT-X / JTDX / MSHV broadcasts (UDP, multicast), and replying to a CQ |
| `common/cty.py` | `CountryFile`: callsign to DXCC entity from cty.dat, kept fresh by download |
| `ruff.toml` | The lint rules (copied to each app's top folder) |
| `app_tests/test_vendored.py` | Copied into each app's `tests/`: fails if a vendored file is edited there |
| `sync.py` | Copies all of this into an app, or checks the app's copies |
| `bump.py` | Sets an app's version in all five places, with changelog entries |

## Using it from an app

Check mp-common out next to the apps (`~/mp-common`, `~/mp-rig-display`, ...). Each app's
Makefile has:

```make
COMMON ?= ../mp-common
sync-common:
	$(PYTHON) $(COMMON)/sync.py . rig_display
check-common:
	$(PYTHON) $(COMMON)/sync.py --check . rig_display
bump:
	$(PYTHON) $(COMMON)/bump.py . rig_display $(V) --notes $(NOTES)
```

- `make sync-common` refreshes every module the app already vendors, plus
  `docs/MP-STYLE.md` and `tests/test_vendored.py`.
- To start vendoring a module, name it once:
  `python3 ../mp-common/sync.py . rig_display serialports`.
- `make check-common` lists copies that differ from this mp-common, without changing anything.
- `make bump V=X.Y.Z NOTES=notes.txt` runs `bump.py`: one change a line in `notes.txt`,
  written for users; nothing is committed or tagged.

Every copy starts with a header such as

```python
# Vendored from mp-common 0.1.0 (sha256 1a2b3c4d5e6f7a8b): edit it there, then run `make sync-common`.
```

The app's `tests/test_vendored.py` checks that hash, so a copy edited in place fails the
app's tests and CI, without CI needing this repo.

## Changing shared code

1. Edit it here, and add a test in `tests/`.
2. `make test` and `make lint`.
3. Bump `VERSION` (patch for fixes, minor for new features, major if apps must change).
4. Commit and push, then `make sync-common` and `make test` in each app that uses it,
   and commit there too.

An app that needs something new in a shared file (another `PillButton` mode, say) gets it
by adding it here, never by changing its own copy.

## License

GNU GPL v3 or later, like the apps.

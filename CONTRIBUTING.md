# Contributing to PatchStation2

Thanks for helping. PatchStation2 is a free, MIT-licensed passion project. It is not affiliated with Sony Interactive Entertainment or the PCSX2 project.

Bug reports, feature ideas and pull requests are all welcome. For a bug or idea, open an issue and fill in the form.

## Ground rules

- **Never commit game data.** No ISO, BIN, CUE, CHD or ELF files, and no download links to them. Tests build tiny synthetic disc images instead (a fake PS2 program inside a generated ISO).
- Keep changes small and focused. One idea per pull request.
- Write plain-language text for players, not developers. US English.

## Set up

You need Python 3.11 or newer. From a clone of the repo:

```
python -m pip install -e ".[dev,gui]"
```

`dev` adds pytest, ruff and mypy. `gui` adds PySide6 for the app window. For command line work only, `".[dev]"` is enough.

Run the app or the command line from your clone:

```
patchstation2-gui
patchstation2 info "Game.iso"
```

## Run the checks

CI runs these three on Linux, Windows and macOS, with Python 3.11 and 3.13. Run them before you open a pull request.

```
python -m ruff check .
python -m mypy
python -m pytest -q
```

- ruff is the linter (line length 100).
- mypy runs in strict mode on the `patchstation2` package.
- The window tests need no screen. If you run them on a machine without a display, set `QT_QPA_PLATFORM=offscreen`.

## Build the Windows release

This is only needed if you work on packaging. CI also does it for changes under `packaging/`.

```
python -m pip install ".[gui,release]"
python packaging/fetch_chdman.py <chdman-folder> --7z 7z
python packaging/build_windows.py --chdman-dir <chdman-folder> --smoke-test
```

- `fetch_chdman.py` downloads chdman from MAME into `<chdman-folder>`. The `--7z 7z` part tells it to use the `7z` command from your PATH.
- `build_windows.py` builds the app folder with PyInstaller, writes the portable zip, builds the installer if Inno Setup 6 (`ISCC.exe`) is installed, and writes `SHA256SUMS.txt`. Everything lands in `dist/release/`.
- `--smoke-test` runs the built program on a synthetic disc.

To build the Python wheel and source package:

```
python -m pip install build
python -m build
```

Releases are made by pushing a tag that starts with `v`. The release workflow then builds everything and publishes it.

## The logo and app icon

The logo source lives in Figma. The icon PNGs are in `assets/`. To rebuild `assets/icon.ico` from them and copy the PNGs into the app:

```
python packaging/make_icon.py
```

The README screenshots are drawn offscreen (no window appears) with a made-up game. To redo them after changing the window:

```
python packaging/screenshots.py
```

## Open a pull request

1. Fork the repo and create a branch from `main`.
2. Make your change. Add or update tests when behavior changes.
3. Run ruff, mypy and pytest (see above).
4. Push your branch and open a pull request against `main`. The template asks what changed and how you tested it.
5. CI must pass before a pull request is merged.

By contributing, you agree that your work is released under the project's MIT license.

Please follow the [Code of Conduct](CODE_OF_CONDUCT.md). To report a security problem, see [SECURITY.md](SECURITY.md).

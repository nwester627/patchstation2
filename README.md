# PatchStation2

Bake PCSX2 `.pnach` patches (widescreen, 60 fps, no-blur…) directly into your own PS2 disc images, keeping the game's original ID code (CRC) so emulators and patch databases still recognize it.

> Work in progress. Milestone 1 (core engine + command line) is done; the app with a window comes later. See [PLAN.md](PLAN.md).

## Command line

Needs Python 3.11 or newer. No other packages.

```
pip install .
patchstation2 info  "Game.iso"
patchstation2 list  "Game.iso" --pnach SLUS-12345_1A2B3C4D.pnach
patchstation2 bake  "Game.iso" --pnach SLUS-12345_1A2B3C4D.pnach --patch "Widescreen 16:9" --dry-run
patchstation2 bake  "Game.iso" --pnach SLUS-12345_1A2B3C4D.pnach --patch "Widescreen 16:9"
```

- **info** shows the game's serial and ID code (CRC).
- **list** shows every patch in the file, marked `[built in]` (can be stored on the disc), `[partly]`, or `[runtime only]` (only works while an emulator applies it), with the reason in plain words.
- **bake** writes `Game (patched).iso` next to the original. The original is never changed. `--replace` swaps the patched disc in and keeps the original as `Game (original).iso`. `--dry-run` lists every address with its old and new value and writes nothing. `--all` picks every patch that can be fully built in.

Safety checks:

- A patch file named for a different ID code (another version of the game) is refused. `--ignore-version` overrides this, for experts only.
- Patches that can only partly be built in are refused unless you add `--allow-partial`.
- After writing, the disc is read back to confirm every change landed and the ID code is unchanged. Only then is the file saved under its final name.

Supported files: `.iso`, `.bin` and single-file `.cue`/`.bin` (raw CD sectors get their error-correction codes rebuilt), and `.chd`. CHD files need **chdman** from the MAME tools, either on your PATH or passed with `--chdman`. The CHD is unpacked next to the game (or in `--temp-dir`), so it needs free space about the size of the uncompressed game.

Exit codes: `0` done, `1` error, `2` wrong command-line usage, `3` refused (wrong version, or the patch can't be built in).

## Development

```
python -m pip install -e ".[dev]"
python -m pytest
python -m ruff check .
python -m mypy
```

Tests build synthetic disc images (a fake PS2 program inside a generated ISO). No real game data is ever used or committed.

---

Not affiliated with Sony Interactive Entertainment or the PCSX2 project. For use with discs you own. No game data is included or distributed.

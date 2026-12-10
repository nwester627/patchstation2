# PatchStation2

Bake PCSX2 `.pnach` patches (widescreen, 60 fps, no-blur…) directly into your own PS2 disc images, keeping the game's original ID code (CRC) so emulators and patch databases still recognize it.

> Work in progress. The engine, command line, patch lookup and a first version of the app window are done; installers come later. See [PLAN.md](PLAN.md).

## Install

**Windows:** download the installer (`PatchStation2-<version>-windows-x64-setup.exe`) or the portable zip (`...-portable.zip`, unzip anywhere) from the Releases page. The installer needs no administrator rights and can optionally add "Open with PatchStation2" for `.iso`, `.chd` and `.cue` files, and can download PCSX2's patch collection (unticked by default). `.chd` support is built in. The downloads are not code-signed, so Windows SmartScreen may warn you: choose **More info**, then **Run anyway**. To check a download, compare its hash with `SHA256SUMS.txt` from the same release:

```
Get-FileHash .\PatchStation2-0.1.0-windows-x64-setup.exe -Algorithm SHA256
```

**Anyone with Python 3.11 or newer:** there is no PyPI package yet. Install the wheel from the Releases page with [pipx](https://pipx.pypa.io/), or install from a clone:

```
pipx install "patchstation2-0.1.0-py3-none-any.whl[gui]"
pipx install ".[gui]"
```

Leave out `[gui]` for the command line only. macOS and Linux app packages come later.

## App

```
pip install ".[gui]"
patchstation2-gui
```

Drop a game on the window (or use File > Open game…). It shows the game's title, serial and ID code, and lists its patches with a plain answer to "Can it be built in?" and the reason. Tick the patches you want, then press **Show changes** to preview every change, or **Bake** to save a patched copy next to the game (or replace it, keeping the original). The patch lookup works the same way as on the command line, described below. The first time you open a game, the app asks whether it may download PCSX2's patch collection; if you say no, you can load your own `.pnach` file.

## Command line

Needs Python 3.11 or newer. No other packages.

```
pip install .
patchstation2 info  "Game.iso"
patchstation2 list  "Game.iso"
patchstation2 bake  "Game.iso" --patch "Widescreen 16:9" --dry-run
patchstation2 bake  "Game.iso" --patch "Widescreen 16:9"
patchstation2 bake  "Game.iso" --all
```

- **info** shows the game's serial and ID code (CRC), and how many patches the saved patch collection has for it. It never goes online.
- **list** shows every patch for the game, marked `[built in]` (can be stored on the disc), `[partly]`, or `[runtime only]` (only works while an emulator applies it), with the reason in plain words.
- **bake** writes `Game (patched).iso` next to the original. The original is never changed. `--replace` swaps the patched disc in and keeps the original as `Game (original).iso`. `--dry-run` lists every address with its old and new value and writes nothing. `--all` picks every patch that can be fully built in.
- **update-patches** downloads the latest patch collection now.
- **settings** shows your settings and where they're saved. `--download-patches on|off` changes whether the patch collection may be downloaded (off until you turn it on).

### Where patches come from

Patches can come from [PCSX2's patch collection](https://github.com/PCSX2/pcsx2_patches), made by the PCSX2 community. Each patch's author is shown next to it. PatchStation2 doesn't include these patches, and **it downloads nothing until you turn that on**. You can turn it on in any of three ways: tick the checkbox in the Windows installer, answer **Download** the first time the app asks, or run `patchstation2 settings --download-patches on`.

Once it's on, PatchStation2 downloads the whole collection (about 2 MB) from GitHub the first time you look a game up. Downloading everything, instead of one file per game, means GitHub never learns which games you have. The copy is saved in your cache folder and refreshed at most once a week; if the refresh fails, the saved copy is used. While it's off, only a copy you already have is used, and you can always use your own `.pnach` file instead.

- `--offline` only uses the saved copy and never connects.
- `--update-patches` downloads a fresh copy first, for that run only (it doesn't change your setting).
- `--pnach FILE` uses your own patch file instead, with no download.

In the app, the **Settings** menu has the same switch ("Download PCSX2's patch collection") and an **Update patch collection now** command.

The settings command shows or changes the setting:

```
patchstation2 settings
patchstation2 settings --download-patches on
patchstation2 settings --download-patches off
```

Settings are saved in `settings.json` in `%APPDATA%\PatchStation2` on Windows, `~/Library/Application Support/PatchStation2` on macOS and `~/.config/patchstation2` on Linux (or set `PATCHSTATION2_CONFIG`). The cache folder is `%LOCALAPPDATA%\PatchStation2\Cache` on Windows, `~/Library/Caches/PatchStation2` on macOS and `~/.cache/patchstation2` on Linux (or set `PATCHSTATION2_CACHE`). Nothing else is ever sent anywhere.

Safety checks:

- Patches from the collection are matched by serial and ID code, so only patches made for your exact version are offered. If the collection only has other versions, it says so.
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

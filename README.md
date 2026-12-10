<p align="center">
  <img src="assets/banner.png" alt="PatchStation2" width="880">
</p>

<p align="center">
  <a href="https://github.com/nwester627/patchstation2/actions/workflows/ci.yml"><img src="https://github.com/nwester627/patchstation2/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <img src="https://img.shields.io/badge/python-3.11%2B-3776AB" alt="Python 3.11+">
  <img src="https://img.shields.io/badge/Windows%20app-x64-2F6BFF" alt="Windows app">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green" alt="MIT license"></a>
</p>

**Better PS2 games, on any setup.** PatchStation2 builds PCSX2 `.pnach` patches (widescreen, 60 fps, no blur or interlacing) straight into your own PS2 disc images. The improvement then works in any emulator and on a real PS2 through OPL, with no patch loading. The patched disc keeps the game's ID code (CRC), so emulators, patch collections and cover databases still recognize it.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/main-dark.png">
  <img src="docs/screenshots/main-light.png" alt="The PatchStation2 window with a game open: each patch is listed with a plain answer to 'Can it be built in?'">
</picture>

## Features

- **Works where patch loading doesn't.** Handhelds, Android emulators (ARMSX2 and other forks), older PCSX2 builds, and real hardware through OPL all get the patched game.
- **Keeps the ID code (CRC).** Per-game settings, patch lookups and cover art keep working with the patched disc.
- **An honest verdict for every patch:** built in, partly, or only works while the game runs, with the reason in plain words.
- **Finds the patches for you** in PCSX2's community patch collection, matched to your exact game version. This is opt-in: nothing is downloaded until you turn it on. You can always use your own `.pnach` file instead.
- **Never harms your original.** It writes a patched copy, reads it back to check every change, and only then saves it.
- **ISO, BIN/CUE and CHD**, through a drag-and-drop window or a command line.
- **Free and open source** (MIT). No accounts, no tracking.

## Install

**Windows:** download the installer (`PatchStation2-<version>-windows-x64-setup.exe`) or the portable zip (`...-portable.zip`, unzip anywhere) from the [Releases page](https://github.com/nwester627/patchstation2/releases). The installer needs no administrator rights. It can add "Open with PatchStation2" for `.iso`, `.chd` and `.cue` files, and it can download PCSX2's patch collection (unticked by default). `.chd` support is built in.

The downloads are not code-signed, so Windows SmartScreen may warn you: choose **More info**, then **Run anyway**. To check a download, compare its hash with `SHA256SUMS.txt` from the same release:

```
Get-FileHash .\PatchStation2-0.1.0-windows-x64-setup.exe -Algorithm SHA256
```

**macOS, Linux, or anyone with Python 3.11 or newer:** there is no PyPI package yet. Install the wheel from the Releases page with [pipx](https://pipx.pypa.io/), or install from a clone:

```
pipx install "patchstation2-0.1.0-py3-none-any.whl[gui]"
pipx install ".[gui]"
```

Leave out `[gui]` for the command line only. Packaged macOS and Linux apps come later.

## Using the app

Start **PatchStation2** from the Start menu, or run `patchstation2-gui`.

1. Drop a game on the window (or use **File > Open game…**). It shows the game's title, serial and ID code.
2. Each patch for that game is listed with a plain answer to **Can it be built in?** and the reason. Select a patch to read about it.
3. Tick the patches you want. **Show changes** previews every change. **Bake** saves a patched copy next to the game, or replaces it and keeps the original.

The first time you open a game, the app asks whether it may download PCSX2's patch collection. If you say no, use **Load a .pnach file…** with your own patch file. The **Settings** menu has the same download switch and an **Update patch collection now** command.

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

Safety checks:

- Patches from the collection are matched by serial and ID code, so only patches made for your exact version are offered. If the collection only has other versions, it says so.
- A patch file named for a different ID code (another version of the game) is refused. `--ignore-version` overrides this, for experts only.
- Patches that can only partly be built in are refused unless you add `--allow-partial`.
- After writing, the disc is read back to confirm every change landed and the ID code is unchanged. Only then is the file saved under its final name.

Supported files: `.iso`, `.bin` and single-file `.cue`/`.bin` (raw CD sectors get their error-correction codes rebuilt), and `.chd`. CHD files need **chdman** from the MAME tools. The Windows app includes it; otherwise put it on your PATH or pass `--chdman`. The CHD is unpacked next to the game (or in `--temp-dir`), so it needs free space about the size of the uncompressed game.

Exit codes: `0` done, `1` error, `2` wrong command-line usage, `3` refused (wrong version, or the patch can't be built in).

## Where patches come from

Patches can come from [PCSX2's patch collection](https://github.com/PCSX2/pcsx2_patches), made by the PCSX2 community. Each patch's author is shown next to it. PatchStation2 doesn't include these patches, and **it downloads nothing until you turn that on**. You can turn it on in any of three ways: tick the checkbox in the Windows installer, answer **Download** the first time the app asks, or run `patchstation2 settings --download-patches on`.

Once it's on, PatchStation2 downloads the whole collection (about 2 MB) from GitHub the first time you look a game up. Downloading everything, instead of one file per game, means GitHub never learns which games you have. The copy is saved in your cache folder and refreshed at most once a week; if the refresh fails, the saved copy is used. While it's off, only a copy you already have is used, and you can always use your own `.pnach` file instead.

- `--offline` only uses the saved copy and never connects.
- `--update-patches` downloads a fresh copy first, for that run only (it doesn't change your setting).
- `--pnach FILE` uses your own patch file instead, with no download.

```
patchstation2 settings
patchstation2 settings --download-patches on
patchstation2 settings --download-patches off
```

Settings are saved in `settings.json` in `%APPDATA%\PatchStation2` on Windows, `~/Library/Application Support/PatchStation2` on macOS and `~/.config/patchstation2` on Linux (or set `PATCHSTATION2_CONFIG`). The cache folder is `%LOCALAPPDATA%\PatchStation2\Cache` on Windows, `~/Library/Caches/PatchStation2` on macOS and `~/.cache/patchstation2` on Linux (or set `PATCHSTATION2_CACHE`). Nothing else is ever sent anywhere.

## How it works

1. **Identify the game.** PatchStation2 reads the disc image, finds the game's main program (the ELF file that `SYSTEM.CNF` boots), and works out its serial and ID code. The ID code is what PCSX2 calls the CRC: every 32-bit word of the main program XOR-ed together.
2. **Sort the patches.** A patch line can be built in when it writes a fixed value into the part of the main program that is stored on the disc. Codes that depend on the running game (conditions, pointers, counters, memory the game fills in itself, or data it loads later) only work while an emulator applies them, so they're marked that way and never written.
3. **Write the changes.** Each memory address is mapped back to its place in the main program on the disc, and the new values are written to a copy. For raw CD images (`.bin`), every changed sector gets its error-correction codes rebuilt.
4. **Keep the ID code.** Because the ID code is a plain XOR, one extra 4-byte "compensation" value restores it. That value goes into a spot in the main program that the PS2 never loads into memory (padding between the file's headers and its program data), so it has no effect on the game.
5. **Check, then save.** The copy is read back to confirm every change landed and the ID code matches. Only then is it saved under its final name. CHD files are unpacked with chdman, patched, packed again and verified.

## FAQ

**Where will a patched disc work?**
Anywhere the original works: any PCSX2 version, Android emulators like ARMSX2 and other forks, handheld setups, and a real PS2 through OPL. The patch is part of the disc, so nothing has to load it.

**Why can't some patches be built in?**
Some codes only make sense while the game is running: they check a condition first, follow a pointer, or change memory the game fills in itself. Those are marked **Only while the game runs** and are left out. Some 60 fps patches are like this. **Partly** means only some of a patch's lines can be stored on the disc, and it's skipped unless you allow it.

**Does it change my original file?**
No. It writes `Game (patched).iso` next to it. If you choose **Replace**, the original is kept as `Game (original).iso`. To undo, delete the patched copy (or rename the original back).

**What does "keeps the ID code" mean for me?**
PCSX2 and other emulators look games up by this code for per-game settings, patches and cover art. The patched disc has the same code, so all of that still applies.

**Will RetroAchievements recognize the patched disc?**
No. RetroAchievements identifies PS2 games by a hash of the main program's full contents, not by the ID code, so any built-in patch changes it. Keep your original disc for achievements.

**Is this legal? Do you include any games?**
PatchStation2 contains no game data and doesn't download games. It's for disc images of games you own. Patches come from the PCSX2 community's collection, only if you turn the download on, or from your own files.

**Does it run on macOS or Linux?**
Yes, from Python (see Install); the tests run on Windows, macOS and Linux. Only the Windows app is packaged so far.

## Contributing

Bug reports, ideas and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for setup and checks, [CHANGELOG.md](CHANGELOG.md) for what's changed, and [SECURITY.md](SECURITY.md) to report a security problem privately. Please follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## License

MIT. See [LICENSE](LICENSE). Bundled third-party software (such as chdman) is listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).

---

Not affiliated with Sony Interactive Entertainment or the PCSX2 project. For use with discs you own. No game data is included or distributed.

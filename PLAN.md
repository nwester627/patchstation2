# PatchStation2 â€” project plan

*Builds PCSX2 `.pnach` patches (widescreen, 60 fps, no-blurâ€¦) directly into a PS2 disc image, so they work in any emulator or on real hardware, with no patch loading needed.*

## 1. Who it's for, and the promise

**User:** someone with a handheld or emulator setup who found a widescreen/60 fps patch, and whose emulator won't load it (ARMSX2 and other Android forks, OPL on real hardware, older PCSX2 builds), or who just wants the fix permanently in the disc.

**Promise:** drop in a game â†’ pick the patches you want â†’ get a patched copy that still identifies as the same game. No hex editing, no command line required, nothing to break.

**Non-goals (v1):** making patches, runtime cheat engines, PS1/other consoles, distributing patched games.

## 2. Features

### Must-have (v1.0)

| Feature | What the user sees |
|---|---|
| **Drag-and-drop GUI** | One window: drop a game file (ISO/CHD), it shows the game's name, serial and ID code (CRC) |
| **Automatic patch lookup** | Finds matching patches in PCSX2's public patch database by serial + CRC, downloaded on the user's machine. Offline: drop in your own `.pnach` |
| **Checklist of patches** | Each patch section ("Widescreen 16:9", "60 FPS", "No Interlacing") as a checkbox with its author and description |
| **Compatibility verdict per patch** | âœ… *Can be built in* / âš ï¸ *Partly* / âŒ *Only works while the game runs* (conditional codes, writes outside the main program, data rewritten at runtime). Plain-language reason shown, e.g. "This code changes a value the game sets while running, so it can't be stored on the disc." |
| **ID code kept (CRC-preserving)** | Patched disc keeps its original CRC, so emulators, patch DBs and cover databases still recognize it (RetroAchievements hashes the whole program, so it does not). Shown as a green "ID code unchanged âœ“" |
| **Safe by default** | Never touches the original: writes `Game (patched).chd` next to it unless the user chooses "replace and keep backup" |
| **Wrong-version guard** | Refuses to apply a patch made for a different version/CRC (the GTA v1.03 vs v3.00 problem), with an override for experts |
| **Preview / dry run** | "Show changes" lists each address, old value, new value |
| **ISO and CHD** | CHD extracted, patched and recompressed automatically (bundled `chdman`) |
| **Verification** | After writing: re-reads the disc, confirms every change landed, CRC matches, CHD passes verify |
| **CLI** | Same engine for power users and scripts: `patchstation2 game.chd --patch "Widescreen 16:9"` |

### Should-have (v1.x)

- **Undo file**: tiny `.pnachundo` that restores the original disc exactly, instead of needing a full multi-GB backup.
- **Batch mode**: point at a folder, choose "Widescreen wherever available", review the list, go.
- **Patch presets**: "Best visual fixes" = widescreen + no-interlace + no-blur where available.
- **Recent games & patch cache** so it works offline after first use.
- **Progress + time estimate** for large CHDs; cancel safely mid-way.
- **Update check** (opt-in) for the app and the patch database.
- **Dark/light theme, high-DPI, keyboard navigation, screen-reader labels.**

### Could-have (later)

- **Android build** (run directly on the handheld â€” big draw for Retroid/Odin users; Kivy/BeeWare or a Kotlin port of the core).
- **Overlay support**: patches that target code loaded from other files on the disc (some games), patched in those files instead of the main program.
- **Report a result**: one-click copy of a short "worked / didn't work on <emulator>" note for community lists (no upload by the app itself).
- **Localization.**

## 3. Ease-of-use details

- **First run:** no setup questions. A three-step hint overlay: *Drop a game â†’ Tick patches â†’ Bake*.
- **Language:** no jargon in the main view. "ID code" with a tooltip explaining CRC; "Built in" instead of "static patch"; errors say what happened and what to do.
- **Errors worth handling well:**
  - Not a PS2 game / unreadable image â†’ "This doesn't look like a PS2 disc image."
  - No patches found â†’ offer "Load a .pnach fileâ€¦" and link to how to find one.
  - Not enough disk space (CHD needs a temporary ISO) â†’ checked before starting, with the amount needed.
  - Game file in a read-only or cloud folder â†’ suggest another output folder.
- **Never lose data:** writes to a temp file, then renames; original untouched unless explicitly replaced, and then backup kept.
- **Logs:** "Copy details" button on any error for bug reports, with paths anonymized.

## 4. Installers and distribution

| Platform | Package | Notes |
|---|---|---|
| **Windows** | Signed-if-possible **installer** (Inno Setup) + **portable .zip** | Start-menu entry, optional "Open with PatchStation2" on .iso/.chd, clean uninstall. Unsigned builds trigger SmartScreen â€” README explains; consider SignPath (free for OSS) later |
| **macOS** | **.dmg** with universal .app | Notarization needs a paid Apple developer account; until then document the right-click â†’ Open step |
| **Linux** | **AppImage** + **Flatpak** (Flathub) | Flathub gives discovery; AppImage for everyone else |
| **Everyone** | `pipx install patchstation2` | CLI + GUI for Python users |

- Built automatically by **GitHub Actions** on each tagged release; checksums (SHA-256) published with every download.
- **Bundled tools:** `chdman` (from MAME, GPL-2.0) shipped as a separate binary with its license and source link â€” kept as a separate program, not linked into ours.

## 5. Tech choices (recommended)

- **Core:** Python 3.11+, no required third-party packages (ISO9660 reading, ELF parsing, pnach parsing, CRC â€” all in-house, already prototyped).
- **GUI:** **PySide6 (Qt)** â€” native-looking on all three OSes, drag-and-drop, accessibility, good packaging support. (Tkinter is lighter but looks dated; a web UI adds complexity.)
- **Packaging:** PyInstaller (or Briefcase) per OS, wrapped in the installers above.
- **Tests:** pytest with **synthetic** disc images generated in the tests (a fake ISO with a fake ELF) â€” no real game data anywhere.
- **Quality:** ruff + mypy, CI on Windows/macOS/Linux.

### Architecture

```
patchstation2/
  core/
    iso9660.py    read/write files inside an ISO (in-place, same size)
    elf.py        program headers, address â†’ file offset
    pnach.py      parse sections, all write types, conditionals
    classify.py   decide built-in / partial / runtime-only, with reasons
    crc.py        PS2 ELF CRC + compensation word
    chd.py        wrapper around chdman (extract/create/verify)
    patchdb.py    fetch + cache PCSX2 patch files by serial/CRC
    undo.py       create/apply undo files
    engine.py     plan â†’ preview â†’ apply â†’ verify
  cli.py
  gui/            PySide6 app
tests/            synthetic-image tests only
```

## 6. Legal & licensing checklist

- [ ] **No game data** in repo, tests, screenshots or releases (no ISOs, ELFs, BIOS, game code excerpts). Screenshots use homebrew or blurred titles.
- [ ] **Don't bundle PCSX2 patch files** â€” the `pcsx2_patches` repo has no license. Fetch at runtime on the user's machine; credit patch authors in the UI and README.
- [ ] **Own code only**, written from scratch (not copied from GPL tools) â†’ license **MIT** (or GPL-3.0 if you prefer copyleft).
- [ ] **chdman** redistributed under GPL-2.0 with license text + source link; separate executable.
- [ ] **Name/branding:** no "PlayStation"/"PS2" in the name or logo; "PS2" only descriptively in text. Statement: *not affiliated with Sony Interactive Entertainment or the PCSX2 project*.
- [ ] **Disclaimer** in README + first run: for use with discs you own; modifies files; provided as-is.
- [ ] **No piracy enablement:** no links to ROM sites, no download features for games, issue template asks reporters not to share game files.
- [ ] **Privacy:** app sends nothing except fetching patch files from GitHub; update check opt-in.

## 7. Milestones

1. **Core engine + CLI** â€” pnach parser, classifier, CRC-preserving writer, ISO + CHD, dry-run, verify. Tests on synthetic images. *(prototype exists: `prototype/ps2_bake.py`)*
2. **Patch database lookup + cache.**
3. **GUI** â€” drop, checklist with verdicts, bake, progress, errors.
4. **Packaging** â€” Windows installer + portable, AppImage, macOS dmg, pipx; CI release pipeline.
5. **Docs & launch** â€” README with GIF demo, "how the ID-code trick works" write-up, FAQ, contributing guide.
6. **v1.x** â€” undo files, batch mode, presets.

## 8. Testing on real games (privately, never committed)

Known-good cases from our own setup: **Bully** (60 fps, 480p, depth-of-field) and **Def Jam: Vendetta** (widescreen) â€” both baked by the prototype with CRC preserved. Known "can't bake" case: **GTA San Andreas** 60 fps (conditional runtime code). Use these to check the verdicts are right.

## 9. Decisions (2026-12-09)

1. **Name** â€” **PatchStation2** (repo patchstation2). Keep the not-affiliated notice.
2. **License** â€” MIT.
3. **GUI toolkit** â€” PySide6.
4. **Platforms for v1** â€” only what can be tested with certainty: **Windows** (installer + portable, tested on a real PC) and the **cross-platform CLI** (pipx), with automated tests on Windows/macOS/Linux in CI. macOS/Linux GUI packages ship later, marked "community-tested", once someone verifies them.
5. **Android** â€” deferred: not testable with certainty in v1. Revisit later (a Retroid is available for hands-on testing).

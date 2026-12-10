# Changelog

All notable changes to PatchStation2 are listed here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

Nothing has been released yet. The version in the code is 0.1.0, and everything below will ship in it.

### Added

- Core engine and command line: bake PCSX2 `.pnach` patches into ISO, BIN/CUE and CHD disc images while keeping the game's ID code (CRC). Commands: `info`, `list`, `bake`. (#1)
- Patch lookup in PCSX2's patch collection, matched by serial and ID code, with a plain verdict for each patch (built in, partly, or runtime only). Adds `update-patches`, `--offline` and `--pnach FILE`. (#2)
- The app window: drop a game on it, pick patches, preview changes and bake. (#3)
- Stop button, progress display, "Copy details" and dark mode in the app window. (#4)
- Windows installer, portable zip and a release workflow that builds them with checksums. (#5)
- The PatchStation2 logo, used as the app icon. (#7)

### Changed

- Downloading PCSX2's patch collection is now opt-in. Nothing is downloaded until you turn it on, in the installer, in the app, or with `patchstation2 settings --download-patches on`. (#6)

[Unreleased]: https://github.com/nwester627/patchstation2/commits/main

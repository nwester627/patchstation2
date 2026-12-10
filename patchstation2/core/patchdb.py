"""PCSX2's public patch collection: download, cache and look up.

The collection (github.com/PCSX2/pcsx2_patches) has no license, so it is never
bundled with PatchStation2: each user's copy downloads it from GitHub on their
own machine, and only after the user has turned that on. The whole collection
(about 2 MB, one zip) is downloaded rather than one file per game, so GitHub
never learns which games someone has. It is
saved in the user's cache folder, refreshed at most once a week, and used
offline after that.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from .. import __version__
from .errors import PatchDbError
from .pnach import PnachFile, parse_pnach

DEFAULT_URL = "https://github.com/PCSX2/pcsx2_patches/releases/download/latest/patches.zip"
COLLECTION_NAME = "PCSX2's patch collection"
MAX_AGE = timedelta(days=7)
MAX_DOWNLOAD = 64 * 1024 * 1024
MAX_ENTRY = 2 * 1024 * 1024
TIMEOUT = 30
USER_AGENT = f"PatchStation2/{__version__}"

# A few files drop the ID code's leading zero (7 digits), so accept those too.
_NAME = re.compile(r"(?:([A-Za-z]{4}-\d{5})_)?([0-9A-Fa-f]{7,8})\.pnach", re.I)

Progress = Callable[[str], None]


def default_cache_dir() -> Path:
    env = os.environ.get("PATCHSTATION2_CACHE")
    if env:
        return Path(env)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        local = Path(base) if base else Path.home() / "AppData" / "Local"
        return local / "PatchStation2" / "Cache"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "PatchStation2"
    xdg = os.environ.get("XDG_CACHE_HOME")
    return (Path(xdg) if xdg else Path.home() / ".cache") / "patchstation2"


@dataclass(frozen=True)
class Entry:
    member: str  # name inside the zip
    file_name: str  # e.g. SLUS-12345_1A2B3C4D.pnach
    serial: str | None
    crc: int


@dataclass
class Lookup:
    pnach: PnachFile | None  # all matching files merged; None when nothing matched
    files: list[str]
    other_crcs: list[int]  # ID codes of other versions of the same serial


def merge(files: list[PnachFile], source_name: str) -> PnachFile:
    merged = PnachFile(sections=[], source_name=source_name)
    for f in files:
        merged.sections += f.sections
        merged.comments += f.comments
        merged.warnings += f.warnings
        merged.gametitle = merged.gametitle or f.gametitle
        merged.serial = merged.serial or f.serial
        merged.crc = merged.crc if merged.crc is not None else f.crc
    return merged


class PatchDatabase:
    def __init__(
        self,
        cache_dir: Path | None = None,
        url: str | None = None,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.cache_dir = cache_dir or default_cache_dir()
        self.url = url or os.environ.get("PATCHSTATION2_PATCHES_URL") or DEFAULT_URL
        if not self.url.startswith(("https://", "file:")):
            raise PatchDbError("The patch collection can only be downloaded over https.")
        self.zip_path = self.cache_dir / "pcsx2_patches.zip"
        self.meta_path = self.cache_dir / "pcsx2_patches.json"
        self._now = now or (lambda: datetime.now(UTC))
        self._entries: list[Entry] | None = None

    # --- cache state ---------------------------------------------------------

    @property
    def available(self) -> bool:
        return self.zip_path.is_file()

    def downloaded_at(self) -> datetime | None:
        if not self.available:
            return None
        try:
            meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
            when = datetime.fromisoformat(meta["downloaded_at"])
            return when if when.tzinfo else when.replace(tzinfo=UTC)
        except (OSError, ValueError, KeyError, TypeError):
            return datetime.fromtimestamp(self.zip_path.stat().st_mtime, UTC)

    def is_stale(self) -> bool:
        when = self.downloaded_at()
        return when is None or self._now() - when > MAX_AGE

    def describe_age(self) -> str:
        when = self.downloaded_at()
        if when is None:
            return "not downloaded yet"
        return f"saved {when.astimezone().strftime('%Y-%m-%d')}"

    # --- download ------------------------------------------------------------

    def update(self, progress: Progress | None = None) -> None:
        """Download the collection now, replacing the saved copy only if the new one is good."""
        if progress:
            progress(f"Downloading {COLLECTION_NAME} from GitHub (about 2 MB)...")
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise PatchDbError(
                f"PatchStation2 can't create its cache folder {self.cache_dir} ({exc.strerror})."
            ) from None
        fd, tmp_name = tempfile.mkstemp(prefix="download-", suffix=".part", dir=self.cache_dir)
        tmp = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as out:
                self._download(out)
            count = self._count_entries(tmp)
            if count == 0:
                raise PatchDbError(
                    f"The downloaded copy of {COLLECTION_NAME} has no patches in it."
                )
            os.replace(tmp, self.zip_path)
            meta = {"downloaded_at": self._now().isoformat(), "url": self.url, "files": count}
            self.meta_path.write_text(json.dumps(meta), encoding="utf-8")
        finally:
            tmp.unlink(missing_ok=True)
        self._entries = None

    def _download(self, out: BinaryIO) -> None:
        request = urllib.request.Request(self.url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
                total = 0
                while chunk := response.read(64 * 1024):
                    total += len(chunk)
                    if total > MAX_DOWNLOAD:
                        raise PatchDbError(
                            f"The download of {COLLECTION_NAME} was much larger than expected, "
                            "so it was stopped."
                        )
                    out.write(chunk)
        except urllib.error.HTTPError as exc:
            raise PatchDbError(
                f"Couldn't download {COLLECTION_NAME}: GitHub answered with error {exc.code}."
            ) from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", None) or exc
            raise PatchDbError(f"Couldn't download {COLLECTION_NAME} ({reason}).") from None

    @staticmethod
    def _count_entries(path: Path) -> int:
        try:
            with zipfile.ZipFile(path) as zf:
                return sum(1 for info in zf.infolist() if _entry(info) is not None)
        except (zipfile.BadZipFile, OSError):
            raise PatchDbError(f"The downloaded copy of {COLLECTION_NAME} is damaged.") from None

    def ensure(
        self,
        *,
        offline: bool = False,
        refresh: bool = False,
        allow_download: bool = False,
        progress: Progress | None = None,
    ) -> list[str]:
        """Make sure a usable copy is saved. Returns warnings to show the user.

        Nothing is downloaded unless the caller passes ``allow_download=True``, which
        it does only after the user has said yes (or asked for an update directly).
        """
        if not offline and not allow_download:
            if not self.available:
                raise PatchDbError(
                    f"Downloading {COLLECTION_NAME} is turned off, so there are no patches "
                    "to look up. You can turn it on, or use your own .pnach file.",
                    cli_hint=(
                        "Turn it on with: patchstation2 settings --download-patches on "
                        "(or use --pnach FILE)."
                    ),
                )
            return []
        if offline:
            if not self.available:
                raise PatchDbError(
                    f"There's no saved copy of {COLLECTION_NAME} yet, and PatchStation2 was "
                    "told not to download it.",
                    cli_hint="Run once without --offline, or use your own file with --pnach.",
                )
            return []
        if not (refresh or not self.available or self.is_stale()):
            return []
        try:
            self.update(progress)
        except PatchDbError as exc:
            if not self.available:
                raise PatchDbError(
                    f"{exc} Check your internet connection, or use your own .pnach file.",
                    cli_hint="Use --pnach FILE.",
                ) from None
            return [f"{exc} Using the copy {self.describe_age()}."]
        return []

    # --- lookup --------------------------------------------------------------

    def entries(self) -> list[Entry]:
        if self._entries is None:
            if not self.available:
                raise PatchDbError(f"There's no saved copy of {COLLECTION_NAME} yet.")
            try:
                with zipfile.ZipFile(self.zip_path) as zf:
                    self._entries = [e for e in map(_entry, zf.infolist()) if e is not None]
            except (zipfile.BadZipFile, OSError):
                self.zip_path.unlink(missing_ok=True)  # the next lookup downloads a fresh copy
                raise PatchDbError(
                    f"The saved copy of {COLLECTION_NAME} was damaged, so it was removed. "
                    "If downloading is turned on, it will be downloaded again the next time "
                    "you look up a game."
                ) from None
        return self._entries

    def lookup(self, serial: str | None, crc: int) -> Lookup:
        matches = [
            e for e in self.entries()
            if e.crc == crc and (e.serial is None or serial is None or e.serial == serial)
        ]
        matches.sort(key=lambda e: (e.serial is None, e.file_name))
        others = sorted({e.crc for e in self.entries() if serial and e.serial == serial} - {crc})
        if not matches:
            return Lookup(None, [], others)
        files: list[PnachFile] = []
        with zipfile.ZipFile(self.zip_path) as zf:
            for e in matches:
                data = zf.read(e.member)
                try:
                    text = data.decode("utf-8")
                except UnicodeDecodeError:
                    text = data.decode("latin-1")
                files.append(parse_pnach(text, source_name=e.file_name))
        names = [e.file_name for e in matches]
        merged = merge(files, f"{COLLECTION_NAME} ({', '.join(names)})")
        merged.crc = crc
        return Lookup(merged, names, others)


def _entry(info: zipfile.ZipInfo) -> Entry | None:
    if info.is_dir() or info.file_size > MAX_ENTRY:
        return None
    name = PurePosixPath(info.filename.replace("\\", "/")).name
    match = _NAME.fullmatch(name)
    if not match:
        return None
    serial = match.group(1).upper() if match.group(1) else None
    return Entry(info.filename, name, serial, int(match.group(2), 16))


def not_found_message(serial: str | None, crc: int, lookup: Lookup) -> str:
    game = f"{serial}, ID code {crc:08X}" if serial else f"ID code {crc:08X}"
    if lookup.other_crcs:
        codes = ", ".join(f"{c:08X}" for c in lookup.other_crcs)
        return (
            f"{COLLECTION_NAME} has patches for other versions of {serial} (ID code {codes}), "
            f"but not for yours ({crc:08X}). Patches made for another version can crash the "
            "game, so they aren't offered."
        )
    return (
        f"{COLLECTION_NAME} has no patches for this game ({game}). "
        "If you have a .pnach file for it, you can use that instead."
    )

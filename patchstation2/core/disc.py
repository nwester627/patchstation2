"""Find a PS2 game's main program and serial through SYSTEM.CNF."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .errors import NotPS2Image
from .iso9660 import Iso9660, IsoEntry

_BOOT2 = re.compile(r"^\s*BOOT2\s*=\s*cdrom0?:\\?(?P<path>[^;\r\n]+?)(?:;\d+)?\s*$", re.I | re.M)
_BOOT_PS1 = re.compile(r"^\s*BOOT\s*=", re.I | re.M)
_SERIAL = re.compile(r"([A-Z]{4})[_-](\d{3})\.?(\d{2})", re.I)


@dataclass(frozen=True)
class BootInfo:
    path: str  # as written in SYSTEM.CNF, e.g. SLUS_209.46
    entry: IsoEntry
    serial: str | None  # e.g. SLUS-20946


def serial_from_boot_path(path: str) -> str | None:
    name = path.replace("\\", "/").rsplit("/", 1)[-1]
    match = _SERIAL.search(name)
    if not match:
        return None
    return f"{match.group(1).upper()}-{match.group(2)}{match.group(3)}"


def read_boot_info(iso: Iso9660) -> BootInfo:
    cnf_entry = iso.find("SYSTEM.CNF")
    if cnf_entry is None or cnf_entry.is_dir or cnf_entry.size > 64 * 1024:
        raise NotPS2Image("This doesn't look like a PS2 disc image (it has no SYSTEM.CNF).")
    text = iso.read_file(cnf_entry).decode("ascii", "replace")
    match = _BOOT2.search(text)
    if not match:
        if _BOOT_PS1.search(text):
            raise NotPS2Image(
                "This looks like a PS1 disc. PatchStation2 only works with PS2 games."
            )
        raise NotPS2Image("This doesn't look like a PS2 disc image (SYSTEM.CNF has no BOOT2 line).")
    path = match.group("path").strip()
    entry = iso.find(path)
    if entry is None or entry.is_dir:
        raise NotPS2Image(
            f"The disc says its program is {path}, but that file isn't on the disc. "
            "The image may be damaged."
        )
    return BootInfo(path=path, entry=entry, serial=serial_from_boot_path(path))

"""Parser for PCSX2 ``.pnach`` patch files.

A pnach file holds named sections, each a patch the player can turn on::

    gametitle=Some Game (NTSC-U) [SLUS-12345]

    [Widescreen 16:9]
    author=someone
    description=Renders in 16:9.
    gsaspectratio=16:9
    patch=1,EE,00123456,word,3F400000

``patch=PLACE,CPU,ADDRESS,TYPE,VALUE``: PLACE says when PCSX2 applies it (0 once
at boot, 1 every frame, 2 both), CPU is EE (main processor) or IOP, TYPE is the
write size (byte, short, word, double, beshort, beword, bedouble, bytes) or
``extended`` for CodeBreaker-style codes. Patch lines outside any section are
always on in PCSX2; they are grouped here under :data:`UNNAMED_SECTION`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from .errors import PnachError

UNNAMED_SECTION = "Unnamed patches"

SIMPLE_TYPES: dict[str, tuple[int, Literal["little", "big"]]] = {
    # type: (size in bytes, byte order); "bytes" has a variable size
    "byte": (1, "little"),
    "short": (2, "little"),
    "word": (4, "little"),
    "double": (8, "little"),
    "beshort": (2, "big"),
    "beword": (4, "big"),
    "bedouble": (8, "big"),
}
KNOWN_TYPES = set(SIMPLE_TYPES) | {"bytes", "extended"}

_TEXT_KEYS = {"author", "description", "comment", "gametitle"}
_HEX = re.compile(r"(?:0x)?([0-9A-Fa-f]+)")
# SERIAL_CRC; a few published files drop the CRC's leading zero (7 digits).
_FILENAME = re.compile(
    r"(?:^|[^0-9A-Za-z])([A-Za-z]{4}-\d{5})_([0-9A-Fa-f]{7,8})(?![0-9A-Fa-f])"
)
_FILENAME_CRC_ONLY = re.compile(r"([0-9A-Fa-f]{7,8})")


@dataclass
class PatchLine:
    line_no: int
    kind: str  # "patch" or "dpatch"
    raw: str
    place: str = ""
    cpu: str = ""
    address: int = 0
    type: str = ""
    value: str = ""
    error: str | None = None


@dataclass
class PnachSection:
    name: str
    author: str | None = None
    description: list[str] = field(default_factory=list)
    comments: list[str] = field(default_factory=list)
    settings: dict[str, str] = field(default_factory=dict)
    lines: list[PatchLine] = field(default_factory=list)


@dataclass
class PnachFile:
    sections: list[PnachSection]
    gametitle: str | None = None
    comments: list[str] = field(default_factory=list)
    serial: str | None = None  # from the file name, e.g. SLUS-12345
    crc: int | None = None  # from the file name: the game version it was made for
    source_name: str | None = None
    warnings: list[str] = field(default_factory=list)

    def find(self, name: str) -> list[PnachSection]:
        wanted = name.strip().casefold()
        return [s for s in self.sections if s.name.casefold() == wanted]


def _hex(text: str) -> int | None:
    match = _HEX.fullmatch(text.strip())
    return int(match.group(1), 16) if match else None


def _strip_comment(value: str) -> str:
    return value.split("//", 1)[0].strip()


def _parse_patch_line(line_no: int, kind: str, value: str, raw: str) -> PatchLine:
    line = PatchLine(line_no=line_no, kind=kind, raw=raw)
    if kind == "dpatch":
        return line  # dynamic (search-and-replace) patch; never built in
    parts = [p.strip() for p in value.split(",")]
    if len(parts) != 5:
        line.error = "a patch line needs 5 parts: when, processor, address, type, value"
        return line
    line.place, line.cpu, address_text, type_text, line.value = parts
    line.cpu = line.cpu.upper()
    line.type = type_text.lower()
    address = _hex(address_text)
    if address is None or address > 0xFFFFFFFF:
        line.error = f"the address {address_text!r} isn't a hexadecimal number"
        return line
    line.address = address
    if line.type not in KNOWN_TYPES:
        line.error = f"unknown patch type {type_text!r}"
    elif line.type == "bytes":
        text = line.value[2:] if line.value.lower().startswith("0x") else line.value
        if not text or len(text) % 2 or _hex(text) is None:
            line.error = "a 'bytes' value must be an even number of hexadecimal digits"
        else:
            line.value = text
    elif _hex(line.value) is None:
        line.error = f"the value {line.value!r} isn't a hexadecimal number"
    return line


def parse_pnach(text: str, *, source_name: str | None = None) -> PnachFile:
    """Parse pnach text. ``source_name`` (the file name) supplies serial and CRC."""
    result = PnachFile(sections=[], source_name=source_name)
    unnamed = PnachSection(name=UNNAMED_SECTION)
    current: PnachSection | None = None

    for line_no, raw_line in enumerate(text.lstrip("﻿").splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("//") or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = PnachSection(name=line[1:-1].strip() or UNNAMED_SECTION)
            result.sections.append(current)
            continue
        key, sep, value = line.partition("=")
        if not sep:
            result.warnings.append(f"Line {line_no} was ignored: {line}")
            continue
        key = key.strip().lower()
        value = value.strip()
        target = current or unnamed
        if key in _TEXT_KEYS:  # free text: may contain "//" in links
            if key == "gametitle":
                result.gametitle = value
            elif key == "author":
                target.author = value
            elif key == "description":
                target.description.append(value)
            elif current is None:
                result.comments.append(value)
            else:
                current.comments.append(value)
            continue
        value = _strip_comment(value)
        if key in ("patch", "dpatch"):
            target.lines.append(_parse_patch_line(line_no, key, value, line))
        else:
            target.settings[key] = value

    if unnamed.lines:
        result.sections.insert(0, unnamed)

    seen: set[str] = set()
    for section in result.sections:
        folded = section.name.casefold()
        if folded in seen:
            result.warnings.append(f"More than one patch is named {section.name!r}.")
        seen.add(folded)

    if source_name:
        stem = Path(source_name).stem
        match = _FILENAME.search(stem)
        if match:
            result.serial = match.group(1).upper()
            result.crc = int(match.group(2), 16)
        elif _FILENAME_CRC_ONLY.fullmatch(stem):
            result.crc = int(stem, 16)
    return result


def load_pnach(path: str | Path) -> PnachFile:
    path = Path(path)
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        raise PnachError(f"The patch file {path.name} doesn't exist.") from None
    except OSError as exc:
        raise PnachError(
            f"The patch file {path.name} couldn't be opened ({exc.strerror})."
        ) from None
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = data.decode("latin-1")
    pnach = parse_pnach(text, source_name=path.name)
    if not pnach.sections:
        raise PnachError(f"The file {path.name} doesn't contain any patches.")
    return pnach

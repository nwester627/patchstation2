"""Minimal ELF reader for PS2 main programs (32-bit, little-endian MIPS)."""

from __future__ import annotations

import struct
from dataclasses import dataclass

from .errors import NotPS2Image

PT_LOAD = 1
SHT_NOBITS = 8
EM_MIPS = 8

# PS2 programs see the same memory through several mirrors (cached, uncached,
# kernel segments). Patches may use any of them, so compare physical addresses.
ADDRESS_MASK = 0x1FFFFFFF

NOT_PS2_PROGRAM = (
    "The game's main program isn't in the format PS2 games use. "
    "This doesn't look like a PS2 disc image."
)


@dataclass(frozen=True)
class Segment:
    type: int
    offset: int
    vaddr: int
    filesz: int
    memsz: int
    flags: int


@dataclass(frozen=True)
class Section:
    type: int
    offset: int
    size: int


class Elf:
    def __init__(self, data: bytes | bytearray) -> None:
        self.size = len(data)
        if len(data) < 52 or data[:4] != b"\x7fELF":
            raise NotPS2Image(NOT_PS2_PROGRAM)
        if data[4] != 1 or data[5] != 1:  # 32-bit, little-endian
            raise NotPS2Image(NOT_PS2_PROGRAM)
        machine = struct.unpack_from("<H", data, 18)[0]
        if machine != EM_MIPS:
            raise NotPS2Image(NOT_PS2_PROGRAM)
        self.entry = struct.unpack_from("<I", data, 24)[0]
        phoff, shoff = struct.unpack_from("<II", data, 28)
        phentsize, phnum, shentsize, shnum = struct.unpack_from("<HHHH", data, 42)
        if phnum == 0 or phentsize < 32 or phoff + phnum * phentsize > len(data):
            raise NotPS2Image(NOT_PS2_PROGRAM)
        self.header_end = max(52, phoff + phnum * phentsize)

        self.segments: list[Segment] = []
        for k in range(phnum):
            fields = struct.unpack_from("<IIIIIII", data, phoff + k * phentsize)
            typ, off, vaddr, _paddr, filesz, memsz, flags = fields
            if typ == PT_LOAD and off + filesz > len(data):
                raise NotPS2Image(NOT_PS2_PROGRAM)
            self.segments.append(Segment(typ, off, vaddr, filesz, memsz, flags))
        if not any(s.type == PT_LOAD for s in self.segments):
            raise NotPS2Image(NOT_PS2_PROGRAM)

        # Section headers are optional for loading; tolerate them being absent or junk.
        self.sections: list[Section] = []
        self.section_table: tuple[int, int] | None = None
        if shoff and shnum and shentsize >= 40 and shoff + shnum * shentsize <= len(data):
            self.section_table = (shoff, shnum * shentsize)
            for k in range(shnum):
                _name, typ, _flags, _addr, off, size = struct.unpack_from(
                    "<IIIIII", data, shoff + k * shentsize
                )
                if typ != SHT_NOBITS and size and off + size <= len(data):
                    self.sections.append(Section(typ, off, size))

    @property
    def load_segments(self) -> list[Segment]:
        return [s for s in self.segments if s.type == PT_LOAD]

    def file_offset(self, vaddr: int, length: int) -> int | None:
        """File offset where ``length`` bytes at ``vaddr`` are stored, or None."""
        addr = vaddr & ADDRESS_MASK
        for seg in self.load_segments:
            start = seg.vaddr & ADDRESS_MASK
            if start <= addr and addr + length <= start + seg.filesz:
                return seg.offset + addr - start
        return None

    def in_zeroed_memory(self, vaddr: int) -> bool:
        """True if ``vaddr`` is program memory that starts as zeros (not stored in the file)."""
        addr = vaddr & ADDRESS_MASK
        for seg in self.load_segments:
            start = seg.vaddr & ADDRESS_MASK
            if start + seg.filesz <= addr < start + seg.memsz:
                return True
        return False

    def used_ranges(self) -> list[tuple[int, int]]:
        """File byte ranges (start, end) that hold headers, loaded code/data or sections."""
        ranges = [(0, self.header_end)]
        ranges += [(s.offset, s.offset + s.filesz) for s in self.load_segments if s.filesz]
        ranges += [(s.offset, s.offset + s.size) for s in self.sections]
        if self.section_table:
            start, length = self.section_table
            ranges.append((start, start + length))
        return ranges

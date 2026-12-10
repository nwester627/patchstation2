"""The PS2 "ID code" (CRC) and how to keep it unchanged after patching.

PCSX2 identifies a game by XOR-ing every 32-bit little-endian word of its main
program (ELF) file. Emulators, patch collections and cover databases key on
this value. (RetroAchievements doesn't: it hashes the program's full contents,
so a patched disc gets a new RetroAchievements hash.)

XOR is its own inverse, so after changing some bytes we can restore the
original value by writing one "compensation word" (old CRC XOR new CRC) into a
spot of the file that the PS2 never loads into memory: padding between the
ELF headers and the program data, for example.
"""

from __future__ import annotations

from .elf import Elf
from .errors import UnsupportedImage


def elf_crc(data: bytes | bytearray) -> int:
    """XOR of all whole 32-bit little-endian words of ``data``."""
    buf = bytes(data[: len(data) // 4 * 4])
    # Fold the buffer in half repeatedly; big-int XOR runs at C speed.
    while len(buf) > 4:
        if (len(buf) // 4) % 2:
            buf += b"\0\0\0\0"
        half = len(buf) // 2
        folded = int.from_bytes(buf[:half], "little") ^ int.from_bytes(buf[half:], "little")
        buf = folded.to_bytes(half, "little")
    return int.from_bytes(buf, "little") if buf else 0


def find_compensation_offset(elf: Elf, data: bytes | bytearray) -> int:
    """Return the file offset of a 4-byte-aligned, all-zero word that is never loaded.

    The word lies outside the ELF headers, every loaded segment, every section
    and the section table, so changing it has no effect on the running game.
    """
    limit = len(data) // 4 * 4
    gaps: list[tuple[int, int]] = []
    cursor = 0
    for start, end in sorted(elf.used_ranges()):
        if start > cursor:
            gaps.append((cursor, start))
        cursor = max(cursor, end)
    gaps.append((cursor, limit))
    for gap_start, gap_end in gaps:
        offset = gap_start + (-gap_start % 4)
        while offset + 4 <= min(gap_end, limit):
            if data[offset : offset + 4] == b"\0\0\0\0":
                return offset
            offset += 4
    raise UnsupportedImage(
        "There's no spare space in this game's main program to keep its ID code "
        "unchanged, so PatchStation2 won't patch it."
    )

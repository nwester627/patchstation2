"""Build synthetic PS2-like disc images for tests. No real game data anywhere.

The fake main program is a valid little-endian MIPS ELF with one loaded
segment (0x2000 bytes of pseudo-random "code" at 0x00100000, followed by
0x1000 bytes of zero-initialized memory), section headers, and zero padding
between the headers and the code, like real PS2 programs.
"""

from __future__ import annotations

import hashlib
import struct
from pathlib import Path

from patchstation2.core.sectors import USER_SIZE, make_raw_sector

BOOT_NAME = "SLUS_123.45"
SERIAL = "SLUS-12345"
VADDR = 0x00100000
CODE_OFFSET = 0x1000
CODE_SIZE = 0x2000
BSS_SIZE = 0x1000


def pseudo_random(n: int, seed: bytes = b"patchstation2") -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < n:
        out += hashlib.sha256(seed + counter.to_bytes(4, "little")).digest()
        counter += 1
    return bytes(out[:n])


def make_elf(seed: bytes = b"patchstation2", *, sections: bool = True) -> bytes:
    shstrtab = b"\0.text\0.bss\0.shstrtab\0"
    code = pseudo_random(CODE_SIZE, seed)
    body = bytearray(CODE_OFFSET) + code
    strtab_off = len(body)
    body += shstrtab
    body += bytes(-len(body) % 4)
    shoff = len(body) if sections else 0
    shnum = 4 if sections else 0

    header = bytearray(52)
    header[0:4] = b"\x7fELF"
    header[4], header[5], header[6] = 1, 1, 1  # 32-bit, little-endian, version 1
    struct.pack_into("<HHI", header, 16, 2, 8, 1)  # executable, MIPS, version
    struct.pack_into("<III", header, 24, VADDR, 52, shoff)  # entry, phoff, shoff
    struct.pack_into("<IHHHHHH", header, 36, 0, 52, 32, 1, 40, shnum, 3 if sections else 0)
    body[0:52] = header
    phdr = struct.pack("<IIIIIIII", 1, CODE_OFFSET, VADDR, VADDR, CODE_SIZE,
                       CODE_SIZE + BSS_SIZE, 7, 0x10)
    body[52:84] = phdr
    if sections:
        def sh(name: int, typ: int, flags: int, addr: int, off: int, size: int) -> bytes:
            return struct.pack("<IIIIIIIIII", name, typ, flags, addr, off, size, 0, 0, 4, 0)

        body += bytes(40)
        body += sh(1, 1, 6, VADDR, CODE_OFFSET, CODE_SIZE)
        body += sh(7, 8, 3, VADDR + CODE_SIZE, CODE_OFFSET + CODE_SIZE, BSS_SIZE)
        body += sh(12, 3, 0, 0, strtab_off, len(shstrtab))
    return bytes(body)


def _both16(v: int) -> bytes:
    return struct.pack("<H", v) + struct.pack(">H", v)


def _both32(v: int) -> bytes:
    return struct.pack("<I", v) + struct.pack(">I", v)


def _record(name: bytes, lba: int, size: int, is_dir: bool) -> bytes:
    length = 33 + len(name)
    length += length % 2
    rec = bytearray(length)
    rec[0] = length
    rec[2:10] = _both32(lba)
    rec[10:18] = _both32(size)
    rec[18:25] = bytes([100, 1, 1, 0, 0, 0, 0])
    rec[25] = 2 if is_dir else 0
    rec[28:32] = _both16(1)
    rec[32] = len(name)
    rec[33 : 33 + len(name)] = name
    return bytes(rec)


def make_iso(files: dict[str, bytes], volume_id: str = "SYNTH_GAME") -> bytes:
    """Build a 2048-byte-sector ISO 9660 image. Paths may have one folder level."""
    root_files = {k: v for k, v in files.items() if "/" not in k}
    folders: dict[str, dict[str, bytes]] = {}
    for key, value in files.items():
        if "/" in key:
            folder, name = key.split("/", 1)
            folders.setdefault(folder, {})[name] = value

    root_lba = 18
    folder_lba = {name: root_lba + 1 + i for i, name in enumerate(sorted(folders))}
    next_lba = root_lba + 1 + len(folders)
    placed: dict[str, tuple[int, bytes]] = {}
    for key in sorted(files):
        placed[key] = (next_lba, files[key])
        next_lba += max(1, (len(files[key]) + USER_SIZE - 1) // USER_SIZE)
    total = next_lba

    def directory(self_lba: int, parent_lba: int, entries: list[bytes]) -> bytes:
        data = _record(b"\0", self_lba, USER_SIZE, True)
        data += _record(b"\1", parent_lba, USER_SIZE, True)
        data += b"".join(entries)
        assert len(data) <= USER_SIZE
        return data.ljust(USER_SIZE, b"\0")

    image = bytearray(total * USER_SIZE)
    pvd = bytearray(USER_SIZE)
    pvd[0], pvd[1:6], pvd[6] = 1, b"CD001", 1
    pvd[8:40] = b"PLAYSTATION".ljust(32)
    pvd[40:72] = volume_id.encode().ljust(32)
    pvd[80:88] = _both32(total)
    pvd[128:132] = _both16(USER_SIZE)
    pvd[156:190] = _record(b"\0", root_lba, USER_SIZE, True)
    image[16 * USER_SIZE : 17 * USER_SIZE] = pvd
    term = bytearray(USER_SIZE)
    term[0], term[1:6], term[6] = 255, b"CD001", 1
    image[17 * USER_SIZE : 18 * USER_SIZE] = term

    root_entries = [_record(f"{n};1".encode(), placed[n][0], len(root_files[n]), False)
                    for n in sorted(root_files)]
    root_entries += [_record(n.encode(), folder_lba[n], USER_SIZE, True) for n in sorted(folders)]
    root = directory(root_lba, root_lba, root_entries)
    image[root_lba * USER_SIZE : (root_lba + 1) * USER_SIZE] = root
    for folder, content in folders.items():
        lba = folder_lba[folder]
        entries = [_record(f"{n};1".encode(), placed[f"{folder}/{n}"][0], len(content[n]), False)
                   for n in sorted(content)]
        image[lba * USER_SIZE : (lba + 1) * USER_SIZE] = directory(lba, root_lba, entries)
    for lba, data in placed.values():
        image[lba * USER_SIZE : lba * USER_SIZE + len(data)] = data
    return bytes(image)


def system_cnf(boot_path: str = BOOT_NAME) -> bytes:
    return f"BOOT2 = cdrom0:\\{boot_path};1\r\nVER = 1.00\r\nVMODE = NTSC\r\n".encode()


def make_game_iso(elf: bytes | None = None, *, boot_path: str = BOOT_NAME,
                  extra: dict[str, bytes] | None = None) -> bytes:
    files = {"SYSTEM.CNF": system_cnf(boot_path), boot_path.replace("\\", "/"): elf or make_elf()}
    files.update(extra or {})
    return make_iso(files)


def to_raw(iso: bytes, mode: int = 2) -> bytes:
    """Convert a 2048-byte-sector image into raw 2352-byte CD sectors."""
    return b"".join(
        bytes(make_raw_sector(lba, iso[lba * USER_SIZE : (lba + 1) * USER_SIZE], mode))
        for lba in range(len(iso) // USER_SIZE)
    )


def write(path: Path, data: bytes) -> Path:
    path.write_bytes(data)
    return path

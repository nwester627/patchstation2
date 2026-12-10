"""Read files inside an ISO 9660 file system and rewrite them in place.

PS2 discs carry ISO 9660 (often bridged with UDF). Both file systems point at
the same sectors, so changing a file's bytes in place, without changing its
size, keeps both valid.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

from .errors import NotPS2Image
from .sectors import NOT_PS2, USER_SIZE, SectorImage

_MAX_DIR_BYTES = 16 * 1024 * 1024


@dataclass(frozen=True)
class IsoEntry:
    name: str  # without the ";1" version suffix
    lba: int
    size: int
    is_dir: bool


class Iso9660:
    def __init__(self, image: SectorImage) -> None:
        self.image = image
        pvd = image.read(16)
        if pvd[0] != 1 or pvd[1:6] != b"CD001":
            raise NotPS2Image(NOT_PS2)
        block_size = struct.unpack_from("<H", pvd, 128)[0]
        if block_size != USER_SIZE:
            raise NotPS2Image(NOT_PS2)
        self.volume_id = pvd[40:72].decode("ascii", "replace").strip()
        root = self._parse_record(pvd, 156)
        if root is None or not root.is_dir:
            raise NotPS2Image(NOT_PS2)
        self.root = root

    @staticmethod
    def _parse_record(buf: bytes, pos: int) -> IsoEntry | None:
        length = buf[pos]
        if length < 34 or pos + length > len(buf):
            return None
        lba = struct.unpack_from("<I", buf, pos + 2)[0]
        size = struct.unpack_from("<I", buf, pos + 10)[0]
        flags = buf[pos + 25]
        name_len = buf[pos + 32]
        raw_name = buf[pos + 33 : pos + 33 + name_len]
        if raw_name in (b"\x00", b"\x01"):
            name = "." if raw_name == b"\x00" else ".."
        else:
            name = raw_name.decode("ascii", "replace").split(";")[0]
            if name.endswith("."):  # "NAME.;1" is how a name without extension is stored
                name = name[:-1]
        return IsoEntry(name=name, lba=lba, size=size, is_dir=bool(flags & 0x02))

    def list_dir(self, directory: IsoEntry) -> list[IsoEntry]:
        if not directory.is_dir or directory.size > _MAX_DIR_BYTES:
            raise NotPS2Image(NOT_PS2)
        sectors = (directory.size + USER_SIZE - 1) // USER_SIZE
        data = self.image.read(directory.lba, sectors)
        entries: list[IsoEntry] = []
        pos = 0
        while pos < len(data):
            if data[pos] == 0:  # records never cross a sector: skip to the next one
                pos = (pos // USER_SIZE + 1) * USER_SIZE
                continue
            record = self._parse_record(data, pos)
            if record is None:
                raise NotPS2Image("This disc image's file list is damaged.")
            if record.name not in (".", ".."):
                entries.append(record)
            pos += data[pos]
        return entries

    def find(self, path: str) -> IsoEntry | None:
        """Find a file by path (``\\`` or ``/`` separated, case-insensitive)."""
        parts = [p for p in path.replace("\\", "/").split("/") if p]
        current = self.root
        for i, part in enumerate(parts):
            wanted = part.split(";")[0].upper()
            match = next((e for e in self.list_dir(current) if e.name.upper() == wanted), None)
            if match is None:
                return None
            if i < len(parts) - 1 and not match.is_dir:
                return None
            current = match
        return current if parts else None

    def read_file(self, entry: IsoEntry) -> bytes:
        sectors = (entry.size + USER_SIZE - 1) // USER_SIZE
        return self.image.read(entry.lba, sectors)[: entry.size]

    def write_file(
        self, entry: IsoEntry, new_data: bytes | bytearray, old_data: bytes
    ) -> list[int]:
        """Rewrite the sectors of ``entry`` whose contents changed.

        ``new_data`` must be exactly as long as the file. Returns the LBAs written.
        """
        if len(new_data) != entry.size or len(old_data) != entry.size:
            raise ValueError("a file can only be rewritten at its original size")
        written: list[int] = []
        for k in range((entry.size + USER_SIZE - 1) // USER_SIZE):
            start = k * USER_SIZE
            chunk_new = bytes(new_data[start : start + USER_SIZE])
            if chunk_new == old_data[start : start + USER_SIZE]:
                continue
            if len(chunk_new) < USER_SIZE:  # last sector: keep what follows the file
                tail = self.image.read(entry.lba + k)[len(chunk_new) :]
                chunk_new += tail
            self.image.write(entry.lba + k, chunk_new)
            written.append(entry.lba + k)
        return written

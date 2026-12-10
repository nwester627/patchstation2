"""Sector-level access to disc images.

A PS2 disc image stores 2048 bytes of file data per sector. Plain ISO images
hold exactly that. Raw CD images (``.bin`` from a ``.cue``, or extracted from a
CD-type CHD) hold 2352 bytes per sector: a sync pattern, an address header,
the 2048 data bytes, and error-detection (EDC) and error-correction (ECC)
codes. When a raw sector is rewritten its EDC and ECC are recomputed, so the
sector stays valid for emulators, burners and real drives.

EDC/ECC follow ECMA-130 (CD-ROM): EDC is a 32-bit CRC with the polynomial
x^32 + x^31 + x^16 + x^15 + x^4 + x^3 + x + 1; ECC is two Reed-Solomon product
codes (P and Q) over GF(2^8) with the field polynomial x^8 + x^4 + x^3 + x^2 + 1.
"""

from __future__ import annotations

import os
from pathlib import Path
from types import TracebackType

from .errors import NotPS2Image, UnsupportedImage

USER_SIZE = 2048
RAW_SIZE = 2352
SYNC = b"\x00" + b"\xff" * 10 + b"\x00"

NOT_PS2 = "This doesn't look like a PS2 disc image."


# --- EDC -------------------------------------------------------------------


def _make_edc_table() -> list[int]:
    table = []
    for i in range(256):
        value = i
        for _ in range(8):
            value = (value >> 1) ^ (0xD8018001 if value & 1 else 0)
        table.append(value)
    return table


_EDC_TABLE = _make_edc_table()


def edc(data: bytes | bytearray | memoryview, value: int = 0) -> int:
    """Return the CD-ROM EDC (a reflected CRC-32, initial value 0, no final XOR)."""
    table = _EDC_TABLE
    for byte in data:
        value = (value >> 8) ^ table[(value ^ byte) & 0xFF]
    return value


# --- ECC -------------------------------------------------------------------

# _ECC_F[x] = x * alpha;  _ECC_B[x * (1 + alpha)] = x   (alpha = 2 in GF(2^8)/0x11D)
_ECC_F = [0] * 256
_ECC_B = [0] * 256
for _i in range(256):
    _j = (_i << 1) ^ (0x11D if _i & 0x80 else 0)
    _ECC_F[_i] = _j
    _ECC_B[_i ^ _j] = _i
del _i, _j

ECC_P_OFFSET = 0x81C  # 2076: 172 bytes of P parity
ECC_Q_OFFSET = 0x8C8  # 2248: 104 bytes of Q parity
_ECC_BASE = 12  # parity covers the sector from the header (byte 12) on


def _ecc_block(
    sector: bytearray,
    major_count: int,
    minor_count: int,
    major_mult: int,
    minor_inc: int,
    dest: int,
) -> None:
    """Compute one set of RS(n, n-2) parity bytes (P or Q) into ``sector``."""
    size = major_count * minor_count
    f, b_table = _ECC_F, _ECC_B
    for major in range(major_count):
        index = (major >> 1) * major_mult + (major & 1)
        acc_a = 0
        acc_b = 0
        for _ in range(minor_count):
            temp = sector[_ECC_BASE + index]
            index += minor_inc
            if index >= size:
                index -= size
            acc_a ^= temp
            acc_b ^= temp
            acc_a = f[acc_a]
        acc_a = b_table[f[acc_a] ^ acc_b]
        sector[dest + major] = acc_a
        sector[dest + major + major_count] = acc_a ^ acc_b


def ecc_fill(sector: bytearray) -> None:
    """Write the P and Q parity of a 2352-byte sector in place."""
    _ecc_block(sector, 86, 24, 2, 86, ECC_P_OFFSET)
    _ecc_block(sector, 52, 43, 86, 88, ECC_Q_OFFSET)


def _user_offset(sector: bytes | bytearray) -> int:
    mode = sector[15]
    if mode == 2:
        if sector[18] & 0x20:
            raise UnsupportedImage(
                "Part of this disc uses a CD format for video or audio streams "
                "(Mode 2 Form 2), which PatchStation2 can't change."
            )
        return 24
    return 16  # Mode 1, or an empty Mode 0 sector


def encode_raw(template: bytes | bytearray, user: bytes | bytearray) -> bytearray:
    """Rebuild a raw sector with new user data, keeping its header and subheader.

    EDC and ECC are recomputed.
    """
    if len(template) != RAW_SIZE or len(user) != USER_SIZE:
        raise ValueError("encode_raw needs a 2352-byte sector and 2048 bytes of data")
    sector = bytearray(template)
    mode = sector[15]
    if mode == 1:
        sector[16:2064] = user
        sector[2064:2068] = edc(sector[0:2064]).to_bytes(4, "little")
        sector[2068:2076] = bytes(8)
        ecc_fill(sector)
    elif mode == 2:
        _user_offset(sector)  # refuses Form 2
        sector[24:2072] = user
        sector[2072:2076] = edc(sector[16:2072]).to_bytes(4, "little")
        header = bytes(sector[12:16])
        sector[12:16] = bytes(4)  # Mode 2 ECC is computed with a zero header
        ecc_fill(sector)
        sector[12:16] = header
    else:
        raise UnsupportedImage("This disc has an empty sector where file data was expected.")
    return sector


def _bcd(value: int) -> int:
    return ((value // 10) << 4) | (value % 10)


def make_raw_sector(lba: int, user: bytes | bytearray, mode: int = 2) -> bytearray:
    """Build a complete raw Mode 1 or Mode 2 Form 1 sector for ``lba``."""
    frames = lba + 150  # the first data sector sits 2 seconds into the disc
    template = bytearray(RAW_SIZE)
    template[0:12] = SYNC
    template[12] = _bcd(frames // (60 * 75))
    template[13] = _bcd((frames // 75) % 60)
    template[14] = _bcd(frames % 75)
    template[15] = mode
    if mode == 2:
        template[16:24] = b"\x00\x00\x08\x00" * 2  # subheader: Form 1 data
    return encode_raw(template, user)


def raw_sector_ok(sector: bytes | bytearray) -> bool:
    """True when a raw sector's stored EDC and ECC match its contents."""
    if len(sector) != RAW_SIZE or sector[0:12] != SYNC or sector[15] not in (1, 2):
        return False
    if sector[15] == 2 and sector[18] & 0x20:
        return True  # Form 2 sectors are never rewritten by us
    start = _user_offset(sector)
    rebuilt = encode_raw(sector, sector[start : start + USER_SIZE])
    return rebuilt == bytearray(sector)


# --- Image access ------------------------------------------------------------


class SectorImage:
    """Read and write the 2048-byte data of logical sectors in an image file."""

    def __init__(self, path: str | os.PathLike[str], *, writable: bool = False) -> None:
        self.path = Path(path)
        try:
            self._file = open(self.path, "r+b" if writable else "rb")
        except FileNotFoundError:
            raise NotPS2Image(f"The file {self.path.name} doesn't exist.") from None
        except PermissionError:
            raise NotPS2Image(
                f"PatchStation2 isn't allowed to open {self.path.name}. "
                "Check that no other program is using it."
            ) from None
        try:
            self._detect()
        except BaseException:
            self._file.close()
            raise

    def _detect(self) -> None:
        size = os.fstat(self._file.fileno()).st_size
        self._file.seek(16 * RAW_SIZE)
        raw_head = self._file.read(16)
        self._file.seek(16 * USER_SIZE + 1)
        cooked_magic = self._file.read(5)
        if size >= 17 * RAW_SIZE and raw_head[:12] == SYNC:
            self.raw = True
            self.sector_size = RAW_SIZE
        elif cooked_magic == b"CD001":
            self.raw = False
            self.sector_size = USER_SIZE
        else:
            raise NotPS2Image(NOT_PS2)
        self.sector_count = size // self.sector_size

    @property
    def format_name(self) -> str:
        if self.raw:
            return "raw CD, 2352-byte sectors"
        return "2048-byte sectors"

    def _check_range(self, lba: int, count: int) -> None:
        if lba < 0 or count < 0 or lba + count > self.sector_count:
            raise NotPS2Image(
                "This disc image is shorter than its own file list says. "
                "The file may be incomplete or damaged."
            )

    def read(self, lba: int, count: int = 1) -> bytes:
        """Return the user data of ``count`` sectors starting at ``lba``."""
        self._check_range(lba, count)
        self._file.seek(lba * self.sector_size)
        data = self._file.read(count * self.sector_size)
        if not self.raw:
            return data
        out = bytearray()
        for k in range(count):
            sector = data[k * RAW_SIZE : (k + 1) * RAW_SIZE]
            start = _user_offset(sector)
            out += sector[start : start + USER_SIZE]
        return bytes(out)

    def read_raw(self, lba: int) -> bytes:
        """Return one whole stored sector (2048 or 2352 bytes)."""
        self._check_range(lba, 1)
        self._file.seek(lba * self.sector_size)
        return self._file.read(self.sector_size)

    def write(self, lba: int, user: bytes | bytearray) -> None:
        """Overwrite the user data of whole sectors starting at ``lba``."""
        if len(user) % USER_SIZE:
            raise ValueError("write() needs whole 2048-byte sectors")
        count = len(user) // USER_SIZE
        self._check_range(lba, count)
        if not self.raw:
            self._file.seek(lba * USER_SIZE)
            self._file.write(user)
            return
        for k in range(count):
            self._file.seek((lba + k) * RAW_SIZE)
            template = self._file.read(RAW_SIZE)
            sector = encode_raw(template, user[k * USER_SIZE : (k + 1) * USER_SIZE])
            self._file.seek((lba + k) * RAW_SIZE)
            self._file.write(sector)

    def flush(self) -> None:
        self._file.flush()
        os.fsync(self._file.fileno())

    def close(self) -> None:
        self._file.close()

    def __enter__(self) -> SectorImage:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.close()

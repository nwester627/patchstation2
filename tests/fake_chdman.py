"""Stand-in for chdman in tests.

A "fake CHD" is a real CHD v5 header (so size detection works) followed by a
4-byte kind tag (b"DVD " or b"CHT2") and the uncompressed image. For CD kind
the payload is the .bin; the .cue is regenerated on extraction.
"""

from __future__ import annotations

import os
import struct
import sys
import time
from pathlib import Path

HEADER = 124


def write_fake_chd(path: Path, payload: bytes, kind: bytes) -> None:
    header = bytearray(HEADER)
    header[0:8] = b"MComprHD"
    struct.pack_into(">II", header, 8, HEADER, 5)
    struct.pack_into(">Q", header, 32, len(payload))
    path.write_bytes(bytes(header) + kind + payload)


def _read(path: Path) -> tuple[bytes, bytes]:
    data = path.read_bytes()
    if data[:8] != b"MComprHD":
        raise SystemExit("not a CHD")
    return data[HEADER : HEADER + 4], data[HEADER + 4 :]


def main(argv: list[str]) -> int:
    command, rest = argv[0], argv[1:]
    opts = dict(zip(rest[::2], rest[1::2], strict=False))
    if command == "info":
        kind, _ = _read(Path(opts["-i"]))
        print(f"Metadata:     Tag='{kind.decode()}'  Index=0  Length=10 bytes")
    elif command == "extractdvd":
        _, payload = _read(Path(opts["-i"]))
        Path(opts["-o"]).write_bytes(payload)
    elif command == "extractcd":
        _, payload = _read(Path(opts["-i"]))
        bin_path = Path(opts["-ob"])
        bin_path.write_bytes(payload)
        Path(opts["-o"]).write_text(
            f'FILE "{bin_path.name}" BINARY\n  TRACK 01 MODE2/2352\n    INDEX 01 00:00:00\n'
        )
    elif command in ("createdvd", "createcd"):
        time.sleep(float(os.environ.get("FAKE_CHDMAN_CREATE_DELAY", "0")))  # a slow compress
        source, out = Path(opts["-i"]), Path(opts["-o"])
        if out.exists():
            print("Error: file already exists", file=sys.stderr)
            return 1
        if command == "createcd":
            line = next(x for x in source.read_text().splitlines() if x.strip().startswith("FILE"))
            payload = (source.parent / line.split('"')[1]).read_bytes()
            write_fake_chd(out, payload, b"CHT2")
        else:
            write_fake_chd(out, source.read_bytes(), b"DVD ")
    elif command == "verify":
        _read(Path(opts["-i"]))
        print("Overall SHA1 verification successful!")
    else:
        print(f"unknown command {command}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

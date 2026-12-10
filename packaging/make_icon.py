"""Pack the icon PNGs in assets/ into assets/icon.ico, and copy them into the app.

Run:  python packaging/make_icon.py

assets/icon.ico is used by the .exe files and the installer. The window loads the same PNGs
from patchstation2/gui/icons/, which this script keeps in step with assets/.
Each size is drawn separately in Figma (16-40 px use the simplified console + "2"), so the
PNGs are stored as they are, never rescaled. Windows Vista and later read PNG-compressed
.ico entries at every size.
"""

from __future__ import annotations

import shutil
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
APP_ICONS = ROOT / "patchstation2" / "gui" / "icons"
SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def png_size(data: bytes) -> tuple[int, int]:
    if data[:8] != PNG_SIGNATURE or data[12:16] != b"IHDR":
        raise ValueError("not a PNG file")
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def build_ico(images: list[bytes]) -> bytes:
    header = struct.pack("<HHH", 0, 1, len(images))  # reserved, type 1 = icon, image count
    offset = len(header) + 16 * len(images)
    entries, blobs = b"", b""
    for data in images:
        width, height = png_size(data)
        entries += struct.pack(
            "<BBBBHHII",
            width % 256,  # 0 means 256
            height % 256,
            0,  # no palette
            0,  # reserved
            1,  # colour planes
            32,  # bits per pixel
            len(data),
            offset,
        )
        blobs += data
        offset += len(data)
    return header + entries + blobs


def main() -> int:
    images = []
    for size in SIZES:
        path = ASSETS / f"icon-{size}.png"
        data = path.read_bytes()
        if png_size(data) != (size, size):
            print(f"{path.name} is {png_size(data)}, expected {size}x{size}", file=sys.stderr)
            return 1
        images.append(data)
    out = ASSETS / "icon.ico"
    out.write_bytes(build_ico(images))
    print(f"wrote {out} ({len(SIZES)} sizes)")
    APP_ICONS.mkdir(exist_ok=True)
    for size in SIZES:
        shutil.copyfile(ASSETS / f"icon-{size}.png", APP_ICONS / f"icon-{size}.png")
    print(f"copied {len(SIZES)} PNGs to {APP_ICONS}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

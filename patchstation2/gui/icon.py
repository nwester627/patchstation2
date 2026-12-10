"""The PatchStation2 icon, for the window's title bar and the taskbar."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QIcon

ICON_DIR = Path(__file__).resolve().parent / "icons"
# Drawn separately for each size (packaging/make_icon.py copies them here from assets/).
ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)


def app_icon() -> QIcon:
    """Every size of the icon, so Qt never has to scale one. Empty if the files are missing."""
    icon = QIcon()
    for size in ICON_SIZES:
        path = ICON_DIR / f"icon-{size}.png"
        if path.is_file():
            icon.addFile(str(path))
    return icon

"""Take the README screenshots of the PatchStation2 window, in a light and a dark theme.

Run:  python packaging/screenshots.py

Writes docs/screenshots/main-light.png and docs/screenshots/main-dark.png. The window is drawn
offscreen (nothing appears on screen) with a made-up game and patch collection in a temporary
folder, so your real cache and settings are never touched. The app has no theme of its own, so
both images use the Fusion style with a plain light or dark palette, which makes the pair match.
"""

from __future__ import annotations

import os
import sys
import tempfile
import zipfile
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"  # before Qt loads: no window ever shows
_FONTS = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
if _FONTS.is_dir():  # the offscreen plugin finds no fonts on its own and draws empty boxes
    os.environ["QT_QPA_FONTDIR"] = str(_FONTS)
os.environ["QT_SCALE_FACTOR"] = "2"  # a 2x pixel ratio, so the PNGs stay sharp on retina screens

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # the repo checkout, and tests/synth.py for the made-up disc

from PySide6.QtCore import Qt, QThreadPool  # noqa: E402
from PySide6.QtGui import QColor, QFont, QPalette  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from patchstation2.core.crc import elf_crc  # noqa: E402
from patchstation2.core.settings import Settings, save_settings  # noqa: E402
from patchstation2.gui.main_window import MainWindow  # noqa: E402
from tests import synth  # noqa: E402

OUT = ROOT / "docs" / "screenshots"
SIZE = (1100, 640)  # logical pixels
SERIAL = "SLUS-12345"
PNACH = """gametitle=Starlight Racer (NTSC-U) [SLUS-12345]
[Widescreen 16:9]
author=tester
description=Wider view for 16:9 screens.
patch=1,EE,00100010,word,3F400000
patch=1,EE,00100020,word,3F100000

[No Interlacing]
author=tester
description=Turns off the flickering interlace effect.
patch=0,EE,00100100,short,0000

[Remove Bloom]
patch=1,EE,00100200,word,00000000

[Skip Intro Videos]
patch=1,EE,00100300,word,24020000

[Skip Loading Screens]
description=Only the first of these two edits fits on the disc.
patch=1,EE,00100500,word,00000000
patch=1,EE,00102010,word,00000000

[Cheat Menu]
description=Added while the game runs, so it can't be built in.
patch=1,EE,E0010001,extended,00100100
patch=1,EE,20100300,extended,00000001

[60 FPS]
author=tester
description=Doubles the frame rate. Needs the emulator.
patch=1,EE,E0010001,extended,00100100
patch=1,EE,20100300,extended,00000001
"""


def build_game(folder: Path) -> Path:
    """Write a made-up game disc and a patch collection for it into folder."""
    elf = synth.make_elf(b"starlight-racer")
    iso = synth.write(folder / "Starlight Racer.iso", synth.make_game_iso(elf))
    with zipfile.ZipFile(folder / "patches.zip", "w") as zf:
        zf.writestr(f"{SERIAL}_{elf_crc(elf):08X}.pnach", PNACH)
    return iso


def settle(window: MainWindow) -> None:
    """Wait for background work and deliver its signals."""
    for _ in range(50):
        QThreadPool.globalInstance().waitForDone()
        for _ in range(3):
            QApplication.processEvents()
        if not window._busy:
            return
    raise RuntimeError("the window stayed busy")


def pick(window: MainWindow) -> None:
    """Tick two patches and select one, so the buttons are live and the details show."""
    tree = window.tree
    for i in range(2):
        item = tree.topLevelItem(i)
        if item is None:
            raise RuntimeError("the patch list is empty")
        item.setCheckState(0, Qt.CheckState.Checked)
    tree.setCurrentItem(tree.topLevelItem(0))
    window.detail.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)  # text is short
    QApplication.processEvents()


def make_palette(dark: bool) -> QPalette:
    """A plain palette: near-white on grey, or light text on charcoal."""
    if dark:
        window, base, text, button = "#2b2b2b", "#1e1e1e", "#e6e6e6", "#3a3a3a"
        disabled = "#7a7a7a"
    else:
        window, base, text, button = "#f0f0f0", "#ffffff", "#1a1a1a", "#e4e4e4"
        disabled = "#9a9a9a"
    palette = QPalette()
    for role, color in (
        (QPalette.ColorRole.Window, window),
        (QPalette.ColorRole.Base, base),
        (QPalette.ColorRole.AlternateBase, window),
        (QPalette.ColorRole.Button, button),
        (QPalette.ColorRole.WindowText, text),
        (QPalette.ColorRole.Text, text),
        (QPalette.ColorRole.ButtonText, text),
        (QPalette.ColorRole.ToolTipBase, base),
        (QPalette.ColorRole.ToolTipText, text),
        (QPalette.ColorRole.PlaceholderText, disabled),
        (QPalette.ColorRole.Highlight, "#2a82da"),
        (QPalette.ColorRole.HighlightedText, "#ffffff"),
        (QPalette.ColorRole.Link, "#5aa9f0" if dark else "#0a5fb4"),
        (QPalette.ColorRole.Mid, "#8a8a8a" if dark else "#a0a0a0"),
        (QPalette.ColorRole.Light, "#4a4a4a" if dark else "#ffffff"),
        (QPalette.ColorRole.Dark, "#151515" if dark else "#a0a0a0"),
    ):
        palette.setColor(role, QColor(color))
    for role in (
        QPalette.ColorRole.WindowText,
        QPalette.ColorRole.Text,
        QPalette.ColorRole.ButtonText,
    ):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(disabled))
    return palette


def shoot(window: MainWindow, dark: bool, path: Path) -> None:
    QApplication.setPalette(make_palette(dark))
    for _ in range(5):
        QApplication.processEvents()
    image = window.grab().toImage()
    if not image.save(str(path)):
        raise RuntimeError(f"could not write {path}")
    print(f"wrote {path} ({image.width()}x{image.height()})")


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        iso = build_game(folder)
        os.environ["PATCHSTATION2_CACHE"] = str(folder / "cache")
        os.environ["PATCHSTATION2_CONFIG"] = str(folder / "config")
        os.environ["PATCHSTATION2_PATCHES_URL"] = (folder / "patches.zip").as_uri()
        save_settings(Settings(download_patches=True))

        app = QApplication.instance() or QApplication(["patchstation2"])
        app.setApplicationName("PatchStation2")
        app.setStyle("Fusion")
        app.setFont(QFont("Segoe UI", 10))
        window = MainWindow()
        window.resize(*SIZE)
        window.open_game(iso)
        settle(window)
        pick(window)
        OUT.mkdir(parents=True, exist_ok=True)
        shoot(window, False, OUT / "main-light.png")
        shoot(window, True, OUT / "main-dark.png")
        window.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

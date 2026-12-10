"""Start the PatchStation2 window."""

from __future__ import annotations

import os
import sys
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtWidgets import QApplication

from .icon import app_icon
from .main_window import MainWindow


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)  # like the command line: no program name
    app = QApplication.instance() or QApplication(["patchstation2", *args])
    app.setApplicationName("PatchStation2")
    QApplication.setWindowIcon(app_icon())
    window = MainWindow()
    if os.environ.get("PATCHSTATION2_SELF_TEST"):  # release check: the window builds, then quit
        app.processEvents()
        window.close()
        # a build that lost the icon files fails here
        return 1 if QApplication.windowIcon().isNull() else 0
    window.show()
    if args:
        window.open_game(Path(args[0]))
    return app.exec()

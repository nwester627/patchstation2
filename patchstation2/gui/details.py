"""Text a user can copy into a bug report. No Qt in here, so it is easy to test."""

from __future__ import annotations

import platform
import re
import sys
import traceback
from pathlib import Path

from .. import __version__
from ..core.errors import PatchStationError


def _qt_version() -> str:
    try:
        import PySide6
    except ImportError:  # pragma: no cover - the GUI is an optional extra
        return "not installed"
    return str(PySide6.__version__)


def anonymize(text: str, home: str | None = None) -> str:
    """Replace the home folder with ``~``, whatever the case or slash direction."""
    home = str(Path.home()) if home is None else home
    parts = [re.escape(part) for part in re.split(r"[\\/]+", home.rstrip("\\/")) if part]
    if not parts:
        return text
    lead = r"[\\/]" if home.startswith(("/", "\\")) else ""
    pattern = lead + r"[\\/]+".join(parts) + r"(?!\w)"
    return re.sub(pattern, "~", text, flags=re.IGNORECASE)


def error_details(exc: BaseException) -> str:
    """Versions, the error, and (for unexpected errors) the traceback, without the user's name."""
    lines = [
        f"PatchStation2 {__version__}",
        f"Python {sys.version.split()[0]}",
        f"Qt (PySide6) {_qt_version()}",
        f"OS {platform.platform()}",
        "",
        f"{type(exc).__name__}: {exc}",
    ]
    if not isinstance(exc, PatchStationError):
        lines += ["", "".join(traceback.format_exception(exc)).rstrip()]
    return anonymize("\n".join(lines))

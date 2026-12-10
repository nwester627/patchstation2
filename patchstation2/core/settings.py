"""PatchStation2's few saved settings, kept in one small JSON file.

The only setting so far is whether PCSX2's patch collection may be downloaded.
It starts out unanswered (``None``), and nothing is downloaded until it is a
clear yes.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .errors import SettingsError

FILE_NAME = "settings.json"


def default_config_dir() -> Path:
    env = os.environ.get("PATCHSTATION2_CONFIG")
    if env:
        return Path(env)
    if sys.platform == "win32":
        base = os.environ.get("APPDATA")
        roaming = Path(base) if base else Path.home() / "AppData" / "Roaming"
        return roaming / "PatchStation2"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "PatchStation2"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    return (Path(xdg) if xdg else Path.home() / ".config") / "patchstation2"


def settings_path() -> Path:
    return default_config_dir() / FILE_NAME


def display_path(path: Path) -> str:
    """The path with the home folder shown as "~", so it can be shared safely."""
    try:
        relative = path.relative_to(Path.home())
    except ValueError:
        return str(path)
    return str(Path("~") / relative)


@dataclass
class Settings:
    download_patches: bool | None = None  # None: the user has never been asked


def load_settings() -> Settings:
    """The saved settings, or the defaults when the file is missing or damaged."""
    try:
        data = json.loads(settings_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Settings()
    if not isinstance(data, dict):
        return Settings()
    value = data.get("download_patches")
    return Settings(download_patches=value if isinstance(value, bool) else None)


def save_settings(settings: Settings) -> None:
    """Save atomically, so a crash never leaves a half-written file."""
    path = settings_path()
    tmp: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(prefix="settings-", suffix=".part", dir=path.parent)
        tmp = Path(name)
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump({"download_patches": settings.download_patches}, out, indent=2)
            out.write("\n")
        os.replace(tmp, path)
    except OSError as exc:
        raise SettingsError(
            f"PatchStation2 couldn't save its settings to {display_path(path)} ({exc.strerror})."
        ) from None
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)

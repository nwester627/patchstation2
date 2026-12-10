"""Work with CHD files through MAME's ``chdman`` tool.

chdman is a separate program (GPL-2.0), run as a subprocess and never linked
into PatchStation2. It is looked up in this order: an explicit path, the
``PATCHSTATION2_CHDMAN`` environment variable, a copy shipped with
PatchStation2 (beside the installed program, or in ``patchstation2/bin``),
then the system PATH.
"""

from __future__ import annotations

import os
import re
import shutil
import struct
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from .cancel import CancelToken
from .errors import ChdmanError, NotPS2Image

CHD_MAGIC = b"MComprHD"
_TAG = re.compile(r"Tag='(\w{3,4}) ?'")
_CD_TAGS = {"CHT2", "CHTR", "CHCD"}

MISSING = (
    "Working with .chd files needs chdman, a free tool from the MAME project. "
    "Install it so PatchStation2 can find it."
)
MISSING_HINT = "Or give its location with --chdman."


def is_chd(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(8) == CHD_MAGIC
    except OSError:
        return False


def chd_logical_size(path: Path) -> int | None:
    """Uncompressed size recorded in a CHD header (v3 to v5), or None."""
    try:
        with open(path, "rb") as f:
            header = f.read(48)
    except OSError:
        return None
    if len(header) < 40 or header[:8] != CHD_MAGIC:
        return None
    version = struct.unpack_from(">I", header, 12)[0]
    if version == 5:
        return int(struct.unpack_from(">Q", header, 32)[0])
    if version in (3, 4):
        return int(struct.unpack_from(">Q", header, 28)[0])
    return None


def _bundled_locations(exe: str) -> list[Path]:
    """Where a copy shipped with PatchStation2 lives: beside the installed program
    (``chdman/`` next to the .exe) or inside the package (``patchstation2/bin``)."""
    places = [Path(__file__).resolve().parent.parent / "bin" / exe]
    if getattr(sys, "frozen", False):
        places.insert(0, Path(sys.executable).resolve().parent / "chdman" / exe)
    return places


def find_chdman(explicit: Sequence[str] | str | None = None) -> list[str]:
    """Return the command (argv prefix) that runs chdman."""
    if explicit:
        if isinstance(explicit, str):
            if not Path(explicit).is_file() and not shutil.which(explicit):
                raise ChdmanError(f"chdman wasn't found at {explicit}.")
            return [explicit]
        return list(explicit)
    env = os.environ.get("PATCHSTATION2_CHDMAN")
    if env:
        return find_chdman(env)
    exe = "chdman.exe" if sys.platform == "win32" else "chdman"
    for bundled in _bundled_locations(exe):
        if bundled.is_file():
            return [str(bundled)]
    found = shutil.which("chdman")
    if found:
        return [found]
    raise ChdmanError(MISSING, cli_hint=MISSING_HINT)


class Chdman:
    def __init__(self, command: Sequence[str], cancel: CancelToken | None = None) -> None:
        self.command = list(command)
        self.cancel = cancel

    def _run(self, *args: str) -> str:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # never flash a console window
        try:
            proc = subprocess.Popen(
                [*self.command, *args],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=flags,
            )
        except FileNotFoundError:
            raise ChdmanError(MISSING, cli_hint=MISSING_HINT) from None
        except OSError as exc:
            raise ChdmanError(f"chdman couldn't be started ({exc.strerror}).") from None
        while True:
            try:
                stdout, stderr = proc.communicate(timeout=0.25)
                break
            except subprocess.TimeoutExpired:
                if self.cancel is not None and self.cancel.cancelled:
                    proc.kill()
                    proc.communicate()
                    self.cancel.check()
        output = (stdout or "") + (stderr or "")
        if proc.returncode != 0:
            tail = "\n".join(line for line in output.replace("\r", "\n").splitlines() if line)
            tail = "\n".join(tail.splitlines()[-5:])
            raise ChdmanError(f"chdman {args[0]} failed:\n{tail}")
        return output

    def kind(self, chd: Path) -> str:
        """``"cd"`` or ``"dvd"``."""
        output = self._run("info", "-i", str(chd))
        tags = set(_TAG.findall(output))
        if "DVD" in tags:
            return "dvd"
        if tags & _CD_TAGS:
            return "cd"
        raise NotPS2Image("This CHD file doesn't hold a CD or DVD image, so it isn't a PS2 game.")

    def extract(self, chd: Path, kind: str, workdir: Path) -> tuple[Path, Path | None]:
        """Extract to ``workdir``. Returns (image path, cue path or None)."""
        if kind == "dvd":
            iso = workdir / "work.iso"
            self._run("extractdvd", "-i", str(chd), "-o", str(iso))
            return iso, None
        cue, bin_path = workdir / "work.cue", workdir / "work.bin"
        self._run("extractcd", "-i", str(chd), "-o", str(cue), "-ob", str(bin_path))
        return bin_path, cue

    def create(self, kind: str, source: Path, out: Path) -> None:
        """Create ``out`` from an ISO (dvd) or a cue sheet (cd)."""
        self._run("createdvd" if kind == "dvd" else "createcd", "-i", str(source), "-o", str(out))

    def verify(self, chd: Path) -> None:
        self._run("verify", "-i", str(chd))

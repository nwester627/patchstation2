# Third-party notices

PatchStation2 itself is MIT licensed (see `LICENSE`). The Windows downloads also contain the
programs and libraries below, each under its own license.

## chdman (from MAME)

The Windows downloads include `chdman.exe` in the `chdman` folder, used to open and rewrite
`.chd` disc images. It comes from the MAME project, release 0.289, and is a separate program:
PatchStation2 starts it like any other command and does not link it in.

- License: GNU General Public License, version 2 or later (GPL-2.0-or-later). The license text
  is in the `chdman` folder next to the program.
- Exact source code: <https://github.com/mamedev/mame/tree/mame0289>
- Project: <https://www.mamedev.org/>

## Qt 6 and PySide6

The window is built with PySide6 and Qt 6 (QtCore, QtGui and QtWidgets only), licensed under the
GNU Lesser General Public License version 3 (LGPL-3.0). They are shipped as separate dynamically
linked libraries (the `.dll` files in the `_internal` folder), so you may replace them with your
own build of the same version. Source code for Qt:
<https://download.qt.io/official_releases/>. PySide6 source and licenses: <https://pypi.org/project/PySide6/>.

## Python runtime

The programs run on the Python interpreter, licensed under the Python Software Foundation
License. See <https://docs.python.org/3/license.html>.

## PyInstaller bootloader

The `.exe` files are made with PyInstaller. Its bootloader is licensed under the GNU General
Public License with a special exception that lets it be used in programs under any license.
See <https://github.com/pyinstaller/pyinstaller/blob/develop/COPYING.txt>.

## PCSX2's patch collection (not included)

PatchStation2 does not include any patches. Only if you turn it on (in the installer, the app, or
with `patchstation2 settings --download-patches on`), your own copy downloads the community patch
collection from <https://github.com/PCSX2/pcsx2_patches>. Credit goes to the
authors of those patches, whose names are shown next to each patch. The collection has its own
license; see that project.

---

Not affiliated with Sony Interactive Entertainment or the PCSX2 project. For use with discs you
own.

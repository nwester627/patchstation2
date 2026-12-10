# PyInstaller spec: one folder, "PatchStation2", with two programs sharing it.
#   patchstation2.exe      the command line (console)
#   patchstation2-gui.exe  the window (no console)
# Build with:  python -m PyInstaller packaging/patchstation2.spec --noconfirm
# (packaging/build_windows.py does this for you.)
import os

# SPECPATH is the folder holding this file; the repo root is one level up.
ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))  # noqa: F821
ENTRY = os.path.join(ROOT, "build", "entry")
os.makedirs(ENTRY, exist_ok=True)

# Tiny launcher scripts, written fresh on every build so no extra files live in the repo.
_launchers = {
    "cli_entry.py": "import sys\nfrom patchstation2.cli import main\nsys.exit(main())\n",
    "gui_entry.py": "import sys\nfrom patchstation2.gui.app import main\nsys.exit(main())\n",
}
for _name, _text in _launchers.items():
    with open(os.path.join(ENTRY, _name), "w", encoding="utf-8") as _f:
        _f.write(_text)

# The window only uses QtCore, QtGui and QtWidgets. Leaving the rest out keeps the download small.
UNUSED_QT = [
    "PySide6.QtNetwork",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtQuickControls2",
    "PySide6.QtQuickWidgets",
    "PySide6.QtPdf",
    "PySide6.QtPdfWidgets",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "PySide6.QtSvg",
    "PySide6.QtSvgWidgets",
    "PySide6.QtDBus",
    "PySide6.QtSql",
    "PySide6.QtTest",
    "PySide6.QtXml",
    "PySide6.QtConcurrent",
    "PySide6.QtDesigner",
    "PySide6.QtHelp",
    "PySide6.QtPrintSupport",
    "PySide6.QtWebEngineCore",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtMultimedia",
    "PySide6.QtMultimediaWidgets",
    "PySide6.Qt3DCore",
    "PySide6.QtCharts",
    "PySide6.QtDataVisualization",
    "PySide6.QtBluetooth",
    "PySide6.QtNfc",
    "PySide6.QtSensors",
    "PySide6.QtSerialPort",
    "PySide6.QtWebSockets",
    "PySide6.QtStateMachine",
    "PySide6.QtRemoteObjects",
    "PySide6.QtScxml",
    "PySide6.QtUiTools",
]
EXCLUDES = UNUSED_QT + ["tkinter", "unittest", "pydoc", "test"]

ICON = os.path.join(ROOT, "assets", "icon.ico")  # made by packaging/make_icon.py
# The window loads its title-bar and taskbar icon from these PNGs.
WINDOW_ICONS = [(os.path.join(ROOT, "patchstation2", "gui", "icons"), "patchstation2/gui/icons")]


def _analysis(script, datas=()):
    return Analysis(  # noqa: F821
        [os.path.join(ENTRY, script)],
        pathex=[ROOT],
        binaries=[],
        datas=list(datas),
        hiddenimports=[],
        excludes=EXCLUDES,
        noarchive=False,
    )


cli = _analysis("cli_entry.py")
gui = _analysis("gui_entry.py", datas=WINDOW_ICONS)

cli_exe = EXE(  # noqa: F821
    PYZ(cli.pure),  # noqa: F821
    cli.scripts,
    [],
    exclude_binaries=True,
    name="patchstation2",
    console=True,
    icon=ICON,
)
gui_exe = EXE(  # noqa: F821
    PYZ(gui.pure),  # noqa: F821
    gui.scripts,
    [],
    exclude_binaries=True,
    name="patchstation2-gui",
    console=False,
    icon=ICON,
)

COLLECT(  # noqa: F821
    cli_exe,
    cli.binaries,
    cli.datas,
    gui_exe,
    gui.binaries,
    gui.datas,
    name="PatchStation2",
)

"""The main window: drop a game, tick patches, bake."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThreadPool, QUrl
from PySide6.QtGui import (
    QAction,
    QCloseEvent,
    QDragEnterEvent,
    QDropEvent,
    QIcon,
    QKeySequence,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QButtonGroup,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QStackedWidget,
    QStyle,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..core.cancel import CancelToken
from ..core.classify import SectionReport, Verdict
from ..core.engine import (
    Analysis,
    BakeOptions,
    BakeResult,
    GameSession,
    Plan,
    Progress,
    backup_path,
    default_output,
)
from ..core.errors import Cancelled, PatchDbError, PatchStationError, VersionMismatch
from ..core.patchdb import COLLECTION_NAME, PatchDatabase, not_found_message
from ..core.pnach import PnachFile, load_pnach
from ..core.settings import Settings, load_settings, save_settings
from .details import error_details
from .worker import Job, Worker

NOTICE = (
    "Not affiliated with Sony Interactive Entertainment or the PCSX2 project. "
    "For use with discs you own."
)
CRC_TIP = (
    "The ID code (CRC) is how emulators and patch lists recognize this exact version of the "
    "game. PatchStation2 keeps it unchanged."
)
GAME_FILTER = "PS2 games (*.iso *.bin *.cue *.chd *.img);;All files (*)"
PNACH_FILTER = "Patch files (*.pnach);;All files (*)"
_NAME_ROLE = Qt.ItemDataRole.UserRole
_INDEX_ROLE = Qt.ItemDataRole.UserRole + 1
_PERCENT = re.compile(r"(\d{1,3})%\s*$")


def _hex(data: bytes) -> str:
    return " ".join(f"{b:02X}" for b in data)


def verdict_text(report: SectionReport) -> str:
    """Words and a symbol, so the meaning never depends on color."""
    if report.verdict is Verdict.BUILT_IN:
        return "✓ Built in"
    if report.verdict is Verdict.PARTIAL:
        return f"⚠ Partly ({len(report.built_in_results)} of {len(report.results)} lines)"
    return "✗ Only while the game runs"


@dataclass
class _Opened:
    session: GameSession
    analysis: Analysis | None
    source_label: str
    message: str | None  # why there are no patches, when there aren't any
    warnings: list[str]


class ErrorDialog(QDialog):
    """An error message with a button that copies the technical details."""

    def __init__(self, title: str, text: str, details: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self._details = details
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        icon = QLabel()
        icon.setPixmap(
            self.style().standardIcon(QStyle.StandardPixmap.SP_MessageBoxWarning).pixmap(32, 32)
        )
        icon.setAlignment(Qt.AlignmentFlag.AlignTop)
        message = QLabel(text)
        message.setWordWrap(True)
        message.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        message.setMinimumWidth(320)
        row.addWidget(icon)
        row.addWidget(message, 1)
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        self.copy_button = QPushButton("Copy details")
        self.copy_button.setAccessibleName("Copy details")
        self.copy_button.setToolTip("Copies technical details you can paste into a bug report.")
        self.copy_button.clicked.connect(self.copy_details)
        buttons.addButton(self.copy_button, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)

    def copy_details(self) -> None:
        QApplication.clipboard().setText(self._details)
        self.copy_button.setText("Copied ✓")


class ChangesDialog(QDialog):
    """What a bake would change, without writing anything."""

    def __init__(self, plan: Plan, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Changes that would be built in")
        self.resize(720, 460)
        layout = QVBoxLayout(self)

        table = QTableWidget(len(plan.changes), 3)
        table.setHorizontalHeaderLabels(["Patch", "Address", "Old → New"])
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.verticalHeader().setVisible(False)
        table.setAccessibleName("Changes table")
        for row, change in enumerate(plan.changes):
            same = "  (already this value)" if change.old == change.new else ""
            table.setItem(row, 0, QTableWidgetItem(change.section))
            table.setItem(row, 1, QTableWidgetItem(f"{change.vaddr:08X}"))
            table.setItem(
                row, 2, QTableWidgetItem(f"{_hex(change.old)} → {_hex(change.new)}{same}")
            )
        header = table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        layout.addWidget(table)

        notes: list[str] = []
        if plan.skipped:
            count = len(plan.skipped)
            notes.append(f"Left out ({count} lines that only work while the game runs):")
            notes += [
                f"• {name}, line {result.line.line_no}: {result.reason}"
                for name, result in plan.skipped
            ]
        notes.append(f"ID code stays {plan.info.crc:08X}")
        notes += [f"Warning: {warning}" for warning in plan.warnings]
        text = QPlainTextEdit("\n".join(notes))
        text.setReadOnly(True)
        text.setMaximumHeight(140)
        text.setAccessibleName("Skipped lines, ID code and warnings")
        layout.addWidget(text)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        close = buttons.button(QDialogButtonBox.StandardButton.Close)
        close.setAccessibleName("Close")
        layout.addWidget(buttons)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("PatchStation2")
        self.resize(780, 760)
        self.setAcceptDrops(True)

        self._session: GameSession | None = None
        self._analysis: Analysis | None = None
        self._own_pnach: tuple[PnachFile, str] | None = None  # the user's own file, and its name
        self._busy = False
        self._cancel: CancelToken | None = None
        self._closing = False  # close the window as soon as the stopped job ends
        self._on_cancelled: Callable[[], None] | None = None
        self._workers: list[Worker] = []
        self._handlers: tuple[
            Callable[[object], None], Callable[[BaseException], None] | None
        ] = (lambda _result: None, None)

        self._settings = load_settings()
        self._build_menus()
        self._build_ui()
        self._build_status_bar()
        self._refresh()

    # --- building the window -------------------------------------------------

    def _build_menus(self) -> None:
        file_menu = self.menuBar().addMenu("&File")
        self.open_action = QAction("&Open game…", self)
        self.open_action.setShortcut(QKeySequence("Ctrl+O"))
        self.open_action.triggered.connect(self.open_game_dialog)
        self.pnach_action = QAction("&Load .pnach file…", self)
        self.pnach_action.triggered.connect(self.load_pnach_dialog)
        quit_action = QAction("&Quit", self)
        quit_action.setShortcut(QKeySequence("Ctrl+Q"))
        quit_action.triggered.connect(self.close)
        file_menu.addAction(self.open_action)
        file_menu.addAction(self.pnach_action)
        file_menu.addSeparator()
        file_menu.addAction(quit_action)

        settings_menu = self.menuBar().addMenu("&Settings")
        self.download_action = QAction(f"&Download {COLLECTION_NAME}", self)
        self.download_action.setCheckable(True)
        self.download_action.setChecked(self._settings.download_patches is True)
        self.download_action.triggered.connect(self.download_toggled)
        self.update_action = QAction("&Update patch collection now", self)
        self.update_action.triggered.connect(self.update_collection)
        settings_menu.addAction(self.download_action)
        settings_menu.addAction(self.update_action)

        help_menu = self.menuBar().addMenu("&Help")
        about_action = QAction("&About PatchStation2", self)
        about_action.triggered.connect(self.show_about)
        help_menu.addAction(about_action)

    def _build_ui(self) -> None:
        self.stack = QStackedWidget()
        self.setCentralWidget(self.stack)
        self.stack.addWidget(self._build_empty_page())
        self.stack.addWidget(self._build_game_page())

    def _build_empty_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 24, 24, 24)

        self.drop_area = QFrame()
        self.drop_area.setObjectName("dropArea")
        self.drop_area.setStyleSheet(
            "#dropArea { border: 3px dashed palette(mid); border-radius: 12px; }"
        )
        self.drop_area.setAccessibleName("Drop area. Drop a PS2 game here.")
        inner = QVBoxLayout(self.drop_area)
        inner.addStretch()
        big = QLabel("Drop a PS2 game here")
        font = big.font()
        font.setPointSize(font.pointSize() + 8)
        font.setBold(True)
        big.setFont(font)
        big.setAlignment(Qt.AlignmentFlag.AlignCenter)
        small = QLabel("ISO, BIN/CUE or CHD")
        small.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.open_button = QPushButton("&Open game…")
        self.open_button.setAccessibleName("Open game")
        self.open_button.clicked.connect(self.open_game_dialog)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(self.open_button)
        row.addStretch()
        inner.addWidget(big)
        inner.addWidget(small)
        inner.addSpacing(12)
        inner.addLayout(row)
        inner.addStretch()
        layout.addWidget(self.drop_area, 1)

        hint = QLabel("1. Drop a game   2. Tick patches   3. Bake")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(hint)
        return page

    def _build_game_page(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)

        form = QFormLayout()
        self.title_label = QLabel()
        self.title_label.setAccessibleName("Game title")
        font = self.title_label.font()
        font.setBold(True)
        self.title_label.setFont(font)
        self.serial_label = QLabel()
        self.serial_label.setAccessibleName("Serial")
        self.crc_label = QLabel()
        self.crc_label.setAccessibleName("ID code")
        self.crc_label.setToolTip(CRC_TIP)
        self.crc_label.setAccessibleDescription(CRC_TIP)
        self.format_label = QLabel()
        self.format_label.setAccessibleName("Format")
        crc_caption = QLabel("ID code:")
        crc_caption.setToolTip(CRC_TIP)
        for label in (self.title_label, self.serial_label, self.crc_label, self.format_label):
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        form.addRow("Title:", self.title_label)
        form.addRow("Serial:", self.serial_label)
        form.addRow(crc_caption, self.crc_label)
        form.addRow("Format:", self.format_label)
        layout.addLayout(form)

        source_row = QHBoxLayout()
        self.source_label = QLabel()
        self.source_label.setWordWrap(True)
        self.source_label.setAccessibleName("Where the patches come from")
        self.load_button = QPushButton("&Load a .pnach file…")
        self.load_button.setAccessibleName("Load a .pnach file")
        self.load_button.clicked.connect(self.load_pnach_dialog)
        source_row.addWidget(self.source_label, 1)
        source_row.addWidget(self.load_button)
        layout.addLayout(source_row)

        self.version_label = QLabel()
        self.version_label.setWordWrap(True)
        self.version_label.setAccessibleName("Warning about the patch file")
        version_font = self.version_label.font()
        version_font.setBold(True)  # emphasis without a color; the ⚠ symbol marks it too
        self.version_label.setFont(version_font)
        self.version_label.hide()
        layout.addWidget(self.version_label)

        self.message_label = QLabel()
        self.message_label.setWordWrap(True)
        self.message_label.setAccessibleName("Why there are no patches")
        self.message_label.hide()
        layout.addWidget(self.message_label)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(2)
        self.tree.setHeaderLabels(["Patch", "Can it be built in?"])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        indicator = self.tree.style()
        self.tree.setIconSize(
            QSize(
                indicator.pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth),
                indicator.pixelMetric(QStyle.PixelMetric.PM_IndicatorHeight),
            )
        )
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.tree.setAccessibleName("Patch list")
        self.tree.setAccessibleDescription("Tick the patches to build in. Press Space to tick.")
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemChanged.connect(self._refresh_buttons)
        self.tree.currentItemChanged.connect(self._show_detail)
        layout.addWidget(self.tree, 3)

        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        self.detail.setAccessibleName("Patch details")
        self.detail.setPlaceholderText("Select a patch to read about it.")
        layout.addWidget(self.detail, 2)

        output_box = QVBoxLayout()
        self.copy_radio = QRadioButton()
        self.replace_radio = QRadioButton()
        self.copy_radio.setAccessibleName("Save a patched copy next to the game")
        self.replace_radio.setAccessibleName("Replace the game file")
        self.copy_radio.setChecked(True)
        group = QButtonGroup(self)
        group.addButton(self.copy_radio)
        group.addButton(self.replace_radio)
        output_box.addWidget(self.copy_radio)
        output_box.addWidget(self.replace_radio)
        layout.addLayout(output_box)

        buttons = QHBoxLayout()
        buttons.addStretch()
        self.changes_button = QPushButton("Show &changes")
        self.changes_button.setAccessibleName("Show changes")
        self.changes_button.clicked.connect(self.show_changes_clicked)
        self.bake_button = QPushButton("&Bake")
        self.bake_button.setAccessibleName("Bake")
        self.bake_button.setDefault(True)
        self.bake_button.clicked.connect(self.bake_clicked)
        buttons.addWidget(self.changes_button)
        buttons.addWidget(self.bake_button)
        layout.addLayout(buttons)

        self.setTabOrder(self.load_button, self.tree)
        self.setTabOrder(self.tree, self.detail)
        self.setTabOrder(self.detail, self.copy_radio)
        self.setTabOrder(self.copy_radio, self.replace_radio)
        self.setTabOrder(self.replace_radio, self.changes_button)
        self.setTabOrder(self.changes_button, self.bake_button)
        return page

    def _build_status_bar(self) -> None:
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 0)  # indeterminate
        self.progress_bar.setMaximumWidth(160)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setAccessibleName("Working")
        self.progress_bar.hide()
        self.statusBar().addPermanentWidget(self.progress_bar)
        self.stop_button = QPushButton("&Stop")
        self.stop_button.setAccessibleName("Stop")
        self.stop_button.setToolTip("Stop the current step. Your game file stays as it is.")
        self.stop_button.clicked.connect(self.stop_clicked)
        self.stop_button.hide()
        self.statusBar().addPermanentWidget(self.stop_button)

    # --- dialogs (tests replace these) -----------------------------------------

    def confirm(
        self, title: str, text: str, accept_label: str, reject_label: str = "Cancel"
    ) -> bool:
        box = QMessageBox(QMessageBox.Icon.Question, title, text, parent=self)
        accept = box.addButton(accept_label, QMessageBox.ButtonRole.AcceptRole)
        reject = box.addButton(reject_label, QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(reject)
        box.exec()
        return box.clickedButton() is accept

    def inform(self, title: str, text: str) -> None:
        QMessageBox.information(self, title, text)

    def warn(self, title: str, text: str, details: str | None = None) -> None:
        if details is None:
            QMessageBox.warning(self, title, text)
        else:
            ErrorDialog(title, text, details, self).exec()

    def show_changes(self, plan: Plan) -> None:
        ChangesDialog(plan, self).exec()

    def choose_game_file(self) -> Path | None:
        name, _filter = QFileDialog.getOpenFileName(self, "Open game", "", GAME_FILTER)
        return Path(name) if name else None

    def choose_pnach_file(self) -> Path | None:
        name, _filter = QFileDialog.getOpenFileName(self, "Load a .pnach file", "", PNACH_FILTER)
        return Path(name) if name else None

    def show_about(self) -> None:
        self.inform(
            "About PatchStation2",
            f"PatchStation2 {__version__}\n\n"
            "Builds patches (widescreen, 60 fps and more) into your own PS2 game files, "
            "keeping the game's ID code unchanged.\n\n"
            f"{NOTICE}\n\n"
            f"Patches come from {COLLECTION_NAME}, written by the PCSX2 community and the "
            "authors named next to each patch. Thank you to all of them.\n\n"
            ".chd files need chdman, a tool that comes with MAME.",
        )

    # --- background work ------------------------------------------------------------

    def _start(
        self,
        job: Job,
        on_done: Callable[[object], None],
        on_failed: Callable[[BaseException], None] | None = None,
        message: str = "Working...",
        *,
        cancel: CancelToken | None = None,
        on_cancelled: Callable[[], None] | None = None,
    ) -> None:
        worker = Worker(job)
        worker.signals.progress.connect(self._on_progress)
        worker.signals.done.connect(self._on_done)
        worker.signals.failed.connect(self._on_failed)
        self._handlers = (on_done, on_failed)
        self._cancel = cancel
        self._on_cancelled = on_cancelled
        self._workers = [w for w in self._workers if not w.finished]
        self._workers.append(worker)
        self._busy = True
        self.progress_bar.setRange(0, 0)
        self.stop_button.setText("&Stop")
        self.statusBar().showMessage(message)
        self._refresh()
        QThreadPool.globalInstance().start(worker)

    def stop_clicked(self) -> None:
        if not self._busy:
            return
        if self._cancel is not None:
            self._cancel.cancel()
        self.stop_button.setEnabled(False)
        self.statusBar().showMessage("Stopping...")

    def _on_progress(self, message: str) -> None:
        if self._cancel is not None and self._cancel.cancelled:
            return  # keep showing "Stopping..."
        match = _PERCENT.search(message)
        if match is None:
            self.progress_bar.setRange(0, 0)
        else:
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(min(int(match.group(1)), 100))
        self.statusBar().showMessage(message)

    def _end_job(self) -> bool:
        """Back to the normal state. Returns True when the window is closing instead."""
        self._busy = False
        self._cancel = None
        self.statusBar().clearMessage()
        self._refresh()
        return self._closing

    def _finish_close(self) -> None:
        self._closing = False
        self.close()

    def _on_done(self, result: object) -> None:
        on_done = self._handlers[0]
        if self._end_job():
            if isinstance(result, _Opened):
                result.session.close()
            self._finish_close()
            return
        try:
            on_done(result)
        except Exception as exc:
            self._show_error(exc)

    def _on_failed(self, exc: object) -> None:
        on_failed = self._handlers[1]
        on_cancelled = self._on_cancelled
        error = exc if isinstance(exc, BaseException) else RuntimeError(str(exc))
        if self._end_job():
            self._finish_close()
            return
        if isinstance(error, Cancelled):
            self.statusBar().showMessage(str(error))
            if on_cancelled is not None:
                on_cancelled()
            return
        (on_failed or self._show_error)(error)

    def _show_error(self, exc: BaseException) -> None:
        title = (
            "PatchStation2 couldn't finish"
            if isinstance(exc, PatchStationError)
            else "Something went wrong"
        )
        self.warn(title, str(exc), error_details(exc))

    # --- opening a game --------------------------------------------------------------

    def open_game_dialog(self) -> None:
        path = self.choose_game_file()
        if path is not None:
            self.open_game(path)

    def open_game(self, path: Path) -> None:
        if self._busy:
            self.inform("Please wait", "Please wait until the current step finishes.")
            return
        self._close_session()
        own = self._own_pnach
        allow_download = own is None and self._download_allowed()
        token = CancelToken()

        def job(progress: Progress) -> object:
            session = GameSession(path, progress=progress, cancel=token)
            try:
                result = self._look_up(session, own, allow_download, progress)
            except BaseException:
                session.close()
                raise
            session.set_progress(None)
            session.set_cancel(None)
            return result

        self._start(
            job,
            self._opened,
            self._open_failed,
            f"Opening {path.name}...",
            cancel=token,
            on_cancelled=lambda: self.stack.setCurrentIndex(0),
        )

    def _download_allowed(self) -> bool:
        """Whether PCSX2's patch collection may be downloaded; asks once if never asked."""
        self._settings = load_settings()
        if self._settings.download_patches is None:
            answer = self.confirm(
                "Download patches?",
                f"PatchStation2 can download {COLLECTION_NAME} (about 2 MB, from GitHub) and "
                "check for updates once a week. Nothing else is sent.\n\n"
                "If you say no, you can still load your own .pnach file. You can change this "
                "any time in the Settings menu.",
                "Download",
                "Don't download",
            )
            self._save_download_setting(answer)
        return self._settings.download_patches is True

    def _save_download_setting(self, value: bool) -> None:
        """Remember the answer for this run, and save it if possible."""
        self._settings = Settings(download_patches=value)
        self.download_action.setChecked(value)
        try:
            save_settings(self._settings)
        except PatchStationError as exc:
            self.warn("Couldn't save the setting", str(exc))
        self._refresh()

    def download_toggled(self, checked: bool) -> None:
        self._save_download_setting(checked)

    def update_collection(self) -> None:
        if self._busy or self._settings.download_patches is not True:
            return

        def job(progress: Progress) -> object:
            db = PatchDatabase()
            db.update(progress)
            return db.describe_age()

        def done(result: object) -> None:
            self.inform(
                "Patches updated",
                f"{COLLECTION_NAME} is up to date ({result}). "
                "Open your game again to see its patches.",
            )

        self._start(job, done, message=f"Downloading {COLLECTION_NAME}...")

    @staticmethod
    def _look_up(
        session: GameSession,
        own: tuple[PnachFile, str] | None,
        allow_download: bool,
        progress: Progress,
    ) -> _Opened:
        if own is not None:
            pnach, name = own
            return _Opened(session, session.analyze(pnach), f"Patches from {name}", None, [])
        db = PatchDatabase()
        try:
            warnings = db.ensure(allow_download=allow_download, progress=progress)
            found = db.lookup(session.info.serial, session.info.crc)
        except PatchDbError as exc:
            return _Opened(session, None, "No patches loaded", str(exc), [])
        if found.pnach is None:
            message = not_found_message(session.info.serial, session.info.crc, found)
            return _Opened(session, None, "No patches loaded", message, warnings)
        label = (
            f"Patches from {COLLECTION_NAME} ({db.describe_age()}), "
            "made by the PCSX2 community"
        )
        return _Opened(session, session.analyze(found.pnach), label, None, warnings)

    def _opened(self, result: object) -> None:
        assert isinstance(result, _Opened)
        self._session = result.session
        self._show_analysis(result.analysis, result.source_label, result.message)
        self.stack.setCurrentIndex(1)
        if result.warnings:
            self.statusBar().showMessage(" ".join(result.warnings))
        self._refresh()

    def _open_failed(self, exc: BaseException) -> None:
        if self._session is None:
            self.stack.setCurrentIndex(0)
        self._show_error(exc)

    def _close_session(self) -> None:
        if self._session is not None:
            self._session.close()
        self._session = None
        self._analysis = None

    # --- loading the user's own .pnach ------------------------------------------------

    def load_pnach_dialog(self) -> None:
        path = self.choose_pnach_file()
        if path is not None:
            self.use_pnach(path)

    def use_pnach(self, path: Path) -> None:
        if self._busy:
            self.inform("Please wait", "Please wait until the current step finishes.")
            return
        try:
            pnach = load_pnach(path)
        except PatchStationError as exc:
            self._show_error(exc)
            return
        self._own_pnach = (pnach, path.name)
        session = self._session
        if session is None:
            self.statusBar().showMessage(f"{path.name} will be used for the next game you open.")
            return

        def job(progress: Progress) -> object:
            session.set_progress(progress)
            try:
                return session.analyze(pnach)
            finally:
                session.set_progress(None)

        def done(result: object) -> None:
            assert isinstance(result, Analysis)
            self._show_analysis(result, f"Patches from {path.name}", None)

        self._start(job, done, message=f"Reading {path.name}...")

    # --- showing a game and its patches ------------------------------------------------

    def _show_analysis(
        self, analysis: Analysis | None, source_label: str, message: str | None
    ) -> None:
        session = self._session
        assert session is not None
        info = session.info
        self._analysis = analysis
        title = analysis.pnach.gametitle if analysis else None
        self.title_label.setText(title or info.source.name)
        self.serial_label.setText(info.serial or "unknown")
        self.crc_label.setText(f"{info.crc:08X}")
        self.format_label.setText(info.container)
        self.source_label.setText(source_label)

        self.copy_radio.setText(
            f"Save a patched copy next to the game ({default_output(info.source).name})"
        )
        self.replace_radio.setText(
            f"Replace the game file (keeps the original as {backup_path(info.source).name})"
        )
        is_cue = session.kind == "cue"
        self.replace_radio.setEnabled(not is_cue)
        self.replace_radio.setToolTip(
            "Replacing isn't available for .cue/.bin games, because they are two files. "
            "Save a patched copy instead."
            if is_cue
            else ""
        )
        if is_cue:
            self.copy_radio.setChecked(True)

        self.tree.blockSignals(True)
        self.tree.clear()
        self.detail.clear()
        if analysis is not None:
            for index, report in enumerate(analysis.reports):
                self.tree.addTopLevelItem(self._make_item(index, report))
        self.tree.blockSignals(False)

        problem = analysis.version_problem if analysis else None
        self.version_label.setText(f"⚠ {problem}" if problem else "")
        self.version_label.setVisible(bool(problem))
        self.message_label.setText(message or "")
        self.message_label.setVisible(bool(message))
        self.tree.setVisible(analysis is not None)
        self.detail.setVisible(analysis is not None)
        self._refresh()

    def _blank_icon(self) -> QIcon:
        """A clear icon as big as a checkbox, so rows without one still line up."""
        style = self.tree.style()
        size = QSize(
            style.pixelMetric(QStyle.PixelMetric.PM_IndicatorWidth),
            style.pixelMetric(QStyle.PixelMetric.PM_IndicatorHeight),
        )
        pixmap = QPixmap(size)
        pixmap.fill(Qt.GlobalColor.transparent)
        return QIcon(pixmap)

    def _make_item(self, index: int, report: SectionReport) -> QTreeWidgetItem:
        author = report.section.author
        text = f"{report.name} (by {author})" if author else report.name
        item = QTreeWidgetItem([text, verdict_text(report)])
        item.setData(0, _NAME_ROLE, report.name)
        item.setData(0, _INDEX_ROLE, index)
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if report.verdict is not Verdict.RUNTIME_ONLY:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
            item.setFlags(flags)
            item.setCheckState(0, Qt.CheckState.Unchecked)
        else:
            item.setFlags(flags)  # can be selected to read why, but not ticked
            item.setIcon(0, self._blank_icon())  # keeps the name in line with the ticked rows
        return item

    def _show_detail(self, current: QTreeWidgetItem | None, _previous: object = None) -> None:
        if current is None or self._analysis is None:
            self.detail.clear()
            return
        report = self._analysis.reports[current.data(0, _INDEX_ROLE)]
        lines = [report.name + (f" (by {report.section.author})" if report.section.author else "")]
        lines += report.section.description
        lines += ["", f"Can it be built in? {verdict_text(report)}"]
        if report.reasons:
            lines += ["", "Why not everything can be built in:"]
            lines += [f"• {reason}" for reason in report.reasons]
        if report.notes:
            lines += ["", "Notes:"]
            lines += [f"• {note}" for note in report.notes]
        self.detail.setPlainText("\n".join(lines))

    # --- enabling and disabling ----------------------------------------------------------

    def checked_names(self) -> list[str]:
        names: list[str] = []
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            if item is not None and item.checkState(0) == Qt.CheckState.Checked:
                name = str(item.data(0, _NAME_ROLE))
                if name not in names:
                    names.append(name)
        return names

    def _refresh_buttons(self, *_args: object) -> None:
        ready = not self._busy and self._analysis is not None and bool(self.checked_names())
        self.changes_button.setEnabled(ready)
        self.bake_button.setEnabled(ready)

    def _refresh(self) -> None:
        busy = self._busy
        has_game = self._session is not None
        is_cue = has_game and self._session is not None and self._session.kind == "cue"
        self.progress_bar.setVisible(busy)
        self.stop_button.setVisible(busy and self._cancel is not None)
        self.stop_button.setEnabled(not (self._cancel is not None and self._cancel.cancelled))
        self.open_action.setEnabled(not busy)
        self.pnach_action.setEnabled(not busy)
        self.update_action.setEnabled(not busy and self._settings.download_patches is True)
        self.open_button.setEnabled(not busy)
        self.load_button.setEnabled(not busy and has_game)
        self.tree.setEnabled(not busy)
        self.copy_radio.setEnabled(not busy)
        self.replace_radio.setEnabled(not busy and has_game and not is_cue)
        self._refresh_buttons()

    # --- Show changes and Bake -----------------------------------------------------------

    def _bake_options(
        self, *, dry_run: bool = False, allow_partial: bool = False, ignore_version: bool = False
    ) -> BakeOptions:
        return BakeOptions(
            replace=self.replace_radio.isChecked(),
            dry_run=dry_run,
            allow_partial=allow_partial,
            ignore_version=ignore_version,
        )

    def show_changes_clicked(self) -> None:
        session, analysis = self._session, self._analysis
        if self._busy or session is None or analysis is None:
            return
        names = self.checked_names()
        if not names:
            return
        options = self._bake_options(dry_run=True, allow_partial=True)
        token = CancelToken()

        def job(progress: Progress) -> object:
            session.set_progress(progress)
            session.set_cancel(token)
            try:
                return session.bake(analysis.pnach, names, options)
            finally:
                session.set_progress(None)
                session.set_cancel(None)

        def done(result: object) -> None:
            assert isinstance(result, BakeResult)
            self.show_changes(result.plan)

        self._start(job, done, message="Working out the changes...", cancel=token)

    def bake_clicked(self) -> None:
        session, analysis = self._session, self._analysis
        if self._busy or session is None or analysis is None:
            return
        names = self.checked_names()
        if not names:
            return
        partly = [
            report
            for report in analysis.reports
            if report.name in names and report.verdict is Verdict.PARTIAL
        ]
        for name in dict.fromkeys(report.name for report in partly):
            if not self.confirm(
                "Only part can be built in",
                f"Only part of “{name}” can be built in. The rest only works while the game "
                "runs. Build in the part that can be?",
                "Yes",
                "No",
            ):
                return
        self._bake(names, allow_partial=bool(partly), ignore_version=False)

    def _bake(self, names: Sequence[str], *, allow_partial: bool, ignore_version: bool) -> None:
        session, analysis = self._session, self._analysis
        if session is None or analysis is None:
            return
        options = self._bake_options(allow_partial=allow_partial, ignore_version=ignore_version)
        token = CancelToken()

        def job(progress: Progress) -> object:
            session.set_progress(progress)
            session.set_cancel(token)
            try:
                return session.bake(analysis.pnach, names, options)
            finally:
                session.set_progress(None)
                session.set_cancel(None)

        def failed(exc: BaseException) -> None:
            if isinstance(exc, VersionMismatch) and not ignore_version:
                text = analysis.version_problem or str(exc)
                if self.confirm("Different version of the game", text, "Apply anyway"):
                    self._bake(names, allow_partial=allow_partial, ignore_version=True)
            else:
                self._show_error(exc)

        def cancelled() -> None:
            if session.kind == "chd":  # a CHD session can't bake again, so open it afresh
                self.open_game(session.source)

        self._start(
            job,
            lambda r: self._baked(r, session),
            failed,
            "Starting...",
            cancel=token,
            on_cancelled=cancelled,
        )

    def _baked(self, result: object, session: GameSession) -> None:
        assert isinstance(result, BakeResult)
        plan = result.plan
        if plan.already_applied or not result.written or result.output is None:
            self.inform(
                "Already built in",
                "These patches are already built into this game, so nothing was written.",
            )
            return
        lines = [
            f"Saved as {result.output.name}",
            f"ID code unchanged ✓ ({plan.info.crc:08X})",
            "Every change was checked on the disc.",
        ]
        if result.backup is not None:
            lines.append(f"Original kept as {result.backup.name}")
        self.inform("Done", "\n".join(lines))
        # A baked CHD session can't bake again, and a replaced file is a new game file.
        if session.kind == "chd" or result.backup is not None:
            self.open_game(session.source)

    # --- drag and drop -----------------------------------------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:
        event.acceptProposedAction()
        self.handle_drop(event.mimeData().urls())

    def handle_drop(self, urls: Sequence[QUrl]) -> None:
        if len(urls) != 1:
            self.inform("Drop one game", "Please drop exactly one game file at a time.")
        elif not urls[0].isLocalFile():
            self.inform("Drop a file", "Please drop a game file from this computer.")
        elif not Path(urls[0].toLocalFile()).is_file():
            self.inform("Drop a file", "That isn't a file. Please drop a game file.")
        else:
            self.open_game(Path(urls[0].toLocalFile()))

    # --- closing -----------------------------------------------------------------------

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._busy:
            if not self._closing and self.confirm(
                "Stop and close?",
                "PatchStation2 is still working. Stop and close the window? "
                "Your original game file won't be changed.",
                "Stop and close",
            ):
                self._closing = True
                self.stop_clicked()
            event.ignore()
            return
        self._close_session()
        event.accept()

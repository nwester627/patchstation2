import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # never show a real window

import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    from PySide6.QtCore import Qt, QThreadPool, QUrl
    from PySide6.QtWidgets import QApplication
except ImportError:  # pragma: no cover - the GUI is an optional extra
    raise unittest.SkipTest("PySide6 isn't installed") from None

from patchstation2.core.crc import elf_crc
from patchstation2.core.engine import Plan
from patchstation2.core.patchdb import COLLECTION_NAME
from patchstation2.gui.main_window import MainWindow
from tests import synth
from tests.test_engine import CRC, ELF, PNACH, read_elf
from tests.test_patchdb import collection

WIDESCREEN = "Widescreen 16:9"


def settle(window: MainWindow) -> None:
    """Wait for background work and deliver its signals."""
    for _ in range(50):
        QThreadPool.globalInstance().waitForDone()
        for _ in range(3):
            QApplication.processEvents()
        if not window._busy:
            return
    raise AssertionError("the window stayed busy")


class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.iso = synth.write(self.dir / "Game.iso", synth.make_game_iso(ELF))
        zip_path = collection(self.dir / "patches.zip")
        env = mock.patch.dict(
            os.environ,
            {
                "PATCHSTATION2_CACHE": str(self.dir / "cache"),
                "PATCHSTATION2_PATCHES_URL": zip_path.as_uri(),
            },
        )
        env.start()
        self.addCleanup(env.stop)

        self.window = MainWindow()
        self.addCleanup(self.window.close)
        self.informed: list[tuple[str, str]] = []
        self.warned: list[tuple[str, str]] = []
        self.confirmed: list[tuple[str, str, str]] = []
        self.confirm_answer = True
        self.plans: list[Plan] = []
        w = self.window
        w.inform = lambda title, text: self.informed.append((title, text))  # type: ignore[method-assign]
        w.warn = lambda title, text: self.warned.append((title, text))  # type: ignore[method-assign]
        w.show_changes = self.plans.append  # type: ignore[method-assign]
        w.confirm = self._confirm  # type: ignore[method-assign]

    def _confirm(self, title: str, text: str, accept_label: str, reject_label: str = "") -> bool:
        self.confirmed.append((title, text, accept_label))
        return self.confirm_answer

    def open(self, path: Path | None = None) -> None:
        self.window.open_game(path or self.iso)
        settle(self.window)

    def tick(self, name: str) -> None:
        tree = self.window.tree
        for i in range(tree.topLevelItemCount()):
            item = tree.topLevelItem(i)
            assert item is not None
            if item.data(0, Qt.ItemDataRole.UserRole) == name:
                item.setCheckState(0, Qt.CheckState.Checked)
                return
        raise AssertionError(name)

    # --- opening ---

    def test_opening_a_game_shows_serial_and_id_code(self) -> None:
        self.open()
        w = self.window
        self.assertEqual(w.serial_label.text(), "SLUS-12345")
        self.assertEqual(w.crc_label.text(), f"{CRC:08X}")
        self.assertIn("exact version", w.crc_label.toolTip())
        self.assertEqual(w.title_label.text(), "Synthetic Game")
        self.assertEqual(w.format_label.text(), "ISO")
        self.assertIn(COLLECTION_NAME, w.source_label.text())
        self.assertIn("Game (patched).iso", w.copy_radio.text())
        self.assertIn("Game (original).iso", w.replace_radio.text())
        self.assertEqual(self.warned, [])

    def test_patch_list_verdicts_and_checkability(self) -> None:
        self.open()
        tree = self.window.tree
        rows = {}
        for i in range(tree.topLevelItemCount()):
            item = tree.topLevelItem(i)
            assert item is not None
            rows[item.text(0)] = item
        built = rows["Widescreen 16:9 (by tester)"]
        self.assertEqual(built.text(1), "✓ Built in")
        self.assertEqual(rows["Half"].text(1), "⚠ Partly (1 of 2 lines)")
        runtime = rows["60 FPS"]
        self.assertEqual(runtime.text(1), "✗ Only while the game runs")
        self.assertFalse(runtime.flags() & runtime.flags().ItemIsUserCheckable)
        self.assertTrue(runtime.flags() & runtime.flags().ItemIsSelectable)
        self.assertTrue(built.flags() & built.flags().ItemIsUserCheckable)
        self.assertEqual(self.window.checked_names(), [])
        tree.setCurrentItem(runtime)
        self.assertIn("• ", self.window.detail.toPlainText())

    def test_buttons_need_a_checked_patch(self) -> None:
        self.open()
        w = self.window
        self.assertFalse(w.bake_button.isEnabled())
        self.assertFalse(w.changes_button.isEnabled())
        self.tick(WIDESCREEN)
        self.assertTrue(w.bake_button.isEnabled())
        self.assertTrue(w.changes_button.isEnabled())

    def test_show_changes_passes_the_plan(self) -> None:
        self.open()
        self.tick(WIDESCREEN)
        self.window.changes_button.click()
        settle(self.window)
        self.assertEqual(len(self.plans), 1)
        self.assertEqual(len(self.plans[0].changes), 2)
        self.assertFalse((self.dir / "Game (patched).iso").exists())

    # --- baking ---

    def test_bake_writes_a_patched_copy(self) -> None:
        self.open()
        self.tick(WIDESCREEN)
        self.window.bake_button.click()
        settle(self.window)
        out = self.dir / "Game (patched).iso"
        self.assertTrue(out.exists())
        self.assertEqual(elf_crc(read_elf(out)), CRC)
        self.assertNotEqual(read_elf(out), ELF)
        self.assertEqual(len(self.informed), 1)
        text = self.informed[0][1]
        self.assertIn("Saved as Game (patched).iso", text)
        self.assertIn(f"ID code unchanged ✓ ({CRC:08X})", text)
        self.assertIn("Every change was checked on the disc.", text)
        self.assertNotIn("Original kept", text)
        self.assertEqual(self.warned, [])

    def test_partial_patch_asks_first(self) -> None:
        self.open()
        self.tick("Half")
        self.confirm_answer = False
        self.window.bake_button.click()
        settle(self.window)
        self.assertIn("Only part of “Half” can be built in", self.confirmed[0][1])
        self.assertFalse((self.dir / "Game (patched).iso").exists())
        self.confirm_answer = True
        self.window.bake_button.click()
        settle(self.window)
        self.assertTrue((self.dir / "Game (patched).iso").exists())

    def test_replace_keeps_the_original(self) -> None:
        self.open()
        self.tick(WIDESCREEN)
        self.window.replace_radio.setChecked(True)
        self.window.bake_button.click()
        settle(self.window)
        self.assertIn("Original kept as Game (original).iso", self.informed[0][1])
        self.assertEqual(read_elf(self.dir / "Game (original).iso"), ELF)
        self.assertNotEqual(read_elf(self.iso), ELF)

    def test_version_mismatch_offers_apply_anyway(self) -> None:
        wrong = self.dir / "SLUS-12345_0BADC0DE.pnach"
        wrong.write_text(PNACH)
        self.open()
        self.window.choose_pnach_file = lambda: wrong  # type: ignore[method-assign]
        self.window.pnach_action.trigger()
        settle(self.window)
        self.assertFalse(self.window.version_label.isHidden())
        self.assertIn("0BADC0DE", self.window.version_label.text())
        self.tick(WIDESCREEN)
        self.confirm_answer = False
        self.window.bake_button.click()
        settle(self.window)
        self.assertEqual(self.confirmed[0][2], "Apply anyway")
        self.assertFalse((self.dir / "Game (patched).iso").exists())
        self.confirm_answer = True
        self.window.bake_button.click()
        settle(self.window)
        self.assertTrue((self.dir / "Game (patched).iso").exists())
        self.assertEqual(self.warned, [])

    # --- other cases ---

    def test_game_not_in_the_collection(self) -> None:
        other = synth.write(self.dir / "Other.iso", synth.make_game_iso(synth.make_elf(b"other")))
        self.open(other)
        w = self.window
        self.assertIn(COLLECTION_NAME, w.message_label.text())
        self.assertFalse(w.message_label.isHidden())
        self.assertTrue(w.tree.isHidden())
        self.assertEqual(w.title_label.text(), "Other.iso")
        self.assertTrue(w.load_button.isEnabled())
        self.assertFalse(w.bake_button.isEnabled())

    def test_cue_games_cannot_be_replaced(self) -> None:
        raw = synth.write(self.dir / "Disc Track.bin", synth.to_raw(synth.make_game_iso(ELF)))
        self.assertTrue(raw.exists())
        cue = self.dir / "Disc.cue"
        cue.write_text(
            'FILE "Disc Track.bin" BINARY\n  TRACK 01 MODE2/2352\n    INDEX 01 00:00:00\n'
        )
        self.open(cue)
        w = self.window
        self.assertFalse(w.replace_radio.isEnabled())
        self.assertTrue(w.replace_radio.toolTip())
        self.assertTrue(w.copy_radio.isChecked())
        self.assertEqual(w.format_label.text(), "BIN/CUE")

    def test_drop_accepts_one_local_file_only(self) -> None:
        w = self.window
        w.handle_drop([QUrl.fromLocalFile(str(self.iso)), QUrl.fromLocalFile(str(self.iso))])
        self.assertEqual(len(self.informed), 1)
        w.handle_drop([QUrl("https://example.com/game.iso")])
        w.handle_drop([QUrl.fromLocalFile(str(self.dir))])
        self.assertEqual(len(self.informed), 3)
        w.handle_drop([QUrl.fromLocalFile(str(self.iso))])
        settle(w)
        self.assertEqual(w.serial_label.text(), "SLUS-12345")

    def test_closing_while_busy_is_refused(self) -> None:
        self.open()
        self.window._busy = True
        self.assertFalse(self.window.close())
        self.assertEqual(self.informed[-1][1], "Please wait until the current step finishes.")
        self.window._busy = False


if __name__ == "__main__":
    unittest.main()

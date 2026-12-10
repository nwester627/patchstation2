import io
import os
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from patchstation2.cli import EXIT_OK, EXIT_REFUSED, main
from patchstation2.core.errors import PatchDbError
from patchstation2.core.patchdb import MAX_ENTRY, PatchDatabase, not_found_message
from patchstation2.core.settings import Settings, load_settings, save_settings, settings_path
from tests import synth
from tests.test_engine import CRC, ELF, PNACH

OTHER_CRC = 0x0BADC0DE


def make_zip(path: Path, files: dict[str, str | bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return path


def collection(path: Path) -> Path:
    return make_zip(path, {
        f"SLUS-12345_{CRC:08X}.pnach": PNACH,
        f"patches/{CRC:08X}.pnach": "[Extra]\npatch=1,EE,00100500,word,1\n",
        f"SLUS-12345_{OTHER_CRC:08X}.pnach": "[Old]\npatch=1,EE,00100000,word,1\n",
        "SLUS-99999_11111111.pnach": "[Unrelated]\npatch=1,EE,00100000,word,1\n",
        "README.md": "not a patch",
    })


class SettingsTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        env = mock.patch.dict(os.environ, {"PATCHSTATION2_CONFIG": str(self.dir / "config")})
        env.start()
        self.addCleanup(env.stop)

    def test_missing_file_gives_defaults(self) -> None:
        self.assertEqual(load_settings(), Settings(download_patches=None))

    def test_round_trip(self) -> None:
        for value in (True, False, None):
            save_settings(Settings(download_patches=value))
            self.assertIs(load_settings().download_patches, value)
        self.assertEqual([p.name for p in (self.dir / "config").iterdir()], ["settings.json"])

    def test_damaged_files_give_defaults(self) -> None:
        path = settings_path()
        path.parent.mkdir(parents=True)
        for text in ("{not json", "[]", '{"download_patches": "yes"}', ""):
            path.write_text(text, encoding="utf-8")
            self.assertEqual(load_settings(), Settings())
        path.write_bytes(b"\xff\xfe\x00")
        self.assertEqual(load_settings(), Settings())


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


class PatchDatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.zip = collection(self.dir / "patches.zip")
        self.clock = Clock()
        self.db = PatchDatabase(self.dir / "cache", self.zip.as_uri(), now=self.clock)

    def test_downloads_when_missing_and_looks_up(self) -> None:
        said: list[str] = []
        self.assertEqual(self.db.ensure(allow_download=True, progress=said.append), [])
        self.assertTrue(said and "Downloading" in said[0])
        self.assertEqual(len(self.db.entries()), 4)
        found = self.db.lookup("SLUS-12345", CRC)
        assert found.pnach is not None
        self.assertEqual(found.files, [f"SLUS-12345_{CRC:08X}.pnach", f"{CRC:08X}.pnach"])
        self.assertEqual(
            [s.name for s in found.pnach.sections],
            ["Widescreen 16:9", "No Interlacing", "60 FPS", "Half", "Extra"],
        )
        self.assertEqual(found.pnach.gametitle, "Synthetic Game")
        self.assertEqual(found.pnach.crc, CRC)
        self.assertEqual(found.other_crcs, [OTHER_CRC])

    def test_other_versions_are_explained(self) -> None:
        self.db.ensure(allow_download=True)
        found = self.db.lookup("SLUS-12345", 0x12345678)
        self.assertIsNone(found.pnach)
        message = not_found_message("SLUS-12345", 0x12345678, found)
        self.assertIn(f"{OTHER_CRC:08X}", message)
        self.assertIn(f"{CRC:08X}", message)
        nothing = self.db.lookup("SLES-00000", 0x12345678)
        self.assertIn("no patches", not_found_message("SLES-00000", 0x12345678, nothing))

    def test_fresh_copy_is_not_downloaded_again(self) -> None:
        self.db.ensure(allow_download=True)
        self.zip.unlink()  # a download now would fail
        self.clock.now += timedelta(days=6)
        self.assertEqual(self.db.ensure(allow_download=True), [])

    def test_stale_copy_is_refreshed(self) -> None:
        self.db.ensure(allow_download=True)
        make_zip(self.zip, {"SLES-11111_22222222.pnach": "[New]\npatch=1,EE,0,word,0\n"})
        self.clock.now += timedelta(days=8)
        self.assertTrue(self.db.is_stale())
        self.assertEqual(self.db.ensure(allow_download=True), [])
        self.assertEqual([e.file_name for e in self.db.entries()], ["SLES-11111_22222222.pnach"])
        self.assertFalse(self.db.is_stale())

    def test_failed_refresh_keeps_old_copy(self) -> None:
        self.db.ensure(allow_download=True)
        self.zip.unlink()
        warnings = self.db.ensure(allow_download=True, refresh=True)
        self.assertEqual(len(warnings), 1)
        self.assertIn("Using the copy saved", warnings[0])
        self.assertIsNotNone(self.db.lookup("SLUS-12345", CRC).pnach)

    def test_damaged_download_is_rejected(self) -> None:
        self.db.ensure(allow_download=True)
        self.zip.write_bytes(b"this is not a zip file")
        warnings = self.db.ensure(allow_download=True, refresh=True)
        self.assertIn("damaged", warnings[0])
        self.assertEqual(len(self.db.entries()), 4)
        self.assertEqual(list((self.dir / "cache").glob("*.part")), [])

    def test_damaged_saved_copy_is_replaced(self) -> None:
        self.db.ensure(allow_download=True)
        self.db.zip_path.write_bytes(b"damaged on disk")
        self.db._entries = None
        with self.assertRaisesRegex(PatchDbError, "downloaded again"):
            self.db.entries()
        self.assertFalse(self.db.available)
        self.assertEqual(self.db.ensure(allow_download=True), [])  # downloads a fresh copy
        self.assertEqual(len(self.db.entries()), 4)

    def test_no_copy_and_no_connection(self) -> None:
        self.zip.unlink()
        with self.assertRaisesRegex(PatchDbError, "internet") as caught:
            self.db.ensure(allow_download=True)
        self.assertIn("--pnach", caught.exception.cli_hint or "")

    def test_offline(self) -> None:
        with self.assertRaises(PatchDbError) as caught:
            self.db.ensure(offline=True)
        self.assertIn("--offline", caught.exception.cli_hint or "")
        self.db.ensure(allow_download=True)
        self.zip.unlink()
        self.clock.now += timedelta(days=30)
        self.assertEqual(self.db.ensure(offline=True), [])

    def test_no_permission_and_no_copy_downloads_nothing(self) -> None:
        with self.assertRaisesRegex(PatchDbError, "turned off") as caught:
            self.db.ensure()
        self.assertIn("settings --download-patches on", caught.exception.cli_hint or "")
        with self.assertRaises(PatchDbError):
            self.db.ensure(refresh=True)
        self.assertFalse(self.db.cache_dir.exists())  # nothing was fetched or created

    def test_no_permission_uses_a_stale_saved_copy(self) -> None:
        self.db.ensure(allow_download=True)
        self.zip.unlink()  # a download now would fail, and would warn
        self.clock.now += timedelta(days=30)
        self.assertTrue(self.db.is_stale())
        self.assertEqual(self.db.ensure(), [])
        self.assertIsNotNone(self.db.lookup("SLUS-12345", CRC).pnach)

    def test_update_downloads_when_called_directly(self) -> None:
        self.db.update()
        self.assertTrue(self.db.available)

    def test_oversized_entries_are_ignored(self) -> None:
        make_zip(self.zip, {
            "SLUS-12345_AAAAAAAA.pnach": "x" * (MAX_ENTRY + 1),
            "SLUS-12345_BBBBBBBB.pnach": "[Ok]\n",
            "SLUS-12345_CCCCCCC.pnach": "[Seven digits]\n",  # leading zero dropped
        })
        self.db.ensure(allow_download=True)
        entries = {e.file_name: e.crc for e in self.db.entries()}
        self.assertEqual(entries, {
            "SLUS-12345_BBBBBBBB.pnach": 0xBBBBBBBB,
            "SLUS-12345_CCCCCCC.pnach": 0x0CCCCCCC,
        })

    def test_only_https(self) -> None:
        with self.assertRaises(PatchDbError):
            PatchDatabase(self.dir, "http://example.invalid/patches.zip")


class CollectionCliTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.iso = synth.write(self.dir / "Game.iso", synth.make_game_iso(ELF))
        self.zip = collection(self.dir / "patches.zip")
        env = mock.patch.dict(os.environ, {
            "PATCHSTATION2_CACHE": str(self.dir / "cache"),
            "PATCHSTATION2_CONFIG": str(self.dir / "config"),
            "PATCHSTATION2_PATCHES_URL": self.zip.as_uri(),
        })
        env.start()
        self.addCleanup(env.stop)
        save_settings(Settings(download_patches=True))

    def run_cli(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_info_stays_offline(self) -> None:
        code, out, _ = self.run_cli("info", str(self.iso))
        self.assertEqual(code, EXIT_OK)
        self.assertIn("look them up", out)
        self.assertFalse((self.dir / "cache").exists())

    def test_list_and_bake_from_collection(self) -> None:
        code, out, err = self.run_cli("list", str(self.iso))
        self.assertEqual(code, EXIT_OK, err)
        self.assertIn("Downloading", err)
        self.assertIn("Game:           Synthetic Game", out)
        self.assertIn("PCSX2's patch collection", out)
        self.assertIn("Extra", out)
        code, out, _ = self.run_cli("info", str(self.iso))
        self.assertIn("Patches:        5 in PCSX2's patch collection", out)
        code, out, err = self.run_cli("bake", str(self.iso), "--all", "--offline", "-q")
        self.assertEqual(code, EXIT_OK, err)
        self.assertIn("Widescreen 16:9: 2 change(s)", out)
        self.assertIn("Extra: 1 change(s)", out)
        self.assertTrue((self.dir / "Game (patched).iso").exists())

    def test_settings_command_shows_and_saves(self) -> None:
        save_settings(Settings())
        code, out, _ = self.run_cli("settings")
        self.assertEqual(code, EXIT_OK)
        self.assertIn("not asked yet (off)", out)
        self.assertIn("Settings file:", out)
        code, out, _ = self.run_cli("settings", "--download-patches", "on")
        self.assertEqual(code, EXIT_OK)
        self.assertTrue(load_settings().download_patches)
        self.assertIn("PCSX2's patch collection: on", out)
        code, out, _ = self.run_cli("settings", "--download-patches", "off")
        self.assertIs(load_settings().download_patches, False)
        self.assertIn("PCSX2's patch collection: off", out)

    def test_settings_command_shows_home_as_tilde(self) -> None:
        with mock.patch.dict(os.environ, {"PATCHSTATION2_CONFIG": str(Path.home() / "ps2cfg")}):
            code, out, _ = self.run_cli("settings")
        self.assertEqual(code, EXIT_OK)
        self.assertIn("~", out)
        self.assertNotIn(str(Path.home()), out)

    def test_setting_off_uses_no_network(self) -> None:
        for value in (False, None):
            save_settings(Settings(download_patches=value))
            code, _, err = self.run_cli("list", str(self.iso))
            self.assertEqual(code, 1)
            self.assertIn("turned off", err)
            self.assertIn("settings --download-patches on", err)
            self.assertFalse((self.dir / "cache").exists())

    def test_setting_off_still_uses_a_saved_copy(self) -> None:
        self.run_cli("update-patches", "-q")
        save_settings(Settings(download_patches=False))
        self.zip.unlink()
        code, out, err = self.run_cli("list", str(self.iso))
        self.assertEqual(code, EXIT_OK, err)
        self.assertIn("Extra", out)

    def test_update_patches_downloads_even_when_off(self) -> None:
        save_settings(Settings(download_patches=False))
        code, out, _ = self.run_cli("update-patches", "-q")
        self.assertEqual(code, EXIT_OK)
        self.assertIn("4 patch files", out)
        self.assertIs(load_settings().download_patches, False)  # the setting is unchanged

    def test_update_patches_flag_downloads_for_one_run_only(self) -> None:
        save_settings(Settings(download_patches=False))
        code, _, err = self.run_cli("list", str(self.iso), "--update-patches", "-q")
        self.assertEqual(code, EXIT_OK, err)
        self.assertTrue((self.dir / "cache" / "pcsx2_patches.zip").exists())
        self.assertIs(load_settings().download_patches, False)

    def test_game_not_in_collection(self) -> None:
        other = synth.write(self.dir / "Other.iso", synth.make_game_iso(synth.make_elf(b"other")))
        code, _, err = self.run_cli("bake", str(other), "--patch", "Widescreen 16:9", "-q")
        self.assertEqual(code, EXIT_REFUSED)
        self.assertIn("other versions of SLUS-12345", err)

    def test_update_patches_command(self) -> None:
        code, out, _ = self.run_cli("update-patches", "-q")
        self.assertEqual(code, EXIT_OK)
        self.assertIn("4 patch files", out)

    def test_patch_and_all_are_exclusive(self) -> None:
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            main(["bake", str(self.iso), "--patch", "X", "--all"])


if __name__ == "__main__":
    unittest.main()

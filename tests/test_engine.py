import hashlib
import io
import os
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from patchstation2.cli import EXIT_OK, EXIT_REFUSED, main
from patchstation2.core.cancel import CancelToken
from patchstation2.core.classify import Verdict
from patchstation2.core.crc import elf_crc
from patchstation2.core.disc import read_boot_info
from patchstation2.core.engine import BakeOptions, GameSession, analyze, bake, inspect
from patchstation2.core.errors import (
    Cancelled,
    ChdmanError,
    OutputError,
    SelectionError,
    VersionMismatch,
)
from patchstation2.core.iso9660 import Iso9660
from patchstation2.core.pnach import load_pnach, parse_pnach
from patchstation2.core.sectors import SectorImage
from tests import synth
from tests.fake_chdman import write_fake_chd

FAKE_CHDMAN = [sys.executable, str(Path(__file__).with_name("fake_chdman.py"))]
ELF = synth.make_elf()
CRC = elf_crc(ELF)

PNACH = """gametitle=Synthetic Game
[Widescreen 16:9]
author=tester
description=Wider.
patch=1,EE,00100010,word,3F400000
patch=1,EE,00100020,beword,11223344

[No Interlacing]
patch=0,EE,00100100,short,0000

[60 FPS]
patch=1,EE,E0010001,extended,00100100
patch=1,EE,20100300,extended,00000001

[Half]
patch=1,EE,00100400,word,1
patch=1,EE,00102010,word,1
"""


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_elf(path: Path) -> bytes:
    with SectorImage(path) as image:
        iso = Iso9660(image)
        return iso.read_file(read_boot_info(iso).entry)


class EngineTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.iso = synth.write(self.dir / "Game.iso", synth.make_game_iso(ELF))
        self.pnach_path = self.dir / f"SLUS-12345_{CRC:08X}.pnach"
        self.pnach_path.write_text(PNACH)
        self.pnach = load_pnach(self.pnach_path)

    def check_patched(self, path: Path) -> None:
        data = read_elf(path)
        self.assertEqual(elf_crc(data), CRC)
        self.assertEqual(data[0x1010:0x1014], bytes.fromhex("0000403F"))
        self.assertEqual(data[0x1020:0x1024], bytes.fromhex("11223344"))
        self.assertNotEqual(data, ELF)
        diff = [i for i in range(len(ELF)) if data[i] != ELF[i]]
        self.assertTrue(all(0x1010 <= i < 0x1024 or 84 <= i < 88 for i in diff), diff)

    def test_inspect(self) -> None:
        info = inspect(self.iso)
        self.assertEqual(info.serial, "SLUS-12345")
        self.assertEqual(info.crc, CRC)
        self.assertEqual(info.container, "ISO")

    def test_analyze_verdicts(self) -> None:
        result = analyze(self.iso, self.pnach)
        verdicts = {r.name: r.verdict for r in result.reports}
        self.assertEqual(verdicts, {
            "Widescreen 16:9": Verdict.BUILT_IN,
            "No Interlacing": Verdict.BUILT_IN,
            "60 FPS": Verdict.RUNTIME_ONLY,
            "Half": Verdict.PARTIAL,
        })
        self.assertIsNone(result.version_problem)

    def test_bake_iso_keeps_original_and_crc(self) -> None:
        before = sha(self.iso)
        result = bake(self.iso, self.pnach, ["Widescreen 16:9"])
        self.assertTrue(result.written)
        self.assertEqual(result.output, self.dir / "Game (patched).iso")
        self.assertEqual(sha(self.iso), before)
        self.check_patched(self.dir / "Game (patched).iso")
        self.assertEqual(result.plan.crc_fix_offset, 84)
        self.assertEqual(len(result.plan.changes), 2)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()),
                         ["Game (patched).iso", "Game.iso", self.pnach_path.name])

    def test_dry_run_writes_nothing(self) -> None:
        result = bake(self.iso, self.pnach, ["Widescreen 16:9"], BakeOptions(dry_run=True))
        self.assertFalse(result.written)
        self.assertEqual(result.plan.changes[0].old, ELF[0x1010:0x1014])
        self.assertFalse((self.dir / "Game (patched).iso").exists())

    def test_rebake_reports_already_applied(self) -> None:
        bake(self.iso, self.pnach, ["Widescreen 16:9"])
        again = bake(self.dir / "Game (patched).iso", self.pnach, ["Widescreen 16:9"])
        self.assertTrue(again.plan.already_applied)
        self.assertFalse(again.written)

    def test_replace_keeps_backup(self) -> None:
        before = sha(self.iso)
        result = bake(self.iso, self.pnach, ["Widescreen 16:9"], BakeOptions(replace=True))
        self.assertEqual(result.backup, self.dir / "Game (original).iso")
        self.assertEqual(sha(self.dir / "Game (original).iso"), before)
        self.check_patched(self.iso)

    def test_refuses_existing_output(self) -> None:
        (self.dir / "Game (patched).iso").write_bytes(b"keep me")
        with self.assertRaises(OutputError):
            bake(self.iso, self.pnach, ["Widescreen 16:9"])
        self.assertEqual((self.dir / "Game (patched).iso").read_bytes(), b"keep me")

    def test_wrong_version_guard(self) -> None:
        other = parse_pnach(PNACH, source_name="SLUS-12345_DEADBEEF.pnach")
        with self.assertRaises(VersionMismatch):
            bake(self.iso, other, ["Widescreen 16:9"])
        result = bake(self.iso, other, ["Widescreen 16:9"], BakeOptions(ignore_version=True))
        self.assertTrue(result.written)
        self.assertTrue(any("DEADBEEF" in w for w in result.plan.warnings))

    def test_runtime_only_and_partial_are_refused(self) -> None:
        with self.assertRaisesRegex(SelectionError, "can't be built"):
            bake(self.iso, self.pnach, ["60 FPS"])
        with self.assertRaisesRegex(SelectionError, "Only part"):
            bake(self.iso, self.pnach, ["Half"])
        result = bake(self.iso, self.pnach, ["Half"], BakeOptions(allow_partial=True))
        self.assertEqual(len(result.plan.changes), 1)
        self.assertEqual(len(result.plan.skipped), 1)

    def test_unknown_patch_name(self) -> None:
        with self.assertRaisesRegex(SelectionError, "Widescreen 16:9"):
            bake(self.iso, self.pnach, ["Bloom off"])

    def test_bin_cue(self) -> None:
        raw = synth.write(self.dir / "Disc Track.bin", synth.to_raw(synth.make_game_iso(ELF)))
        cue = self.dir / "Disc.cue"
        cue.write_text(
            'FILE "Disc Track.bin" BINARY\n  TRACK 01 MODE2/2352\n    INDEX 01 00:00:00\n'
        )
        before = sha(raw)
        result = bake(cue, self.pnach, ["Widescreen 16:9"])
        self.assertEqual(result.output, self.dir / "Disc (patched).cue")
        self.assertIn('"Disc (patched).bin"', (self.dir / "Disc (patched).cue").read_text())
        self.assertEqual(sha(raw), before)
        self.check_patched(self.dir / "Disc (patched).bin")
        self.assertEqual(inspect(self.dir / "Disc (patched).cue").container, "BIN/CUE")

    def test_chd_dvd_and_cd(self) -> None:
        for kind, payload in ((b"DVD ", synth.make_game_iso(ELF)),
                              (b"CHT2", synth.to_raw(synth.make_game_iso(ELF)))):
            with self.subTest(kind=kind):
                chd = self.dir / f"Game {kind.decode().strip()}.chd"
                write_fake_chd(chd, payload, kind)
                before = sha(chd)
                info = inspect(chd, chdman=FAKE_CHDMAN)
                self.assertEqual(info.crc, CRC)
                result = bake(chd, self.pnach, ["Widescreen 16:9"], BakeOptions(chdman=FAKE_CHDMAN))
                self.assertEqual(sha(chd), before)
                assert result.output is not None
                out_payload = result.output.read_bytes()[128:]
                fmt = ".iso" if kind == b"DVD " else ".bin"
                extracted = synth.write(self.dir / f"check{fmt}", out_payload)
                self.check_patched(extracted)
                leftovers = [p.name for p in self.dir.iterdir() if p.name.startswith(".")]
                self.assertEqual(leftovers, [])

    def test_session_unpacks_a_chd_once(self) -> None:
        chd = self.dir / "Game.chd"
        write_fake_chd(chd, synth.make_game_iso(ELF), b"DVD ")
        said: list[str] = []
        with GameSession(chd, chdman=FAKE_CHDMAN, progress=said.append) as session:
            reports = session.analyze(self.pnach).reports
            self.assertEqual(len(reports), 4)
            result = session.bake(self.pnach, ["Widescreen 16:9"])
            self.assertTrue(result.written)
            with self.assertRaises(RuntimeError):  # the unpacked copy was changed
                session.bake(self.pnach, ["No Interlacing"])
        self.assertEqual(sum("Unpacking" in m for m in said), 1)
        self.assertEqual([p.name for p in self.dir.iterdir() if p.name.startswith(".")], [])

    def test_missing_chdman(self) -> None:
        chd = self.dir / "Game.chd"
        write_fake_chd(chd, synth.make_game_iso(ELF), b"DVD ")
        with self.assertRaisesRegex(ChdmanError, "chdman"):
            inspect(chd, chdman=str(self.dir / "no-such-chdman"))


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        env = mock.patch.dict(os.environ, {"PATCHSTATION2_CACHE": str(self.dir / "cache")})
        env.start()
        self.addCleanup(env.stop)
        self.iso = synth.write(self.dir / "Game.iso", synth.make_game_iso(ELF))
        self.pnach = self.dir / f"SLUS-12345_{CRC:08X}.pnach"
        self.pnach.write_text(PNACH)

    def run_cli(self, *args: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_info(self) -> None:
        code, out, _ = self.run_cli("info", str(self.iso))
        self.assertEqual(code, EXIT_OK)
        self.assertIn(f"ID code (CRC):  {CRC:08X}", out)
        self.assertIn("SLUS-12345", out)

    def test_list(self) -> None:
        code, out, _ = self.run_cli("list", str(self.iso), "--pnach", str(self.pnach), "-v")
        self.assertEqual(code, EXIT_OK)
        self.assertIn("[built in]     Widescreen 16:9  (by tester)", out)
        self.assertIn("[runtime only]", out)
        self.assertIn("[partly]", out)

    def test_dry_run_and_bake(self) -> None:
        code, out, _ = self.run_cli("bake", str(self.iso), "--pnach", str(self.pnach),
                                    "--patch", "Widescreen 16:9", "--dry-run")
        self.assertEqual(code, EXIT_OK)
        self.assertIn("file offset 0x001010", out)
        self.assertIn("Dry run", out)
        code, out, _ = self.run_cli(
            "bake", str(self.iso), "--pnach", str(self.pnach), "--all", "-q"
        )
        self.assertEqual(code, EXIT_OK)
        self.assertIn(f"ID code unchanged: {CRC:08X}", out)
        self.assertIn("No Interlacing: 1 change(s)", out)

    def test_refusal_exit_code(self) -> None:
        code, _, err = self.run_cli("bake", str(self.iso), "--pnach", str(self.pnach),
                                    "--patch", "60 FPS")
        self.assertEqual(code, EXIT_REFUSED)
        self.assertIn("condition", err)

    def test_not_a_game(self) -> None:
        junk = synth.write(self.dir / "junk.iso", b"\0" * 50_000)
        code, _, err = self.run_cli("info", str(junk))
        self.assertEqual(code, 1)
        self.assertIn("doesn't look like a PS2 disc image", err)


if __name__ == "__main__":
    unittest.main()


class CancelTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.pnach = parse_pnach(PNACH, source_name=f"SLUS-12345_{CRC:08X}.pnach")

    def assert_nothing_left(self, original: Path, before: str) -> None:
        self.assertEqual(sha(original), before)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), [original.name])

    def test_stop_before_baking(self) -> None:
        iso = synth.write(self.dir / "Game.iso", synth.make_game_iso(ELF))
        before = sha(iso)
        token = CancelToken()
        token.cancel()
        with GameSession(iso, cancel=token) as session, self.assertRaises(Cancelled):
            session.bake(self.pnach, ["Widescreen 16:9"])
        self.assert_nothing_left(iso, before)

    def test_stop_while_copying_a_replace(self) -> None:
        iso = synth.write(self.dir / "Game.iso", synth.make_game_iso(ELF))
        before = sha(iso)
        token = CancelToken()

        def progress(message: str) -> None:
            if message.startswith("Copying"):
                token.cancel()

        with GameSession(iso, progress=progress, cancel=token) as session:
            with self.assertRaisesRegex(Cancelled, "wasn't changed"):
                session.bake(self.pnach, ["Widescreen 16:9"], BakeOptions(replace=True))
        self.assert_nothing_left(iso, before)

    def test_stop_kills_a_running_chdman(self) -> None:
        chd = self.dir / "Game.chd"
        write_fake_chd(chd, synth.make_game_iso(ELF), b"DVD ")
        before = sha(chd)
        token = CancelToken()

        def progress(message: str) -> None:
            if message.startswith("Compressing"):
                token.cancel()

        started = time.monotonic()
        with mock.patch.dict(os.environ, {"FAKE_CHDMAN_CREATE_DELAY": "30"}):
            with GameSession(chd, chdman=FAKE_CHDMAN, progress=progress, cancel=token) as s:
                with self.assertRaises(Cancelled):
                    s.bake(self.pnach, ["Widescreen 16:9"], BakeOptions(chdman=FAKE_CHDMAN))
        self.assertLess(time.monotonic() - started, 15)
        self.assert_nothing_left(chd, before)

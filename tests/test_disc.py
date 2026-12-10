import tempfile
import unittest
from pathlib import Path

from patchstation2.core.crc import elf_crc, find_compensation_offset
from patchstation2.core.disc import read_boot_info, serial_from_boot_path
from patchstation2.core.elf import Elf
from patchstation2.core.errors import NotPS2Image
from patchstation2.core.iso9660 import Iso9660
from patchstation2.core.sectors import SectorImage
from tests import synth


def naive_crc(data: bytes) -> int:
    crc = 0
    for i in range(0, len(data) // 4 * 4, 4):
        crc ^= int.from_bytes(data[i : i + 4], "little")
    return crc


class CrcTests(unittest.TestCase):
    def test_matches_naive_xor(self) -> None:
        for n in [0, 3, 4, 5, 8, 12, 20, 36, 1000, 4097, 65536 + 12]:
            data = synth.pseudo_random(n, str(n).encode())
            self.assertEqual(elf_crc(data), naive_crc(data), n)

    def test_compensation_word_is_in_padding(self) -> None:
        data = synth.make_elf()
        offset = find_compensation_offset(Elf(data), data)
        self.assertEqual(offset, 84)  # first free word after the program header

    def test_compensation_skips_used_words(self) -> None:
        data = bytearray(synth.make_elf())
        data[84:92] = b"\x01" * 8
        self.assertEqual(find_compensation_offset(Elf(data), data), 92)


class ElfTests(unittest.TestCase):
    def setUp(self) -> None:
        self.elf = Elf(synth.make_elf())

    def test_maps_addresses_and_mirrors(self) -> None:
        self.assertEqual(self.elf.file_offset(0x00100000, 4), 0x1000)
        self.assertEqual(self.elf.file_offset(0x00100010, 4), 0x1010)
        self.assertEqual(self.elf.file_offset(0x20100010, 4), 0x1010)  # uncached mirror
        self.assertEqual(self.elf.file_offset(0x80100010, 4), 0x1010)  # kernel mirror
        self.assertIsNone(self.elf.file_offset(0x00101FFE, 4))  # crosses the end
        self.assertIsNone(self.elf.file_offset(0x00500000, 4))

    def test_zeroed_memory(self) -> None:
        self.assertTrue(self.elf.in_zeroed_memory(0x00102000))
        self.assertFalse(self.elf.in_zeroed_memory(0x00101000))
        self.assertFalse(self.elf.in_zeroed_memory(0x00103000))

    def test_without_section_headers(self) -> None:
        elf = Elf(synth.make_elf(sections=False))
        self.assertEqual(elf.sections, [])
        self.assertEqual(elf.file_offset(0x00100000, 4), 0x1000)

    def test_rejects_non_elf(self) -> None:
        with self.assertRaises(NotPS2Image):
            Elf(b"MZ" + bytes(100))
        big_endian = bytearray(synth.make_elf())
        big_endian[5] = 2
        with self.assertRaises(NotPS2Image):
            Elf(big_endian)


class IsoTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)  # runs after the images are closed
        self.dir = Path(self.tmp.name)

    def open(self, iso: bytes) -> tuple[SectorImage, Iso9660]:
        image = SectorImage(synth.write(self.dir / "g.iso", iso))
        self.addCleanup(image.close)
        return image, Iso9660(image)

    def test_finds_boot_program(self) -> None:
        elf = synth.make_elf()
        _img, iso = self.open(synth.make_game_iso(elf))
        boot = read_boot_info(iso)
        self.assertEqual(boot.serial, "SLUS-12345")
        self.assertEqual(iso.read_file(boot.entry), elf)
        self.assertEqual(iso.volume_id, "SYNTH_GAME")

    def test_boot_program_in_a_folder(self) -> None:
        elf = synth.make_elf(b"sub")
        _img, iso = self.open(synth.make_game_iso(elf, boot_path="MAIN\\SCES_501.23"))
        boot = read_boot_info(iso)
        self.assertEqual(boot.serial, "SCES-50123")
        self.assertEqual(iso.read_file(boot.entry), elf)
        self.assertIsNotNone(iso.find("main/sces_501.23;1"))

    def test_ps1_disc_is_explained(self) -> None:
        cnf = b"BOOT = cdrom:\\SLUS_000.01;1\r\n"
        iso = synth.make_iso({"SYSTEM.CNF": cnf, "SLUS_000.01": b"x"})
        _img, fs = self.open(iso)
        with self.assertRaisesRegex(NotPS2Image, "PS1"):
            read_boot_info(fs)

    def test_missing_system_cnf(self) -> None:
        _img, fs = self.open(synth.make_iso({"README.TXT": b"hello"}))
        with self.assertRaises(NotPS2Image):
            read_boot_info(fs)

    def test_serial_parsing(self) -> None:
        self.assertEqual(serial_from_boot_path("SLUS_209.46"), "SLUS-20946")
        self.assertEqual(serial_from_boot_path("DATA\\sles_123.45"), "SLES-12345")
        self.assertIsNone(serial_from_boot_path("MAIN.ELF"))


if __name__ == "__main__":
    unittest.main()

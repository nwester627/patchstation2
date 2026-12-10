import tempfile
import unittest
from pathlib import Path

from patchstation2.core.errors import NotPS2Image, UnsupportedImage
from patchstation2.core.sectors import (
    RAW_SIZE,
    USER_SIZE,
    SectorImage,
    edc,
    encode_raw,
    make_raw_sector,
    raw_sector_ok,
)
from tests import synth


def gf_mul(a: int, b: int) -> int:
    """Plain GF(2^8) multiply with x^8+x^4+x^3+x^2+1, independent of the module's tables."""
    out = 0
    while b:
        if b & 1:
            out ^= a
        a <<= 1
        if a & 0x100:
            a ^= 0x11D
        b >>= 1
    return out


def gf_pow(a: int, n: int) -> int:
    out = 1
    for _ in range(n):
        out = gf_mul(out, a)
    return out


def syndromes(vector: list[int]) -> tuple[int, int]:
    """ECMA-130 check: sum(v) and sum(v_i * alpha^(n-1-i)) must both be 0."""
    s0 = s1 = 0
    n = len(vector)
    for i, v in enumerate(vector):
        s0 ^= v
        s1 ^= gf_mul(v, gf_pow(2, n - 1 - i))
    return s0, s1


def check_ecc(sector: bytes | bytearray) -> None:
    base = 12
    for n_p in range(43):  # P vectors: 43 words x 2 bytes, 26 rows (ECMA-130 layout)
        for b in range(2):
            vec = [sector[base + 2 * (43 * m + n_p) + b] for m in range(26)]
            assert syndromes(vec) == (0, 0), ("P", n_p, b)
    for n_q in range(26):  # Q vectors: 26 diagonals x 2 bytes, 45 entries
        for b in range(2):
            vec = [sector[base + 2 * ((44 * m + 43 * n_q) % 1118) + b] for m in range(43)]
            vec += [sector[base + 2 * (1118 + n_q) + b], sector[base + 2 * (1118 + 26 + n_q) + b]]
            assert syndromes(vec) == (0, 0), ("Q", n_q, b)


class EdcTests(unittest.TestCase):
    def test_check_value(self) -> None:
        # CRC-32/CD-ROM-EDC catalogue check value
        self.assertEqual(edc(b"123456789"), 0x6EC2EDC4)

    def test_residue_is_zero(self) -> None:
        data = synth.pseudo_random(2056)
        self.assertEqual(edc(data + edc(data).to_bytes(4, "little")), 0)


class EccTests(unittest.TestCase):
    def test_mode2_form1_parity_satisfies_ecma130(self) -> None:
        sector = make_raw_sector(1234, synth.pseudo_random(USER_SIZE), mode=2)
        zeroed = bytearray(sector)
        zeroed[12:16] = bytes(4)  # Mode 2 parity is computed with a zero header
        check_ecc(zeroed)
        self.assertEqual(sector[2072:2076], edc(sector[16:2072]).to_bytes(4, "little"))
        self.assertTrue(raw_sector_ok(sector))

    def test_mode1_parity_satisfies_ecma130(self) -> None:
        sector = make_raw_sector(99, synth.pseudo_random(USER_SIZE, b"m1"), mode=1)
        check_ecc(sector)
        self.assertEqual(sector[2064:2068], edc(sector[0:2064]).to_bytes(4, "little"))
        self.assertTrue(raw_sector_ok(sector))

    def test_header_is_kept_and_damage_detected(self) -> None:
        sector = make_raw_sector(7, bytes(USER_SIZE))
        rebuilt = encode_raw(sector, b"\x55" * USER_SIZE)
        self.assertEqual(rebuilt[:24], sector[:24])
        rebuilt[100] ^= 1
        self.assertFalse(raw_sector_ok(rebuilt))

    def test_form2_is_refused(self) -> None:
        sector = make_raw_sector(7, bytes(USER_SIZE))
        sector[18] |= 0x20
        with self.assertRaises(UnsupportedImage):
            encode_raw(sector, bytes(USER_SIZE))


class SectorImageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.iso = synth.make_game_iso()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_cooked_and_raw_read_the_same(self) -> None:
        cooked = synth.write(self.dir / "a.iso", self.iso)
        raw = synth.write(self.dir / "a.bin", synth.to_raw(self.iso))
        with SectorImage(cooked) as a, SectorImage(raw) as b:
            self.assertFalse(a.raw)
            self.assertTrue(b.raw)
            self.assertEqual(a.sector_count, b.sector_count)
            self.assertEqual(a.read(16, 3), b.read(16, 3))

    def test_raw_write_rebuilds_codes(self) -> None:
        raw = synth.write(self.dir / "a.bin", synth.to_raw(self.iso))
        new = synth.pseudo_random(USER_SIZE * 2, b"new")
        with SectorImage(raw, writable=True) as img:
            img.write(20, new)
        with SectorImage(raw) as img:
            self.assertEqual(img.read(20, 2), new)
            self.assertTrue(raw_sector_ok(img.read_raw(20)))
            self.assertTrue(raw_sector_ok(img.read_raw(21)))
            self.assertEqual(len(img.read_raw(20)), RAW_SIZE)

    def test_not_a_disc(self) -> None:
        junk = synth.write(self.dir / "junk.iso", synth.pseudo_random(100_000))
        with self.assertRaises(NotPS2Image):
            SectorImage(junk)

    def test_missing_file(self) -> None:
        with self.assertRaises(NotPS2Image):
            SectorImage(self.dir / "nope.iso")

    def test_truncated_read(self) -> None:
        path = synth.write(self.dir / "a.iso", self.iso)
        with SectorImage(path) as img, self.assertRaises(NotPS2Image):
            img.read(img.sector_count, 1)


if __name__ == "__main__":
    unittest.main()

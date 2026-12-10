import unittest

from patchstation2.core.classify import (
    R_CONDITIONAL,
    R_DYNAMIC,
    R_IOP,
    R_OUTSIDE,
    R_ZEROED,
    Verdict,
    classify_section,
)
from patchstation2.core.elf import Elf
from patchstation2.core.pnach import UNNAMED_SECTION, PnachSection, parse_pnach
from tests import synth

SAMPLE = """\ufeffgametitle=Synthetic Game (NTSC-U) [SLUS-12345]
comment=Made for tests
// a comment line

[Widescreen 16:9]
author=tester
description=Renders in 16:9. See https://example.invalid/page
gsaspectratio=16:9
patch=1,EE,00100010,word,3F400000 // trailing comment
patch=0,EE,00100020,byte,7F

[60 FPS]
patch=1,EE,E0020001,extended,00100100
patch=1,EE,00100200,extended,00000001
patch=1,EE,00100204,extended,00000002
"""


def section(text: str) -> PnachSection:
    return parse_pnach("[Test]\n" + text).sections[0]


class ParserTests(unittest.TestCase):
    def test_sections_and_metadata(self) -> None:
        p = parse_pnach(SAMPLE, source_name="SLUS-12345_1A2B3C4D.pnach")
        self.assertEqual(p.gametitle, "Synthetic Game (NTSC-U) [SLUS-12345]")
        self.assertEqual(p.comments, ["Made for tests"])
        self.assertEqual(p.serial, "SLUS-12345")
        self.assertEqual(p.crc, 0x1A2B3C4D)
        self.assertEqual([s.name for s in p.sections], ["Widescreen 16:9", "60 FPS"])
        ws = p.sections[0]
        self.assertEqual(ws.author, "tester")
        self.assertIn("https://example.invalid/page", ws.description[0])
        self.assertEqual(ws.settings, {"gsaspectratio": "16:9"})
        self.assertEqual(len(ws.lines), 2)
        self.assertEqual(ws.lines[0].value, "3F400000")
        self.assertEqual(ws.lines[0].address, 0x00100010)
        self.assertIsNone(ws.lines[0].error)
        self.assertEqual(p.find("widescreen 16:9"), [ws])

    def test_crc_only_file_name(self) -> None:
        p = parse_pnach("patch=1,EE,00100000,word,0", source_name="1A2B3C4D.pnach")
        self.assertEqual(p.crc, 0x1A2B3C4D)
        self.assertIsNone(p.serial)

    def test_unnamed_patches(self) -> None:
        p = parse_pnach("patch=1,EE,00100000,word,0\n[Named]\npatch=1,EE,00100004,word,0\n")
        self.assertEqual([s.name for s in p.sections], [UNNAMED_SECTION, "Named"])

    def test_malformed_lines_are_kept_with_errors(self) -> None:
        s = section(
            "patch=1,EE,00100000,word\n"
            "patch=1,EE,zz,word,0\n"
            "patch=1,EE,00100000,quad,0\n"
            "patch=1,EE,00100000,bytes,ABC\n"
        )
        self.assertTrue(all(line.error for line in s.lines))

    def test_duplicate_names_warn(self) -> None:
        p = parse_pnach("[A]\npatch=1,EE,00100000,word,0\n[a]\npatch=1,EE,00100000,word,0\n")
        self.assertTrue(p.warnings)


class ClassifyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.elf = Elf(synth.make_elf())

    def classify(self, text: str):  # type: ignore[no-untyped-def]
        return classify_section(section(text), self.elf)

    def test_simple_types_encode(self) -> None:
        r = self.classify(
            "patch=1,EE,00100000,byte,1FF\n"
            "patch=1,EE,00100004,short,1234\n"
            "patch=1,EE,00100008,word,11223344\n"
            "patch=1,EE,00100010,double,0102030405060708\n"
            "patch=1,EE,00100020,beshort,1234\n"
            "patch=1,EE,00100024,beword,11223344\n"
            "patch=1,EE,00100030,bedouble,0102030405060708\n"
            "patch=1,EE,00100040,bytes,DEADBEEF00\n"
        )
        self.assertEqual(r.verdict, Verdict.BUILT_IN)
        data = [w.data for w in r.writes]
        self.assertEqual(data, [
            b"\xff", b"\x34\x12", b"\x44\x33\x22\x11", bytes.fromhex("0807060504030201"),
            b"\x12\x34", b"\x11\x22\x33\x44", bytes.fromhex("0102030405060708"),
            bytes.fromhex("DEADBEEF00"),
        ])
        self.assertEqual(r.writes[2].file_offset, 0x1008)

    def test_runtime_only_reasons(self) -> None:
        cases = {
            "patch=1,EE,00102010,word,1": R_ZEROED,
            "patch=1,EE,00600000,word,1": R_OUTSIDE,
            "patch=1,IOP,00100000,word,1": R_IOP,
            "dpatch=0,1,0,0,0,00100000,0,0": R_DYNAMIC,
        }
        for text, reason in cases.items():
            r = self.classify(text)
            self.assertEqual(r.verdict, Verdict.RUNTIME_ONLY, text)
            self.assertEqual(r.reasons, [reason], text)

    def test_extended_writes(self) -> None:
        r = self.classify(
            "patch=1,EE,00100000,extended,000000AB\n"
            "patch=1,EE,10100002,extended,0000BEEF\n"
            "patch=1,EE,20100004,extended,CAFEF00D\n"
        )
        self.assertEqual(r.verdict, Verdict.BUILT_IN)
        self.assertEqual([w.data for w in r.writes], [b"\xab", b"\xef\xbe", b"\x0d\xf0\xfe\xca"])

    def test_serial_write_expands(self) -> None:
        r = self.classify(
            "patch=1,EE,40100100,extended,00030002\n"  # 3 words, every 2 words
            "patch=1,EE,00000010,extended,00000001\n"  # start 0x10, +1 each
        )
        self.assertEqual(r.verdict, Verdict.BUILT_IN)
        self.assertEqual([(w.vaddr, w.data) for w in r.writes], [
            (0x00100100, (0x10).to_bytes(4, "little")),
            (0x00100108, (0x11).to_bytes(4, "little")),
            (0x00100110, (0x12).to_bytes(4, "little")),
        ])

    def test_conditional_block_is_runtime_only(self) -> None:
        r = self.classify(
            "patch=1,EE,E0020001,extended,00100100\n"  # if ... then next 2 lines
            "patch=1,EE,20100200,extended,00000001\n"
            "patch=1,EE,20100204,extended,00000002\n"
        )
        self.assertEqual(r.verdict, Verdict.RUNTIME_ONLY)
        self.assertIn(R_CONDITIONAL, r.reasons)

    def test_condition_ends_after_its_lines(self) -> None:
        r = self.classify(
            "patch=1,EE,D0100100,extended,00000001\n"  # governs one line
            "patch=1,EE,20100200,extended,00000001\n"
            "patch=1,EE,20100204,extended,00000002\n"
        )
        self.assertEqual(r.verdict, Verdict.PARTIAL)
        self.assertEqual([w.vaddr for w in r.writes], [0x00100204])

    def test_c_condition_governs_the_rest(self) -> None:
        r = self.classify(
            "patch=1,EE,20100000,extended,00000001\n"
            "patch=1,EE,C0100100,extended,00000001\n"
            "patch=1,EE,20100200,extended,00000001\n"
            "patch=1,EE,20100204,extended,00000002\n"
        )
        self.assertEqual(r.verdict, Verdict.PARTIAL)
        self.assertEqual([w.vaddr for w in r.writes], [0x00100000])

    def test_multi_line_codes_consume_their_lines(self) -> None:
        r = self.classify(
            "patch=1,EE,30400000,extended,00100100\n"  # 32-bit increment (2 lines)
            "patch=1,EE,00000005,extended,00000000\n"
            "patch=1,EE,20100204,extended,00000002\n"
        )
        self.assertEqual(r.verdict, Verdict.PARTIAL)
        self.assertEqual(len(r.results), 3)
        self.assertEqual([w.vaddr for w in r.writes], [0x00100204])

    def test_settings_only_section(self) -> None:
        r = self.classify("gsaspectratio=16:9\n")
        self.assertEqual(r.verdict, Verdict.RUNTIME_ONLY)
        self.assertTrue(r.notes)


if __name__ == "__main__":
    unittest.main()

import unittest
from pathlib import Path

from patchstation2 import __version__
from patchstation2.core.errors import PatchStationError
from patchstation2.gui.details import error_details


class ErrorDetailsTests(unittest.TestCase):
    def test_home_folder_becomes_a_tilde(self) -> None:
        home = str(Path.home())
        variants = [home, home.upper(), home.lower(), home.replace("\\", "/")]
        for variant in variants:
            with self.subTest(variant=variant):
                exc = PatchStationError(f"Can't read {variant}/Games/a.iso")
                text = error_details(exc)
                self.assertIn("~", text)
                self.assertNotIn(variant, text)

    def test_version_line_is_present(self) -> None:
        text = error_details(PatchStationError("x"))
        self.assertEqual(text.splitlines()[0], f"PatchStation2 {__version__}")
        self.assertIn("Python ", text)
        self.assertIn("Qt (PySide6) ", text)

    def test_traceback_only_for_unexpected_errors(self) -> None:
        try:
            raise ValueError("boom")
        except ValueError as exc:
            self.assertIn("Traceback (most recent call last)", error_details(exc))
        try:
            raise PatchStationError("expected")
        except PatchStationError as exc:
            text = error_details(exc)
            self.assertNotIn("Traceback", text)
            self.assertIn("PatchStationError: expected", text)


if __name__ == "__main__":
    unittest.main()

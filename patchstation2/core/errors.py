"""Errors raised by the engine.

Every message is written for the person using the app: it says what happened
and, where possible, what to do next. No jargon in the first sentence.
"""

from __future__ import annotations


class PatchStationError(Exception):
    """Base class for every error the engine reports to the user.

    The message suits any front end. ``cli_hint`` optionally adds what to type
    on the command line (a flag to use); the window never shows it.
    """

    def __init__(self, message: str, *, cli_hint: str | None = None) -> None:
        super().__init__(message)
        self.cli_hint = cli_hint


class NotPS2Image(PatchStationError):
    """The file isn't a readable PS2 disc image."""


class UnsupportedImage(PatchStationError):
    """The file is a disc image, but in a layout PatchStation2 can't change yet."""


class PnachError(PatchStationError):
    """A patch file couldn't be read."""


class SelectionError(PatchStationError):
    """The patches the user asked for don't exist or can't be built in."""


class VersionMismatch(PatchStationError):
    """The patch file was made for a different version of the game."""


class ChdmanError(PatchStationError):
    """chdman is missing or failed."""


class InsufficientSpace(PatchStationError):
    """Not enough free disk space for the job."""


class OutputError(PatchStationError):
    """The output file can't be written where the user asked."""


class VerifyFailed(PatchStationError):
    """The written disc didn't contain exactly what was planned."""


class Cancelled(PatchStationError):
    """The user stopped the job. Nothing was changed."""


class PatchDbError(PatchStationError):
    """PCSX2's patch collection couldn't be downloaded or read."""


class SettingsError(PatchStationError):
    """The settings couldn't be saved."""


class NoPatchesFound(SelectionError):
    """The patch collection has nothing for this game (or this version of it)."""

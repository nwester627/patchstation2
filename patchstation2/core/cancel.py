"""Stopping long jobs safely.

The engine checks a token between steps (and while copying or running
chdman). Stopping never leaves a half-written game behind: work happens in
temporary files that are deleted, and the original is only touched in the
very last step, which isn't interrupted.
"""

from __future__ import annotations

import threading

from .errors import Cancelled

STOPPED = "Stopped. Your original game file wasn't changed."


class CancelToken:
    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        """Ask the job to stop at its next check. Safe to call from any thread."""
        self._event.set()

    @property
    def cancelled(self) -> bool:
        return self._event.is_set()

    def check(self) -> None:
        if self._event.is_set():
            raise Cancelled(STOPPED)


def check(token: CancelToken | None) -> None:
    if token is not None:
        token.check()

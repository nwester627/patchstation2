"""Run engine calls off the UI thread."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QObject, QRunnable, Signal

from ..core.engine import Progress

Job = Callable[[Progress], object]


class WorkerSignals(QObject):
    progress = Signal(str)
    done = Signal(object)
    failed = Signal(object)


class Worker(QRunnable):
    """Calls ``job(progress)`` on a thread pool and reports the outcome by signal.

    Connect the signals to methods of a QObject (not lambdas) so they arrive on
    the UI thread.
    """

    def __init__(self, job: Job) -> None:
        super().__init__()
        self.setAutoDelete(False)  # the window keeps the worker until it has finished
        self.signals = WorkerSignals()
        self.finished = False
        self._job = job

    def run(self) -> None:
        try:
            result = self._job(self.signals.progress.emit)
        except BaseException as exc:  # reported to the user; never lost on the thread
            self.signals.failed.emit(exc)
        else:
            self.signals.done.emit(result)
        finally:
            self.finished = True

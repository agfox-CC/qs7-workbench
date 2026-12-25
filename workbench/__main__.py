"""Starts the Workbench: python -m workbench. With --practice it plays with a simulated QS7 and says so. Without the factory sounds in
library/ it starts with the window that reads them out of the QS7, and also when that was cut off before it had put the QS7 back."""
from __future__ import annotations

import argparse
import contextlib
import datetime
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QLockFile
from PySide6.QtWidgets import QApplication, QMessageBox

from qs7 import practice as made_up, sample
from qs7.adapter import Ports, Remembered
from qs7.codec import ROOT
from qs7.firsttime import FirstTime, Trouble, What
from qs7.library import Library, LibraryError, factory_file, presets
from qs7.project import ProjectError
from qs7.session import Session
from qs7.sim import SimPort

from .bench import Bench
from .firsttime import FirstStart
from .theme import load_fonts
from .window import Window


def open_session(home: Path, practice: bool, ports: Ports | None = None, stored=None):
    """stored: what the simulated QS7 has in its memory, when that is not the factory sounds."""
    if practice:
        return lambda report: Session(lambda: SimPort(real=True, stored=stored), lambda: True, home, report, simulated=True)
    adapter = Remembered(home / "config.json", ports)
    return lambda report: Session(adapter.open, adapter.there, home, report)


def open_bench(home: Path, practice: bool, ports: Ports | None = None, around: bool = False) -> Bench:
    """Practice without the factory sounds has made-up ones, in a folder of its own, so that nothing made with them gets in between
    his own things. around: he only looks around, so always those. Raises LibraryError when the factory sounds are there but damaged."""
    stored = None
    if around or practice and not factory_file(home).exists():
        home, stored = home / "practice", made_up.sounds()
    library = made_up.library(home) if stored else Library.load(home)
    with contextlib.suppress(ProjectError, OSError):    # without the sample there are two other ways to start
        sample.write(home / "library" / "House sketch.qs7project", library)
    return Bench(home, library, open_session(home, practice, ports, stored))


def show(app: QApplication, window, settings: dict) -> None:
    room = app.primaryScreen().availableGeometry()
    wide, high = settings.get("size", [1600, 900])
    window.resize(min(wide, room.width()), min(high, room.height() - 40))
    window.showMaximized() if settings.get("maximized", True) else window.show()


def only_one(home: Path) -> QLockFile | None:
    """Two copies on one folder would save over each other. None: another one is running."""
    lock = QLockFile(str(home / ".workbench.lock"))
    lock.setStaleLockTime(0)                    # only a program that is really gone leaves a lock behind
    return lock if lock.tryLock(100) or lock.error() != QLockFile.LockError.LockFailedError else None


def keep_error(home: Path, kind, error, trace) -> None:
    """There is no console to print to, so a mistake in the program goes to a file, and he is told."""
    folder = home / "logs"
    folder.mkdir(exist_ok=True)
    with (folder / "workbench-errors.txt").open("a", encoding="utf-8") as f:
        f.write(f"\n{datetime.datetime.now():%Y-%m-%d %H:%M:%S}\n" + "".join(traceback.format_exception(kind, error, trace)))


def main(argv: list[str] | None = None, ports: Ports | None = None) -> int:
    """ports: made-up MIDI ports for a test."""
    a = argparse.ArgumentParser(prog="python -m workbench")
    a.add_argument("--practice", action="store_true", help="a simulated QS7 in place of the real one")
    a.add_argument("--home", type=Path, default=ROOT, help="the folder with library, backups and projects")
    a = a.parse_args(argv)
    if sys.platform == "win32":     # its own icon in the taskbar instead of Python's
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("QS7.Workbench")
    app = QApplication(sys.argv[:1])
    app.setApplicationName("QS7 Workbench")
    load_fonts()
    lock = only_one(a.home)
    if not lock:
        QMessageBox.information(None, "QS7 Workbench", "The Workbench is already open. Look for it in the taskbar.")
        return 1
    windows = []                                # or Python throws them away while they are open

    def begin(practice: bool, around: bool = False) -> bool:
        try:
            bench = open_bench(a.home, practice, ports, around)
        except LibraryError as e:
            QMessageBox.critical(None, "QS7 Workbench", str(e))
            return False
        window = Window(bench)
        windows.append(window)

        def failed(kind, error, trace) -> None:
            keep_error(a.home, kind, error, trace)
            bench.said.emit("Something in this program went wrong, and that step may not have worked. Your project is still here. "
                            "The details are in logs, workbench-errors.txt.")
        sys.excepthook = failed
        show(app, window, bench.settings)
        window.begin()
        bench.start()
        return True

    try:
        first_time = None if a.practice else FirstTime(a.home, ports)
        ready = a.practice or presets(a.home) and not first_time.cut_off
    except LibraryError as e:
        QMessageBox.critical(None, "QS7 Workbench", str(e))
        return 1
    if ready:
        return app.exec() if begin(a.practice) else 1

    first = FirstStart(first_time, lambda e: keep_error(a.home, type(e), e, e.__traceback__))

    def failed_first(kind, error, trace) -> None:
        keep_error(a.home, kind, error, trace)
        if not first.reading:
            first.trouble(Trouble(What.MISTAKE))

    def go_on(practice: bool) -> None:
        if not windows:                         # a second click may have been on its way
            first.hide() if begin(practice, around=practice) else app.exit(1)
    sys.excepthook = failed_first
    first.finished.connect(go_on)
    show(app, first, {})
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

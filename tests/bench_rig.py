"""A whole Workbench in a folder of its own with the simulated QS7, for tests and pictures. Nothing real is touched."""
import shutil
import sys
import time
import traceback
from pathlib import Path

from PySide6.QtWidgets import QApplication

from qs7.codec import ROOT
from qs7.library import Library
from qs7.session import Session, Status
from qs7.sim import SimPort
from workbench.bench import Bench
from workbench.theme import load_fonts
from workbench.window import Window

import sample

FAST = 10       # the session's clock runs this much faster than the real one
_app = None


def app() -> QApplication:
    global _app
    if _app is None:
        _app = QApplication.instance() or QApplication([])
        load_fonts()
    return _app


def home(folder: Path) -> Path:
    """The library and one backup, copied, so a test may write."""
    (folder / "library").mkdir(parents=True, exist_ok=True)
    (folder / "backups").mkdir(exist_ok=True)
    for name in ("factory-sounds.bin", "House sketch.qs7project"):
        shutil.copy(ROOT / "library" / name, folder / "library" / name)
    shutil.copy(ROOT / "backups" / "QS7-backup-2026-12-24-161535.syx", folder / "backups")
    return folder


class Rig:
    def __init__(self, folder: Path, project=None, size=(1920, 1080), use=True):
        self.app, self.errors = app(), []
        sys.excepthook = lambda *what: self.errors.append("".join(traceback.format_exception(*what)))
        self.sim, self.plugged = SimPort(real=True), True
        root = home(folder)
        self.bench = Bench(root, Library.load(root),
                           lambda report: Session(lambda: self.sim, lambda: self.plugged, root, report, simulated=True,
                                                  sleep=lambda s: time.sleep(s / FAST), now=lambda: time.perf_counter() * FAST))
        self.window = Window(self.bench)
        self.window.resize(*size)
        self.window.show()
        self.said = []
        self.bench.said.connect(self.said.append)
        if use:                 # else as the program starts, with nothing chosen yet
            self.bench.use(project or sample.sample(), sample=project is None)
        self.settle()

    def settle(self) -> None:
        for _ in range(3):
            self.app.processEvents()

    def start(self) -> "Rig":
        self.bench.start()
        return self.sync()

    def sync(self, *want: Status, seconds: float = 10) -> "Rig":
        """Wait until the QS7 has reported this about what is wanted now, not about what was wanted before."""
        want, end, s = want or (Status.IN_SYNC,), time.monotonic() + seconds, self.bench.session
        while self.bench.report.status not in want or want == (Status.IN_SYNC,) and s._checked != s._target:
            assert time.monotonic() < end, f"still {self.bench.report}"
            self.app.processEvents()
            time.sleep(.005)
        self.settle()
        return self

    def until(self, true, seconds: float = 5) -> None:
        end = time.monotonic() + seconds
        while not true():
            assert time.monotonic() < end, "it never happened"
            self.app.processEvents()
            time.sleep(.002)
        self.settle()

    def picture(self, path) -> None:
        self.settle()
        self.window.grab().save(str(path))

    def close(self) -> None:
        self.bench.session.close()
        self.bench._keeper.stop()
        self.window._lights.stop()
        self.window.hide()
        self.window.deleteLater()
        self.app.processEvents()
        sys.excepthook = sys.__excepthook__
        assert not self.errors, "an error inside a click or a repaint:\n" + "\n".join(self.errors)

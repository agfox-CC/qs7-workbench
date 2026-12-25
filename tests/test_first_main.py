"""Starting the program without the factory sounds, as somebody does who has just got it: in a process of its own, with a simulated QS7
on a made-up adapter. And the start of the owner's copy, which has them, stays as it was."""
import json
import os
import subprocess
import sys

import pytest

from conftest import ROOT
from qs7 import practice
from qs7.firsttime import FirstTime, Step
from qs7.library import factory_file

RUN = """
import sys, time
sys.path.insert(0, "tests")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import workbench.__main__ as m
from fake_ports import FakePorts
from qs7 import practice
from qs7.sim import SimPort
from workbench.widgets import Button
sim = SimPort(real=True, stored=practice.sounds(), listen=1)
ports = FakePorts.one(sim, NAME)
app = lambda: QApplication.instance()
def seen(name):
    return next((w for w in app().topLevelWidgets() if type(w).__name__ == name and w.isVisible()), None)
def until(true, seconds=30):
    end = time.monotonic() + seconds
    while not true():
        assert time.monotonic() < end, "it never happened"
        app().processEvents(); time.sleep(.01)
def press(window, text):
    button = next(b for b in window.findChildren(Button) if b.isVisible() and b.text() == text)
    QTest.mouseClick(button, Qt.MouseButton.LeftButton, pos=button.rect().center()); app().processEvents()
def leave(window):
    window._leaving = True; window.close()
def look(self=None):
    THEN
    return 0
QApplication.exec = look
sys.exit(m.main(sys.argv[1:], ports))
"""


def start(folder, *lines, name="UM-ONE", options=()):
    code = RUN.replace("NAME", repr(name)).replace("    THEN", "\n".join(f"    {line}" for line in lines))
    done = subprocess.run([sys.executable, "-c", code, *options, "--home", str(folder)], cwd=ROOT, capture_output=True, text=True,
                          timeout=100, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert done.returncode == 0 and "Traceback" not in done.stderr, done.stdout + done.stderr
    return done.stdout.splitlines()


SAMPLE = ("press(w, 'Open the sample, House sketch')", "until(lambda: w.bench.report.status.name == 'IN_SYNC')",
          "print(w.bench.project.now.title, w.bench.sample, len([p for p in w.bench.project.now.parts if p]), w.bench.report.simulated)")


def test_from_the_first_window_to_the_sample(tmp_path):
    (tmp_path / "library").mkdir()
    (tmp_path / "library/factory-sounds.part").write_bytes(b"".join(practice.sounds()[128:128 + 506]))
    out = start(tmp_path, "first = seen('FirstStart')", "assert first and not seen('Window') and not ports.sent", "press(first, 'Go on reading')",
                "until(lambda: seen('Window'))", "w = seen('Window')", "print(seen('FirstStart'), len(w.bench.library.sounds), w.bench.root.name)",
                "until(lambda: w.bench.report.status.name == 'IDLE')", *SAMPLE, "leave(w)", "print(ports.opened[-1])")
    assert out == [f"None 640 {tmp_path.name}", "House sketch True 8 False", "('UM-ONE 0', 'UM-ONE 1')"]
    assert factory_file(tmp_path).read_bytes() == b"".join(practice.sounds()[128:])
    config = json.loads((tmp_path / "config.json").read_text())
    assert config["channel"] == 1 and config["adapter"] == ["UM-ONE 0", "UM-ONE 1"]


def test_looking_around_stays_in_a_folder_of_its_own(tmp_path):
    out = start(tmp_path, "press(seen('FirstStart'), 'Look around without a QS7')", "w = seen('Window')",
                "print(seen('FirstStart'), len(w.bench.library.sounds), w.bench.root.name, len(ports.sent))",
                "until(lambda: w.bench.report.status.name == 'IDLE')", *SAMPLE, "leave(w)")
    assert out == ["None 640 practice 0", "House sketch True 8 True"]
    assert {p.name for p in tmp_path.iterdir()} <= {"practice", ".workbench.lock"}
    again = start(tmp_path, "print(bool(seen('FirstStart')), bool(seen('Window')))", "seen('FirstStart').close()")
    assert again == ["True False"]                      # his own QS7 can still be read


def test_a_damaged_file_is_no_dead_end(tmp_path):
    """There was only a message, at every start, and his QS7 could not be read again."""
    (tmp_path / "library").mkdir()
    factory_file(tmp_path).write_bytes(b"short")
    out = start(tmp_path, "first = seen('FirstStart')", "print(first.title.text)", "press(first, 'Look around without a QS7')", "w = seen('Window')",
                "until(lambda: w.bench.report.status.name == 'IDLE')", *SAMPLE, "leave(w)")
    assert out == ["The sounds have to be read again", "House sketch True 8 True"]
    (tmp_path / "library/factory-sounds.part").write_bytes(b"".join(practice.sounds()[128:128 + 508]))
    out = start(tmp_path, "press(seen('FirstStart'), 'Go on reading')", "until(lambda: seen('Window'))", "print(len(seen('Window').bench.library.sounds))",
                "leave(seen('Window'))")
    assert out == ["640"] and factory_file(tmp_path).read_bytes() == b"".join(practice.sounds()[128:])


def test_cut_off_while_the_qs7_was_put_back(tmp_path):
    """All the sounds are there, but the QS7 is not as it was and there is no backup."""
    from test_firsttime import Try, cut_off
    t = Try(tmp_path, ready=508)
    assert cut_off(t, lambda p: p.step is Step.RETURNING) and factory_file(tmp_path).exists()
    out = start(tmp_path, "press(seen('FirstStart'), 'Go on')", "until(lambda: seen('Window'))", "print(len(seen('Window').bench.library.sounds))", "leave(seen('Window'))")
    assert out == ["640"] and not FirstTime(tmp_path).cut_off
    assert start(tmp_path, "print(bool(seen('FirstStart')))", "leave(seen('Window'))") == ["False"]


def test_the_practice_switch_needs_no_sounds_either(tmp_path):
    out = start(tmp_path, "w = seen('Window')", "until(lambda: w.bench.report.status.name == 'IDLE')", *SAMPLE, "leave(w)", options=["--practice"])
    assert out == ["House sketch True 8 True"]


def test_two_clicks_open_one_window(tmp_path):
    out = start(tmp_path, "first = seen('FirstStart')", "first.finished.emit(True)", "first.finished.emit(True)",
                "print(sum(type(w).__name__ == 'Window' for w in app().topLevelWidgets()))", "leave(seen('Window'))")
    assert out == ["1"]


def test_a_mistake_in_the_first_window_is_written_down_and_said(tmp_path):
    out = start(tmp_path, "first = seen('FirstStart')", "from PySide6.QtCore import QTimer", "QTimer.singleShot(0, lambda: 1 / 0)", "time.sleep(.01)",
                "app().processEvents()", "print(first.title.text)", "first.close()")
    assert out == ["Something went wrong in this program."]
    assert "ZeroDivisionError" in (tmp_path / "logs/workbench-errors.txt").read_text(encoding="utf-8")


@pytest.mark.skipif(not factory_file(ROOT).exists(), reason="the factory sounds are not in the library folder")
def test_the_owners_copy_starts_as_before(tmp_path):
    from bench_rig import home
    home(tmp_path)
    kept = '{\n "channel": 2,\n "program_select": 1,\n "mix_select": 3\n}'
    (tmp_path / "config.json").write_text(kept)
    before = {p: p.read_bytes() for p in (tmp_path / "library").iterdir()}
    out = start(tmp_path, "assert not seen('FirstStart')", "w = seen('Window')", "until(lambda: w.bench.report.status.name == 'IDLE')",
                "print(w.bench.root.name, w.bench.report.simulated, ports.opened)", "leave(w)", name="USB MIDI Interface")
    assert out == [f"{tmp_path.name} False [('USB MIDI Interface 0', 'USB MIDI Interface 1')]"]
    assert (tmp_path / "config.json").read_text() == kept and all(p.read_bytes() == data for p, data in before.items())

"""The first window a stranger sees, with the mouse and the keys. Simulated QS7 on a made-up adapter, with our practice sounds."""
import sys
import time
import traceback

import pytest
from PySide6.QtCore import QPoint, QRect, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from bench_rig import app
from fake_ports import FakePorts
from qs7 import codec as c
from qs7.firsttime import FirstTime, Step, Trouble, What
from qs7.keyboard import Setup
from qs7.library import factory_file
from test_firsttime import NOTE, THEIRS, WHOLE, Try, busy_player, cut_off, held, qs7
from workbench.firsttime import FirstStart, time_left

FAST = 40


class Start:
    def __init__(self, home, sim=None, ports=None, ready=0, size=(1920, 1080)):
        self.app, self.errors, self.kept, self.done = app(), [], [], []
        QApplication.setDoubleClickInterval(1)                  # a test is quicker with the mouse than any hand
        sys.excepthook = lambda *what: self.errors.append("".join(traceback.format_exception(*what)))
        self.home, self.sim = home, sim or qs7()
        self.ports = ports or FakePorts.one(self.sim)
        if ready:
            (home / "library").mkdir(exist_ok=True)
            (home / "library/factory-sounds.part").write_bytes(WHOLE[:ready * 350])
        self.first = FirstTime(home, self.ports, sleep=lambda s: time.sleep(s / FAST), wait=.02)
        self.first.timeout, self.first.backup_timeout = .05, .05
        self.window = FirstStart(self.first, self.kept.append)
        self.window.finished.connect(self.done.append)
        self.window.resize(*size)
        self.window.show()
        self.window.activateWindow()
        self.app.processEvents()

    def until(self, true, seconds=20):
        end = time.monotonic() + seconds
        while not true():
            assert time.monotonic() < end, f"it never happened: {self.words}"
            self.app.processEvents()
            time.sleep(.002)
        self.app.processEvents()

    def press(self, button):
        assert button.isVisible() and button.isEnabled()
        QTest.mouseClick(button, Qt.MouseButton.LeftButton, pos=button.rect().center())
        self.app.processEvents()

    def double(self, button):
        """Two clicks in one place, whatever is there by then."""
        at = button.mapTo(self.window, QPoint(button.height(), button.height() // 2))
        for _ in range(2):
            there = self.window.childAt(at)
            QTest.mouseClick(there, Qt.MouseButton.LeftButton, pos=there.mapFrom(self.window, at))
            QTest.qWait(20)

    @property
    def words(self):
        """Everything that can be read in the window."""
        w = self.window
        shown = [w.title, w.text, w.points, w.steps, w.count, w.left, w.which, w.note]
        return " | ".join(x.accessibleName() for x in shown if x.isVisible())

    def button(self, text):
        return next(b for b in self.window.buttons if b.isVisible() and b.text() == text)

    def read(self):
        self.press(self.window.go)
        return self

    def fails(self):
        self.read()
        self.until(lambda: not self.window.reading)
        return self

    def picture(self, path):
        self.app.processEvents()
        self.window.grab().save(str(path))

    def close(self):
        self.window.wait()
        self.window.hide()
        self.window.deleteLater()
        self.app.processEvents()
        QApplication.setDoubleClickInterval(400)
        sys.excepthook = sys.__excepthook__
        assert not self.errors, "\n".join(self.errors)


@pytest.fixture
def begin(tmp_path):
    made = []

    def make(*a, **k):
        made.append(Start(tmp_path, *a, **k))
        return made[-1]
    yield make
    for start in made:
        start.close()


# --- before anything happens

def test_it_says_what_will_happen_and_touches_nothing(begin):
    s = begin()
    assert "about 5 minutes" in s.words and "MIDI IN and MIDI OUT" in s.words
    assert "sounds and mixes in the QS7 stay" in s.words and "MIDI Program Select" in s.words      # the one thing that is changed meanwhile
    assert "press PROGRAM on it" in s.words                     # the Workbench plays through the mix, and he is left on that
    assert s.window.go.text() == "Read my QS7" and s.button("Look around without a QS7") and "made-up sounds" in s.words
    assert "hear nothing" in s.words
    time.sleep(.05)
    s.app.processEvents()
    assert s.ports.sent == [] and s.ports.opened == [] and not s.done


def test_looking_around_needs_no_qs7(begin):
    s = begin()
    s.press(s.button("Look around without a QS7"))
    assert s.done == [True] and s.ports.sent == []


def test_enter_begins_and_tab_goes_to_the_next_button(begin):
    s = begin()
    assert s.window.focusWidget() is s.window.go
    QTest.keyClick(s.window.focusWidget(), Qt.Key.Key_Tab)
    assert s.window.focusWidget() is s.button("Look around without a QS7")
    QTest.keyClick(s.window.focusWidget(), Qt.Key.Key_Tab)
    QTest.keyClick(s.window.focusWidget(), Qt.Key.Key_Return)
    s.until(lambda: s.window.reading)
    s.window.first.stop()
    s.until(lambda: not s.window.reading)


def test_closing_it_before_the_start_just_closes(begin):
    s = begin()
    assert s.window.close() and not s.done


def test_the_time_is_that_for_what_is_left(begin):
    assert "about 3 minutes" in begin(ready=300).words


# --- a double click, as many do on anything

def test_a_double_click_on_read_does_not_stop_it(begin):
    """Stop comes where the first click was, and got the second."""
    s = begin(ready=440)
    QApplication.setDoubleClickInterval(400)
    s.double(s.window.go)
    assert s.window.reading and not s.window.stopping
    s.until(lambda: s.done)
    assert s.done == [False]


def test_a_double_enter_does_not_stop_it_either(begin):
    s = begin(ready=505)
    QApplication.setDoubleClickInterval(400)
    for _ in range(2):
        QTest.keyClick(s.window.focusWidget(), Qt.Key.Key_Return)
    assert not s.window.stopping
    s.until(lambda: s.done)


def test_a_double_click_when_the_trouble_comes_at_once(begin):
    """The next thing to check was gone before he had read the first."""
    s = begin(ports=FakePorts([], ["Microsoft GS Wavetable Synth 0"]))
    QApplication.setDoubleClickInterval(400)
    checks = Trouble(What.NO_ADAPTER).checks
    s.press(s.window.go)
    s.until(lambda: not s.window.reading)
    s.press(s.window.go)
    assert not s.window.reading and checks[0] in s.words
    QTest.qWait(420)
    s.press(s.window.go)
    s.until(lambda: not s.window.reading)
    assert checks[1] in s.words
    QTest.qWait(420)
    s.double(s.button("Something else to check"))               # but here he may be as fast as he likes
    assert checks[0] in s.words


def test_a_click_after_that_counts(begin):
    s = begin(ready=440)
    QApplication.setDoubleClickInterval(100)
    s.double(s.window.go)
    QTest.qWait(120)
    s.press(s.button("Stop"))
    s.until(lambda: not s.window.reading)
    assert s.window.title.text == "Stopped" and not s.done


# --- the last time it was cut off

def test_after_a_cut_he_is_told_and_the_qs7_is_put_back(begin, tmp_path):
    t = Try(tmp_path, ready=490)
    before = busy_player(t.sim, 1)
    assert cut_off(t, lambda p: p.count == 500)
    s = begin(t.sim)
    assert "Welcome back" in s.words and "cut off" in s.words and "store it on the QS7 first" in s.words and s.window.go.text() == "Go on reading"
    s.read()
    s.until(lambda: s.done)
    assert held(s.sim) == before and not (tmp_path / NOTE).exists()


def test_cut_off_with_all_the_sounds_read(begin, tmp_path):
    t = Try(tmp_path, ready=508)
    before = busy_player(t.sim, 0)
    assert cut_off(t, lambda p: p.step is Step.RETURNING)
    s = begin(t.sim)
    assert "All 512" in s.words and "cut off" in s.words and "less than a minute" in s.words and s.window.go.text() == "Go on"
    s.read()
    s.until(lambda: s.done)
    assert s.done == [False] and held(s.sim) == before


def test_a_damaged_file_is_read_again(begin, tmp_path):
    """The program only said that it is damaged, and there was no way on."""
    factory_file(tmp_path).parent.mkdir()
    factory_file(tmp_path).write_bytes(WHOLE[:-700])
    s = begin(ready=500)
    assert "damaged" in s.words and "factory-sounds.bin" in s.words and s.button("Look around without a QS7")
    s.read()
    s.until(lambda: s.done)
    assert factory_file(tmp_path).read_bytes() == WHOLE and len(list((tmp_path / "library").glob("*.damaged.bin"))) == 1


# --- reading

def test_a_click_reads_the_qs7_and_goes_on_to_the_program(begin):
    s = begin(ready=490)
    before = busy_player(s.sim, 1)
    assert "490 of 512" in s.words and s.window.go.text() == "Go on reading"
    s.read()
    s.until(lambda: s.done)
    assert s.done == [False] and factory_file(s.home).read_bytes() == WHOLE and held(s.sim) == before
    assert Setup.load(s.home / "config.json").adapter == ("UM-ONE 0", "UM-ONE 1")


def test_it_shows_the_sound_it_just_read_and_how_far_it_is(begin):
    s = begin(ready=440)
    s.read()
    seen, bar = {}, []
    while not s.done:
        s.until(lambda: True)
        assert s.window.isEnabled()
        if s.window.count.isVisible():
            seen[s.window.count.text] = s.window.picture.lcd.lines
            bar.append(s.window.bar.done)
        time.sleep(.001)
    counted = [text for text in seen if " of 512 " in text]
    assert len(counted) > 30 and bar == sorted(bar)
    n = int(counted[20].split()[0]) - 1
    assert seen[counted[20]] == (f"PRG  GenMIDI {n - 384:03}", c.program_name(THEIRS[128 + n]).ljust(16))


def test_the_time_left_is_in_words():
    assert [time_left(s) for s in (322, 250, 95, 61, 40, 12, 3)] == [
        "about 5 minutes left", "about 4 minutes left", "about 2 minutes left", "about a minute left", "less than a minute left",
        "a few seconds left", "a few seconds left"]


def test_stop_keeps_what_there_is_and_go_on_goes_on(begin):
    s = begin(ready=450)
    before = busy_player(s.sim, 0)
    s.read()
    s.until(lambda: s.first.count >= 460)
    s.press(s.button("Stop"))
    assert s.window.title.text == "Putting the QS7 back as it was" == s.window.steps.now.text and s.window.left.text == ""
    s.until(lambda: not s.window.reading)
    assert s.window.steps.done == [Step.LOOKING, Step.KEEPING, Step.CHANNEL]       # not the sounds: those were not finished
    assert s.window.bar.done < .85
    assert held(s.sim) == before and not s.done
    assert f"{s.first.count} of 512" in s.words and "as it was" in s.words
    s.press(s.button("Go on reading"))
    s.until(lambda: s.done)
    assert s.done == [False] and factory_file(s.home).read_bytes() == WHOLE


def test_stopped_before_the_first_sound_nothing_is_kept(begin):
    s = begin().read()
    s.press(s.button("Stop"))
    assert "kept" not in s.words
    s.until(lambda: not s.window.reading)
    assert "No sound has been read yet" in s.words and "kept" not in s.words and s.window.go.text() == "Read my QS7"


def test_closing_in_the_middle_puts_the_qs7_back_and_then_closes(begin):
    s = begin(ready=450)
    before = busy_player(s.sim, 0)
    s.read()
    s.until(lambda: s.first.count >= 460)
    assert not s.window.close() and s.window.isVisible() and "Putting the QS7 back" in s.words
    assert not s.window.close()                                 # he may press it again
    s.until(lambda: not s.window.isVisible())
    assert held(s.sim) == before and not s.done and not s.window.reading


# --- trouble

SILENT = dict(silent=True)


@pytest.mark.parametrize("sim, ports, where, says", [
    (None, FakePorts([], ["Microsoft GS Wavetable Synth 0"]), "adapter", "No MIDI adapter is plugged in"),
    (SILENT, None, "cables", "not answering"),
    (dict(general_midi=True), None, "qs7", "General MIDI"),
    (dict(dead=True), None, "qs7", "does not change its sound"),
])
def test_trouble_is_said_in_words_and_shown_in_the_picture(begin, sim, ports, where, says):
    s = begin(qs7(**sim) if sim else None, ports).fails()
    assert says in s.words and s.window.picture.where == where
    assert s.window.go.text() == "Try again" and s.button("Look around without a QS7") and not s.done


def test_another_program_has_the_adapter(begin):
    ports = FakePorts.one(qs7())
    ports.busy = {"UM-ONE 0", "UM-ONE 1"}
    s = begin(ports=ports).fails()
    assert "Another program" in s.words and "UM-ONE is taken" in s.words and s.window.picture.where == "computer"


def test_one_thing_to_check_at_a_time(begin):
    s = begin(qs7(silent=True))
    checks = Trouble(What.SILENT).checks
    s.fails()
    assert checks[0] in s.words and checks[1] not in s.words and f"1 of {len(checks)}" in s.words
    s.press(s.button("Something else to check"))
    assert checks[1] in s.words and checks[0] not in s.words
    s.press(s.window.go)                                        # tried, and it is still silent: the next one
    s.until(lambda: not s.window.reading)
    assert checks[2] in s.words
    for _ in checks[3:]:
        s.press(s.button("Something else to check"))
    s.press(s.button("Something else to check"))
    assert checks[0] in s.words


def test_a_single_thing_to_check_is_not_counted(begin):
    s = begin(qs7(general_midi=True)).fails()
    assert " of 1" not in s.words and "Try again" in s.words
    assert [b.text() for b in s.window.buttons if b.isVisible()] == ["Try again", "Look around without a QS7"]


def test_plugging_it_in_and_trying_again_works(begin):
    s = begin(ready=505)
    ins, outs = s.ports.ins, s.ports.outs
    s.ports.unplug()
    s.fails()
    s.ports.ins, s.ports.outs = ins, outs
    s.press(s.window.go)
    s.until(lambda: s.done)
    assert s.done == [False]


def test_the_adapter_pulled_in_the_middle(begin):
    s = begin(ready=450)
    before, ins, outs = busy_player(s.sim, 1), s.ports.ins, s.ports.outs
    s.read()
    s.until(lambda: s.first.count >= 460)
    s.ports.unplug()
    s.until(lambda: not s.window.reading)
    assert "no longer there" in s.words and "could not be put back" in s.words and s.window.picture.where == "adapter"
    s.ports.ins, s.ports.outs = ins, outs
    s.press(s.button("Go on reading"))
    s.until(lambda: s.done)
    assert held(s.sim) == before


def test_only_the_backup_missing_does_not_keep_him_out(begin):
    s = begin(qs7(lose_in_backup=40), ready=505).fails()
    assert "backup" in s.words and not s.done and s.window.go.text() == "Try the backup again"
    s.press(s.button("Go on without the User sounds"))
    assert s.done == [False] and not list((s.home / "backups").glob("*.syx"))


def test_a_mistake_in_the_program_is_kept_and_said(begin, monkeypatch):
    monkeypatch.setattr(FirstTime, "_sounds", lambda self, qs7: 1 / 0)
    s = begin().fails()
    assert "Something went wrong" in s.words and isinstance(s.kept[0], ZeroDivisionError)


# --- how it looks

def rects(s):
    """Where everything that shows is in the window."""
    w = s.window
    return {name: QRect(x.mapTo(w, x.rect().topLeft()), x.size()) for name in
            ("title", "text", "points", "steps", "bar", "count", "left", "which", "note", "go", "other", "look", "picture")
            if (x := getattr(w, name)).isVisible()}


@pytest.mark.parametrize("size", [(1180, 660), (1280, 720), (1920, 990), (3840, 1529), (1200, 1400)])
def test_nothing_is_cut_off_or_covered(begin, size):
    s = begin(size=size)
    w = s.window

    def look(what):
        s.app.processEvents()
        at = rects(s)
        for name, r in at.items():
            assert w.rect().contains(r), (what, name, r)
            if name in ("title", "text", "note", "points", "steps"):
                assert getattr(w, name).needed() <= r.height() + 1, (what, name)
        names = [n for n in at if n not in ("count", "left")]
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                if {a, b} <= {"go", "other", "look"}:           # only the empty rims of buttons may touch
                    assert not at[a].adjusted(4, 4, -4, -4).intersects(at[b].adjusted(4, 4, -4, -4)), (what, a, b)
                else:
                    assert not at[a].intersects(at[b]), (what, a, b, at[a], at[b])

    look("welcome")
    (s.home / NOTE).parent.mkdir(parents=True)
    for damaged in (False, True):
        s.first._before = object()              # the longest texts there are
        s.first._kept = WHOLE[:350]
        if damaged:
            factory_file(s.home).parent.mkdir()
            factory_file(s.home).write_bytes(b"short")
        w.welcome()
        look(("cut off", damaged))
    s.first._before = None
    for what in What:
        trouble = Trouble(what, "UM-ONE and Another adapter with a long name are")
        trouble.note = ("The QS7 could not be put back as it was. No sound or mix stored in it was changed. It is put back when you go on, or "
                        "you pick your sound on it again yourself and set MIDI Program Select in its Global settings to Channel 14.")
        for i in range(len(trouble.checks)):
            w.trouble(trouble)
            w.at = i
            w.show_check()
            look((what.name, i))
    w.stopped("")
    look("stopped")
    w.show_reading()
    look("reading")

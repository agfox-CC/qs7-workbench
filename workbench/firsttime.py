"""The first window for somebody who has just got the program: it reads the sounds out of his QS7, or lets him look around without
one. qs7/firsttime.py does the reading, in a thread of its own, and this shows it."""
from __future__ import annotations

import math
import threading
import time
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QWidget

from qs7 import codec as c
from qs7.firsttime import SOUNDS, FirstTime, Progress, Step, Stopped, Trouble, What

from .dialogs import paragraph
from .lcd import Lcd
from .pages.backup import Progress as Bar
from .theme import AA, theme
from .widgets import Button, IconPainter, Label, Panel, Part, write

CABLES = "Both cables have to be in, MIDI IN and MIDI OUT", "The program asks on one of them and the QS7 answers on the other."
UNTOUCHED = ("The sounds and mixes in the QS7 stay as they are",
             "One setting is changed meanwhile, MIDI Program Select. At the end it is put back.")
AFTER = "Then the program opens and the QS7 shows a mix", "The Workbench plays through that. For a single sound press PROGRAM on it."
WHERE = {What.NO_ADAPTER: "adapter", What.UNPLUGGED: "adapter", What.SILENT: "cables", What.DAMAGED: "cables", What.BUSY: "computer",
         What.DISK: "computer", What.MISTAKE: "computer"}      # everything else is about the QS7
AS_BEFORE = "The QS7 is as it was before."
CUT_OFF = ("The last time it was cut off before the QS7 was put back as it was. That comes at the end now. If you have made something on it "
           "since, store it on the QS7 first.")
LOOKING_AROUND = ("Looking around uses made-up sounds under the real names, and you hear nothing. To read your QS7 after that, close the "
                  "program and start it again.")


def how_long(seconds: float) -> str:
    if seconds < 20:
        return "a few seconds"
    minutes = round(seconds / 60)
    return "less than a minute" if seconds < 50 else f"about {'a minute' if minutes < 2 else f'{minutes} minutes'}"


def time_left(seconds: float) -> str:
    return how_long(seconds) + " left"


class Words(Part, QWidget):
    """Some lines of text, broken to the width there is."""

    def __init__(self, size: float, weight: int = 550, color=None, parent: QWidget | None = None):
        super().__init__(parent)
        self.text, self.size_, self.weight, self.color, self.icon = "", size, weight, color or theme.text, ""

    def set_text(self, text: str, icon: str = "") -> None:
        self.text, self.icon = text, icon
        self.setAccessibleName(text)
        self.setVisible(bool(text))
        self.update()

    def needed(self) -> int:
        return math.ceil(self._lines(None))

    def _lines(self, p: QPainter | None) -> float:
        left = theme.px(1.35 * self.size_) if self.icon else 0
        return paragraph(p, self.text, theme.font(self.size_, self.weight), self.color, left, 0, self.width() - left)

    def paintEvent(self, e):
        p, size = QPainter(self), theme.px(1.05 * self.size_)
        if self.icon:
            IconPainter.paint(p, self.icon, QRect(0, theme.px(.06 * self.size_), size, size), theme.changed)
        self._lines(p)


class Points(Part, QWidget):
    """What he should know before he begins: the thing itself, and a line about it."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.points: tuple[tuple[str, str], ...] = ()

    def set(self, *points: tuple[str, str]) -> None:
        self.points = points
        self.setAccessibleName(". ".join(f"{lead}: {more}" for lead, more in points))
        self.update()

    def _all(self, p: QPainter | None) -> float:
        y = 0.0
        for lead, more in self.points:
            y += theme.px(1.15) if y else 0
            y += paragraph(p, lead, theme.font(1.25, 700), theme.text, 0, y, self.width()) + theme.px(.1)
            y += paragraph(p, more, theme.font(1.12, 550), theme.soft, 0, y, self.width())
        return y

    def needed(self) -> int:
        return math.ceil(self._all(None))

    def paintEvent(self, e):
        self._all(QPainter(self))


class Steps(Part, QWidget):
    """What is done, what is going on, and what comes after it."""
    HIGH = 1.85

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.now, self.done = Step.LOOKING, []

    def set(self, now: Step, whole: bool = True) -> None:
        """whole: everything before it is done. No: it was stopped, and what was going on until then is not."""
        steps = list(Step)
        if whole or now is not self.now:
            self.done = steps[:steps.index(now if whole else self.now)]
        self.now = now
        self.setAccessibleName(now.text)
        self.update()

    def needed(self) -> int:
        return theme.px(self.HIGH) * len(Step)

    def paintEvent(self, e):
        p, high, steps = QPainter(self), theme.px(self.HIGH), list(Step)
        for i, step in enumerate(steps):
            now, y, size = step is self.now, i * high, theme.px(1.15)
            box = QRect(0, y + (high - size) // 2, size, size)
            if now or step in self.done:
                IconPainter.paint(p, "chevron" if now else "check", box, theme.select_edge if now else theme.soft)
            write(p, QRectF(theme.px(2), y, self.width() - theme.px(2), high), step.text, theme.font(1.2, 700 if now else 550),
                  theme.text if now else theme.soft)


class BigLcd(Lcd):
    """The display of the QS7 in the picture, larger than the one in the top bar."""
    TIMES = 1.7

    def _dot(self) -> float:
        return super()._dot() * self.TIMES

    def sizeHint(self) -> QSize:
        return QSize(round((self.columns * 6 - .14) * self._dot()) + 2 * theme.px(.9), theme.px(2.5 * self.TIMES))


class Picture(Part, QWidget):
    """How it is connected: computer, adapter, both cables, QS7. where: the part of it that needs a look, or empty."""
    WIDE, HIGH = 38, 40

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.where, self.talking = "", False
        self.lcd = BigLcd(parent=self)
        self.set("")

    def set(self, where: str, talking: bool = False) -> None:
        self.where, self.talking = where, talking
        self.setAccessibleName("Computer, USB MIDI adapter, one cable to MIDI IN and one from MIDI OUT of the QS7")
        self.update()

    def restyle(self) -> None:
        super().restyle()
        self.arrange()

    def resizeEvent(self, e):
        self.arrange()

    def arrange(self) -> None:
        glass, px = self.lcd.sizeHint(), theme.px
        self.lcd.setGeometry((self.width() - glass.width()) // 2, px(27.7), glass.width(), glass.height())

    def paintEvent(self, e):
        p, px, r = QPainter(self), theme.px, theme.rem
        theme.well(p, self.body())
        p.setRenderHint(AA)
        line = lambda color, wide=.16, style=Qt.PenStyle.SolidLine: QPen(color, wide * r, style, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        at = lambda x, y: QPointF(x * r, y * r)
        box = lambda x, y, w, h: QRectF(x * r, y * r, w * r, h * r)
        color = lambda part: theme.changed if part == self.where else theme.soft

        def name(part: str, words: str, x: float, y: float) -> None:
            here = part == self.where
            if here:
                IconPainter.paint(p, "warning", box(x, y - .7, 1.4, 1.4), theme.changed)
            write(p, box(x + (1.9 if here else 0), y - 1, 11, 2), words, theme.font(1.12, 700 if here else 600), theme.text if here else theme.soft)

        # the computer
        p.setPen(line(color("computer"), .2))
        p.setBrush(theme.select if self.talking else theme.well_low)
        p.drawRoundedRect(box(11.5, 2.3, 12, 7.4), .5 * r, .5 * r)
        p.drawLine(at(9.5, 10.4), at(25.5, 10.4))
        name("computer", "This computer", 26, 6)

        # the adapter: only its outline when there is none
        missing = self.where == "adapter"
        p.setPen(line(theme.select_edge if self.talking else theme.soft, .2, Qt.PenStyle.DotLine if missing else Qt.PenStyle.SolidLine))
        p.drawLine(at(17.5, 10.9), at(17.5, 14.4))
        p.setPen(line(color("adapter"), .16, Qt.PenStyle.DotLine if missing else Qt.PenStyle.SolidLine))
        p.setBrush(Qt.BrushStyle.NoBrush if missing else theme.block)
        p.drawRoundedRect(box(14, 14.6, 7, 3), .4 * r, .4 * r)
        name("adapter", "USB MIDI adapter", 26, 16.1)

        # the QS7
        p.setPen(line(color("qs7"), .16))
        p.setBrush(theme.ground)
        p.drawRoundedRect(box(2, 22.6, 34, 15.4), .5 * r, .5 * r)
        for x, word, side in ((10, "MIDI IN", -1), (25, "MIDI OUT", 1)):
            p.setPen(line(color("cables"), .14))
            p.setBrush(theme.slot)
            p.drawEllipse(at(x, 25.1), 1.5 * r, 1.5 * r)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.soft)
            for i in range(5):                  # the five pins, open toward the top
                turn = math.radians(180 - 45 * i)
                p.drawEllipse(at(x + .85 * math.cos(turn), 25.1 + .85 * math.sin(turn)), .16 * r, .16 * r)
            write(p, box(x - 7.5 if side < 0 else x + 2.1, 24.1, 5.4, 2), word, theme.font(1.05, 600), theme.soft,
                  Qt.AlignmentFlag.AlignRight if side < 0 else Qt.AlignmentFlag.AlignLeft)
        name("qs7", "QS7", 3 if self.where != "qs7" else 2.7, 29.9)
        keys = box(3, 33.2, 32, 4.1)
        p.setPen(line(theme.key_line, .06))
        whites = 28
        for i in range(whites):
            p.setBrush(theme.white_key)
            p.drawRect(QRectF(keys.x() + i * keys.width() / whites, keys.y(), keys.width() / whites, keys.height()))
        p.setBrush(theme.black_key)
        for i in range(whites - 1):
            if i % 7 not in (1, 4):             # the QS7 begins with an E
                p.drawRect(QRectF(keys.x() + (i + .68) * keys.width() / whites, keys.y(), .64 * keys.width() / whites, .6 * keys.height()))

        # the cables, over everything they pass
        cable = color("cables") if self.where == "cables" else theme.select_edge if self.talking else theme.soft
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(line(cable, .3))
        for start, end in ((16, 10), (19, 25)):
            path = QPainterPath(at(start, 17.8))
            path.cubicTo(at(start, 21.5), at(end, 19), at(end, 24.4))
            p.drawPath(path)
        if self.where == "cables":
            IconPainter.paint(p, "warning", box(16.4, 20.2, 2.2, 2.2), theme.changed)


class Top(Panel):
    """The bar of the normal window, with nothing in it yet."""

    def paintEvent(self, e):
        super().paintEvent(e)
        write(QPainter(self), QRectF(theme.px(1.2), 0, theme.px(20), self.height() - theme.px(.1)), "QS7 Workbench", theme.font(1.3, 700), theme.text)


class FirstStart(QWidget):
    finished = Signal(bool)         # on to the program. True: without a QS7, to look around
    _went = Signal(object)          # from the thread that reads
    _ended = Signal(object)

    def __init__(self, first: FirstTime, keep_error: Callable[[BaseException], None] = lambda e: None):
        super().__init__()
        self.first, self.keep_error = first, keep_error
        self.setWindowTitle("QS7 Workbench")
        self.setWindowIcon(QIcon(str(Path(__file__).parent / "assets" / "icon.png")))
        self.setMinimumSize(1180, 660)
        self._thread: threading.Thread | None = None
        self._closing = self.reading = self.stopping = False
        self._trouble: Trouble | None = None
        self.at = 0                             # which of the things to check is on the screen

        self.top = Top("low", edges="bottom", parent=self)
        self.back = Panel("ground", parent=self)
        self.back.lower()
        self.picture = Picture(self)
        self.title, self.text, self.note = Words(2.3, 700, parent=self), Words(1.3, 550, parent=self), Words(1.12, 550, theme.soft, self)
        self.points, self.steps, self.bar = Points(self), Steps(self), Bar(self)
        self.count, self.left = Label("", 1.2, 650, parent=self), Label("", 1.2, align=Qt.AlignmentFlag.AlignRight, parent=self)
        self.which = Label("", 1.12, color=theme.soft, parent=self)
        self.go, self.other, self.look = Button("Go", strong=True, parent=self), Button("Other", parent=self), Button("Look", parent=self)
        self.buttons = self.go, self.other, self.look
        self._does: dict[Button, Callable] = {}
        self._pressed, self._did = 0.0, (0.0, None)         # when he pressed one, and what the last one did
        for button in self.buttons:
            button.pressed.connect(lambda: setattr(self, "_pressed", time.perf_counter()))
            button.clicked.connect(lambda _=False, button=button: self._do(button))
        self._went.connect(self._show_progress)
        self._ended.connect(self._finish)
        self.welcome()

    def _do(self, button: Button) -> None:
        does, (when, did) = self._does[button], self._did
        if self._pressed - when <= QApplication.doubleClickInterval() / 1000 and not does == did == self.next_check:
            return                              # the second click of two, and another button has come to its place
        self._did = time.perf_counter(), does
        does()

    # what it shows

    def _show(self, title: str, text: str = "", note: str = "", icon: str = "", points: bool = False, steps: bool = False, which: str = "",
              go=None, other=None, look=None) -> None:
        self.title.set_text(title, icon)
        self.text.set_text(text)
        self.note.set_text(note)
        self.which.set_text(which)
        for widget, there in ((self.points, points), (self.steps, steps), (self.bar, steps), (self.count, steps), (self.left, steps),
                              (self.which, bool(which))):
            widget.setVisible(there)
        for button, what in ((self.go, go), (self.other, other), (self.look, look)):
            button.setVisible(what is not None)
            if what:
                button.setText(what[0])
                button.setAccessibleName(what[0])
                button.setEnabled(True)
                self._does[button] = what[1]
        self.arrange()
        first = next((button for button, what in ((self.go, go), (self.other, other)) if what), None)
        if first:
            first.setFocus()

    def welcome(self) -> None:
        first, count = self.first, self.first.count
        self.picture.set("")
        if first.damaged:
            text = ("factory-sounds.bin in the folder library is damaged, so the 512 preset sounds are read out of your QS7 again. If you have "
                    "a copy of that file, close this and put it back instead.")
        elif first.complete:
            text = f"All {SOUNDS} preset sounds are in. The backup of your User bank is still missing."
        elif count:
            text = f"{count} of {SOUNDS} sounds have been read. The rest comes now."
        else:
            text = ("The sounds of the QS7 belong to Alesis, so they do not come with this program. It reads them out of your own keyboard "
                    "once, and from then on you can find them, layer them, split them and change them here.")
        rest = "A backup of your User bank." if first.complete else (
            f"{SOUNDS - count} preset sounds and a backup of your User bank. You can stop and go on later.")
        self.points.set(CABLES, (f"It takes {how_long(first.seconds)}", rest), *[UNTOUCHED] * (not first.cut_off), AFTER)
        title = "Welcome back" if count or first.cut_off else "Welcome to the QS7 Workbench"
        self._show("The sounds have to be read again" if first.damaged else title,
                   text + (f"\n{CUT_OFF}" if first.cut_off else ""), "" if first.complete else LOOKING_AROUND, "warning" if first.damaged else "",
                   points=True, go=(self._go_on() if first.complete or count else "Read my QS7", self.read), look=self._around())

    def _go_on(self) -> str:
        return "Go on" if self.first.complete else "Go on reading"

    def _around(self) -> tuple[str, Callable]:
        if self.first.complete:
            return "Go on without the User sounds", lambda: self.finished.emit(False)
        return "Look around without a QS7", lambda: self.finished.emit(True)

    def show_reading(self) -> None:
        self.picture.set("", talking=True)
        self._show("Reading your QS7", "Please leave its buttons alone until this is done. You can use the computer for something else meanwhile.",
                   steps=True, other=("Stop", self.stop))

    def show_stopping(self) -> None:
        self.steps.set(Step.RETURNING, whole=self.first.complete)
        self.left.set_text("")
        self._show("Putting the QS7 back as it was", "This takes a few seconds." + (
            " Then the window closes by itself." if self._closing else " What has been read is kept." if self.first.count else ""),
                   steps=True, other=("Stop", self.stop))
        self.other.setEnabled(False)

    def stopped(self, note: str) -> None:
        self.picture.set("")
        if self.first.complete:
            text, go = f"All {SOUNDS} preset sounds are in. Only the backup of your User bank is missing.", "Make the backup"
        else:
            text, go = self._kept() or "No sound has been read yet.", "Go on reading" if self.first.count else "Read my QS7"
        self._show("Stopped", text + ("" if note else f"\n{AS_BEFORE}"), note, go=(go, self.read), look=self._around())

    def _kept(self) -> str:
        count = self.first.count
        return f"{count} of {SOUNDS} sounds have been read, and they are kept." if count and not self.first.complete else ""

    def trouble(self, trouble: Trouble) -> None:
        """One thing to check at a time. If the same is still wrong after another try, the next one."""
        again = self._trouble and self._trouble.what is trouble.what
        self.at = (self.at + 1) % len(trouble.checks) if again else 0
        self._trouble = trouble
        self.show_check()

    def show_check(self) -> None:
        trouble, count = self._trouble, self.first.count
        self.picture.set(WHERE.get(trouble.what, "qs7"))
        self._show(trouble.title, trouble.checks[self.at], trouble.note or self._kept(), "warning",
                   which=f"{self.at + 1} of {len(trouble.checks)} things to check" if len(trouble.checks) > 1 else "",
                   go=("Try the backup again" if self.first.complete else "Go on reading" if count else "Try again", self.read),
                   other=("Something else to check", self.next_check) if len(trouble.checks) > 1 else None, look=self._around())

    def next_check(self) -> None:
        self.at = (self.at + 1) % len(self._trouble.checks)
        self.show_check()

    # the reading

    def read(self) -> None:
        if self.reading:
            return
        self.reading, self.stopping = True, False
        self.steps.set(Step.LOOKING)
        self.bar.set(0)
        self.count.set_text("")
        self.left.set_text("")
        self.show_reading()
        self._thread = threading.Thread(target=self._work, daemon=True)
        self._thread.start()

    def _work(self) -> None:
        """In its own thread. What comes out goes to the window as signals."""
        try:
            self.first.run(self._went.emit)
        except (Stopped, Trouble) as e:
            self._ended.emit(e)
        else:
            self._ended.emit(None)

    def _show_progress(self, at: Progress) -> None:
        if not self.reading:
            return
        now = Step.RETURNING if self.stopping else at.step
        self.steps.set(now, whole=now is not Step.RETURNING or self.first.complete)
        self.bar.set(max(at.done, self.bar.done))
        self.count.set_text(f"{at.count} of {SOUNDS} sounds")
        self.left.set_text("" if self.stopping else time_left(at.seconds))
        name = at.name if at.step is Step.SOUNDS else ""
        bank = ("User", "Preset1", "Preset2", "Preset3", "GenMIDI")[at.bank]
        self.picture.lcd.set_lines(f"PRG  {bank:7} {at.number:03}" if name else "", name)

    def stop(self) -> None:
        self.stopping = True
        self.first.stop()
        self.show_stopping()

    def _finish(self, e: Exception | None) -> None:
        self.wait()
        self.first.clear_stop()                 # it may have come too late to stop anything
        self.reading = self.stopping = False
        self.picture.lcd.set_lines("", "")
        if isinstance(e, Trouble) and e.what is What.MISTAKE:
            self.keep_error(e.__cause__ or e)
        if self._closing:
            self.close()
        elif e is None:
            self.finished.emit(False)
        elif isinstance(e, Trouble):
            self.trouble(e)
        else:
            self._trouble = None
            self.stopped(e.note)

    def wait(self) -> None:
        if self._thread:
            self._thread.join(20)

    def closeEvent(self, e):
        """In the middle of it the QS7 is put back first."""
        if not self.reading:
            return
        e.ignore()
        self._closing = True
        self.stop()

    # where everything is

    def restyle(self) -> None:
        self.arrange()

    def resizeEvent(self, e):
        theme.set_size(self.width(), self.height())
        self.arrange()

    def arrange(self) -> None:
        """The words at the left, the picture at the right, together in the middle of the window."""
        px, rim = theme.px, theme.rim
        high = px(3.2)
        self.top.setGeometry(0, 0, self.width(), high)
        self.back.setGeometry(0, high, self.width(), self.height() - high)
        words, gap = px(42), px(6)
        x = (self.width() - words - gap - px(Picture.WIDE)) // 2
        top = high + (self.height() - high - px(Picture.HIGH)) // 2
        self.picture.setGeometry(x + words + gap, top, px(Picture.WIDE), px(Picture.HIGH))

        y = top + px(1)
        for widget, room in ((self.title, .9), (self.text, 2.2), (self.which, 1.6), (self.points, 0), (self.steps, 1.4)):
            if widget.isVisibleTo(self):
                widget.resize(words, 1)
                tall = widget.needed() if widget is not self.which else widget.sizeHint().height()
                if widget is self.text and self.which.isVisibleTo(self):
                    room = .9
                widget.setGeometry(x, y, words, tall)
                y += tall + px(room)
        if self.bar.isVisibleTo(self):
            self.bar.setGeometry(x - rim, y, words + 2 * rim, self.bar.sizeHint().height())
            y += self.bar.height() + px(.5)
            self.count.setGeometry(x, y, words // 2, self.count.sizeHint().height())
            self.left.setGeometry(x + words // 2, y, words - words // 2, self.count.sizeHint().height())

        floor = top + px(Picture.HIGH)
        rows, right = [[]], x - rim
        for button in self.buttons:
            if button.isVisibleTo(self):
                size = button.sizeHint()
                if rows[-1] and right + size.width() > x + words + rim:
                    rows, right = [*rows, []], x - rim
                rows[-1].append((button, right, size))
                right += size.width() + px(.6)
        for row in reversed(rows):
            tall = max((size.height() for _, _, size in row), default=0)
            floor -= tall
            for button, left, size in row:
                button.setGeometry(left, floor + (tall - size.height()) // 2, size.width(), size.height())
        if self.note.isVisibleTo(self):
            self.note.resize(words, 1)
            self.note.setGeometry(x, floor - px(1.4) - self.note.needed(), words, self.note.needed())

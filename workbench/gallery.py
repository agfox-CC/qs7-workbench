"""Every part in every state on one sheet: python -m workbench.gallery [picture.png].
Without a file name it opens a window to try them in."""
from __future__ import annotations

import os
import sys

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QApplication, QScrollArea, QWidget

from . import theme as looks
from .graphs import EnvelopeGraph, FilterGraph, KeyStrip, MiniEnvelope, MiniFilter
from .lcd import Lcd
from .theme import theme
from .widgets import (Button, ChangesPanel, Chip, Fader, IconButton, IconPainter, Label, List, NumberBox, Panel, Row, Slider,
                      Stepper, Switch, Toggle, write)

ONE, TWO, THREE, FOUR = theme.layers
PAN = ("<3", "<2", "<1", "center", "1>", "2>", "3>")
KINDS = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
CHANGES = [("Part 2 House Bass, Sound 2", "Filter cutoff", "0 to 24", lambda: None),
           ("Part 3 HousePiano", "Lowest key", "C-2 to C3", lambda: None),
           ("Part 4 Ana String", "Volume", "74 to 62", lambda: None)]
LONG = [("Part 16 WWWWWWWWWW, Sound 4", "Filter envelope release", "0 to 99", lambda: None),
        ("Part 16 WWWWWWWWWW", "Sound", "AAAAAAAAAA to WWWWWWWWWW", lambda: None), *CHANGES * 3]
USER = ("Dance X", "PsychoBass", "Space Bass", "House Bass", "Jazzy Bass", "LatelyBass", "WWWWWWWWWW", "Quack", "Trick Bass", "DanceGlide")
PARTS = ("Disco Kit", "House Bass", "HousePiano", "Ana String", "Discotron", "GospelOrgn")


def note(n: int) -> str:
    return f"{KINDS[n % 12]}{n // 12 - 2}"


def notes(typed: str) -> int | None:
    return next((n for n in range(128) if note(n) == typed.upper()), None)


def under_mouse(part: QWidget) -> QWidget:
    part.setAttribute(Qt.WidgetAttribute.WA_UnderMouse)
    return part


def focused(part: QWidget) -> QWidget:
    """Only one part can really have the focus, so these pretend."""
    target = getattr(part, "box", part)
    target.ring, target.hasFocus = True, lambda: True
    return part


def held(part: QWidget) -> QWidget:
    part.setDown(True)
    return part


def off(part: QWidget) -> QWidget:
    part.setEnabled(False)
    return part


def was(part: QWidget, value: int) -> QWidget:
    part.was = value
    return part


def on_blue(part: QWidget) -> QWidget:
    part.selected = True
    return part


class Finish(QWidget):
    """The surfaces the pages paint for themselves."""

    def paintEvent(self, e):
        p, px = QPainter(self), theme.px
        theme.plate(p, QRect(px(.7), px(.3), px(11.5), px(4.4)), selected=True)
        theme.plate(p, QRect(px(13.5), px(.3), px(9), px(4.4)))
        for x in (.05, 11.55):
            theme.cap(p, QRect(px(x), px(.6), px(1.3), px(3.8)), "end")
        write(p, QRect(px(2), px(.3), px(9), px(4.4)), "House Bass", theme.font(1.6, 750), theme.on_select)
        write(p, QRect(px(14.2), px(.3), px(8), px(4.4)), "Ana String", theme.font(1.6, 700), theme.on_block)
        theme.swatch(p, px(24), px(1.6), THREE)
        theme.swatch(p, px(24), px(3.2), None)


class Icons(QWidget):
    def paintEvent(self, e):
        p, px = QPainter(self), theme.px
        for i, name in enumerate(IconPainter.SHAPES):
            x, y = i % 8 * 3.6, i // 8 * 2.6
            IconPainter.paint(p, name, QRect(px(x + 1.1), px(y), px(1.4), px(1.4)), theme.text)
            below = QRect(px(x), px(y + 1.45), px(3.6), px(.9))
            write(p, below, name.replace("_", " "), theme.font(.7, 550), theme.soft, Qt.AlignmentFlag.AlignHCenter)


class Sheet(Panel):
    """Everything has a place in rem, so it follows the window like the real pages do."""

    def __init__(self):
        super().__init__("high", light=True)
        self.places: list[tuple[QWidget, float, float, float | None, float | None]] = []
        self.build()

    def put(self, part: QWidget, x: float, y: float, wide: float | None = None, high: float | None = None) -> QWidget:
        part.setParent(self)
        self.places.append((part, x, y, wide, high))
        return part

    def words(self, text: str, x: float, y: float, wide: float = 12, size: float = .95) -> None:
        self.put(Label(text, size, color=theme.soft), x, y, wide)

    def title(self, text: str, x: float, y: float) -> None:
        self.put(Label(text, 1.25, 700), x, y, 20)

    def resizeEvent(self, e):
        theme.set_size(self.width(), self.height())
        for part, x, y, wide, high in self.places:
            hint = part.sizeHint()
            part.setGeometry(theme.px(x), theme.px(y), theme.px(wide) if wide else hint.width(), theme.px(high) if high else hint.height())

    def build(self) -> None:
        put, words, title = self.put, self.words, self.title

        title("Buttons", 1, .6)
        for i, (state, part) in enumerate((
                ("at rest", Button("Undo", "undo")), ("mouse on it", under_mouse(Button("Undo", "undo"))),
                ("held", held(Button("Undo", "undo"))), ("keys", focused(Button("Undo", "undo"))),
                ("not now", off(Button("Redo", "redo"))))):
            words(state, 1 + i * 5.7, 2.4, 5.4)
            put(part, 1 + i * 5.7, 3.5)
        put(Button("Open the sound", strong=True), 1, 6.4)
        put(focused(Button("Hear last save", "swap", strong=True)), 11.3, 6.4)
        for i, (state, part) in enumerate((
                ("on", Toggle("On", True)), ("off", Toggle("Solo")), ("mouse", under_mouse(Toggle("Solo"))),
                ("keys", focused(Toggle("On", True))), ("keys", focused(Toggle("Solo"))))):
            words(state, 1 + i * 3, 9.6, 2.7)
            put(part, 1 + i * 3, 10.7, 2.8)
        for i, part in enumerate((IconButton("grip", "Move this part"), IconButton("star_off", "Favorite"),
                                  under_mouse(IconButton("folder", "Open a file")), held(IconButton("trash", "Delete")),
                                  focused(IconButton("pencil", "Rename")))):
            put(part, 17.4 + i * 2.4, 10.8)
        for x, part in ((1, Switch("QS7 keys", True)), (8.6, Switch("Turn on")), (15, focused(Switch("Computer", True))),
                        (22.8, off(Switch("Not now", True)))):
            put(part, x, 13.9)

        title("Numbers", 1, 17)
        for i, (state, part) in enumerate((
                ("at rest", NumberBox(27, str, int, 0, 99)), ("keys", focused(NumberBox(27, str, int, 0, 99))),
                ("below zero", NumberBox(-12, str, int, -24, 24)), ("over the top", NumberBox(120, str, int, 0, 99)),
                ("not now", off(NumberBox(27, str, int, 0, 99))))):
            words(state, 1 + i * 5.7, 18.8, 5.6)
            put(part, 1 + i * 5.7, 19.9, 4.6)
        for x, wide, high in ((1, 9, 2.7), (10.6, 5, 2.4), (16.2, 3.6, 2.4)):
            put(was(NumberBox(24, str, int, 0, 99), 0), x, 22.8, wide, high)
        put(NumberBox(88, str, int, 0, 99, label="Volume").fit(width=2.2, height=1.95, size=1.4), 22.6, 22.8, 5.9)
        put(was(NumberBox(62, str, int, 0, 99, label="Volume").fit(width=2.2, height=1.95, size=1.4), 74), 22.6, 25.8, 5.9)
        put(Stepper(28, note, notes, 0, 127), 1, 26, 7.9)
        put(was(Stepper(60, note, notes, 0, 127), 0), 10, 26, 7.9)
        put(focused(Stepper(59, note, notes, 0, 127)), 1, 29, 7.9)
        for x, part in ((10, Chip("3").fit(size=1.2)), (12.2, Chip("0 to 24")), (16.9, Chip("24", was="was 0")), (22, Chip("0 to -12"))):
            put(part, x, 29.3)

        title("Sliders", 1, 32.4)
        for i, (state, part) in enumerate((
                ("lowest", Slider(0, 99, 0)), ("middle", Slider(0, 99, 50)), ("highest", Slider(0, 99, 99)),
                ("over the top", Slider(0, 99, 120)), ("was 74", was(Slider(0, 99, 62), 74)), ("mouse", under_mouse(Slider(0, 99, 30))),
                ("keys", focused(Slider(0, 99, 70))), ("Pan", Slider(-3, 3, -1, bipolar=True, ticks=7)),
                ("Half steps", Slider(-24, 24, -12, bipolar=True, ticks=1)), ("not now", off(Slider(0, 99, 50))))):
            x, y = 1 + i % 2 * 14.6, 34.2 + i // 2 * 2
            words(state, x, y + .3, 5.2)
            put(part, x + 4.9, y, 9.2)
        put(Panel("select", soft=True), 1, 45, 28.4, 4.2)
        for i, part in enumerate((Slider(0, 99, 54), Slider(-3, 3, 1, bipolar=True, ticks=7), Slider(0, 99, 60, small=True),
                                  Slider(-3, 3, -2, bipolar=True, ticks=7, small=True))):
            put(on_blue(part), 1.5 + i % 2 * 14, 45.2 + i // 2 * 2, 13)
        for i, part in enumerate((Slider(0, 99, 60, small=True), focused(Slider(-3, 3, -2, bipolar=True, ticks=7, small=True)),
                                  was(Slider(0, 99, 20, small=True), 45))):
            put(part, 1 + i * 9.6, 50, 9)
        title("Finish", 1, 53)
        put(Finish(), 1, 54.8, 27, 5.2)

        title("Faders", 31, .6)
        for i, (state, part) in enumerate((
                ("0", Fader(0, 99, 0)), ("48", Fader(0, 99, 48)), ("99", Fader(0, 99, 99)), ("120", Fader(0, 99, 120)),
                ("was 74", was(Fader(0, 99, 62), 74)), ("his strip", on_blue(Fader(0, 99, 88))),
                ("mouse", under_mouse(Fader(0, 99, 70))), ("keys", focused(Fader(0, 99, 80))), ("empty", off(Fader(0, 99, 0))))):
            words(state, 31.3 + i % 5 * 5.8, 2.4 + i // 5 * 15.4, 5.2)
            put(part, 31 + i % 5 * 5.8, 3.5 + i // 5 * 15.4, 5.65, 14.1)
        for i, (low, high) in enumerate(((0, 127), (28, 59), (60, 103), (60, 60), (0, 20))):
            put(KeyStrip(low, high), 54.2, 19.2 + i * 1.7, 5.65)
        put(Lcd(), 31, 34.4).set_lines("MIX  User     00", "HouseSktch")
        put(Lcd(), 45, 34.4).set_lines("", "")
        title("Lists", 31, 38.4)
        sounds = put(focused(List(drag=lambda key: None)), 31, 40.2, 16.7, 13)
        sounds.set_rows([Row("User bank", heading=True),
                         *(Row(name, f"{40 + i:03}", "in use, part 2" if i in (3, 6) else "", i, star=i % 2 == 1)
                           for i, name in enumerate(USER))])
        sounds.select(3)
        parts = put(List().fit(row=2.04, size=1.15, number=1.5, left=1.2), 48.6, 40.2, 11.6, 13)
        parts.weight, parts.outline = 550, True
        parts.set_rows([Row(name, str(i + 1), key=i) for i, name in enumerate(PARTS)])
        parts.select(1)
        title("Icons", 31, 54.4)
        put(Icons(), 31, 56.2, 29.5, 8)

        title("What changed", 62, .6)
        put(ChangesPanel("Changed since the last save"), 62, 2.4, 26, 14.9).set_rows(CHANGES)
        put(ChangesPanel("Changed since the last save"), 62, 18, 17.7, 17.6).set_rows(CHANGES)
        put(ChangesPanel("Changed since the last save"), 80.6, 18, 14.8, 17.6).set_rows([])
        put(ChangesPanel("Changed since the last save"), 80.6, 23, 14.8, 12.6).set_rows(LONG[2:4])
        put(ChangesPanel("Changed since the last save"), 62, 36.2, 26, 14.9).set_rows(LONG)
        title("Curves", 62, 52)
        curves = [("Sound 1", ONE, 0, 25, 43, 10), ("Sound 2", TWO, 0, 27, 51, 10), ("Sound 3", THREE, 0, 31, 61, 58)]
        put(EnvelopeGraph(TWO), 61.6, 53.8, 16.5, 12.4).set_curves(curves, 1)
        close = [("Sound 4", FOUR, 40, 70, 60, 99), ("Sound 1", ONE, 0, 25, 58, 10), ("Sound 2", TWO, 0, 36, 58, 10)]
        put(focused(EnvelopeGraph(FOUR)), 78.6, 53.8, 16.5, 12.4).set_curves(close, 0)
        put(FilterGraph(), 31, 66.4, 21, 11).set(24, 0, TWO, "Sound 2")
        put(focused(FilterGraph()), 52.6, 66.4, 21, 11).set(88, None, ONE, "Sound 1")
        put(MiniEnvelope(ONE), 75, 68, 6).set(0, 25, 43, 10)
        put(MiniEnvelope(THREE), 82, 68, 6).set(0, 31, 61, 58)
        put(MiniFilter(TWO), 75, 73, 13).set(24)


def main(arguments: list[str]) -> int:
    if arguments:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QApplication(sys.argv[:1])
    looks.load_fonts()
    sheet = Sheet()
    sheet.resize(1920, 1560)
    if arguments:
        sheet.show()
        app.processEvents()
        return 0 if sheet.grab().save(arguments[0]) else 1
    window = QScrollArea()
    window.setWindowTitle("QS7 Workbench, the parts")
    window.setWidget(sheet)
    for bar in (window.verticalScrollBar(), window.horizontalScrollBar()):
        bar.valueChanged.connect(sheet.update)
    window.showMaximized()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

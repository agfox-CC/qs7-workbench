"""The Sound page: what is inside one sound. Its four layers side by side, and below them everything about the one he is
working on. The filter and the envelopes are always there, the rest opens in their place, one section at a time.

Places are in rem. A layer is "Sound 1" to "Sound 4" on screen, as on the QS7.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Sequence

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QApplication, QLineEdit, QSizePolicy, QWidget

from qs7 import words
from qs7.library import wave_groups, wave_name
from qs7.project import Change, Part as Used, ProjectError

from ..dialogs import menu
from ..graphs import EnvelopeGraph, FilterGraph, KeyStrip, cutoff_curve, faint, held, joined, line
from ..theme import AA, theme
from ..widgets import (ENTER, FINE, Button, ChangesPanel, Chip, Hand, IconPainter, Key, Label, Left, List, NumberBox, Panel, Part, Press,
                       Ranged, Row, Slider, Stepping, Switch, UndoButton, finish_typing, shown, squeeze, width_of, write)

SIDE, NAMES, TITLE, TABLE, BAND, MORE, HEAD = 13, 9, 4.8, 16.3, 4, 2.8, 3.4      # rem: columns, then rows from top to bottom
KIND, GROUP, SAMPLE, ENABLE = "Voice/Sound Type", "Voice/Sample Group", "Voice/Sample", "Voice/Sound Enable"
LOW, HIGH, CUTOFF = "Amp/Range/Low Limit", "Amp/Range/High Limit", "Filter/Frequency"
IN_COLUMNS = ("Level/Volume", "Level/Pan", "Pitch/Semitone", "Pitch/Detune", "Level/Effect Level")
ADSR = ("Attack", "Decay", "Sustain", "Release")
ORDINAL = ("first", "second", "third", "fourth")
MIDDLE, RIGHT = Qt.AlignmentFlag.AlignHCenter, Qt.AlignmentFlag.AlignRight
NOBODY = (None,) * 16

GRAPHS, FILTER, FILTER_ENV, VOLUME_ENV = "Filter and envelopes", "Filter", "Filter envelope", "Volume envelope"
PITCH, PITCH_ENV, WOBBLE, MODULATION, GLIDE, KEYS = ("Pitch", "Pitch envelope", "Wobble (LFOs)", "Modulation", "Glide",
                                                     "Keys and output")
SECTIONS = (PITCH, PITCH_ENV, WOBBLE, MODULATION, GLIDE, KEYS)                  # the row at the bottom
ENVELOPES = {"Filter": FILTER_ENV, "Amp": VOLUME_ENV, "Pitch": PITCH_ENV}       # the QS7's name and his
AMOUNT = {"Filter": "Filter/Filter Envelope Depth", "Pitch": "Pitch/Pitch Envelope Depth"}
DEPTH = {"Pitch": "Pitch/Pitch LFO Depth", "Filter": "Filter/Filter LFO Depth", "Amp": "Amp/Range/Amp LFO Depth"}
REST = ("Delay", "Sustain Decay", "Level", "Velocity Mod", "Trigger", "Time Tracking", "Sustain Pedal")
LFO = ("Wave", "Speed", "Delay", "Trigger", "Level", "Mod Wheel Depth", "Aftertouch Depth")
LISTS = {       # which settings are in which list, and the words over it
    PITCH: (PITCH, ("Pitch/Pitch Wheel Range", "Pitch/Aftertouch Depth", "Pitch/Detune Type")),
    GLIDE: (GLIDE, ("Pitch/Portamento Rate", "Pitch/Portamento Curve", "Pitch/Keyboard Mode")),
    KEYS: (KEYS, (LOW, HIGH, "Amp/Range/Sound Overlap", "Amp/Range/Velocity Curve", "Amp/Range/Aftertouch Depth", "Level/Output",
                  "Level/Effect Bus")),
    FILTER: ("What else moves the filter", ("Filter/Keyboard Track", "Filter/Velocity", "Filter/Wheel Depth", "Filter/Aftertouch Depth")),
    **{ENVELOPES[env]: ("Timing and touch", tuple(f"{env} Env/{n}" for n in REST if f"{env} Env/{n}" in words.LAYER)) for env in ENVELOPES},
    **{f"{env} LFO": (f"{his} wobble", (DEPTH[env], *(f"{env} LFO/{n}" for n in LFO)))
       for env, his in (("Pitch", "Pitch"), ("Filter", "Filter"), ("Amp", "Volume"))},
}
HELP = {        # what a setting does, by its key or by the end of it
    "Pitch/Pitch Wheel Range": "How far the pitch wheel bends, in half steps.",
    "Pitch/Aftertouch Depth": "How far pressing into the keys bends the pitch.",
    "Pitch/Detune Type": "Equal detunes low notes more, so the beating stays even over the keys.",
    "Pitch/Portamento Rate": "How long it takes to slide from one note to the next.",
    "Pitch/Portamento Curve": "The shape of the slide.",
    "Pitch/Keyboard Mode": "Mono plays one note at a time, Poly plays many.",
    LOW: "The lowest key this layer plays on.",
    HIGH: "The highest key this layer plays on.",
    "Amp/Range/Sound Overlap": "How many old notes may ring on while new ones play.",
    "Amp/Range/Velocity Curve": "How touch becomes loudness. Some curves are for fading from one layer to another.",
    "Amp/Range/Aftertouch Depth": "How much pressing into the keys changes the loudness.",
    "Level/Output": "The jacks this layer comes out of.",
    "Level/Effect Bus": "Which of the four effect sends this layer feeds.",
    "Filter/Keyboard Track": "Opens the filter as you play higher.",
    "Filter/Velocity": "Playing harder makes it brighter.",
    "Filter/Wheel Depth": "The mod wheel makes it brighter.",
    "Filter/Aftertouch Depth": "Pressing into the keys makes it brighter.",
    AMOUNT["Filter"]: "How far the envelope moves the filter.",
    AMOUNT["Pitch"]: "How far the envelope moves the pitch.",
    "Env/Delay": "Waits this long before the attack.",
    "Env/Sustain Decay": "Held notes keep fading. 99 holds steady.",
    "Env/Level": "How strong the whole envelope is.",
    "Env/Velocity Mod": "How much playing harder raises the level.",
    "Env/Trigger": "What a new note does to the envelope.",
    "Env/Time Tracking": "High notes run faster than low ones.",
    "Env/Sustain Pedal": "The pedal holds this envelope.",
    **{key: "How much the wobble is heard. Zero is none." for key in DEPTH.values()},
    "LFO/Wave": "The shape of the wobble.",
    "LFO/Speed": "How fast it wobbles.",
    "LFO/Delay": "Fades the wobble in after the note starts.",
    "LFO/Trigger": "Whether the notes share one wobble, and whether a key starts it again.",
    "LFO/Level": "A steady amount that is always there.",
    "LFO/Mod Wheel Depth": "How much the mod wheel adds.",
    "LFO/Aftertouch Depth": "How much pressing into the keys adds.",
}


def short(key: str) -> str:
    """A setting's name under a heading that already says what it belongs to."""
    label = words.label(0, key)
    for his in ("Pitch", "Filter", "Volume"):
        for kind in ("envelope", "wobble"):
            label = label.removeprefix(f"{his} {kind} ")
    return label[0].upper() + label[1:]


def help_for(key: str) -> str:
    return HELP.get(key) or HELP.get(" ".join(key.split(" ")[1:]), "")


def place(part: QWidget, x: float, y: float, wide: float, high: float) -> None:
    """Put what a control draws here, in rem. It gets the room for its shadow and ring on top."""
    px, rim = theme.px, theme.rim
    part.setGeometry(px(x) - rim, px(y) - rim, px(x + wide) - px(x) + 2 * rim, px(y + high) - px(y) + 2 * rim)


def center(part: QWidget, x: float, middle: float, wide: float | None = None, right: bool = False) -> None:
    """The same with the height it asks for, around a line. right: x is where it ends."""
    hint, rim = part.sizeHint(), theme.rim
    pixels = hint.width() if wide is None else theme.px(x + wide) - theme.px(x) + 2 * rim
    left = theme.px(x) + rim - pixels if right else theme.px(x) - rim
    part.setGeometry(left, theme.px(middle) - hint.height() // 2, pixels, hint.height())


def label_at(label: Label, x: float, middle: float, wide: float) -> None:
    high = label.sizeHint().height()
    label.setGeometry(theme.px(x), theme.px(middle) - high // 2, theme.px(x + wide) - theme.px(x), high)


def in_rem(pixels: float) -> float:
    return pixels / theme.rem


def show_value(control, raw: int, was: int | None) -> None:
    control.set_value(raw)
    control.was = was


class Holder:
    """Places its own children in arrange(). Goes in front of a Qt class."""

    def restyle(self) -> None:
        self.arrange()
        self.update()

    def resizeEvent(self, e):
        self.arrange()

    @property
    def wide(self) -> float:
        return in_rem(self.width())

    @property
    def high(self) -> float:
        return in_rem(self.height())


class Box(Holder, QWidget):
    """A piece of the page with nothing of its own behind it."""


class Sheet(Holder, Panel):
    """A piece of the page on its own metal."""


# --- controls only this page has

class Value(NumberBox):
    """The number at the end of a slider: plain until the mouse or the keys are on it, then a box to type in."""
    rems = dict(width=4, height=2.02, size=1.25)

    def __init__(self, *what, **more):
        super().__init__(*what, **more)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def _arrange(self) -> None:
        super()._arrange()
        plain = self.was is None
        self.setAlignment(RIGHT if plain else Qt.AlignmentFlag.AlignCenter)
        if plain:
            m = self.textMargins()
            self.setTextMargins(m.left(), m.top(), m.right() + theme.px(.35), m.bottom())

    def paintEvent(self, e):
        if self.was is not None:
            return super().paintEvent(e)
        typing = self.hasFocus()
        if typing or self.underMouse():
            theme.number_box(QPainter(self), self._box)
        if typing:
            QLineEdit.paintEvent(self, e)
        p = QPainter(self)
        if not typing:
            place = self._box.adjusted(0, 0, -theme.px(.35), 0)
            write(p, place, *squeeze(shown(self.text()), self._font(), place.width()), theme.text, RIGHT)
        self.draw_ring(p)


class Choice(Ranged, QAbstractButton):
    """One out of a list of names. A click opens the list, the wheel and the arrows step through it.
    When .was is set it turns amber and says the old one too."""
    changed = Signal(int, object)
    released = Signal()
    rems = dict(height=1.95, size=1.1, pad=.55)

    def __init__(self, text: Callable[[int], str], high: int, parent: QWidget | None = None):
        super().__init__(parent)
        self.as_text = text
        self._begin(0, high, 0)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self.open)
        self.show_value()

    def sizeHint(self) -> QSize:
        return QSize(theme.px(12) + 2 * theme.rim, self.px("height") + 2 * theme.rim)

    def show_value(self) -> None:
        self.setAccessibleDescription(self.as_text(self.value) + ("" if self.was is None else f", was {self.as_text(self.was)}"))
        self.update()

    def open(self) -> None:
        names = menu(self, [(self.as_text(raw), lambda raw=raw: self._go(raw, object())) for raw in range(self.high + 1)])
        names.setMinimumWidth(self.body().width())
        now = names.actions()[self.value] if self.value <= self.high else None
        names.popup(self.mapToGlobal(self.body().bottomLeft()))
        if now:
            names.setActiveAction(now)

    def nudge(self, steps: int) -> None:
        super().nudge(-steps)                   # up is the one before, as in the list

    def keyPressEvent(self, e):
        if e.key() in ENTER:
            if not e.isAutoRepeat():
                self.show_ring()
                self.click()
        elif e.key() in (Key.Key_Left, Key.Key_Right) and not e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            super().nudge(1 if e.key() == Key.Key_Right else -1)
            self.show_ring()
        elif not self.step_key(e):
            super().keyPressEvent(e)

    def paintEvent(self, e):
        p, amber, pad, size = QPainter(self), self.was is not None, self.px("pad"), theme.px(.95)
        body, hot = self.body(), self.underMouse() and self.isEnabled()
        if amber:
            theme.raised(p, body, theme.changed_high if hot else theme.changed, self.isDown(), shine=False)
        else:
            theme.raised(p, body, theme.btn_high if hot else theme.btn, self.isDown())
        color = theme.on_changed if amber else theme.text
        IconPainter.paint(p, "chevron_down", QRect(body.right() - pad - size + 1, body.y(), size, body.height()), color)
        place, text = body.adjusted(pad, 0, -2 * pad - size, 0), shown(self.as_text(self.value))
        font = theme.font(self.rems["size"], 700 if amber else 600, tabular=True)
        if amber:
            old, small, gap = shown(f"was {self.as_text(self.was)}"), theme.font(self.rems["size"] * .88, 550, tabular=True), theme.px(.5)
            left = place.width() - width_of(text, font) - gap
            if left >= width_of(old, small):
                write(p, place.adjusted(place.width() - math.floor(left), 0, 0, 0), old, small, color)
            else:                               # no room beside it: the old one goes under the new one
                half = place.height() * 56 // 100
                write(p, place.adjusted(0, half - theme.px(.06), 0, -theme.px(.12)), *squeeze(old, theme.font(.8, 550, tabular=True), place.width()), color)
                place, font = place.adjusted(0, theme.px(.06), 0, half - place.height()), theme.font(.98, 700, tabular=True)
        write(p, place, *squeeze(text, font, place.width()), color)
        self.draw_ring(p)


class Flip(Box):
    """A switch, and what it was at the last save when that differs. right: it ends at the right side of its room."""
    changed = Signal(int, object)

    def __init__(self, text: Callable[[int], str], old: Callable[[int], str] | None = None, right: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.as_text, self.old, self.right, self._was = text, old or text, right, None
        self.switch, self.chip = Switch(text(0), parent=self), Chip(parent=self).fit(size=1, height=1.4)
        self.chip.hide()
        self.switch.changed.connect(self.changed)
        self.setFocusProxy(self.switch)

    value = property(lambda self: self.switch.value)

    def set_value(self, on: int) -> None:
        self.switch.set_value(on)
        if self.switch.text() != self.as_text(on):
            self.switch.setText(self.as_text(on))
            self.arrange()

    @property
    def was(self) -> int | None:
        return self._was

    @was.setter
    def was(self, value: int | None) -> None:
        if value != self._was:
            self._was = value
            self.chip.setVisible(value is not None)
            if value is not None:
                self.chip.set_text(f"was {self.old(value)}")
            self.arrange()

    def setAccessibleName(self, name: str) -> None:
        super().setAccessibleName(name)
        self.switch.setAccessibleName(name)

    def setToolTip(self, text: str) -> None:
        self.switch.setToolTip(text)

    def sizeHint(self) -> QSize:
        return self.switch.sizeHint()

    def arrange(self) -> None:
        switch, chip, gap = self.switch.sizeHint(), self.chip.sizeHint(), theme.px(.4)
        wide = min(switch.width(), self.width())
        old = min(chip.width(), max(0, self.width() - wide - gap))
        x = self.width() - wide if self.right else 0
        self.switch.setGeometry(x, (self.height() - switch.height()) // 2, wide, switch.height())
        self.chip.setGeometry(x - gap - old if self.right else wide + gap, (self.height() - chip.height()) // 2, old, chip.height())


class Line:
    """One setting: its name, what changes it, and what it does in a few words when there is room for them."""

    def __init__(self, page: "SoundPage", key: str, parent: QWidget):
        self.key = key
        self.label = Label(short(key), parent=parent)
        self.controls = page.controls(key, parent)
        self.help = Label(help_for(key), 1, color=theme.soft, parent=parent)
        page.lines[key] = self

    def show(self, raw: int, was: int | None) -> None:
        for control in self.controls:
            show_value(control, raw, was)

    def put(self, x: float, middle: float, names: float, slide: float, room: float, high: float) -> None:
        """high: what there is for each line. In a low window a number is wider, so what it was goes beside it and not under it."""
        label_at(self.label, x, middle, names - .5)
        x, room, low = x + names, room - names, high < 2.1
        for control in self.controls:
            if isinstance(control, (Value, Choice)):
                usual = type(control).rems["height"]
                control.fit(height=min(usual, high - .12) if low else usual)
        if len(self.controls) == 2:
            (slider, number), wide = self.controls, 6.4 if low else 4.5
            slider_at(slider, x + .4, middle, slide + 4.1 - wide)
            center(number, x + slide + 5 - wide, middle, wide)
        else:
            center(self.controls[0], x, middle, slide + 5 if isinstance(self.controls[0], Choice) else room)
        x, room = x + slide + 6.4, room - slide - 6.4
        self.help.setVisible(room > 8)
        label_at(self.help, x, middle, max(room, 1))


def slider_at(slider: Slider, x: float, middle: float, wide: float) -> None:
    """The track from x on, so wide. The cap needs a little more on both sides."""
    high = slider.sizeHint().height()
    left = theme.px(x) - slider.inset
    slider.setGeometry(left, theme.px(middle) - high // 2, theme.px(x + wide) + slider.inset - left, high)


class Lines(Box):
    """Settings under each other, with a heading."""

    def __init__(self, page: "SoundPage", name: str, parent: QWidget):
        super().__init__(parent)
        heading, keys = LISTS[name]
        self.page, self.names = page, name
        self.heading = Label(heading, 1.35, 700, parent=self)
        self.lines = [Line(page, key, self) for key in keys]
        self.keys = KeyStrip(0, 127, self) if name == KEYS else None
        self.says = Label("The 76 keys of the QS7", 1, color=theme.soft, parent=self) if self.keys else None

    def refresh(self) -> None:
        for one in self.lines:
            one.show(self.page.raw(one.key), self.page.was(one.key))
        if self.keys:
            self.keys.set_range(self.page.raw(LOW), self.page.raw(HIGH))

    def arrange(self) -> None:
        wide, room = self.wide, self.wide - 2.4
        self.step = min(2.6, (self.high - HEAD - .5) / len(self.lines))
        names = max(in_rem(one.label.sizeHint().width()) for one in self.lines) + 1.4
        slide = 16 if wide > 60 else room - names - 5.1 if wide < 30 else 9.6
        label_at(self.heading, 1.2, HEAD / 2, 14)
        for i, one in enumerate(self.lines):
            one.put(1.2, HEAD + (i + .5) * self.step, names, slide, room, self.step)
        if self.keys:                           # beside the words of the two ends, where he can see the zone
            x = 1.2 + names + slide + 6.4 + 17
            place(self.keys, x, HEAD + self.step * .2, min(26, wide - x - 1.2), self.step * .6)
            label_at(self.says, x, HEAD + self.step * 1.5, 15)

    def paintEvent(self, e):
        p, px = QPainter(self), theme.px
        for i in range(len(self.lines) + 1):
            p.fillRect(px(1.2), px(HEAD + i * self.step), self.width() - px(2.4), theme.thin(.05), theme.line)


# --- at the left: the parts, and the last save

class Take(Press):
    """Now, or the last save: which one is heard, a small picture of its filter, and in words what differs."""

    def __init__(self, name: str, solid: bool, parent: QWidget):
        super().__init__(name, parent)
        self.solid, self.words, self.cutoff, self.color = solid, "", None, theme.layers[0]
        self.setCheckable(True)
        self.setAutoExclusive(True)

    def set(self, said: Sequence[str], cutoff: int | None, color) -> None:
        """said: the same thing in fewer and fewer words, the first that fits is used."""
        if (said, cutoff, color) != (self.words, self.cutoff, self.color):
            self.words, self.cutoff, self.color = said, cutoff, color
            self.setAccessibleName(f"{self.text()}: {said[0]}")
            self.setToolTip(said[0])
            self.update()

    def paintEvent(self, e):
        p, px, box = QPainter(self), theme.px, self.rect()
        chosen = self.isChecked()
        if chosen or self.underMouse() and self.isEnabled():
            theme.brushed(p, box, theme.high if chosen else theme.ground)
        if not self.isEnabled():
            p.setOpacity(.45)
        p.setRenderHint(AA)
        ring = px(1.1)
        spot = QRectF(px(1.2), px(.95), ring, ring)
        edge = px(.32) if chosen else theme.thin(.12)
        p.setPen(QPen(theme.select_edge if chosen else theme.text, edge))
        p.setBrush(theme.high)
        p.drawEllipse(spot.adjusted(edge / 2, edge / 2, -edge / 2, -edge / 2))
        write(p, QRectF(px(2.9), px(.75), px(9), px(1.5)), self.text(), theme.font(1.25, 700), theme.text)
        plot = QRectF(px(1.2), px(2.9), self.width() - px(2.4), self.height() - px(2.9 + 2.72))
        if self.cutoff is not None:
            curve = cutoff_curve(plot, held(self.cutoff))
            if self.solid:
                p.fillPath(joined(curve), faint(self.color))
            line(p, curve, self.color, .16)
        p.fillRect(QRectF(plot.x(), plot.bottom(), plot.width(), px(.1)), theme.soft)
        font = theme.font(1.1, 550, tabular=True)
        text = next((t for t in self.words if width_of(t, font) <= plot.width() * 1.12), self.words[-1] if self.words else "")
        write(p, QRectF(plot.x(), self.height() - px(2.12), plot.width(), px(1.32)), *squeeze(shown(text), font, plot.width()), theme.text)
        p.setOpacity(1)
        if chosen:
            theme.ring(p, QRectF(box), 0, theme.select_edge)
        if self.ring and self.hasFocus():
            theme.ring(p, QRectF(box).adjusted(3, 3, -3, -3))


class Side(Sheet):
    """The parts, and the two versions he can compare by ear."""

    def __init__(self, page: "SoundPage"):
        super().__init__("low", edges="right", parent=page)
        self.page = page
        self.heading, self.used = Label("Parts", 1.4, 700, parent=self), Label(size=1, color=theme.soft, parent=self)
        self.parts = List(parent=self).fit(row=2.04, size=1.15, number=1.5, left=1.2)
        self.parts.weight, self.parts.outline = 550, True
        self.parts.setAccessibleName("Parts")
        self.parts.chosen.connect(self.choose)
        self.versions = Label("Versions", 1.4, 700, parent=self)
        self.now, self.saved = Take("Now", True, self), Take("Last save", False, self)
        self.now.clicked.connect(lambda: page.hear_saved(False))
        self.saved.clicked.connect(lambda: page.hear_saved(True))
        self.hear = Button("Hear last save", "swap", strong=True, on_click=lambda: page.hear_saved(not page.bench.hearing_saved), parent=self)
        self.say = [Label(size=1, color=theme.soft, parent=self) for _ in range(2)]

    def choose(self, part: int) -> None:
        if part != self.page.bench.selected:
            self.page.bench.select(part)

    def refresh(self) -> None:
        bench = self.page.bench
        parts = bench.project.now.parts
        self.used.set_text(f"{sum(p is not None for p in parts)} of 16 used")
        wide = 1.95 if any(parts[9:]) or bench.selected > 8 else 1.5       # two figures need more room
        if self.parts.rems.get("number") != wide:
            self.parts.fit(number=wide)
        self.parts.set_rows(tuple(Row(p.name if p else "Empty", str(i + 1), key=i) for i, p in enumerate(parts) if p or i == bench.selected))
        if self.parts.key != bench.selected:
            self.parts.select(bench.selected)
        differs = bench.project.now != bench.project.saved
        for part in (self.saved, self.hear):
            part.setEnabled(differs or bench.hearing_saved)
        (self.saved if bench.hearing_saved else self.now).setChecked(True)
        text = "Back to now" if bench.hearing_saved else "Hear last save"
        if text != self.hear.text():
            self.hear.setText(text)
            self.hear.setAccessibleName(text)
        said = ("Swaps the two on the", "QS7 to compare by ear.") if differs else ("Nothing has changed", "since the last save.")
        for label, words_ in zip(self.say, said):
            label.set_text(words_)
        for take, saved in ((self.now, False), (self.saved, True)):
            take.set(*self.page.take(saved))

    def arrange(self) -> None:
        inner = self.wide - .1
        label_at(self.heading, 1.2, 1.75, 11)
        label_at(self.used, 1.2, 3.2, 11)
        room = theme.px(TITLE + TABLE) - theme.px(TITLE)
        self.parts.fit(row=in_rem(room // 8))   # eight fit exactly
        self.parts.setGeometry(0, theme.px(TITLE), theme.px(inner), room)
        top = TITLE + TABLE
        label_at(self.versions, 1.2, top + 1.85, 11)
        words_ = self.high > 47                 # in a low window the pictures need that room more
        tall = round(max(6.2, min(9.2, (self.high - top - 3.5 - (7.9 if words_ else 5.3)) / 2)), 1)
        y = top + 3.5
        for take in (self.now, self.saved):
            take.setGeometry(0, theme.px(y), theme.px(inner), theme.px(y + tall) - theme.px(y))
            y += tall
        place(self.hear, 1.2, y + 1.2, inner - 2.4, 2.6)
        for i, label in enumerate(self.say):
            label.setVisible(words_)
            label_at(label, 1.2, y + 5.1 + 1.2 * i, 11.4)

    def paintEvent(self, e):
        super().paintEvent(e)
        p, thin = QPainter(self), theme.thin(.05)
        wide = self.width() - theme.px(.1)
        p.fillRect(0, theme.px(TITLE + TABLE), wide, theme.px(.1), theme.edge)
        for take in (self.now, self.saved):
            p.fillRect(0, take.y() - thin, wide, thin, theme.line)
        p.fillRect(0, self.saved.geometry().bottom() + 1, wide, thin, theme.line)


# --- at the top: whose sound it is, and what changed in it

class Rest(Button):
    """Two short lines, flat until it is the only way to see more changes."""
    lines, stands = ("", ""), False

    def set(self, lines: tuple[str, str], stands: bool) -> None:
        if (lines, stands) != (self.lines, self.stands):
            self.lines, self.stands = lines, stands
            self.setAccessibleName(" ".join(lines))
            self.restyle()

    def sizeHint(self) -> QSize:
        wide = max(width_of(text, theme.font(1, 600 if self.stands else 550)) for text in self.lines)
        return QSize(math.ceil(wide) + 2 * theme.px(.5) + 2 * theme.rim, theme.px(2.7) + 2 * theme.rim)

    def paint_face(self, p) -> None:
        if self.stands or self.underMouse() or self.isDown():
            super().paint_face(p)

    def paint_words(self, p, color) -> None:
        body, high = self.body(), theme.px(1.2)
        lines = [text for text in self.lines if text]
        y = body.center().y() + 1 - high * len(lines) // 2
        for text in lines:
            write(p, QRect(body.x() + theme.px(.5), y, body.width(), high), text, theme.font(1, 600 if self.stands else 550),
                  color if self.stands else theme.soft)
            y += high


class ChangedHere(Box):
    """The newest change in this sound with its own Undo, how many there are, and the way to all of them."""

    def __init__(self, page: "SoundPage", parent: QWidget):
        super().__init__(parent)
        self.page, self.change, self.divider, self._look = page, None, None, None
        self.heading = [Label(size=1.2, weight=700, parent=self) for _ in range(2)]
        self.count = Chip(parent=self).fit(size=1.2)
        self.where, self.what = Label(size=.95, color=theme.soft, parent=self), Label(size=1.12, weight=650, parent=self)
        self.chip = Chip(parent=self)
        self.undo = UndoButton(self)
        self.undo.settled.connect(lambda: self._late and self.refresh(*self._late))
        self._late: tuple | None = None         # what there is to show once he lets go of Undo
        self.rest = Rest("", on_click=page.show_all, parent=self)
        self.rest.setToolTip("Everything that changed since the last save")

    def refresh(self, here: list[Change], total: int, open_: bool) -> None:
        self._late = (here, total, open_) if self.undo.held else None
        if self._late:
            return                              # or Undo slides away under his mouse
        self.change = here[0] if here else None
        self.undo.take_back = lambda change=self.change: self.page.revert(change)
        place_ = "this sound" if self.page.bench.part else "this part"
        for label, text in zip(self.heading, ("Changed in", place_) if here else ("Nothing changed", f"in {place_}")):
            label.set_text(text)
        self.count.set_text(str(len(here)))
        for part in (self.count, self.where, self.what, self.chip, self.undo):
            part.setVisible(bool(here))
        if self.change:
            ch = self.change
            where = f"Part {ch.part + 1}" if ch.layer is None else f"Sound {ch.layer + 1}"
            self.where.set_text(where)
            self.what.set_text(ch.what)
            replaced = ch.what == "Sound" and self.page.bench.part and ch.new == self.page.bench.part.name     # the title says the new one
            self.chip.set_text(f"was {ch.old}" if replaced else f"{ch.old} to {ch.new}")
            self.chip.setToolTip(f"{ch.old} to {ch.new}")
            self.undo.setAccessibleName(f"Undo {where}, {ch.what}, {ch.old} to {ch.new}")
        others = total - len(here)
        if open_:
            lines = ("Close", "the list")
        elif len(here) > 1:
            lines = (f"See all {total}", "in the project" if others else "")
        elif others:
            lines = (f"{others} more in", "the project") if here else (f"{others} in the rest", "of the project")
        else:
            lines = ("", "")
        self.rest.set(lines, open_ or len(here) > 1)
        self.rest.setVisible(bool(lines[0]))
        look = bool(here), self.count.text, self.where.text, self.what.text, self.chip.text, lines
        if look != self._look:
            self._look = look
            self.restyle()

    def arrange(self) -> None:
        px, middle, high = theme.px, self.height() // 2, theme.px(1.3)
        right = self.width() - px(.5)
        words_ = max(label.sizeHint().width() for label in self.heading)
        for i, label in enumerate(self.heading):
            label.setGeometry(px(1.15), middle - high + i * high, words_ + 2, high)
        x = px(1.15) + words_ + px(.5)
        self.divider = None
        if not self.rest.isHidden():
            hint = self.rest.sizeHint()
            right -= hint.width() - theme.rim
            self.rest.setGeometry(right, middle - hint.height() // 2, hint.width(), hint.height())
            if not self.rest.stands:
                self.divider = right - px(.35)
            right -= px(.6)
        if not self.change:
            return
        count, undo = self.count.sizeHint(), self.undo.sizeHint()
        self.count.setGeometry(x, middle - count.height() // 2, count.width(), count.height())
        x += count.width()
        chip, what = self.chip.sizeHint(), max(self.what.sizeHint().width(), self.where.sizeHint().width())
        least, count_ = px(.7), 3 if self.divider is None else 4
        room = right - x - (undo.width() - 2 * theme.rim) - 3 * least
        old = min(chip.width(), max(room - what, room // 2))
        what = min(what, room - old)
        gap = min(px(2), least + (room - what - old) // count_)
        self.where.setGeometry(x + gap, middle - high + px(.05), what + 1, high)
        self.what.setGeometry(x + gap, middle, what + 1, high)
        x += 2 * gap + what
        self.chip.setGeometry(x, middle - chip.height() // 2, old, chip.height())
        x += old + gap
        self.undo.setGeometry(x - theme.rim, middle - undo.height() // 2, undo.width(), undo.height())

    def paintEvent(self, e):
        p = QPainter(self)
        theme.changed_frame(p, self.rect(), amber=self.change is not None)
        if self.change and self.divider:
            p.fillRect(self.divider, self.height() // 2 - theme.px(1.2), theme.thin(.05), theme.px(2.4), theme.line)


class Title(Sheet):
    def __init__(self, page: "SoundPage"):
        super().__init__("ground", parent=page)
        self.page = page
        self.name = Label(size=2.9, weight=700, spacing=-.012, parent=self)
        self.origin = Label(size=1.1, weight=650, tabular=False, parent=self)
        self.who = Label(size=1.1, color=theme.soft, tabular=False, parent=self)
        self.changed = ChangedHere(page, self)

    def refresh(self) -> None:
        bench, part = self.page.bench, self.page.bench.part
        at = bench.selected
        before = self.name.text, self.origin.text, self.who.text
        self.name.set_text(part.name if part else f"Part {at + 1} is empty")
        self.origin.set_text(part.origin if part else "")
        self.who.set_text(self.about(at, part) if part else "")
        if before != (self.name.text, self.origin.text, self.who.text):
            self.arrange()
        here, everything = self.page.changes
        self.changed.refresh(here, len(everything), not self.page.everything.isHidden())

    @staticmethod
    def about(at: int, part: Used) -> str:
        low, high = part.get("Range/Low Limit"), part.get("Range/High Limit")
        keys = "all keys" if (low, high) == (0, 127) else f"{words.note(low)} to {words.note(high)}"
        by = [name for key, name in (("Keyboard/MIDI/Keyboard", "QS7 keys"), ("Keyboard/MIDI/MIDI In", "computer")) if part.get(key)]
        return ", ".join((f"Part {at + 1}", *(() if part.on else ("off in the mixer",)), keys, f"played by {' and '.join(by) or 'nothing'}"))

    def arrange(self) -> None:
        px, half = theme.px, theme.px(NAMES) + (self.width() - theme.px(NAMES)) // 2
        self.changed.setGeometry(half, px(.6), self.width() - px(1.2) - half, px(TITLE - .6) - px(.6))
        room = half - px(1.2) - px(1)
        name = self.name.sizeHint().width() + 2
        said = max(self.origin.sizeHint().width(), self.who.sizeHint().width()) + 2
        name = min(name, max(room - px(1.5) - said, room // 2))
        self.name.setGeometry(px(1.2), px(TITLE / 2) - px(1.75), name, px(3.4))
        x = px(1.2) + name + px(1.5)
        for label, middle in ((self.origin, TITLE / 2 - .73), (self.who, TITLE / 2 + .63)):
            high = label.sizeHint().height()
            label.setGeometry(x, px(middle) - high // 2, max(0, min(said, half - px(1) - x)), high)

    def paintEvent(self, e):
        super().paintEvent(e)
        QPainter(self).fillRect(0, self.height() - theme.thin(.05), self.width(), theme.thin(.05), theme.line)


# --- the four layers

class Pick(Press):
    """A layer's color and name. Click it to work on that layer, or go left and right with the arrows."""
    stepped = Signal(int)
    on, selected = True, False

    def __init__(self, layer: int, parent: QWidget):
        super().__init__(f"Sound {layer + 1}", parent)
        self.layer = layer

    def sizeHint(self) -> QSize:
        return QSize(theme.px(2.1) + math.ceil(width_of(self.text(), theme.font(1.35, 700, tabular=True))) + 2 * theme.px(.3), theme.px(2))

    def keyPressEvent(self, e):
        if e.key() in (Key.Key_Left, Key.Key_Right):
            self.stepped.emit(1 if e.key() == Key.Key_Right else -1)
        else:
            super().keyPressEvent(e)

    def paintEvent(self, e):
        p, pad = QPainter(self), theme.px(.3)
        theme.swatch(p, pad, self.height() / 2, theme.layers[self.layer] if self.on else None)
        color = theme.on_select if self.selected else theme.text
        write(p, QRectF(pad + theme.px(2.1), 0, self.width(), self.height()), self.text(), theme.font(1.35, 700, tabular=True), color)
        if self.ring and self.hasFocus():
            theme.ring(p, QRectF(self.rect()))


class Column(Box):
    """One layer: on or off, its waveform, and the five settings he balances the layers with."""

    def __init__(self, page: "SoundPage", layer: int, parent: "Layers"):
        super().__init__(parent)
        self.page, self.layer, self.look, name = page, layer, None, f"Sound {layer + 1}"
        self.pick = Pick(layer, self)
        self.pick.clicked.connect(self.choose)
        self.pick.stepped.connect(parent.step)
        self.switch = page.follow(Flip(lambda on: "On" if on else "Turn on", lambda on: "on" if on else "off", right=True, parent=self),
                                  ENABLE, layer)
        self.wave, self.group = Label(size=1.4, weight=700, parent=self), Label(size=1, color=theme.soft, parent=self)
        self.old = Chip(parent=self).fit(size=.95, height=1.15)
        self.change = Button("Change", on_click=self.open, parent=self).fit(height=1.9, pad=.7)
        self.change.setAccessibleName(f"Change the {name} waveform")
        self.controls = {key: page.controls(key, self, layer) for key in IN_COLUMNS}
        self.off = Label("Off", 1.4, 600, parent=self), Label(size=1.1, color=theme.soft, parent=self)
        for part in self.findChildren(QWidget):
            part.installEventFilter(self)

    def choose(self) -> None:
        self.page.choose_layer(self.layer)

    def open(self) -> None:
        self.choose()                           # by key he may come from another layer
        self.page.choose_waveform()

    def eventFilter(self, part, e):
        typing = e.type() == QEvent.Type.KeyPress and isinstance(part, NumberBox) and (
            e.key() in (Key.Key_Backspace, Key.Key_Delete) or e.text().strip() and e.text().isprintable())
        if typing or e.type() == QEvent.Type.MouseButtonPress:
            self.choose()                       # whatever he takes hold of or types in a layer, that is the layer he works on
        return False

    def mousePressEvent(self, e):
        self.choose()

    def refresh(self, selected: bool) -> tuple:
        page, layer = self.page, self.layer
        part = page.bench.part
        kit, on = part.get(KIND, layer), part.get(ENABLE, layer)
        look = "kit" if kit else "on" if on else "off", selected
        if look != self.look:
            self.look = look
            self.pick.on, self.pick.selected = bool(kit or on), selected
            self.pick.setAccessibleDescription("The layer you are working on" if selected else "")
            self.pick.update()
            self.switch.setVisible(not kit)
            for one in (self.wave, self.group, self.change, *(c for pair in self.controls.values() for c in pair)):
                one.setVisible(look[0] == "on")
            for label in self.off:
                label.setVisible(look[0] != "on")
            self.group.color = theme.on_select if selected else theme.soft
            self.off[1].color = theme.on_select if selected else theme.soft
            for slider, _ in self.controls.values():
                slider.selected = selected
                slider.update()
            self.off[0].set_text("Drum kit" if kit else "Off")
        if look[0] == "on":
            self.show_wave(part.get(GROUP, layer), part.get(SAMPLE, layer), page.old_wave(layer))
            for key, pair in self.controls.items():
                raw, was = part.get(key, layer), page.was(key, layer)
                for control in pair:
                    show_value(control, raw, was)
        else:
            self.old.hide()
            used = sum(part.get(KIND, i) or part.get(ENABLE, i) for i in range(4))
            self.off[1].set_text("Its inside cannot be changed here." if kit else f"Turn it on to add a {ORDINAL[min(used, 3)]} layer.")
        if not kit:
            show_value(self.switch, on, page.was(ENABLE, layer))
        return look

    def show_wave(self, group: int, sample: int, old: str | None) -> None:
        said = wave_name(group, sample), "" if old is not None else words.text(0, GROUP, group), f"was {old}" if old is not None else ""
        if said == (self.wave.text, self.group.text, self.old.text) and self.old.isHidden() == (old is None):
            return
        self.wave.set_text(said[0])
        self.group.set_text(said[1])
        self.old.set_text(said[2])
        self.old.setVisible(old is not None)
        self.arrange()

    def arrange(self) -> None:
        end = self.wide - 1.2
        self.pick.setGeometry(theme.px(.9), theme.px(1.35) - self.pick.sizeHint().height() // 2, self.pick.sizeHint().width(),
                              self.pick.sizeHint().height())
        begin = self.pick.geometry().right() + 1
        self.switch.setGeometry(begin, theme.px(1.35) - theme.px(1), theme.px(end) + theme.rim - begin, theme.px(2))
        center(self.change, end, 4.1, right=True)
        room = in_rem(self.change.x()) - 1.6
        name = in_rem(self.wave.sizeHint().width() + 1)
        if self.old.text:
            label_at(self.wave, 1.2, 3.55, min(name, room))
            chip = self.old.sizeHint()
            self.old.setGeometry(theme.px(1.2), theme.px(4.25), min(chip.width(), theme.px(room)), chip.height())
        else:
            group = in_rem(self.group.sizeHint().width() + 1)
            name = min(name, max(room - group - .6, room * .6))
            label_at(self.wave, 1.2, 4.1, name)
            label_at(self.group, 1.8 + name, 4.2, max(0, min(group, room - name - .6)))
        for i, (slider, number) in enumerate(self.controls.values()):
            middle = 5.5 + (i + .5) * 2.16
            slider_at(slider, 1.6, middle, end - 4.6 - 1.6)
            center(number, end - 4.15, middle, 4.5)
        label_at(self.off[0], 1.2, 4.2, end - 1.2)
        label_at(self.off[1], 1.2, 5.95, end - 1.2)


class Layers(Sheet):
    """The table: a column for each layer, and the names of the settings before them."""

    def __init__(self, page: "SoundPage"):
        super().__init__("ground", parent=page)
        self.page, self.looks = page, None
        self.names = [Label(text, parent=self) for text in ("Waveform", *(words.label(0, key) for key in IN_COLUMNS))]
        self.columns = [Column(page, i, self) for i in range(4)]

    def step(self, way: int) -> None:
        layer = max(0, min(3, self.page.bench.layer + way))
        self.page.choose_layer(layer)
        self.columns[layer].pick.setFocus()
        self.columns[layer].pick.show_ring()

    def refresh(self) -> None:
        looks = [column.refresh(i == self.page.bench.layer) for i, column in enumerate(self.columns)]
        if looks != self.looks:
            self.looks = looks
            for i, name in enumerate(self.names):
                name.setVisible(any(look == "on" for look, _ in looks))
            self.update()

    def left(self, column: int) -> int:
        """Where a layer's column begins, in pixels."""
        first = theme.px(NAMES)
        return first + (self.width() - first) * column // 4

    def arrange(self) -> None:
        for i, column in enumerate(self.columns):
            column.setGeometry(self.left(i), 0, self.left(i + 1) - self.left(i), self.height())
        label_at(self.names[0], 1.2, 4.05, NAMES - 1.5)
        for i, name in enumerate(self.names[1:]):
            label_at(name, 1.2, 5.5 + (i + .5) * 2.16, NAMES - 1.5)

    def paintEvent(self, e):
        super().paintEvent(e)
        p, px, thin, high = QPainter(self), theme.px, theme.thin(.05), self.height()
        rows = [px(2.7), px(5.5), *(px(5.5 + 2.16 * i) for i in range(1, 5))]
        for i in range(4) if self.looks else ():
            look, selected = self.looks[i]
            box = QRect(self.left(i), 0, self.left(i + 1) - self.left(i), high)
            if selected:
                theme.brushed(p, box, theme.select, soft=True)
            elif look == "off":
                theme.brushed(p, box, theme.low)
            for y in rows if look == "on" else rows[:1]:
                p.fillRect(box.x(), y - thin, box.width(), thin, theme.line)
        for y in rows if self.looks and any(look == "on" for look, _ in self.looks) else rows[:1]:
            p.fillRect(0, y - thin, self.left(0), thin, theme.line)
        for i in range(4):
            p.fillRect(self.left(i), 0, thin, high, theme.line)
        edge, at = theme.thin(.12), self.page.bench.layer
        left, right = self.left(at) - thin, min(self.width(), self.left(at + 1) + thin)
        for box in ((left, 0, edge, high), (right - edge, 0, edge, high), (left, 0, right - left, edge)):
            p.fillRect(*box, theme.select_edge)


# --- the waveform and its neighbors

class WaveStrip(Ranged, QWidget):
    """The waveforms around the present one, as a row of buttons in one piece. Click one, or step with the arrows or the wheel."""
    changed = Signal(int, object)
    released = Signal()
    COUNT, BEFORE = 13, 5

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.group, self.first, self._hover = None, 1, -1
        self._begin(1, 1, 1)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Waveforms in this group")

    def set(self, group: int, sample: int) -> None:
        groups = wave_groups()
        count = len(groups[group][1]) if group < len(groups) else 0
        if (group, sample) == (self.group, self.value):
            return
        jump, self.group, self.value = group != self.group, group, sample
        self.low, self.high = (1, count) if count else (sample, sample)
        self.center(jump)
        self.setAccessibleDescription(wave_name(group, sample))
        self.update()

    def center(self, jump: bool = False) -> None:
        """Keep the row where it is while he picks inside it, so the names do not move away under the mouse."""
        last = max(self.low, self.high - self.COUNT + 1)
        if jump or not self.first < self.value < self.first + self.COUNT - 1:
            self.first = self.value - self.BEFORE
        self.first = max(self.low, min(last, self.first))

    def show_value(self) -> None:
        self.center()
        self.setAccessibleDescription(wave_name(self.group or 0, self.value))
        self.update()

    def nudge(self, steps: int) -> None:
        odd = self.value != self.held(self.value)       # none, or one that is not in the chart: the first step is the nearest
        self._go(self.held(self.value) + (0 if odd else steps), self.hand.step())

    def _go(self, value: int, gesture: object) -> None:
        value = self.held(value)
        if value != self.value:                 # and not only when both ends of the row differ, as in a slider
            self.value = value
            self.show_value()
            self.changed.emit(value, gesture)

    def cells(self) -> list[tuple[int, QRectF, str]]:
        """Which waveforms are shown, where, and their names. All of the row is used, longer names get more of it."""
        samples = list(range(self.first, min(self.high, self.first + self.COUNT - 1) + 1))
        if self.value > self.high:
            samples = [*samples[1 - self.COUNT:], self.value]       # not in the chart, but it is what the sound uses
        body = QRectF(self.body())
        names = [wave_name(self.group or 0, n) for n in samples]
        wide = [width_of(name, theme.font(1, 750 if n == self.value else 600)) + theme.rem * .5 for n, name in zip(samples, names)]
        spare = (body.width() - sum(wide)) / len(wide)
        if spare < 0:
            wide, spare = [w * body.width() / sum(wide) for w in wide], 0
        out, x = [], body.x()
        for n, w, name in zip(samples, wide, names):
            left, x = round(x), x + w + spare
            out.append((n, QRectF(left, body.y(), round(x) - left, body.height()), name))
        return out

    def at(self, spot: QPointF) -> int | None:
        return next((n for n, box, _ in self.cells() if box.contains(spot)), None)

    def mousePressEvent(self, e):
        sample = self.at(e.position()) if e.button() == Left else None
        if sample is None:
            return e.ignore()
        self.hand.take()
        if sample != self.value and sample <= self.high:
            self._go(sample, self.hand.gesture)

    def mouseReleaseEvent(self, e):
        self.hand.end()

    def mouseMoveEvent(self, e):
        hover = self.at(e.position()) or -1
        if hover != self._hover:
            self._hover = hover
            self.update()

    def leaveEvent(self, e):
        self._hover = -1
        self.update()

    def keyPressEvent(self, e):
        if not self.step_key(e):
            super().keyPressEvent(e)

    def paintEvent(self, e):
        p, body, cells = QPainter(self), self.body(), self.cells()
        theme.raised(p, body, theme.btn)
        edge = theme.thin(.08)
        for i, (n, box, name) in enumerate(cells):
            inner = box.adjusted(edge if not i else 0, edge, -edge if i == len(cells) - 1 else 0, -edge)
            mine = n == self.value
            if mine:
                metal = QLinearGradient(0, inner.top(), 0, inner.bottom())
                metal.setColorAt(0, "#ffffff")
                metal.setColorAt(1, "#d5d9e0")
                p.fillRect(inner, metal)
            elif n == self._hover:
                p.fillRect(inner, theme.btn_high)
            if i:
                p.fillRect(QRectF(box.x(), inner.y(), theme.thin(.05), inner.height()), theme.btn_edge)
            text, font = squeeze(name, theme.font(1, 750 if mine else 600), inner.width() - theme.px(.2))
            write(p, inner, text, font, theme.grab_mark if mine else theme.text, MIDDLE)
        self.draw_ring(p)


class Band(Sheet):
    """The selected layer, opened: the blue of its column runs on into this."""

    def __init__(self, page: "SoundPage"):
        super().__init__("select", soft=True, parent=page)
        self.page = page
        self.name, self.where = Label(size=1.5, weight=750, color=theme.on_select, parent=self), Label(size=.95, color=theme.on_select, parent=self)
        self.strip = WaveStrip(self)
        self.strip.changed.connect(lambda sample, gesture: page.pick_wave(self.strip.group, sample, gesture))

    def refresh(self) -> None:
        page, part, layer = self.page, self.page.bench.part, self.page.bench.layer
        kit, on = part.get(KIND, layer), part.get(ENABLE, layer)
        self.name.set_text(f"Sound {layer + 1}")
        self.strip.setVisible(bool(on and not kit))
        if kit or not on:
            self.where.set_text("Drum kit" if kit else "Off")
            return
        group, sample = part.get(GROUP, layer), part.get(SAMPLE, layer)
        groups = wave_groups()
        if group >= len(groups) or sample > len(groups[group][1]):
            self.where.set_text("Not in the chart")
            self.where.setToolTip("The QS7's chart of waveforms has no name for this number. It is kept as it is.")
        else:
            self.where.setToolTip("")
            self.where.set_text(f"{sample or 'None'} of {len(groups[group][1])} in {groups[group][0]}")
        self.strip.set(group, sample)

    def arrange(self) -> None:
        label_at(self.name, 1.2, 1.4, NAMES - 1.5)
        label_at(self.where, 1.2, 2.72, NAMES - 1.5)
        place(self.strip, NAMES, .77, self.wide - NAMES - 1.2, 2.46)

    def paintEvent(self, e):
        super().paintEvent(e)
        p, edge, layers = QPainter(self), theme.thin(.12), self.page.layers
        p.fillRect(0, 0, self.width(), edge, theme.select_edge)
        left, right = layers.left(self.page.bench.layer), min(self.width(), layers.left(self.page.bench.layer + 1))
        inner = theme.thin(.05)
        open_ = QRect(left - inner + edge, 0, right - left + 2 * inner - 2 * edge, edge)
        if self.page.bench.layer == 3:
            open_.setRight(self.width() - edge - 1)
        p.setClipRect(open_)
        theme.brushed(p, self.rect(), theme.select, soft=True)
        p.setClipping(False)
        p.fillRect(0, self.height() - edge, self.width(), edge, theme.select_edge)


# --- the graphs

class Others(Part, QWidget):
    """The cutoff of the other layers, to compare with."""
    layers: tuple = ()

    def set(self, layers: tuple[tuple[int, int], ...]) -> None:
        if layers != self.layers:
            self.layers = layers
            self.setAccessibleName(", ".join(f"Sound {n + 1} cutoff {raw}" for n, raw in layers))
            self.update()

    def paintEvent(self, e):
        p, rem = QPainter(self), theme.rem
        small, big = theme.font(1.1, 550, tabular=True), theme.font(1.2, 700, tabular=True)
        for text, gap in ((" cutoff", 1.6), ("", 1.6), ("", .9)):          # shorter when there is no room for all of it
            names = [(f"Sound {n + 1}{text}", str(raw)) for n, raw in self.layers]
            wide = [rem * 2.4 + width_of(a, small) + width_of(b, big) for a, b in names]
            if sum(wide) + rem * gap * (len(wide) - 1) <= self.width():
                break
        x = self.width() - sum(wide) - rem * gap * (len(wide) - 1)
        for (n, _), (name, raw), w in zip(self.layers, names, wide):
            theme.swatch(p, x, self.height() / 2, theme.layers[n])
            write(p, QRectF(x + rem * 1.9, 0, w, self.height()), name, small, theme.text)
            write(p, QRectF(x, 0, w, self.height()), raw, big, theme.text, RIGHT)
            x += w + rem * gap


class FilterPanel(Box):
    """The filter of the selected layer as a picture, and as a number he can type."""

    def __init__(self, page: "SoundPage", parent: QWidget):
        super().__init__(parent)
        self.page = page
        self.heading = Label(FILTER, 1.35, 700, parent=self)
        self.more = MoreHere(FILTER, page, self)
        self.hint = Label("Drag any numbered dot. Left is darker, right is brighter.", color=theme.soft, parent=self)
        self.graph = page.follow(FilterGraph(self), CUTOFF)
        self.graph.picked.connect(lambda number: page.choose_layer(number - 1))
        self.label = Label(words.label(0, CUTOFF), 1, color=theme.soft, parent=self)
        self.box = page.number(CUTOFF, self)
        self.others = Others(self)

    def refresh(self) -> None:
        page, layer = self.page, self.page.bench.layer
        raw, was = page.raw(CUTOFF), page.was(CUTOFF)
        self.graph.set(raw, was, theme.layers[layer], f"Sound {layer + 1}", layer + 1,
                       tuple((n + 1, page.raw(CUTOFF, n), theme.layers[n]) for n in page.playing() if n != layer))
        moved = (was is None) != (self.box.was is None)
        show_value(self.box, raw, was)
        self.others.set(tuple((n, page.raw(CUTOFF, n)) for n in page.playing() if n != layer))
        if moved:
            self.arrange()

    def arrange(self) -> None:
        wide, high = self.wide, self.high
        label_at(self.heading, 1.2, HEAD / 2, 3.7)
        center(self.more, 5.2, HEAD / 2)
        begin, hint = in_rem(self.more.geometry().right()) + 1, in_rem(self.hint.sizeHint().width() + 1)
        label_at(self.hint, max(begin, wide - 1.2 - hint), HEAD / 2, min(hint, wide - 1.2 - begin))
        self.graph.setGeometry(graph_at(wide, high))
        label_at(self.label, 1.2, high - 4, 10)
        box = 8.7 if self.box.was is not None else 4.6
        place(self.box, 1.2, high - 3.25, box, 2.4)
        self.others.setGeometry(theme.px(1.2 + box + 1), theme.px(high - 3.25), theme.px(wide - 1.2) - theme.px(2.2 + box), theme.px(2.4))


def graph_at(wide: float, high: float) -> QRect:
    """The room of a graph in a panel this large: under its heading, over its numbers."""
    px, rim = theme.px, theme.rim
    left, top = px(1.2) - px(.65) - rim, px(HEAD) - px(.35) - rim
    return QRect(left, top, px(wide) - 2 * left, px(high - 4.6 - 2.7) + px(.1) + px(1.9) + rim - top)


class EnvelopePanel(Box):
    """One envelope with those of the other layers behind it, and its four numbers."""

    def __init__(self, page: "SoundPage", env: str, parent: QWidget):
        super().__init__(parent)
        self.page, self.env, self.full, name = page, env, page.full_name(env), ENVELOPES[env]
        self.heading = Label(name, 1.35, 700, parent=self)
        self.more = MoreHere(name, page, self)
        self.amount = page.number(AMOUNT[env], self) if env in AMOUNT else None
        self.says = Label("Amount", 1, color=theme.soft, parent=self) if self.amount else None
        self.graph = EnvelopeGraph(theme.layers[0], self)
        self.graph.setAccessibleName(name)
        self.graph.changed.connect(lambda what, raw, gesture: page.put(f"{env} Env/{what.capitalize()}", raw, gesture))
        self.graph.picked.connect(lambda number: page.choose_layer(number - 1))
        self.labels = [Label(what, 1, color=theme.soft, parent=self) for what in ADSR]
        self.boxes = {what: page.number(f"{env} Env/{what}", self) for what in ADSR}

    def refresh(self) -> None:
        page = self.page
        playing = page.playing()
        self.graph.set_curves([(f"Sound {n + 1}", theme.layers[n], *(page.raw(f"{self.env} Env/{what}", n) for what in ADSR))
                               for n in playing], playing.index(page.bench.layer), [n + 1 for n in playing])
        for what, box in self.boxes.items():
            show_value(box, page.raw(f"{self.env} Env/{what}"), page.was(f"{self.env} Env/{what}"))
        if self.amount:
            show_value(self.amount, page.raw(AMOUNT[self.env]), page.was(AMOUNT[self.env]))

    def arrange(self) -> None:
        wide, high = self.wide, self.high
        name = in_rem(self.heading.sizeHint().width() + 1)
        label_at(self.heading, 1.2, HEAD / 2, name)
        center(self.more, 1.2 + name + .5, HEAD / 2)
        if self.amount:
            place(self.amount, wide - 5.2, HEAD / 2 - 1.2, 4, 2.4)
            says = in_rem(self.says.sizeHint().width() + 1)
            label_at(self.says, wide - 5.8 - says, HEAD / 2, says)
        self.graph.setGeometry(graph_at(wide, high))
        each = (min(wide, 28) - 2.4 - 3 * .8) / 4
        for i, (label, box) in enumerate(zip(self.labels, self.boxes.values())):
            x = 1.2 + i * (each + .8)
            label_at(label, x, high - 4, each + .5)
            place(box, x, high - 3.25, each, 2.4)


class MoreHere(Button):
    """Beside a heading: opens the rest of the settings that belong to it."""

    def __init__(self, section: str, page: "SoundPage", parent: QWidget):
        super().__init__("More", on_click=lambda: page.open(section), parent=parent)
        self.fit(height=1.65, pad=.45, size=.95)
        self.setAccessibleName(f"More {section.lower()} settings")
        self.setToolTip(self.accessibleName())


# --- modulation

class Mods(Box):
    """Six times: this moves that, by so much."""
    WIDE = (1.2, 2.8, 14.2, 27.8, 40.4, 45.6)       # where the number, what, moves what, how much, its number and the gate begin

    def __init__(self, page: "SoundPage", parent: QWidget):
        super().__init__(parent)
        self.page = page
        self.heading = Label(MODULATION, 1.35, 700, parent=self)
        self.names = [Label(text, 1, color=theme.soft, parent=self) for text in ("What", "Moves what", "How much")]
        self.numbers, self.rows = [], []
        for i in range(1, 7):
            gate = f"Mod {i}/Gate" if f"Mod {i}/Gate" in words.LAYER else f"Mod {i}/Gate/Quantize"
            keys = f"Mod {i}/Source", f"Mod {i}/Destination", f"Mod {i}/Level", gate
            self.numbers.append(Label(str(i), 1.15, 600, color=theme.soft, parent=self))
            self.rows.append({key: page.controls(key, self) for key in keys})
            for part in self.rows[-1][gate]:
                part.setToolTip("The QS7 calls this Gate." if i < 4 else
                                "The QS7 calls this Gate or Quantize. Quantize makes the pitch move in half steps.")

    def refresh(self) -> None:
        for row in self.rows:
            for key, controls in row.items():
                raw, was = self.page.raw(key), self.page.was(key)
                for control in controls:
                    show_value(control, raw, was)

    def arrange(self) -> None:
        number, what, moves, much, value, gate = self.WIDE
        self.step = min(2.75, (self.high - HEAD - 1.6 - .4) / 6)
        for part in (part for row in self.rows for controls in row.values() for part in controls if isinstance(part, (Value, Choice))):
            part.fit(height=min(type(part).rems["height"], self.step - .05))
        label_at(self.heading, 1.2, HEAD / 2, 12)
        for label, x in zip(self.names, (what, moves, much)):
            label_at(label, x, HEAD + .6, 10)
        for i, (label, row) in enumerate(zip(self.numbers, self.rows)):
            middle = HEAD + 1.6 + (i + .5) * self.step
            label_at(label, number, middle, 1.4)
            (source,), (target,), (slider, box), (flip,) = row.values()
            center(source, what, middle, moves - what - .6)
            center(target, moves, middle, much - moves - 1)
            slider_at(slider, much, middle, value - much - .7)
            center(box, value - .2, middle, 4.5)
            center(flip, gate, middle, self.wide - gate - .8)

    def paintEvent(self, e):
        p, px = QPainter(self), theme.px
        for i in range(7):
            p.fillRect(px(1.2), px(HEAD + 1.6 + i * self.step), self.width() - px(2), theme.thin(.05), theme.line)


class Bends(Stepping, QWidget):
    """The tracking curve: eleven points from the lowest input to the highest. Pull one up or down. With the keys,
    left and right go from point to point and up and down move it."""
    changed = Signal(int, int, object)      # which point, its value
    picked = Signal()
    released = Signal()
    low, high, COUNT = 0, 100, 11
    steps = False

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.values, self.old, self.point, self.color = [0] * 11, [None] * 11, 0, theme.layers[0]
        self.hand = Hand(self, self.released.emit)
        self._aim, self._y, self._hover = None, 0.0, None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName("Tracking curve")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set(self, values: list[int], old: list[int | None], color) -> None:
        if (values, old, color) != (self.values, self.old, self.color):
            self.values, self.old, self.color = values, old, color
            self.setAccessibleDescription(f"Point {self.point} is {self.values[self.point]}")
            self.update()

    def set_steps(self, on: bool) -> None:
        if on != self.steps:
            self.steps = on
            self.update()

    def corners(self) -> list[QPointF]:
        """The line through the points: straight from one to the next, or each held until the next."""
        spots = [self.spot(i) for i in range(self.COUNT)]
        if not self.steps:
            return spots
        return [spots[0], *(p for a, b in zip(spots, spots[1:]) for p in (QPointF(b.x(), a.y()), b))]

    def spot(self, i: int, value: float | None = None) -> QPointF:
        value = max(0, min(100, self.values[i] if value is None else value))
        box = QRectF(self.body()).adjusted(theme.px(.9), theme.px(.9), -theme.px(.9), -theme.px(.9))
        return QPointF(box.x() + box.width() * i / (self.COUNT - 1), box.bottom() - box.height() * value / 100)

    def pick(self, point: int) -> None:
        finish_typing()                         # a number half typed belongs to the point he typed it for
        self.point = max(0, min(self.COUNT - 1, point))
        self.setAccessibleDescription(f"Point {self.point} is {self.values[self.point]}")
        self.update()
        self.picked.emit()

    def nearest(self, at: QPointF) -> int:
        return min(range(self.COUNT), key=lambda i: abs(self.spot(i).x() - at.x()))

    def _tell(self, value: float, gesture: object) -> None:
        value = max(0, min(100, round(value)))
        if value != max(0, min(100, self.values[self.point])):
            self.values = [value if i == self.point else v for i, v in enumerate(self.values)]
            self.update()
            self.changed.emit(self.point, value, gesture)

    def wheelEvent(self, e):
        if e.angleDelta().y() and not self.hand.holding:
            self.pick(self.nearest(e.position()))
        super().wheelEvent(e)

    def nudge(self, steps: int) -> None:
        self._tell(max(0, min(100, self.values[self.point])) + steps, self.hand.step())

    def jump(self, value: int) -> None:
        self._tell(value, self.hand.step())

    def _pull(self, y: float) -> float:
        """How much of the value one step of the mouse is worth."""
        return (self._y - y) * 100 / max(1, self.spot(0, 0).y() - self.spot(0, 100).y())

    def mousePressEvent(self, e):
        if e.button() != Left:
            return e.ignore()
        self.pick(self.nearest(e.position()))
        self.hand.take()
        spot, self._y = self.spot(self.point), e.position().y()
        self._aim = float(max(0, min(100, self.values[self.point])))
        if abs(spot.y() - self._y) > theme.rem * .9:            # not on the point: it comes to the mouse
            self._aim += (spot.y() - self._y) * 100 / max(1, self.spot(0, 0).y() - self.spot(0, 100).y())
            self._tell(self._aim, self.hand.gesture)

    def mouseMoveEvent(self, e):
        if self._aim is None:
            hover = self.nearest(e.position())
            if hover != self._hover:
                self._hover = hover
                self.update()
            return
        if not e.buttons() & Left:
            return self.let_go()
        step, self._y = self._pull(e.position().y()), e.position().y()
        self._aim += step * (FINE if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1)
        self._tell(self._aim, self.hand.gesture)

    def mouseReleaseEvent(self, e):
        self.let_go()

    def let_go(self) -> None:
        self._aim = None
        self.hand.end()

    def hideEvent(self, e):
        if vars(self):                          # empty when Python is throwing it away
            self.let_go()
        super().hideEvent(e)

    def leaveEvent(self, e):
        self._hover = None
        self.update()

    def keyPressEvent(self, e):
        if e.key() in (Key.Key_Left, Key.Key_Right):
            self.pick(self.point + (1 if e.key() == Key.Key_Right else -1))
            self.show_ring()
        elif not self.step_key(e):
            super().keyPressEvent(e)

    def paintEvent(self, e):
        p, spots = QPainter(self), [self.spot(i) for i in range(self.COUNT)]
        theme.well(p, self.body())
        p.setRenderHint(AA)
        floor = self.spot(0, 0).y()
        corners = self.corners()
        area = joined([QPointF(spots[0].x(), floor), *corners, QPointF(spots[-1].x(), floor)])
        p.fillPath(area, faint(self.color))
        line(p, corners, self.color, .2)
        for i, spot in enumerate(spots):
            if self.old[i] is not None:
                old = self.spot(i, self.old[i])
                p.fillRect(QRectF(old.x() - theme.rem * .5, old.y() - theme.rem * .12, theme.rem, theme.rem * .24), theme.changed)
            radius = theme.rem * (.52 if i == self.point else .34)
            p.setPen(QPen(self.color, theme.rem * .16))
            p.setBrush(theme.select if i == self.point else theme.btn_high if i == self._hover else theme.high)
            p.drawEllipse(spot, radius, radius)
        self.draw_ring(p)


class Tracking(Box):
    """Turns one thing into another by a curve, for the rows that say Tracking curve or Tracking steps."""

    def __init__(self, page: "SoundPage", parent: QWidget):
        super().__init__(parent)
        self.page = page
        self.heading = Label("Tracking curve", 1.35, 700, parent=self)
        self.from_ = Label("Follows", 1, color=theme.soft, parent=self)
        (self.source,) = page.controls("Track Gen/Input", self)
        self.curve = Bends(self)
        self.curve.changed.connect(lambda i, raw, gesture: page.put(f"Track Gen/Point {i}", raw, (gesture, i)))
        self.curve.picked.connect(self.refresh)
        self.point = Label(size=1, color=theme.soft, parent=self)
        self.box = NumberBox(0, str, lambda typed: words.parse(0, "Track Gen/Point 0", typed), 0, 100, parent=self)
        self.box.changed.connect(lambda raw, gesture: page.put(f"Track Gen/Point {self.curve.point}", raw, gesture))
        self.hint = Label(size=1, color=theme.soft, parent=self)

    def refresh(self) -> None:
        page = self.page
        show_value(self.source, page.raw("Track Gen/Input"), page.was("Track Gen/Input"))
        values = [page.raw(f"Track Gen/Point {i}") for i in range(11)]
        old = [page.was(f"Track Gen/Point {i}") for i in range(11)]
        self.curve.set(values, old, theme.layers[page.bench.layer])
        self.point.set_text(f"Point {self.curve.point}")
        self.box.setAccessibleName(f"Tracking curve, point {self.curve.point}")
        show_value(self.box, values[self.curve.point], old[self.curve.point])
        used = {words.text(0, f"Mod {i}/Source", page.raw(f"Mod {i}/Source")) for i in range(1, 7)}
        self.curve.set_steps("Tracking steps" in used and "Tracking curve" not in used)
        self.hint.set_text("Lowest input at the left." if used & {"Tracking curve", "Tracking steps"} else
                           "Not in use. No row says Tracking curve or Tracking steps.")

    def arrange(self) -> None:
        end = self.wide - 1.2
        label_at(self.heading, 1.2, HEAD / 2, 10)
        label_at(self.from_, 1.2, HEAD + .95, 4)
        center(self.source, 5.2, HEAD + .95, end - 5.2)
        place(self.curve, 1.2, HEAD + 2.4, end - 1.2, self.high - HEAD - 2.4 - 3.1)
        label_at(self.point, 1.2, self.high - 1.6, 4)
        place(self.box, 5.2, self.high - 2.8, 4, 2.4)
        label_at(self.hint, 10, self.high - 1.6, end - 10)


# --- the waveform chooser

class Names(Part, QWidget):
    """Names in columns. Pick one with the mouse or the arrows."""
    chosen = Signal(int)
    kept = Signal()

    def __init__(self, columns: int, rows: int, parent: QWidget | None = None):
        super().__init__(parent)
        self.columns, self.rows, self.names, self.notes, self.current, self._hover = columns, rows, (), (), -1, -1
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)

    def set(self, names: tuple[str, ...], current: int, notes: tuple[str, ...] = ()) -> None:
        if (names, current, notes) != (self.names, self.current, self.notes):
            self.names, self.current, self.notes = names, current, notes
            self.setAccessibleDescription(names[current] if 0 <= current < len(names) else "")
            self.update()

    def cell(self, i: int) -> QRect:
        box = self.body().adjusted(theme.px(.3), theme.px(.3), -theme.px(.3), -theme.px(.3))
        column, row = divmod(i, self.rows)
        left, right = (box.x() + box.width() * n // self.columns for n in (column, column + 1))
        top, bottom = (box.y() + box.height() * n // self.rows for n in (row, row + 1))
        return QRect(left, top, right - left, bottom - top)

    def at(self, spot) -> int:
        return next((i for i in range(len(self.names)) if self.cell(i).contains(spot.toPoint())), -1)

    def go(self, i: int) -> None:
        if 0 <= i < len(self.names) and i != self.current:
            self.chosen.emit(i)

    def mousePressEvent(self, e):
        i = self.at(e.position())
        if e.button() == Left and i >= 0:
            self.chosen.emit(i)                 # also the one he is on, to hear it again

    def mouseDoubleClickEvent(self, e):
        if e.button() == Left and self.at(e.position()) == self.current >= 0:
            self.kept.emit()

    def mouseMoveEvent(self, e):
        hover = self.at(e.position())
        if hover != self._hover:
            self._hover = hover
            self.setCursor(Qt.CursorShape.PointingHandCursor if hover >= 0 else Qt.CursorShape.ArrowCursor)
            self.update()

    def leaveEvent(self, e):
        self._hover = -1
        self.update()

    def keyPressEvent(self, e):
        steps = {Key.Key_Up: -1, Key.Key_Down: 1, Key.Key_Left: -self.rows, Key.Key_Right: self.rows}
        if e.key() in ENTER:
            self.kept.emit()
        elif e.key() in (Key.Key_Home, Key.Key_End):
            self.go(0 if e.key() == Key.Key_Home else len(self.names) - 1)
        elif e.key() in steps:
            self.go(self.current + steps[e.key()] if self.current >= 0 else 0)
        else:
            return super().keyPressEvent(e)
        self.show_ring()

    def paintEvent(self, e):
        p, pad = QPainter(self), theme.px(.55)
        theme.well(p, self.body())
        for i, name in enumerate(self.names):
            box, mine = self.cell(i), i == self.current
            if mine or i == self._hover:
                p.fillRect(box, theme.select if mine else theme.high)
            if mine:
                theme.ring(p, QRectF(box), 0, theme.select_edge)
            color, room = theme.on_select if mine else theme.text, box.width() - 2 * pad
            if self.notes:
                font = theme.font(.95, 550, tabular=True)
                write(p, box.adjusted(0, 0, -pad, 0), self.notes[i], font, color if mine else theme.soft, RIGHT)
                room -= int(width_of(self.notes[i], font)) + pad
            size = min(1.1, in_rem(box.height()) * .86)
            write(p, box.adjusted(pad, 0, 0, 0), *squeeze(name, theme.font(round(size, 2), 700 if mine else 600), room), color)
        self.draw_ring(p)


class Chooser(Box):
    """All waveforms, by group. A click changes the sound at once so he hears it. The whole visit is one undo step."""

    def __init__(self, page: "SoundPage", parent: QWidget):
        super().__init__(parent)
        self.page, self.group, self.first, self.gesture, self.owner, self._seen = page, 0, (0, 0), None, None, None
        self.heading = Label(size=1.35, weight=700, parent=self)
        self.groups = Names(2, math.ceil(len(wave_groups()) / 2), self)
        self.groups.setAccessibleName("Waveform groups")
        self.waves = Names(7, 13, self)
        self.waves.setAccessibleName("Waveforms")
        self.back = Button("", on_click=self.give_up, parent=self)
        self.back.setToolTip("Esc")
        self.keep = Button("Keep it", on_click=self.close_, parent=self)
        self.keep.setToolTip("Enter")
        self.groups.chosen.connect(self.look_at)
        self.waves.chosen.connect(lambda i: page.pick_wave(self.group, i + 1, self.gesture))
        for names in (self.groups, self.waves):
            names.kept.connect(self.close_)
        self.hide()

    def begin(self) -> None:
        page = self.page
        self.first = page.raw(GROUP), page.raw(SAMPLE)
        self.group = min(self.first[0], len(wave_groups()) - 1)
        self.gesture, self.owner = object(), page.owner()
        self.heading.set_text(f"Waveform for Sound {page.bench.layer + 1}")
        self.back.setText(f"Back to {wave_name(*self.first)}")
        self.back.setAccessibleName(self.back.text())

    def look_at(self, group: int) -> None:
        self.group = group
        self.refresh()

    def refresh(self) -> None:
        group, sample = self.page.raw(GROUP), self.page.raw(SAMPLE)
        if (group, sample) != self._seen:
            self._seen = group, sample
            if group < len(wave_groups()):
                self.group = group              # follow him, also when he uses the row above or Undo
        names = wave_groups()
        self.groups.set(tuple(name for name, _ in names), self.group, tuple(str(len(waves)) for _, waves in names))
        waves = tuple(wave_name(self.group, i + 1) for i in range(len(names[self.group][1])))
        self.waves.set(waves, sample - 1 if group == self.group and sample <= len(waves) else -1)
        self.back.setEnabled((group, sample) != self.first)

    def give_up(self) -> None:
        self.page.pick_wave(*self.first, self.gesture, play=False)
        self.close_()

    def close_(self) -> None:
        self.page.open(self.page.before)        # the keys go to the window, so Space plays what he picked

    def arrange(self) -> None:
        end = self.wide - 1.2
        label_at(self.heading, 1.2, HEAD / 2, 20)
        center(self.keep, end, HEAD / 2, right=True)
        center(self.back, in_rem(self.keep.x() + theme.rim) - .5, HEAD / 2, right=True)
        high = self.high - HEAD - .9
        place(self.groups, 1.2, HEAD, 17, high)
        place(self.waves, 19.2, HEAD, end - 19.2, high)


# --- what is said when there is nothing to change

class Message(Box):
    """Why there is nothing to change here, and what he can do about it."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.title, self.text = Label(size=1.6, weight=700, parent=self), Label(size=1.15, color=theme.soft, parent=self)
        self.buttons = [Button("", parent=self) for _ in range(2)]
        self.do: tuple = ()
        self._said = None
        for i, button in enumerate(self.buttons):
            button.clicked.connect(lambda _=False, i=i: self.do[i][1]())

    def set(self, title: str, text: str, do: tuple[tuple[str, Callable], ...]) -> None:
        self.do = do
        said = title, text, tuple(name for name, _ in do)
        if said == self._said:
            return
        self._said = said
        self.title.set_text(title)
        self.text.set_text(text)
        for button, name in zip(self.buttons, (*said[2], "")):
            button.setText(name)
            button.setAccessibleName(name)
            button.setVisible(bool(name))
        self.arrange()

    def arrange(self) -> None:
        top = min(4.0, self.high * .2)
        label_at(self.title, 1.2, top, self.wide - 2.4)
        label_at(self.text, 1.2, top + 2, self.wide - 2.4)
        x = 1.2
        for button in self.buttons:
            center(button, x, top + 4.8)
            x = in_rem(button.geometry().right()) + .5


# --- the lower half

class Back(Button):
    """The way back to the graphs, with an arrow to the left, which the icons do not have."""
    rems = {**Button.rems, "arrow": 1.1}

    def sizeHint(self) -> QSize:
        return super().sizeHint() + QSize(self.px("arrow") + self.px("gap"), 0)

    def paint_words(self, p, color) -> None:
        body, arrow = self.body().translated(0, int(self.isDown())), self.px("arrow")
        p.save()
        p.translate(body.x() + self.px("pad") + arrow, body.y())
        p.scale(-1, 1)
        IconPainter.paint(p, "chevron", QRect(0, 0, arrow, body.height()), color)
        p.restore()
        x = self.px("pad") + arrow + self.px("gap")
        write(p, body.adjusted(x, 0, 0, 0), self.text(), theme.font(self.rems["size"], self.weight, tabular=True), color)


class Lower(Sheet):
    """One view at a time: the graphs, or a section with the rest of the settings, or the waveform chooser, or a message."""

    def __init__(self, page: "SoundPage"):
        super().__init__("high", light=True, parent=page)
        self.page, self.view, self.cuts = page, None, []
        self.filter = FilterPanel(page, self)
        self.envelopes = {env: EnvelopePanel(page, env, self) for env in ENVELOPES}
        self.lists = {name: Lines(page, name, self) for name in LISTS}
        self.mods, self.tracking = Mods(page, self), Tracking(page, self)
        self.chooser, self.message = Chooser(page, self), Message(self)
        self.back = Back(GRAPHS, on_click=lambda: page.open(GRAPHS), parent=self).fit(height=1.95)
        self.back.setAccessibleName(f"Back to {GRAPHS.lower()}")
        env, lists = self.envelopes, self.lists
        self.views = {      # what is in each view, and how the width is shared
            GRAPHS: ((self.filter, 1.6), (env["Filter"], 1), (env["Amp"], 1)),
            FILTER: ((self.filter, 1.6), (lists[FILTER], 2)),
            **{ENVELOPES[e]: ((env[e], 1.6), (lists[ENVELOPES[e]], 2)) for e in ENVELOPES},
            WOBBLE: tuple((lists[f"{e} LFO"], 1) for e in ("Pitch", "Filter", "Amp")),
            MODULATION: ((self.mods, 2.42), (self.tracking, 1)),
            **{name: ((lists[name], 1),) for name in (PITCH, GLIDE, KEYS)},
            "chooser": ((self.chooser, 1),),
            "message": ((self.message, 1),),
        }
        for part in self.children():
            if isinstance(part, QWidget):
                part.hide()

    def show_view(self, view: str) -> None:
        if view == self.view:
            return
        keys = QApplication.focusWidget()
        if keys and self.isAncestorOf(keys):
            self.window().setFocus()            # or Qt hands them to the next button, and Space presses that
        self.view = view
        shown_ = [part for part, _ in self.views[view]]
        for part in {part for parts in self.views.values() for part, _ in parts}:
            part.setVisible(part in shown_)
        for panel, name in ((self.filter, FILTER), *((self.envelopes[env], name) for env, name in ENVELOPES.items())):
            panel.more.setVisible(view != name)
        self.back.setVisible(view in LISTS or view in SECTIONS)
        self.back.raise_()
        self.arrange()
        self.update()

    def refresh(self) -> None:
        if self.view != "message":
            for part, _ in self.views[self.view]:
                part.refresh()

    def arrange(self) -> None:
        if self.view is None:
            return
        parts, total, x = self.views[self.view], sum(share for _, share in self.views[self.view]), 0.0
        self.cuts = []
        for part, share in parts:
            left, x = round(x), x + self.width() * share / total
            part.setGeometry(left, 0, round(x) - left, self.height())
            if left:
                self.cuts.append(left)
        center(self.back, self.wide - 1.2, HEAD / 2, right=True)

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        for x in self.cuts:
            p.fillRect(x, 0, theme.thin(.05), self.height(), theme.line)


class SectionButton(Press):
    """Opens a section in the place of the graphs, and closes it again."""

    def __init__(self, name: str, parent: QWidget):
        super().__init__(name, parent)
        self.setCheckable(True)

    def paintEvent(self, e):
        p, px, box, open_ = QPainter(self), theme.px, self.rect(), self.isChecked()
        if open_ or self.underMouse():
            theme.brushed(p, box, theme.high if open_ else theme.ground)
        if open_:
            p.fillRect(0, 0, box.width(), px(.2), theme.select_edge)
        size = px(1.38)
        IconPainter.paint(p, "chevron_down" if open_ else "chevron", QRect(px(1.2), 0, size, box.height()), theme.text)
        left = px(1.2) + size + px(.6)
        text, font = squeeze(self.text(), theme.font(1.15, 700 if open_ else 600), box.width() - left - px(.4))
        write(p, QRectF(left, 0, box.width() - left, box.height()), text, font, theme.text)
        if self.ring and self.hasFocus():
            theme.ring(p, QRectF(box).adjusted(3, 3, -3, -3))


class MoreRow(Sheet):
    def __init__(self, page: "SoundPage"):
        super().__init__("low", edges="top", parent=page)
        self.page = page
        self.buttons = {name: SectionButton(name, self) for name in SECTIONS}
        for name, button in self.buttons.items():
            button.clicked.connect(lambda _=False, name=name: page.open(GRAPHS if page.view == name else name))

    def refresh(self) -> None:
        for name, button in self.buttons.items():
            button.setChecked(name == self.page.view)

    def arrange(self) -> None:
        for i, button in enumerate(self.buttons.values()):
            left, right = (self.width() * n // len(self.buttons) for n in (i, i + 1))
            button.setGeometry(left + (theme.thin(.05) if i else 0), theme.px(.1), right - left, self.height() - theme.px(.1))

    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        for button in list(self.buttons.values())[1:]:
            p.fillRect(button.x() - theme.thin(.05), theme.px(.1), theme.thin(.05), self.height(), theme.line)


# --- the page

class Since:
    """Which change he made last."""

    def __init__(self):
        self._seen: dict[tuple, tuple] = {}         # each change, and when it became what it is
        self._clock = 0

    def newest_first(self, changes: list[Change]) -> list[Change]:
        """All of them, the one he made last first. Those that came together keep their order."""
        self._clock += 1
        before, self._seen = self._seen, {}
        for ch in changes:
            name, said = (ch.uid, ch.layer, ch.key, ch.what), (ch.old, ch.new)
            old = before.get(name)
            self._seen[name] = old if old and old[0] == said else (said, self._clock)
        return sorted(changes, key=lambda ch: -self._seen[ch.uid, ch.layer, ch.key, ch.what][1])


class SoundPage(Panel):
    def __init__(self, bench, window):
        super().__init__(parent=window)
        self.bench, self.window_ = bench, window
        self.view = self.before = GRAPHS        # the section that is open, and the one before the waveform chooser
        self.lines: dict[str, Line] = {}
        self.changes: tuple[list[Change], list[Change]] = [], []
        self._since, self._project, self._shape, self._ends = Since(), None, None, (None, 0, 127)
        self.side, self.title = Side(self), Title(self)
        self.everything = ChangesPanel("Changed since the last save", self)
        self.everything.put_back.connect(lambda: bench.project.revert_all())
        self.everything.hide()
        self.layers, self.band, self.lower, self.more = Layers(self), Band(self), Lower(self), MoreRow(self)

    # what the controls are made with

    @staticmethod
    def full_name(env: str) -> str:
        return ENVELOPES[env]

    def follow(self, control, key: str, layer: int | None = None):
        """Tie a control to a setting of one layer, or of whichever is selected."""
        control.setAccessibleName(words.label(0, key) if layer is None else f"Sound {layer + 1} {words.label(0, key).lower()}")
        control.setToolTip(help_for(key))
        control.changed.connect(lambda raw, gesture: self.put(key, raw, gesture, layer))
        return control

    def number(self, key: str, parent: QWidget, layer: int | None = None, kind: type = NumberBox) -> NumberBox:
        top = words.field(0, key)["max"]
        return self.follow(kind(0, lambda raw: words.text(0, key, raw), lambda typed: words.parse(0, key, typed), 0, top, parent=parent),
                           key, layer)

    def controls(self, key: str, parent: QWidget, layer: int | None = None) -> tuple:
        """What fits the setting: a slider with its number, a list of names, or a switch."""
        field = words.field(0, key)
        named = (words.NAMES.get(key) or field["labels"]) if field["labels"] != "note" else None
        text = lambda raw: words.text(0, key, raw)
        if field["labels"] == ["Off", "On"]:
            gate = {"Gate": "Gate", "Quantize": "Gate or steps"}.get(key.split("/")[-1])
            return self.follow(Flip((lambda on: gate) if gate else text, lambda on: text(on).lower(), parent=parent), key, layer),
        if key == "Level/Effect Bus" or named and key != "Level/Pan":
            return self.follow(Choice(text, field["max"], parent), key, layer),
        middle = 3 if key == "Level/Pan" else -field["offset"] if field["offset"] < 0 else None
        ticks = 7 if key == "Level/Pan" else 1 if middle else 0
        slider = self.follow(Slider(0, field["max"], 0, bipolar=middle is not None, ticks=ticks, parent=parent), key, layer)
        number = self.number(key, parent, layer, Value)
        slider.home = number.home = middle
        return slider, number

    # what he is working on

    def raw(self, key: str, layer: int | None = None) -> int:
        return self.bench.part.get(key, self.bench.layer if layer is None else layer)

    def was(self, key: str, layer: int | None = None) -> int | None:
        return self.bench.project.was(self.bench.selected, key, self.bench.layer if layer is None else layer)

    def old_wave(self, layer: int) -> str | None:
        """The waveform at the last save, if it was another one."""
        group, sample = self.was(GROUP, layer), self.was(SAMPLE, layer)
        if group is None and sample is None:
            return None
        group = self.raw(GROUP, layer) if group is None else group
        return wave_name(group, self.raw(SAMPLE, layer) if sample is None else sample)

    def playing(self) -> list[int]:
        """The layers that sound and are not drum kits."""
        part = self.bench.part
        return [n for n in range(4) if part.get(ENABLE, n) and not part.get(KIND, n)]

    def owner(self) -> tuple:
        """Whose settings are on the page."""
        part = self.bench.part
        return self.bench.project, part and part.uid, self.bench.layer

    def take(self, saved: bool) -> tuple[tuple[str, ...], int | None, object]:
        """For the two versions: what to say about the selected layer, longest first, its cutoff, and its color."""
        bench, layer, now = self.bench, self.bench.layer, self.bench.part
        color, name = theme.layers[layer], f"Sound {layer + 1}"
        there = bench.project.saved.parts[bench.selected]
        if now is None:
            return (there.name if saved and there else "Empty",), None, color
        if saved and (there is None or there.uid != now.uid):       # another sound was in this part, and that is what he hears
            return (there.name if there else f"Part {bench.selected + 1} was empty",), None, color
        part = there if saved else now
        cutoff = part.get(CUTOFF, layer) if part.get(ENABLE, layer) and not part.get(KIND, layer) else None
        here = [ch for ch in self.changes[0] if ch.layer == layer or ch.what == "Sound"]
        if here:
            ch = here[0]
            raw = ch.old if saved else ch.new
            if ch.what == "Sound":
                return (raw,), cutoff, color
            what, count = "cutoff" if ch.key == CUTOFF else ch.what[0].lower() + ch.what[1:], len(here)
            said = f"is {raw.lower()}" if ch.key == ENABLE else f"{what}: {raw}" if what[-1].isdigit() else f"{what} {raw}"
            upper = said[0].upper() + said[1:]
            if count == 1:
                return (f"{name} {said}", upper), cutoff, color
            return (f"{name} {said} and {count - 1} more", f"{upper} and {count - 1} more",
                    f"Before the {count} changes" if saved else f"With {count} changes"), cutoff, color
        if saved:
            return (f"{name} is the same",), cutoff, color
        plain = "is a drum kit" if part.get(KIND, layer) else "is off" if cutoff is None else f"cutoff {cutoff}"
        return (f"{name} {plain}",), cutoff, color

    # what he does

    def put(self, key: str, raw: int, gesture: object, layer: int | None = None) -> None:
        """Change a setting. Touching a layer is also working on it."""
        layer = self.bench.layer if layer is None else layer
        self.choose_layer(layer)
        part = self.bench.part
        gesture = gesture, part and part.uid, layer         # the same hand on another part is another step
        if part and key in (LOW, HIGH):
            return self._put_end(key, raw, gesture, layer)
        self._set(key, raw, gesture, layer)

    def _set(self, key: str, raw: int, gesture: object, layer: int) -> None:
        try:
            self.bench.project.set(self.bench.selected, key, raw, layer, gesture)
        except (ProjectError, IndexError) as e:
            self.bench.said.emit(str(e))
            self.refresh()

    def _put_end(self, key: str, raw: int, gesture: object, layer: int) -> None:
        """An end of the key range that is pulled past the other takes it along, and lets it go again on the way back."""
        if self._ends[0] != gesture:
            self._ends = gesture, self.raw(LOW, layer), self.raw(HIGH, layer)
        _, low, high = self._ends
        self._set(key, raw, gesture, layer)
        self._set(*((HIGH, max(high, raw)) if key == LOW else (LOW, min(low, raw))), gesture, layer)

    def pick_wave(self, group: int, sample: int, gesture: object, play: bool = True) -> None:
        """Another waveform for the selected layer, heard at once. The group goes first: the QS7 checks a number against its group."""
        if not self.lower.chooser.isHidden():
            gesture = self.lower.chooser.gesture
        part, layer = self.bench.part, self.bench.layer
        try:
            self.bench.project.set_wave(self.bench.selected, layer, group, sample, (gesture, part and part.uid, layer))
        except (ProjectError, IndexError) as e:
            self.bench.said.emit(str(e))
        if play:
            self.bench.session.quiet()
            self.bench.play_part(layer)

    def choose_layer(self, layer: int) -> None:
        if layer != self.bench.layer:
            finish_typing()                     # what is half typed belongs to the layer it was typed for
            self.bench.select(self.bench.selected, layer)
            keys = QApplication.focusWidget()
            if keys and any(column.isAncestorOf(keys) for i, column in enumerate(self.layers.columns) if i != layer):
                self.window().setFocus()        # or the arrows go on changing the layer he left

    def choose_waveform(self) -> None:
        if self.nothing_to_change(self.bench.part):
            return                              # the sound went away while the mouse was down
        self.lower.chooser.begin()
        if self.view != "chooser":
            self.before = self.view
        self.open("chooser")
        self.lower.chooser.waves.setFocus()

    def open(self, view: str) -> None:
        """Show the graphs, a section or the chooser in the lower half."""
        self.view = view
        self.refresh()

    def hear_saved(self, on: bool) -> None:
        self.bench.hear_saved(on)

    def revert(self, change: Change) -> None:
        try:
            self.bench.project.revert(change)
        except (ProjectError, IndexError) as e:
            self.bench.said.emit(str(e))

    def show_all(self) -> None:
        """The list of everything that changed, over the table, or away again."""
        self.everything.setVisible(self.everything.isHidden())
        if self.everything.isHidden():
            QApplication.instance().removeEventFilter(self)
        else:
            self.everything.raise_()
            QApplication.instance().installEventFilter(self)
        self.refresh()

    def enter(self) -> bool:
        """Enter from the window, when the keys are somewhere else. The waveform he picked stays."""
        if self.view != "chooser":
            return False
        self.lower.chooser.close_()
        return True

    def escape(self) -> bool:
        """Esc from the window, when the keys are somewhere else. Close what is open here, if anything is."""
        if not self.everything.isHidden():
            self.show_all()
        elif self.view == "chooser":
            self.lower.chooser.give_up()
        else:
            return False
        return True

    def eventFilter(self, part, e):
        """A click anywhere else closes the list."""
        if e.type() == QEvent.Type.MouseButtonPress and isinstance(part, QWidget) and not self.everything.isHidden():
            mine = self.everything, self.title.changed
            if part.window() is self.window() and not any(part is one or one.isAncestorOf(part) for one in mine):
                self.show_all()
        return False

    def event(self, e):
        # Esc belongs to the window, except while there is something here to close or a number half typed.
        if e.type() == QEvent.Type.ShortcutOverride and e.key() == Key.Key_Escape:
            typing = isinstance(QApplication.focusWidget(), QLineEdit) and QApplication.focusWidget().isModified()
            if typing or self.view == "chooser" or not self.everything.isHidden():
                e.accept()
                return True
        return super().event(e)

    def keyPressEvent(self, e):
        if not (e.key() == Key.Key_Escape and self.escape()):
            super().keyPressEvent(e)

    def hideEvent(self, e):
        if not vars(self):                      # Python is throwing it away
            return super().hideEvent(e)
        if not self.everything.isHidden():
            self.show_all()
        if self.view == "chooser":
            self.view = self.before             # what he picked stays
        super().hideEvent(e)

    # drawing

    def refresh(self) -> None:
        bench, part = self.bench, self.bench.part
        if bench.project is not self._project:
            self._project, self._since = bench.project, Since()
        everything = bench.project.changes()
        self.changes = [ch for ch in self._since.newest_first(everything) if ch.part == bench.selected], everything
        if self.view == "chooser" and (part is None or self.lower.chooser.owner != self.owner() or not self.raw(ENABLE)):
            self.view = self.before
        self.side.refresh()
        if not self.everything.isHidden():
            mine = [ch for ch in everything if ch.part == bench.selected]
            rows = mine + [ch for ch in everything if ch.part != bench.selected]
            self.everything.set_rows([(ch.where, ch.what, f"{ch.old} to {ch.new}", lambda ch=ch: self.revert(ch)) for ch in rows])
            if not rows:
                return self.show_all()
            self.place_list()
        self.title.refresh()
        said = self.nothing_to_change(part)
        for piece, there in ((self.layers, part is not None), (self.band, part is not None), (self.more, said is None)):
            if piece.isHidden() == there:
                piece.setVisible(there)
        if part:
            layer = self.layers.looks and [selected for _, selected in self.layers.looks].index(True)
            self.layers.refresh()
            self.band.refresh()
            if layer != bench.layer:
                self.band.update()              # its open side moves along
        if said:
            self.lower.message.set(*said)
        self.lower.show_view("message" if said else self.view)
        self.lower.refresh()
        self.more.refresh()
        if (part is None, said is None) != self._shape:
            self._shape = part is None, said is None
            self.arrange()

    def nothing_to_change(self, part: Used | None) -> tuple | None:
        bench, window = self.bench, self.window_
        at, layer = bench.selected, bench.layer
        if part is None:
            return ("Nothing plays here yet", "Pick a sound from the Library and it goes into this part.",
                    (("Choose a sound", lambda: window.choose_sound(at)),))
        if part.get(KIND, layer):
            return (f"Sound {layer + 1} is a drum kit", "The inside of a drum kit cannot be changed here, but you can still mix it and play it.",
                    (("Open the Mixer", lambda: window.go("Mixer")), ("Choose another sound", lambda: window.choose_sound(at))))
        if not part.get(ENABLE, layer):
            return (f"Sound {layer + 1} is off", "Its filter, envelopes and other settings are kept for when it is on.",
                    (("Turn it on", lambda: self.put(ENABLE, 1, object())),))
        return None

    def restyle(self) -> None:
        super().restyle()
        self.arrange()

    def resizeEvent(self, e):
        self.arrange()

    def arrange(self) -> None:
        px, wide, high = theme.px, self.width(), self.height()
        x = px(SIDE)
        self.side.setGeometry(0, 0, x, high)
        ys = [px(TITLE), px(TITLE + TABLE), px(TITLE + TABLE + BAND), high - (0 if self.more.isHidden() else px(MORE))]
        self.title.setGeometry(x, 0, wide - x, ys[0])
        self.layers.setGeometry(x, ys[0], wide - x, ys[1] - ys[0])
        self.band.setGeometry(x, ys[1], wide - x, ys[2] - ys[1])
        top = ys[0] if self.layers.isHidden() else ys[2]
        self.lower.setGeometry(x, top, wide - x, ys[3] - top)
        self.more.setGeometry(x, ys[3], wide - x, high - ys[3])
        self.place_list()

    def place_list(self) -> None:
        """The list of changes: under its button, as high as it needs."""
        frame, top = self.title.changed.geometry(), self.title.changed.geometry().bottom() + theme.px(.3)
        tall = min(theme.px(2.6 + 2.8 * len(self.changes[1]) + 3.8), self.height() - top - theme.px(.6))
        self.everything.setGeometry(self.title.x() + frame.x(), top, frame.width(), tall)

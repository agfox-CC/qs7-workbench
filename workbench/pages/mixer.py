"""The Mixer: 16 strips side by side, the part he is working on opened up below them, and what changed since the last save.

Tab goes along a row, from volume to volume. The heads of the strips are one stop, and the arrow keys go from strip to strip there.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QLineEdit, QWidget

from qs7 import words
from qs7.library import WAVES, wave_name
from qs7.project import GROUP, HIGH, LOW, SAMPLE, TYPE, Part as ProjectPart, ProjectError

from ..dialogs import menu, paragraph
from ..drag import carried_sound
from ..graphs import KeyStrip, MiniEnvelope
from ..theme import black, theme, white
from ..widgets import (Button, ChangesPanel, Fader, IconPainter, Label, Leaves, LeavesBox, NumberBox, Panel, Part, Press, Reason, Slider, Toggle,
                       shown, squeeze, width_of, write)

ON, VOLUME, PAN, SEND = "Level/Enable", "Level/Volume", "Level/Pan", "Level/Effect Level"
OCTAVE, HALF_STEPS = "Pitch/Octave", "Pitch/Semitone"
BY_COMPUTER, BY_KEYS = "Keyboard/MIDI/MIDI In", "Keyboard/MIDI/Keyboard"
LAYER_ON = "Voice/Sound Enable"
LAYER_ROWS = ("Level/Volume", "Filter/Frequency", "Pitch/Semitone")
STAGES = ("Attack", "Decay", "Sustain", "Release")
OWN, OWN_PAN = 100, 7           # an effect send and a pan that are left to the sound
CENTER = 3                      # the pan's number for the middle
OWN_TIP = {SEND: "The sound uses its own effect send. Move the slider or type a number to set one for this part.",
           PAN: "The sound uses its own pan. Move the slider or type a place to set one for this part."}
TIP = {SEND: "How much of this part goes to the effects", PAN: "Left or right. A double click puts it in the middle."}
Key, Middle, ToRight = Qt.Key, Qt.AlignmentFlag.AlignHCenter, Qt.AlignmentFlag.AlignRight
Left, Right = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton
WITH_KEYS = Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier


def place(widget: QWidget, x: int, y: int, wide: int, high: int) -> None:
    """Where the widget is drawn. The room for its shadow and its ring goes around that."""
    rim = theme.rim
    widget.setGeometry(x - rim, y - rim, wide + 2 * rim, high + 2 * rim)


def reach_words(now: ProjectPart, before: ProjectPart | None) -> tuple[str, str]:
    """The keys that play a part, and in what way that was different."""
    def ends(part):
        return part.get(LOW), part.get(HIGH)

    def between(low, high):
        return "all keys" if (low, high) == (0, 127) else f"{words.note(low)} to {words.note(high)}"
    a, was = ends(now), ends(before or now)
    if a == was:
        old = ""
    elif was == (0, 127) or a[0] != was[0] and a[1] != was[1]:
        old = f"was {between(*was)}"
    else:
        old = f"was from {words.note(was[0])}" if a[0] != was[0] else f"was to {words.note(was[1])}"
    text = between(*a)
    return text[0].upper() + text[1:], old


def pitch_words(now: ProjectPart, before: ProjectPart | None) -> tuple[str, bool]:
    """Octave and half steps together, and whether that differs from the last save. Empty: neither up nor down."""
    def steps(part):
        return sum(size * (part.get(key) + words.low(None, key)) for key, size in ((OCTAVE, 12), (HALF_STEPS, 1)))

    def signed(n):
        return f"{n:+}" if n else "0"
    a, was = steps(now), steps(before or now)
    if a % 12 == was % 12 == 0:
        text, old = f"octave {signed(a // 12)}", signed(was // 12)
    else:
        text, old = f"{signed(a)} half step{'' if abs(a) == 1 else 's'}", signed(was)
    return (f"{text} was {old}", True) if a != was else (text if a else "", False)


# --- the small controls in a strip

class Quiet(NumberBox):
    """The line over a small slider: its name, the number, and in amber what that was.
    The number looks like a box only while the mouse is on it or he types."""
    rems = dict(width=1.5, height=1.3, size=.98)
    short = ""                  # the name when there is not much room
    _over = False

    def _font(self) -> QFont:
        return theme.font(self.rems["size"], 700)

    def _small(self) -> QFont:
        font = theme.font(.86, 550)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -.02 * theme.rem)
        return font

    def _arrange(self) -> None:
        super()._arrange()
        px, body, small = theme.px, self.body(), self._small()
        line = body.adjusted(px(.14), 0, -px(.14), 0)
        number = math.ceil(width_of(shown(self.text()), self._font()))
        room = line.width() - number - px(.12)
        names = [self.label, self.short]
        if self.was is not None:
            old = f"was {shown(self.as_text(self.was))}"
            names = [f"{self.label} {old}", f"{self.short} {old}", old]
        name = next((n for n in names if width_of(n, small) * .88 <= room), names[-1])
        self._name = QRect(line.x(), body.y(), room, body.height()), name
        self._line = line
        wide = max(self.px("width"), number + px(.35))
        self._box = QRect(line.right() + 1 + px(.1) - wide, body.y(), wide, body.height())
        self.setTextMargins(self._box.x(), body.y(), self.width() - line.right() - 3, self.height() - body.bottom() - 1)
        self.setAlignment(ToRight)

    def paintEvent(self, e):
        p, amber, typing = QPainter(self), self.was is not None, self.hasFocus()
        if amber:
            theme.amber(p, self.body(), .2)
        place, name = self._name
        write(p, place, *squeeze(name, self._small(), place.width()), theme.on_changed if amber else theme.soft)
        if typing or self._over:
            theme.number_box(p, self._box, amber)
        if typing:
            p.end()
            QLineEdit.paintEvent(self, e)
            p = QPainter(self)
        else:
            number = squeeze(shown(self.text()), self._font(), self._line.width())
            write(p, self._line, *number, theme.on_changed if amber else theme.text, ToRight)
        if typing and self.ring:
            theme.ring(p, self._box.adjusted(-1, -1, 1, 1))

    # beside the number it is only a word on the strip

    def _hover(self, over: bool) -> None:
        if over != self._over:
            self._over = over
            self.setCursor(Qt.CursorShape.IBeamCursor if over else Qt.CursorShape.ArrowCursor)
            self.update()

    def mouseMoveEvent(self, e):
        self._hover(e.position().x() >= self._box.x())
        super().mouseMoveEvent(e)

    def enterEvent(self, e):
        super().enterEvent(e)
        self._hover(e.position().x() >= self._box.x())

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self._hover(False)

    def mousePressEvent(self, e):
        if e.position().x() < self._box.x():
            e.ignore()
        else:
            super().mousePressEvent(e)


class OwnBox(LeavesBox, Quiet):
    """Effect send or pan. Shows "own" when the part leaves it to its sound."""

    def __init__(self, key: str, value: int, high: int, name: str, parent: QWidget):
        super().__init__(value, lambda raw: "own" if raw == high + 1 else words.text(None, key, raw),
                         lambda typed: words.parse(None, key, typed), 0, high, name, parent)
        self.key = key
        self.show_value()

    key = slider = None

    def show_value(self) -> None:
        super().show_value()
        if self.key:
            self.setAccessibleDescription(words.text(None, self.key, self.value))
            self.setToolTip(OWN_TIP[self.key] if self.value == self.high + 1 else "")

    def focusNextPrevChild(self, forward: bool) -> bool:
        if not forward:                         # its own slider is just before it, and back is the strip before
            self.slider.setFocus(Reason.BacktabFocusReason)
        return super().focusNextPrevChild(forward)


class SendBox(OwnBox):
    short = "Send"


class PanBox(OwnBox):
    rems = dict(width=3.1, height=1.3, size=.98)
    short, away = "Pan", CENTER


class Small(Slider):
    """A small slider that says its value in words to a screen reader."""

    def __init__(self, key: str, low: int, high: int, parent: QWidget, **more):
        super().__init__(low, high, low, small=True, parent=parent, **more)
        self.key = key
        self.show_value()

    def show_value(self) -> None:
        super().show_value()
        self.setAccessibleDescription(words.text(None, self.key, self.value))


class OwnSlider(Leaves, Small):
    def show_value(self) -> None:
        super().show_value()
        self.setToolTip(OWN_TIP[self.key] if self.value > self.high else TIP[self.key])


class Reach(Part, QWidget):
    """Which keys play the part, with what that was. Or, when that is as saved, how far the part is tuned up or down."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.first = self.second = ""
        self.keys_changed = self.pitch_changed = False

    @property
    def amber(self) -> bool:
        return self.keys_changed or self.pitch_changed

    def set(self, part: ProjectPart, before: ProjectPart | None) -> None:
        (first, old), (pitch, pitch_changed) = reach_words(part, before), pitch_words(part, before)
        new = first, old or pitch, bool(old), pitch_changed and not old
        if new != (self.first, self.second, self.keys_changed, self.pitch_changed):
            self.first, self.second, self.keys_changed, self.pitch_changed = new
            self.update()
        said = ", ".join(filter(None, (first, old, pitch)))
        self.setAccessibleName(f"Keys: {said}")
        self.setToolTip(said if old and pitch else "")

    def paintEvent(self, e):
        p, px = QPainter(self), theme.px
        pad, half = px(.14), px(.08) + px(1.1)
        first, second = QRect(0, 0, self.width(), half), QRect(0, half, self.width(), self.height() - half)
        if self.amber:
            theme.amber(p, self.rect() if self.keys_changed else second, .2)
        for box, text, font, amber, quiet in (
                (first.adjusted(pad, px(.08), 0, 0), self.first, theme.font(1, 600), self.keys_changed, False),
                (second.adjusted(pad, 0, 0, -px(.08)), self.second, theme.font(.92, 550), self.amber, True)):
            text, font = squeeze(shown(text), font, self.width() - 2 * pad)
            write(p, box, text, font, theme.on_changed if amber else theme.soft if quiet else theme.text)


class Dots(Part, QWidget):
    """Where the keys are when he is on a strip. The mouse belongs to the head, which can be dragged anywhere."""

    def __init__(self, head: "Head"):
        super().__init__(head)
        self.head = head
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setToolTip("Drag to move this part. By key: Ctrl with the left or right arrow.")

    def keyPressEvent(self, e):
        if not self.head.arrow(e, moves=True):
            super().keyPressEvent(e)

    def paintEvent(self, e):
        p, body, strip = QPainter(self), self.body(), self.head.strip
        if self.underMouse():
            p.fillRect(body, theme.select_high if strip.selected else theme.ground)
        if strip.selected:
            theme.ring(p, QRectF(body), .2, theme.on_select)
        size = theme.px(1.32)
        box = QRect(0, 0, size, size)
        box.moveCenter(body.center())
        IconPainter.paint(p, "grip", box, theme.on_select if strip.selected else theme.soft)
        self.draw_ring(p)


class Add(Button):
    """The button on an empty strip."""

    def __init__(self, head: "Head"):
        super().__init__("Add", "plus", parent=head)
        self.head = head

    def paint_face(self, p) -> None:
        theme.raised(p, self.body(), theme.high if self.underMouse() else theme.ground, self.isDown())

    def keyPressEvent(self, e):
        if e.key() == Key.Key_Space and not self.ring:
            e.ignore()                          # a click on the strip put the keys here, not he
        elif not self.head.arrow(e, moves=False):
            super().keyPressEvent(e)


# --- a strip

class Head(Panel):
    """Number, dots, name and where the sound came from. A click selects, a drag moves the part."""

    def __init__(self, strip: "Strip"):
        super().__init__(parent=strip)
        self.strip = strip
        self.tag = self.was_on = ""         # "Off" or "Silent" beside the number, and in amber what On was
        self._from: QPoint | None = None    # where the mouse took hold
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        number = strip.index + 1
        self.number = Label(str(number), 1.3, 600, theme.soft, parent=self)
        self.name = Label(size=1, weight=750, spacing=-.026, parent=self)
        self.bank, self.program = (Label(size=.92, tabular=False, parent=self) for _ in range(2))
        self.grip, self.add = Dots(self), Add(self)
        self.add.setAccessibleName(f"Add a sound to part {number}")
        self.add.clicked.connect(lambda: strip.page.window_.choose_sound(strip.index))
        self.swapped = False

    def show_part(self, part: ProjectPart | None, before: ProjectPart | None) -> None:
        strip = self.strip
        blue, bright = strip.selected, theme.on_select if strip.selected else theme.text
        quiet = theme.on_select if blue else theme.soft
        self.tag = "" if not strip.silent else "Silent" if part.on else "Off"
        self.was_on = "" if not before or before.on == part.on else "was on" if before.on else "was off"
        self.swapped = bool(before and before.place != part.place)
        if part:
            bank, number = part.origin.split(" program ")
            self.name.set_text(part.name)
            self.bank.set_text(f"{bank}, {number}" if self.swapped else bank)
            self.program.set_text(self._old(part, before) if self.swapped else f"program {number}")
        self.setCursor(Qt.CursorShape.OpenHandCursor if part else Qt.CursorShape.ArrowCursor)
        self.number.color = quiet
        self.name.color = theme.soft if strip.silent and not blue else bright
        self.bank.color, self.program.color = quiet, theme.on_changed if self.swapped else quiet
        self.arrange()

    @staticmethod
    def _old(part: ProjectPart, before: ProjectPart) -> str:
        return f"was {before.name if before.name != part.name else before.origin.replace(' program', '')}"

    def restyle(self) -> None:
        super().restyle()
        self.arrange()

    def resizeEvent(self, e):
        self.arrange()

    def arrange(self) -> None:
        px, wide = theme.px, self.width() - theme.thin(.05)
        pad = px(.34)
        self.number.setGeometry(pad, px(.35), math.ceil(width_of(self.number.text, theme.font(1.3, 600, tabular=True))) + 1, px(1.75))
        place(self.grip, wide - px(.3) - px(1.75), px(.35), px(1.75), px(1.75))
        place(self.add, pad, px(2.6), wide - 2 * pad, px(2.1))
        size = min(1.4, .168 * self.width() / theme.rem)            # so that the widest name of the QS7 fits a strip
        if size != self.name.rems["size"]:
            self.name.fit(size=size)
        self.name.setGeometry(pad, px(2.1), wide - pad, px(1.6))
        self.bank.setGeometry(pad, px(3.7), wide - 2 * pad - (self._chip().width() + px(.15) if self.was_on else 0), px(1.12))
        self.program.setGeometry(pad, px(4.82), wide - 2 * pad, px(1.12))
        self.update()

    def _chip(self) -> QRect:
        """The amber behind "was on", at the right of the bank's line."""
        wide = math.ceil(width_of(self.was_on, theme.font(.8, 550))) + 2 * theme.px(.14)
        return QRect(self.width() - theme.thin(.05) - theme.px(.2) - wide, theme.px(3.74), wide, theme.px(1.06))

    def paintEvent(self, e):
        strip, px, thin = self.strip, theme.px, theme.thin(.05)
        hover = self.underMouse() and strip.part
        self.base = ("select_high" if hover else "select") if strip.selected else "high" if hover else strip.base
        self.soft = strip.selected
        super().paintEvent(e)
        p, wide = QPainter(self), self.width()
        p.fillRect(0, self.height() - thin, wide, thin, theme.select_edge if strip.selected else theme.line)
        strip.paint_edge(p, self.rect())
        if self.swapped:
            theme.amber(p, QRectF(px(.2), px(4.82), wide - thin - 2 * px(.2), px(1.14)))
        if self.was_on:
            theme.amber(p, self._chip())
            write(p, self._chip(), self.was_on, theme.font(.8, 550), theme.on_changed, Middle)
        if self.tag:
            left = self.number.geometry().right() + px(.25)
            box = QRect(left, px(.35), self.grip.x() + theme.rim - px(.08) - left, px(1.75))
            write(p, box, *squeeze(self.tag, theme.font(.92, 650), box.width()), theme.on_select if strip.selected else theme.text)

    # keys

    def arrow(self, e, moves: bool) -> bool:
        """The left and right arrows go to the next strip, with Ctrl they take the part along."""
        way = {Key.Key_Left: -1, Key.Key_Right: 1}.get(e.key())
        if way is None:
            return False
        page, there = self.strip.page, self.strip.index + way
        if 0 <= there < 16:
            if not e.modifiers() & WITH_KEYS:
                page.select(there, Reason.TabFocusReason)
            elif moves and e.modifiers() & WITH_KEYS == Qt.KeyboardModifier.ControlModifier:
                page.move_part(self.strip.index, there, Reason.TabFocusReason)
        return True

    # the mouse

    def mousePressEvent(self, e):
        self.strip.mousePressEvent(e)
        if e.button() == Left and self.strip.part:
            self._from = e.position().toPoint()

    def mouseMoveEvent(self, e):
        page, at = self.strip.page, e.position().toPoint()
        if self._from is None:
            return
        if not e.buttons() & Left:
            self._from = None
            page.drop_part(None)
        elif page.carried is not None or (at - self._from).manhattanLength() >= QApplication.startDragDistance():
            page.carry(self.strip.index, self._from, self.mapTo(page, at))

    def mouseReleaseEvent(self, e):
        if e.button() == Left and self._from is not None:
            self.strip.page.drop_part(self.mapTo(self.strip.page, e.position().toPoint()))
            self._from = None

    def let_go(self) -> None:
        """The move is over, whatever the mouse still does."""
        self._from = None
        self.setCursor(Qt.CursorShape.OpenHandCursor if self.strip.part else Qt.CursorShape.ArrowCursor)


class Hush(QWidget):
    """Dims what moves in a strip that can not be heard. The words and numbers stay as clear as they were."""

    def __init__(self, strip: "Strip"):
        super().__init__(strip)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def paintEvent(self, e):
        p, strip, dim = QPainter(self), self.parentWidget(), QColor(theme.low)
        dim.setAlphaF(.62)
        for part in (strip.span, strip.send_slider, strip.pan_slider):
            p.fillRect(part.geometry(), dim)
        box = strip.fader.geometry()
        scale = box.width() // 2 - theme.px(1.4)
        p.fillRect(box.adjusted(scale, 0, 0, 0), dim)
        dim.setAlphaF(.3)
        p.fillRect(QRect(box.x(), box.y(), scale, box.height()), dim)


class Strip(Panel):
    """One part. Changes go to the page, and show_part() draws what the project then holds."""

    def __init__(self, page: "MixerPage", index: int):
        super().__init__(parent=page)
        self.page, self.index = page, index
        self.part: ProjectPart | None = None
        self.selected = self.silent = False
        self._shown: tuple | None = None
        top = words.field(None, VOLUME)["max"]
        self.head = Head(self)
        self.span, self.reach = KeyStrip(0, 127, self), Reach(self)
        self.send, self.send_slider = SendBox(SEND, OWN, 99, "Effect send", self), OwnSlider(SEND, 0, 99, self)
        self.pan, self.pan_slider = PanBox(PAN, CENTER, 6, "Pan", self), OwnSlider(PAN, 0, 6, self, bipolar=True, ticks=7)
        self.send.slider, self.pan.slider = self.send_slider, self.pan_slider
        self.pan.home = self.pan_slider.home = self.pan_slider.away = CENTER
        self.fader = Fader(0, top, 0, self)
        self.volume = NumberBox(0, lambda raw: words.text(None, VOLUME, raw), lambda typed: words.parse(None, VOLUME, typed), 0, top, "Volume", self).fit(width=2.2, height=1.95, size=1.4)
        self.on, self.solo = Toggle("On", parent=self), Toggle("Solo", parent=self)
        self.solo.setToolTip("Hear only the parts on Solo. The project stays as it is.")
        self.hush = Hush(self)
        self.pairs = ((SEND, self.send, self.send_slider), (PAN, self.pan, self.pan_slider), (VOLUME, self.volume, self.fader))
        for key, *both in self.pairs:
            for control in both:
                control.changed.connect(lambda raw, gesture, key=key: page.edit(self.index, key, raw, gesture))
        self.on.changed.connect(lambda on, gesture: page.edit(self.index, ON, on, gesture))
        self.solo.changed.connect(lambda *_: page.toggle_solo(self.index))
        for button in (self.on, self.solo):
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)      # after a click, Space still plays the part
        for box in (self.send, self.pan):
            box.setFocusPolicy(Qt.FocusPolicy.ClickFocus)       # by key the slider is enough, a number can be typed on it
        self.controls = (self.span, self.reach, self.send, self.send_slider, self.pan, self.pan_slider, self.volume, self.on, self.solo)

    @property
    def handle(self) -> QWidget:
        """What has the keys when he is on this strip."""
        return self.head.grip if self.part else self.head.add

    def show_part(self, part: ProjectPart | None, before: ProjectPart | None, selected: bool, silent: bool, solo: bool) -> None:
        """before: the same part as last saved, or None if it is new."""
        new = part, before, selected, silent, solo
        if self._shown is not None and all(a is b for a, b in zip(new, self._shown)):
            return
        first, named = self._shown is None, not self._shown or not self.part or not part or part.name != self.part.name
        swapped = first or bool(part) != bool(self.part)
        self._shown, self.part, self.selected, self.silent = new, part, selected, silent
        self.base = "low" if silent or not part else "high" if selected else "ground"
        if swapped:
            self._swap()
        for handle in (self.head.grip, self.head.add):
            handle.setFocusPolicy(Qt.FocusPolicy.TabFocus if selected else Qt.FocusPolicy.NoFocus)
        self.fader.selected = self.send_slider.selected = self.pan_slider.selected = selected
        self.head.show_part(part, before)
        self.hush.setVisible(silent)
        if part:
            for key, *both in self.pairs:
                raw = part.get(key)
                was = before.get(key) if before else raw
                for control in both:
                    control.set_value(raw)
                    control.was = None if was == raw else was
            wide = 2.2 if self.volume.value < 100 else 2.5          # a stored number above the top has three figures
            if wide != self.volume.rems["width"]:
                self.volume.fit(width=wide)
            self.on.set_value(part.on)
            self.solo.set_value(solo)
            ends = part.get(LOW), part.get(HIGH)
            if ends != (self.span.low, self.span.high):
                self.span.set_range(*ends)
            self.reach.set(part, before)
            if named:
                self._name(f"Part {self.index + 1} {part.name}")
        self.update()

    def _swap(self) -> None:
        """From empty to used, or the other way. The keys stay on this strip if they were on it."""
        at = QApplication.focusWidget()
        mine = at is not None and self.isAncestorOf(at)
        ring = getattr(at, "ring", False)
        self.handle.show()
        self.fader.setEnabled(bool(self.part))
        if mine:
            self.handle.setFocus(Reason.TabFocusReason if ring else Reason.OtherFocusReason)
        for one in (self.head.grip, self.head.name, self.head.bank, self.head.program, *self.controls):
            one.setVisible(bool(self.part))
        self.head.add.setVisible(not self.part)

    def _name(self, name: str) -> None:
        self.head.grip.setAccessibleName(name)
        for (_, *both), what in zip(self.pairs, ("effect send", "pan", "volume")):
            for control in both:
                control.setAccessibleName(f"{name}, {what}")
        self.on.setAccessibleName(f"{name}, on")
        self.solo.setAccessibleName(f"{name}, solo")

    # where everything goes

    def restyle(self) -> None:
        super().restyle()
        self.arrange()

    def resizeEvent(self, e):
        self.arrange()

    def arrange(self) -> None:
        px, high, wide = theme.px, self.height(), self.width() - theme.thin(.05)
        pad, edge = px(.34), px(.2)
        self.head.setGeometry(0, 0, self.width(), px(6.3))
        place(self.span, pad, px(6.85), wide - 2 * pad, px(.7))
        self.reach.setGeometry(edge, px(7.77), wide - 2 * edge, px(2.31))
        for box, slider, y in ((self.send, self.send_slider, 10.25), (self.pan, self.pan_slider, 12.95)):
            place(box, edge, px(y), wide - 2 * edge, px(1.3))
            inset, tall = slider.inset, slider.sizeHint().height()
            top = max(px(y + 1.8) - tall // 2, box.geometry().bottom() + 1 - 2 * theme.rim)       # never over the number
            slider.setGeometry(px(.64) - inset, top, wide - 2 * px(.64) + 2 * inset, tall)
        side = px(.3)
        place(self.fader, side, px(16), wide - 2 * side, high - px(5.65) - px(16))
        place(self.volume, edge, high - px(5.45), wide - 2 * edge, px(2.7))
        half = (wide - 2 * pad - side) // 2
        place(self.on, pad, high - px(2.4), half, px(2.05))
        place(self.solo, wide - pad - half, high - px(2.4), half, px(2.05))
        self.hush.setGeometry(self.rect())
        self.hush.raise_()

    def paint_edge(self, p: QPainter, box: QRect) -> None:
        """The line between two strips, or the blue frame. box: the strip or its head."""
        wide, high, thin = box.width(), self.height(), theme.thin(.05)
        if not self.selected:
            if self.index < 15:
                p.fillRect(wide - thin, 0, thin, box.height(), theme.line)
            return
        line = theme.thin(.16)
        for x, y, w, h in ((0, 0, wide, line), (0, high - line, wide, line), (0, 0, line, high), (wide - line, 0, line, high)):
            p.fillRect(x, y, w, h, theme.select_edge)

    def paintEvent(self, e):
        super().paintEvent(e)
        self.paint_edge(QPainter(self), self.rect())

    # the strip itself

    def mousePressEvent(self, e):
        if e.button() in (Left, Right):
            self.page.select(self.index, Reason.MouseFocusReason)
        else:
            super().mousePressEvent(e)

    def contextMenuEvent(self, e):
        if self.page.carried is not None:
            self.page.drop_part(None)           # the right button calls a move off
        else:
            self.page.menu_for(self.index, e.globalPos())

    def keyPressEvent(self, e):
        """Numbers typed on a slider or a fader go into its box."""
        at = QApplication.focusWidget()
        box = next((box for _, box, slider in self.pairs if slider is at), None)
        if box and e.text().strip() and e.text().isprintable() and not e.modifiers() & WITH_KEYS:
            box.setFocus(Reason.ShortcutFocusReason)
            box.selectAll()
            box.keyPressEvent(e)
        else:
            super().keyPressEvent(e)


# --- what lies over the strips

class Over(Part, QWidget):
    """Something to look at that lets the mouse through."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()


class Ghost(Over):
    """The head of the strip he is carrying, under his mouse."""
    picture: QPixmap | None = None

    def paintEvent(self, e):
        p = QPainter(self)
        p.setOpacity(.94)
        p.drawPixmap(0, 0, self.picture)


class Mark(Over):
    """The strip where it will land, and what happens to the part that is there."""
    icon = word = name = ""
    plate = QRect()

    def set(self, strip: Strip, over: QRect, icon: str, word: str, name: str = "") -> None:
        """over: what hangs under the mouse. The words go below it, or above when there is no room, never behind it."""
        self.setGeometry(strip.geometry())
        self.icon, self.word, self.name = icon, word, name
        px, gap = theme.px, theme.px(.5)
        high = px(5.6 if name else 4.4)
        y = over.bottom() + gap if over.bottom() + 2 * gap + high <= self.height() else over.top() - gap - high
        self.plate = QRect(px(.4), max(gap, y), self.width() - 2 * px(.4), high)
        self.show()
        self.raise_()
        self.update()

    def paintEvent(self, e):
        p, px, box, line, plate = QPainter(self), theme.px, self.rect(), theme.thin(.2), self.plate
        p.fillRect(box, black(.4))
        for side in (QRect(0, 0, box.width(), line), QRect(0, box.height() - line, box.width(), line),
                     QRect(0, 0, line, box.height()), QRect(box.width() - line, 0, line, box.height())):
            p.fillRect(side, theme.text)
        theme.plate(p, plate)
        IconPainter.paint(p, self.icon, QRect(plate.x(), plate.y() + px(.6), plate.width(), px(1.7)), theme.text)
        for text, size, weight, y in ((self.word, 1.15, 700, 2.5), (self.name, 1, 550, 3.9)):
            line = QRect(plate.x(), plate.y() + px(y), plate.width(), px(1.3))
            write(p, line, *squeeze(text, theme.font(size, weight), plate.width() - px(.4)), theme.text, Middle)


class Tip(Over):
    """One sentence across the empty strips."""
    text = ""

    def paintEvent(self, e):
        p = QPainter(self)
        theme.brushed(p, self.rect(), theme.low)
        paragraph(p, self.text, theme.font(1.05, 550), theme.soft, 0, theme.px(.3), self.width() - theme.px(.6))


# --- the band below

class Who(Panel):
    """The part he is working on, in blue."""

    def __init__(self, page: "MixerPage", parent: QWidget):
        super().__init__("select", soft=True, parent=parent)
        self.page = page
        line = lambda size, weight=550, **more: Label(size=size, weight=weight, color=theme.on_select, parent=self, **more)
        self.title = line(2.1, 700, spacing=-.01)
        self.origin, self.first, self.second = (line(1.05, tabular=False) for _ in range(3))
        self.change = Button("Change sound", on_click=lambda: page.choose(), parent=self).fit(height=1.95, pad=.4, size=1)
        self.remove = Button("Remove", on_click=lambda: page.remove(page.bench.selected), parent=self).fit(height=1.95, pad=.4, size=1)
        self.open = Button("Open the sound", strong=True, on_click=self._open, parent=self)
        for button in (self.change, self.remove, self.open):
            button.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def _open(self) -> None:
        self.page.open_sound() if self.page.bench.part else self.page.choose()

    def show_part(self, number: int, part: ProjectPart | None) -> None:
        keys, computer = (part.get(BY_KEYS), part.get(BY_COMPUTER)) if part else (0, 0)
        self.title.set_text(part.name if part else f"Part {number}")
        self.origin.set_text(f"Part {number}, {part.origin}" if part else "This part is empty.")
        self.first.set_text("" if not part else "Played by QS7 keys" if keys else "Played by computer" if computer else "Nothing plays it")
        self.second.set_text("and computer" if keys and computer else "")
        for button in (self.change, self.remove):
            button.setVisible(bool(part))
        self.open.setText("Open the sound" if part else "Add a sound")
        self.open.setAccessibleName(self.open.text())
        self.arrange()

    def restyle(self) -> None:
        super().restyle()
        self.arrange()

    def resizeEvent(self, e):
        self.arrange()

    def arrange(self) -> None:
        px, high = theme.px, self.height()
        x, wide = px(1.2), self.width() - 2 * px(1.2)
        needs = width_of(self.title.text, theme.font(2.1, 700, tabular=True)) * 1.02
        size = max(1.1, min(2.1, 2.1 * wide / max(1, needs)))       # ten wide letters are still whole
        if size != self.title.rems["size"]:
            self.title.fit(size=size)
        self.title.setGeometry(x, px(.7), wide, px(2.2))
        for label, y in ((self.origin, 3.2), (self.first, 4.85), (self.second, 6.2)):
            label.setGeometry(x, px(y), wide, px(1.35))
        place(self.open, x, high - px(3.6), wide, px(2.6))
        gap = px(.35)
        change = min(self.change.sizeHint().width() - 2 * theme.rim, (wide - gap) * 6 // 10)
        y = high - px(3.6) - px(.45) - px(1.95)
        place(self.change, x, y, change, px(1.95))
        place(self.remove, x + change + gap, y, wide - change - gap, px(1.95))


class Layer(Press):
    """One of the four layers of the sound. A click opens it on the Sound page."""

    def __init__(self, page: "MixerPage", index: int, parent: QWidget):
        super().__init__("", parent)
        self.index, self.color = index, theme.layers[index]
        self.on, self.wave, self.note = False, "Off", ""
        self.wave_was = self.on_was = ""
        self.rows: list[tuple[str, str, str]] = []                  # what, the number, what it was
        self.envelopes = [MiniEnvelope(self.color, self) for _ in range(2)]
        self.clicked.connect(lambda: page.open_sound(index))

    def show_part(self, at: int, part: ProjectPart, project) -> None:
        get, was = (lambda key: part.get(key, self.index)), (lambda key: project.was(at, key, self.index))
        kit, title = bool(get(TYPE)), f"Sound {self.index + 1}"
        self.on = bool(get(LAYER_ON)) and (kit or bool(get(SAMPLE)))
        old = was(LAYER_ON)
        self.on_was = "" if old is None else "was on" if old else "was off"
        self.note = "" if not (self.on and kit) else \
            "Each key plays its own drum. What is inside a kit cannot be changed here."
        self.rows, self.wave, self.wave_was = [], "Off", ""
        if self.on and kit:
            self.wave = "Drum kit"
        elif self.on:
            group, wave = get(GROUP), get(SAMPLE)
            self.wave = wave_name(group, wave)
            if group < len(WAVES) and self.wave in WAVES[group][1]:
                self.wave += f" ({WAVES[group][0]})"
            if (old := was(SAMPLE)) is not None or was(GROUP) is not None:
                self.wave_was = f"was {wave_name(was(GROUP) if was(GROUP) is not None else group, wave if old is None else old)}"
            for key in LAYER_ROWS:
                old = was(key)
                number = lambda raw: words.text(self.index, key, raw)
                self.rows.append((words.label(self.index, key), number(get(key)), "" if old is None else f"was {number(old)}"))
            for envelope, name in zip(self.envelopes, ("Filter", "Amp")):
                envelope.set(*(get(f"{name} Env/{stage}") for stage in STAGES))
        for envelope in self.envelopes:
            envelope.setVisible(bool(self.rows))
        said = [title, " ".join(filter(None, (self.wave, self.wave_was)))]
        said += [" ".join(filter(None, (what[0].lower() + what[1:], number, old))) for what, number, old in self.rows]
        self.setAccessibleName(", ".join(filter(None, (*said, self.on_was))))
        self.setToolTip(f"Open {title}")
        self.update()

    def restyle(self) -> None:
        super().restyle()
        self.arrange()

    def resizeEvent(self, e):
        self.arrange()

    def arrange(self) -> None:
        px = theme.px
        x, wide = px(1), self.width() - theme.thin(.05) - 2 * px(1)
        gap = px(1) if wide >= px(14) else px(.5)
        half = (wide - gap) // 2
        for i, envelope in enumerate(self.envelopes):
            place(envelope, x + i * (half + gap), px(10.6), half, px(3.3))

    def paintEvent(self, e):
        p, px, thin = QPainter(self), theme.px, theme.thin(.05)
        x, wide = px(1), self.width() - thin - 2 * px(1)
        if self.isDown() or self.underMouse():
            p.fillRect(self.rect(), white(.02 if self.isDown() else .045))
        p.fillRect(self.width() - thin, 0, thin, self.height(), theme.line)

        title = QRect(x, px(.7), wide, px(1.5))
        theme.swatch(p, x, title.center().y() + 1, self.color if self.on else None)
        font, left = theme.font(1.25, 700, tabular=True), x + px(1.4) + px(.5)
        write(p, title.adjusted(left - x, 0, 0, 0), f"Sound {self.index + 1}", font, theme.text)
        if self.on_was:
            left += math.ceil(width_of(f"Sound {self.index + 1}", font)) + px(.4)
            self._old(p, QRect(left, title.y(), x + wide - left, title.height()), "", self.on_was, right=False)
        line = QRect(x, px(2.2), wide, px(1.4))
        if self.wave_was:
            self._old(p, line, self.wave, self.wave_was, right=False)
        else:
            write(p, line, *squeeze(self.wave, theme.font(1.1, 550, tabular=True), wide), theme.text)
        if self.note:
            paragraph(p, self.note, theme.font(1, 550), theme.soft, x, px(4), wide)

        for i, (what, number, old) in enumerate(self.rows):
            row = QRect(x, px(3.95 + 1.6 * i), wide, px(1.6))
            p.fillRect(x, row.y(), wide, thin, theme.line)
            write(p, row, what, theme.font(1, 550, tabular=True), theme.soft)
            if old:
                self._old(p, row, number, old, right=True)
            else:
                write(p, row, shown(number), theme.font(1.15, 700, tabular=True), theme.text, ToRight)
        if self.rows:
            p.fillRect(x, px(8.75), wide, thin, theme.line)
            _, small = squeeze("Volume envelope", theme.font(.95, 550), self.envelopes[0].width() + px(.1))
            for envelope, name in zip(self.envelopes, ("Filter envelope", "Volume envelope")):
                write(p, QRect(envelope.x() + theme.rim, px(9.05), envelope.width(), px(1.2)), name, small, theme.soft)
        if self.ring and self.hasFocus():
            theme.ring(p, QRectF(self.rect()).adjusted(2, 2, -2 - thin, -2))

    def _old(self, p, line: QRect, now: str, was: str, right: bool) -> None:
        """What it is and what it was, on amber. The amber stands out a little so that the words stay in line."""
        px, pad = theme.px, theme.px(.4)
        big, small = theme.font(1.15 if right else 1.1, 700, tabular=True), theme.font(.95, 550, tabular=True)
        now, was = shown(now), f"{' ' if now else ''}{shown(was)}"
        first = math.ceil(width_of(now, big))
        was, small = squeeze(was, small, max(px(1), line.width() - first))
        wide = first + math.ceil(width_of(was, small))
        x = line.right() + 1 - wide if right else line.x() + (0 if now else pad)
        theme.amber(p, QRectF(x - pad, line.center().y() + 1 - px(1.35) // 2, wide + 2 * pad, px(1.35)))
        write(p, QRect(x, line.y(), first, line.height()), now, big, theme.on_changed)
        write(p, QRect(x + first, line.y(), wide - first, line.height()), was, small, theme.on_changed)


# --- the page

class MixerPage(Panel):
    def __init__(self, bench, window):
        super().__init__(parent=window)
        self.bench, self.window_ = bench, window
        self.carried: int | None = None         # the part he is dragging to another strip
        self._states = self._below = self._filled = None        # what is drawn, so that the same is not drawn twice
        self.strips = [Strip(self, i) for i in range(16)]
        self.tip, self.mark, self.ghost = Tip(self), Mark(self), Ghost(self)
        self.band = Panel("high", light=True, parent=self)
        self.who = Who(self, self.band)
        self.layers = [Layer(self, i, self.band) for i in range(4)]
        self.changes = ChangesPanel("Changed since the last save", self.band)
        self.changes.put_back.connect(lambda: bench.project.revert_all())
        self.setAcceptDrops(True)
        stops = [w for s in self.strips for w in (s.head.grip, s.head.add)]
        for row in ("send_slider", "pan_slider", "fader", "volume", "on", "solo"):
            stops += [getattr(s, row) for s in self.strips]
        stops += [self.who.change, self.who.remove, self.who.open, *self.layers, self.changes.back]
        for a, b in zip(stops, stops[1:]):
            QWidget.setTabOrder(a, b)
        for s in self.strips:                   # no stops themselves, but Tab goes on from here to the next strip
            QWidget.setTabOrder(s.send_slider, s.send)
            QWidget.setTabOrder(s.pan_slider, s.pan)

    # drawing

    def restyle(self) -> None:
        super().restyle()
        self.arrange()

    def resizeEvent(self, e):
        self.arrange()

    def arrange(self) -> None:
        px, wide = theme.px, self.width()
        self._low = self.height() - px(15)
        for i, strip in enumerate(self.strips):
            x = round(i * wide / 16)
            strip.setGeometry(x, 0, round((i + 1) * wide / 16) - x, self._low)
        top = self._low + px(.1)
        self.band.setGeometry(0, top, wide, self.height() - top)
        high, changes = self.band.height(), px(26)
        self.who.setGeometry(0, 0, px(13.5), high)
        self.changes.setGeometry(wide - changes, 0, changes, high)
        self._arrange_layers()
        self._arrange_tip()

    def _arrange_layers(self) -> None:
        """Layers that are on share the room, the others are narrow."""
        left, right, on = theme.px(13.5), self.width() - theme.px(26), sum(layer.on for layer in self.layers)
        off = theme.px(8)
        wide = min((right - left - (4 - on) * off) / on, theme.px(22)) if on else 0
        off = (right - left - on * wide) / (4 - on) if on < 4 else 0
        x = left
        for layer in self.layers:
            end = x + (wide if layer.on else off)
            layer.setGeometry(round(x), 0, round(end) - round(x), self.band.height())
            x = end

    def _arrange_tip(self) -> None:
        """Across empty strips that lie side by side, if there are enough of them. Not over the blue frame."""
        parts, px, strips = self.bench.project.now.parts, theme.px, self.strips
        self.tip.text = "Drag the dots to move a part to another strip. Add puts a sound in an empty one." if any(parts) \
            else "There is no sound in this project yet. Add puts one in a strip."
        font = theme.font(1.05, 550)
        whole = math.ceil(width_of(self.tip.text, font)) + 2 + px(.6)
        rows, start = [], 0
        for i in range(17):
            if i == 16 or parts[i] or i == self.bench.selected:
                if i > start:
                    rows.append((strips[start].x() + px(.35), strips[i - 1].geometry().right() - strips[start].x() - px(.7)))
                start = i + 1
        found = next((row for row in rows if row[1] >= whole), None) or max(rows, key=lambda row: row[1], default=(0, 0))
        wide = min(whole, found[1])
        self.tip.setVisible(wide >= px(16))
        high = paragraph(None, self.tip.text, font, None, 0, 0, wide - px(.6))
        self.tip.setGeometry(found[0], px(7.2), wide, math.ceil(high) + 2 * px(.3))

    def paintEvent(self, e):
        super().paintEvent(e)
        QPainter(self).fillRect(0, self._low, self.width(), theme.px(.1), theme.edge)

    def refresh(self) -> None:
        bench, project = self.bench, self.bench.project
        now, saved, alone = project.now, project.saved, bench.solo
        before = {p.uid: p for p in saved.parts if p}
        for i, (strip, part) in enumerate(zip(self.strips, now.parts)):
            solo = bool(part and part.uid in alone)
            silent = bool(part and (not part.on or alone and not solo))
            strip.show_part(part, before.get(part.uid) if part else None, i == bench.selected, silent, solo)
        below = bench.selected, bench.part, before.get(bench.part.uid) if bench.part else None
        if self._below is None or any(a is not b for a, b in zip(below, self._below)):
            self._below = below
            self._show_below()
        filled = [bool(part) or i == bench.selected for i, part in enumerate(now.parts)]
        if filled != self._filled:
            self._filled = filled
            self._arrange_tip()
        if self._states is None or now is not self._states[0] or saved is not self._states[1]:
            self._states = now, saved
            self._show_changes()
        if self.carried is not None and not now.parts[self.carried]:
            self.drop_part(None)

    def _show_below(self) -> None:
        at, part = self.bench.selected, self.bench.part
        self.who.show_part(at + 1, part)
        for layer in self.layers:
            if part:
                layer.show_part(at, part, self.bench.project)
            layer.setVisible(bool(part))
        self._arrange_layers()

    def _show_changes(self) -> None:
        self.changes.set_rows([(where, what, chip, lambda undo=undo: self.attempt(undo))
                               for where, what, chip, undo in self.bench.change_rows()])

    # what he does

    def attempt(self, what) -> None:
        """Do it, or tell him why it can not be done."""
        try:
            what()
        except ProjectError as e:
            self.bench.said.emit(str(e))

    def edit(self, part: int, key: str, raw: int, gesture: object) -> None:
        if self.bench.project.now.parts[part]:
            self.attempt(lambda: self.bench.project.set(part, key, raw, gesture=gesture))

    def toggle_solo(self, part: int) -> None:
        self.bench.toggle_solo(part)
        p = self.bench.project.now.parts[part]
        self.strips[part].solo.set_value(p is not None and p.uid in self.bench.solo)        # during a backup it stays off

    def select(self, part: int, reason: Reason) -> None:
        if part != self.bench.selected:
            self.bench.select(part)
        self.strips[part].handle.setFocus(reason)

    def move_part(self, part: int, to: int, reason: Reason) -> None:
        """Move or swap, and go along with the part."""
        layer = self.bench.layer if part == self.bench.selected else 0
        if part != to and self.bench.project.now.parts[part]:
            self.bench.project.move(part, to)
            self.bench.select(to, layer)
            self.strips[to].handle.setFocus(reason)

    def remove(self, part: int) -> None:
        self.bench.project.remove(part)

    def choose(self) -> None:
        self.window_.choose_sound(self.bench.selected)

    def open_sound(self, layer: int | None = None) -> None:
        if layer is not None:
            self.bench.select(self.bench.selected, layer)
        self.window_.go("Sound")

    def menu_for(self, part: int, at: QPoint) -> None:
        self.select(part, Reason.OtherFocusReason)
        there, project, empty = self.bench.part, self.bench.project, self.bench.first_empty()
        items = [("Add a sound", self.choose)]
        if there:
            items = [("Change the sound", self.choose), ("Open the sound", self.open_sound)]
            if empty is not None:
                items.append(("Move to first empty", lambda: self.move_part(part, empty, Reason.OtherFocusReason)))
            items.append(("Remove this part", lambda: self.remove(part)))
            back = [(f"Use the sound's own {name}", lambda key=key, own=own: self.edit(part, key, own, object()))
                    for name, key, own in (("effect send", SEND, OWN), ("pan", PAN, OWN_PAN)) if there.get(key) != own]
            items += [None, *back] if back else []
        menu(self, items).popup(at)

    def keyPressEvent(self, e):
        """Delete takes the part away, but only with the keys on its own strip. A Mac's delete key is Backspace."""
        strip = self.strips[self.bench.selected]
        if e.key() in (Key.Key_Delete, Key.Key_Backspace) and not e.modifiers() & WITH_KEYS and not e.isAutoRepeat() \
                and strip.part and strip.isAncestorOf(QApplication.focusWidget() or self):
            self.remove(strip.index)
        else:
            super().keyPressEvent(e)

    # a part under his mouse

    def _strip_at(self, at: QPoint) -> Strip | None:
        return next((s for s in self.strips if s.geometry().contains(at)), None)

    def carry(self, part: int, held_at: QPoint, at: QPoint) -> None:
        """The part goes with the mouse. held_at: where he took hold of its head."""
        strip, there = self.strips[part], self._strip_at(at)
        if self.carried is None:
            self.carried, self.ghost.picture = part, strip.head.grab()
            self.ghost.resize(strip.head.size())
            strip.head.setCursor(Qt.CursorShape.ClosedHandCursor)
            QApplication.instance().installEventFilter(self)
        self.ghost.move(at - held_at)
        if there is None or there is strip:
            self.mark.hide()
        elif there.part:
            self.mark.set(there, self.ghost.geometry(), "swap", "Swap", there.part.name)
        else:
            self.mark.set(there, self.ghost.geometry(), "chevron_down", "Move here")
        self.ghost.show()
        self.ghost.raise_()

    def drop_part(self, at: QPoint | None) -> None:
        """Let go of it here. None: it stays where it was."""
        part, self.carried = self.carried, None
        if part is None:
            return
        QApplication.instance().removeEventFilter(self)
        self.ghost.hide()
        self.mark.hide()
        self.strips[part].head.let_go()
        there = self._strip_at(at) if at is not None else None
        if there:
            self.move_part(part, there.index, Reason.MouseFocusReason)

    def eventFilter(self, thing, e) -> bool:
        """Only while he carries a part: Esc puts it back, before the window hears of it."""
        if e.type() == e.Type.ShortcutOverride and e.key() == Key.Key_Escape:
            self.drop_part(None)
            e.accept()
            return True
        return False

    def hideEvent(self, e):
        if vars(self):                          # empty when Python is throwing it away
            self.drop_part(None)
            self.mark.hide()
        super().hideEvent(e)

    # a sound from the library

    def _landing(self, e) -> tuple:
        sound = carried_sound(e.mimeData(), self.bench.library)
        return sound, self._strip_at(e.position().toPoint()) if sound else None

    def dragEnterEvent(self, e):
        if self._landing(e)[0]:
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        there = self._landing(e)[1]
        if there is None:
            self.mark.hide()
            e.ignore()
            return
        row = QRect(e.position().toPoint() - QPoint(0, theme.px(1.6)), QSize(1, theme.px(3.2)))
        if there.part:
            self.mark.set(there, row, "chevron_down", "Replace", there.part.name)
        else:
            self.mark.set(there, row, "plus", "Add here")
        e.acceptProposedAction()

    def dragLeaveEvent(self, e):
        self.mark.hide()

    def dropEvent(self, e):
        sound, there = self._landing(e)
        self.mark.hide()
        if there:
            e.acceptProposedAction()
            self.bench.put(sound, there.index)
            there.handle.setFocus(Reason.MouseFocusReason)

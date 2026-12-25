"""The key map: the library on the left, who plays what in the middle, the part he is working on at the right.

Places across the keys are counted in white keys: 0 is the left side of E0, 45 the right side of G6.
"""
from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Callable, Iterable
from typing import NamedTuple

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QDrag, QFont, QFontMetricsF, QKeyEvent, QKeySequence, QPainter, QPalette, QPen, QRegion
from PySide6.QtWidgets import QApplication, QLineEdit, QWidget

from qs7 import codec as c
from qs7 import words
from qs7.library import KINDS, Sound
from qs7.project import ADDED, HIGH, LOW, MOVED, SOUND, Change, Part as Used, ProjectError

from .. import drag
from ..dialogs import paragraph
from ..theme import AA, black, fade, theme, white
from ..widgets import (BY_KEY, ENTER, NOT_HIS_DOING, Button, ChangesPanel, Hand, IconButton, IconPainter, Label, Leaves, LeavesBox, List, NumberBox, Panel, Part, Press, Row,
                       Slider, Stepper, Stepping, Switch, shown, squeeze, width_of, write)

Left, Key, Align, Focus, Cursor = Qt.MouseButton.LeftButton, Qt.Key, Qt.AlignmentFlag, Qt.FocusPolicy, Qt.CursorShape
FIRST, LAST, WHITES = 28, 103, 45           # E0 and G6, and how many white keys that is
VOLUME, PAN, SEND, OCTAVE, STEPS = "Level/Volume", "Level/Pan", "Level/Effect Level", "Pitch/Octave", "Pitch/Semitone"
COMPUTER, KEYS = "Keyboard/MIDI/MIDI In", "Keyboard/MIDI/Keyboard"
PAD = .95                                   # rem beside everything in the middle
IN_OCTAVE = (0, .62, 1, 1.8, 2, 3, 3.58, 4, 4.71, 5, 5.84, 6)
BLACK_WIDE, BLACK_HIGH = .58, .63
OVER = .8                                   # this far past the last key means every key there is


# --- places on the keyboard

def edge(note: int) -> float:
    """Where a key begins, which is also where the one before it ends. Past the QS7's own keys all are equally wide."""
    if FIRST <= note <= LAST:
        return note // 12 * 7 + IN_OCTAVE[note % 12] - 16
    return (note - FIRST) * WHITES / 76 if note < FIRST else WHITES + (note - LAST - 1) * WHITES / 76


EDGES = [edge(n) for n in range(129)]


def nearest(at: float, low: int, high: int) -> int:
    """The key from low to high that begins closest to this place."""
    i = max(low + 1, min(high, bisect_right(EDGES, at, low, high + 1)))
    return i if EDGES[i] - at < at - EDGES[i - 1] else i - 1


def is_black(note: int) -> bool:
    return note % 12 in (1, 3, 6, 8, 10)


def seen(low: int, high: int) -> tuple[int, int]:
    """What of a range is on the QS7's own keys. Empty when the first is above the second."""
    return max(FIRST, low), min(LAST, high)


def shifted(low: int, high: int, steps: int) -> tuple[int, int]:
    """A range moved along the keys, whole. It stops at the walls of the QS7's keyboard. One that sticks out, where only the
    computer can play, can come in but goes no further out. An end that is all the way out counts as the wall."""
    a, b = low, high
    if seen(low, high)[0] <= seen(low, high)[1]:
        a, b = FIRST if low == 0 else low, LAST if high == 127 else high
    steps = min(steps, max(0, LAST - b)) if steps > 0 else max(steps, min(0, FIRST - a))
    return (a + steps, b + steps) if steps else (low, high)


def between(low: int, high: int) -> str:
    return f"{words.note(low)} to {words.note(high)}"


def pack(spans: dict[int, tuple[int, int]], rows: dict[int, int], first: int | None = None) -> dict[int, int]:
    """The row of every block, counted from the bottom. Blocks that share a key never share a row.
    Each keeps the row it had if it can. first is the one he just moved: it stays, and what is in its way goes."""
    done: dict[int, int] = {}

    def free(uid: int, row: int) -> bool:
        low, high = spans[uid]
        return all(at != row or o == uid or spans[o][1] < low or spans[o][0] > high for o, at in done.items())

    def lowest(uid: int) -> int:
        return next(row for row in range(len(spans)) if free(uid, row))

    for uid in sorted((u for u in spans if u in rows), key=lambda u: (u != first, rows[u])):
        if free(uid, rows[uid]):
            done[uid] = rows[uid]
    for uid in spans:
        if uid not in done:
            done[uid] = lowest(uid)
    moved = True
    while moved:                                # down into room that came free, the lower parts first
        moved = False
        for uid in spans:
            row = lowest(uid)
            if row < done[uid]:
                done[uid], moved = row, True
    return done


# --- words on cards and blocks

class Fact(NamedTuple):
    """A setting in words. was: the last saved value when it differs, which makes it amber."""
    words: str
    value: str
    was: str = ""


class Ink:
    """Words, amber and dots, placed once and drawn as often as needed."""
    PAD, GAP = .5, .45          # rem inside an amber box, and between the new value and the old

    def __init__(self):
        self.marks: list[tuple] = []

    def text(self, x: float, middle: float, text: str, font: QFont, color: QColor) -> float:
        """Returns where the text ends."""
        high, wide = QFontMetricsF(font).height(), width_of(text, font)
        self.marks.append((QRectF(x, middle - high / 2, wide, high), text, font, color))
        return x + wide

    @staticmethod
    def _pieces(fact: Fact, size: float, big: float, names: bool) -> list[tuple[str, QFont]]:
        small, strong = theme.font(size, 550, tabular=not names), theme.font(big, 750, tabular=not names)
        return [(t, f) for t, f in ((f"{fact.words} " if fact.value else fact.words, small), (shown(fact.value), strong)) if t.strip()]

    @classmethod
    def wide(cls, fact: Fact, size: float, big: float = 0, names: bool = False) -> float:
        """How much room a fact needs, from the left of its words. An amber box reaches a little further to both sides."""
        wide = sum(width_of(*piece) for piece in cls._pieces(fact, size, big or size, names))
        if fact.was:
            wide += theme.rem * cls.GAP + width_of(f"was {shown(fact.was)}", theme.font(size, 550, tabular=not names))
        return wide

    def fact(self, x: float, middle: float, fact: Fact, size: float, high: float, strong: QColor, soft: QColor,
             big: float = 0, names: bool = False) -> float:
        """size: of the words, big: of the value, high: of the amber box, all in rem. names: key names, where 0 is not the letter O."""
        wide = self.wide(fact, size, big, names)
        if fact.was:
            pad, high = self.PAD * theme.rem, theme.px(high)
            self.marks.append((QRectF(round(x - pad), round(middle - high / 2), round(wide + 2 * pad), high), None, None, None))
            strong = soft = theme.on_changed
        for i, (text, font) in enumerate(self._pieces(fact, size, big or size, names)):
            x = self.text(x, middle, text, font, strong if font.weight() == theme.font(1, 750).weight() and text == shown(fact.value) else soft)
        if fact.was:
            x = self.text(x + self.GAP * theme.rem, middle, f"was {shown(fact.was)}", theme.font(size, 550, tabular=not names), soft)
        return x

    def dots(self, box: QRectF, color: QColor) -> None:
        self.marks.append((box, None, None, color))

    def boxes(self) -> list[QRectF]:
        return [mark[0] for mark in self.marks if mark[1]]

    def texts(self) -> list[str]:
        return [mark[1].strip() for mark in self.marks if mark[1]]

    def paint(self, p: QPainter) -> None:
        for box, text, font, color in self.marks:
            if text:
                write(p, box, text, font, color)
            elif color:
                IconPainter.paint(p, "grip", box, color)
            else:
                theme.amber(p, box)


def fitting(facts: Iterable[Fact], room: float, size: float, gap: float) -> list[Fact]:
    """As many as there is room for. The last goes first, and what he changed goes after what he did not."""
    kept = list(facts)
    wide = [Ink.wide(f, size) + gap + bool(f.was) * Ink.PAD * theme.rem for f in kept]
    while kept and sum(wide) - gap > room:
        i = next((i for i in reversed(range(len(kept))) if not kept[i].was), len(kept) - 1)
        del kept[i], wide[i]
    return kept


# --- the library column

class Find(Part, QLineEdit):
    """The search box. Esc or the cross empties it, Down goes to the list."""

    def __init__(self, to_list: Callable[[], None], parent: QWidget):
        super().__init__(parent)
        self.to_list, self.his = to_list, False
        self.setPlaceholderText("Find a sound")
        self.setAccessibleName("Find a sound")
        self.setFrame(False)
        self.setAcceptDrops(False)
        self.clear_button = IconButton("close", "Clear the search", on_click=self.clear, parent=self).fit(icon=1)
        self.clear_button.setFocusPolicy(Focus.NoFocus)
        self.clear_button.hide()
        self.textChanged.connect(lambda text: self.clear_button.setVisible(bool(text)))
        self.restyle()

    def restyle(self) -> None:
        self.setFont(theme.font(1.1, 550, tabular=True))
        self.setStyleSheet(f"QLineEdit{{background:transparent;color:{theme.text.name()};padding:0 {theme.px(2.2)}px 0 {theme.px(2.6)}px;"
                           f"selection-background-color:{theme.select.name()};placeholder-text-color:{theme.soft.name()}}}")

    def resizeEvent(self, e):
        super().resizeEvent(e)
        size = self.clear_button.sizeHint()
        self.clear_button.setGeometry(self.width() - size.width() - theme.px(.3), (self.height() - size.height()) // 2, size.width(), size.height())

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self.his |= e.reason() in (*BY_KEY, Qt.FocusReason.MouseFocusReason)
        if not self.his:
            self.clearFocus()                   # Qt gives the first box in a window the keys. Space should play a note, not land here

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.his &= e.reason() in NOT_HIS_DOING

    def event(self, e):
        # Undo belongs to the project, not to these letters. Esc is for this box as long as something is in it.
        if e.type() == QEvent.Type.ShortcutOverride:
            if e.matches(QKeySequence.StandardKey.Undo) or e.matches(QKeySequence.StandardKey.Redo):
                e.ignore()
                return False
            if e.key() == Key.Key_Escape and self.text():
                e.accept()
                return True
        return super().event(e)

    def keyPressEvent(self, e):
        if e.key() == Key.Key_Escape and self.text():
            self.clear()
        elif e.key() in (Key.Key_Down, *ENTER):
            self.to_list()
        else:
            super().keyPressEvent(e)

    def paintEvent(self, e):
        p, box, wide = QPainter(self), QRectF(self.rect()), theme.thin(.08)
        p.setRenderHint(AA)
        p.setPen(QPen(theme.box_edge, wide))
        p.setBrush(theme.low)
        p.drawRoundedRect(box.adjusted(wide / 2, wide / 2, -wide / 2, -wide / 2), theme.rem * .2, theme.rem * .2)
        IconPainter.paint(p, "search", QRect(theme.px(.7), 0, theme.px(1.32), self.height()), theme.soft)
        if self.hasFocus():
            theme.ring(p, box, .2)
        p.end()
        super().paintEvent(e)


class Kind(Press):
    """One of the QS7's 13 kinds of sound. Pressing the chosen one again shows them all."""

    def __init__(self, name: str, choose: Callable[[str], None], parent: QWidget):
        super().__init__(name, parent)
        self.setCheckable(True)
        self.clicked.connect(lambda: choose(name))
        self.beside: Callable[[QWidget, int], None] = lambda *a: None

    def keyPressEvent(self, e):
        ways = {Key.Key_Left: -1, Key.Key_Up: -1, Key.Key_Right: 1, Key.Key_Down: 1}
        if e.key() in ways:
            self.beside(self, ways[e.key()])
        else:
            super().keyPressEvent(e)

    def paintEvent(self, e):
        p, on, line = QPainter(self), self.isChecked(), theme.thin(.05)
        p.fillRect(self.rect(), theme.btn_edge)
        face = self.rect().adjusted(0, 0, -line, -line)
        if on:
            p.fillRect(face, theme.select)
            theme.sunk_edge(p, face)
            theme.ring(p, self.rect(), 0, theme.select_edge)
        else:
            p.fillRect(face, theme.btn_high if self.underMouse() or self.isDown() else theme.btn)
            p.fillRect(face, fade(0, face.height(), (0, white(.07)), (1, white(0))))
            p.fillRect(0, 0, face.width(), theme.thin(.06), theme.btn_light)
        font = theme.font(1.05, 750 if on else 600, tabular=True)
        write(p, face, *squeeze(self.text(), font, face.width() - theme.px(.3)), theme.on_select if on else theme.text, Align.AlignHCenter)
        if self.ring and self.hasFocus():
            theme.ring(p, QRectF(face).adjusted(2, 2, -2, -2), .1)


class Sounds(List):
    """The library's list. Two quick clicks are two clicks here: the first tries the sound, the second stops."""

    def mouseDoubleClickEvent(self, e):
        self.mousePressEvent(e)


class Lines(QWidget):
    """A few words that may take more than one line."""

    def __init__(self, parent: QWidget, size: float = 1):
        super().__init__(parent)
        self.size, self.text = size, ""
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def set_text(self, text: str) -> None:
        if text != self.text:
            self.text = text
            self.setAccessibleName(text)
            self.update()

    def paintEvent(self, e):
        paragraph(QPainter(self), self.text, theme.font(self.size, 550, tabular=True), theme.soft, 0, 0, self.width())


# --- parts that only the computer plays

class Card(Part, QWidget):
    """A part that is not on the keys. A click works on it, dragging it down puts it on the keys."""

    def __init__(self, page: "KeyMapPage", part: int, parent: QWidget):
        super().__init__(parent)
        self.page, self.part = page, part
        self.state: tuple | None = None
        self.ink, self.pressed = Ink(), None
        self.setFocusPolicy(Focus.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setCursor(Cursor.OpenHandCursor)
        self.hide()

    def set(self, name: str, facts: tuple[Fact, ...], selected: bool) -> None:
        if (name, facts, selected) != self.state:
            self.state = name, facts, selected
            told = ", ".join(f"{f.words} {f.value}".strip() for f in facts)
            self.setAccessibleName(f"Part {self.part + 1}, {name}, {told}" + (", selected" if selected else ""))
            self.arrange()

    def restyle(self) -> None:
        self.arrange()

    def resizeEvent(self, e):
        self.arrange()

    def arrange(self) -> None:
        if not self.state:
            return
        (name, facts, selected), ink, rem = self.state, Ink(), theme.rem
        body = QRectF(self.body())
        strong, soft = (theme.on_select, theme.on_select) if selected else (theme.text, theme.soft)
        tall = body.height() > 3 * rem
        x, right = body.x() + .7 * rem, body.right() - .4 * rem
        middle = body.y() + 1.41 * rem if tall else body.center().y()
        dots = QRectF(right - 1.32 * rem, middle - .66 * rem, 1.32 * rem, 1.32 * rem)
        ink.dots(dots, soft)
        x = ink.text(x, middle + .04 * rem, str(self.part + 1), theme.font(1.2, 600, tabular=True), strong) + .45 * rem
        text, font = squeeze(name, theme.font((1.35 if body.width() > 10 * rem else 1.17) if tall else 1.12, 700, tabular=True), dots.left() - .2 * rem - x)
        end = ink.text(x, middle, text, font, strong)
        all_told = text == name
        if tall:
            x, room, gap = body.x() + .7 * rem, body.width() - 1.2 * rem, .6 * rem
            middle = body.y() + 2.93 * rem
        else:
            x, gap = end + .7 * rem, .6 * rem
            room = dots.left() - .3 * rem - x
        kept = fitting(facts, room, 1.05, gap)
        for fact in kept:
            x = ink.fact(x, middle, fact, 1.05, 1.5, strong, soft) + gap + bool(fact.was) * ink.PAD * rem
        self.ink = ink
        self.setToolTip("" if all_told and len(kept) == len(facts) else self.accessibleName())
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Left:
            self.pressed = e.position().toPoint()
            self.page.bench.select(self.part)

    def mouseMoveEvent(self, e):
        if self.pressed is None or not e.buttons() & Left:
            return
        if (e.position().toPoint() - self.pressed).manhattanLength() >= QApplication.startDragDistance():
            carry, at = QDrag(self), self.pressed
            self.pressed = None
            carry.setMimeData(drag.carry_part(self.part))
            carry.setPixmap(self.grab())
            carry.setHotSpot(at)
            carry.exec(Qt.DropAction.CopyAction)

    def mouseReleaseEvent(self, e):
        self.pressed = None

    def keyPressEvent(self, e):
        if e.key() in ENTER and self.page.enter():
            return
        if e.key() in ENTER or e.key() == Key.Key_Space and self.page.bench.selected != self.part:
            self.ring = True
            self.page.bench.select(self.part)
        else:
            super().keyPressEvent(e)

    def paintEvent(self, e):
        p, selected = QPainter(self), bool(self.state and self.state[2])
        hover = self.underMouse()
        if selected:
            theme.plate(p, self.body(), theme.select_high if hover else theme.select, True)
        else:
            theme.raised(p, self.body(), theme.btn_high if hover else theme.high)
        self.ink.paint(p)
        if self.page.aimed_at(self.part):
            theme.ring(p, self.body(), .2)
        self.draw_ring(p)


class Shelf(Panel):
    """Where the cards are. lit: what he is dragging would land here."""
    lit = False

    def glow(self, on: bool) -> None:
        if on != self.lit:
            self.lit = on
            self.update()

    def paintEvent(self, e):
        super().paintEvent(e)
        p, line = QPainter(self), theme.thin(.05)
        if self.lit:
            p.fillRect(self.rect(), white(.06))
            theme.ring(p, self.rect().adjusted(theme.px(.2), theme.px(.2), -theme.px(.2), -theme.px(.2)), .2)
        p.fillRect(0, 0, self.width(), line, theme.line)
        p.fillRect(0, self.height() - line, self.width(), line, theme.line)


def shelf_grid(count: int) -> tuple[int, int, float, float]:
    """Columns, rows, and in rem how high a card is and the room between two rows. Up to 12 cards take the same height."""
    if count <= 6:
        return max(5, count), 1, 4.2, .4
    return 6, math.ceil(count / 6), 1.9, .4


# --- blocks on the keys

class State(NamedTuple):
    """What a block shows."""
    name: str
    low: int
    high: int
    low_was: str
    high_was: str
    selected: bool
    on: bool
    facts: tuple[Fact, ...]
    more: tuple[Fact, ...]      # changes that have no other place


class Held(Stepping):
    """What blocks and their ends share: the mouse pulls them over the keys, the arrows move them key by key."""
    low, high = 0, 127
    part = 0

    def _begin(self, field: "Field") -> None:
        self.field, self.page = field, field.page
        self.hand = Hand(self, self.page.release)
        self.setFocusPolicy(Focus.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def _at(self, e) -> QPointF:
        return QPointF(self.field.mapFromGlobal(e.globalPosition()))

    def mouseMoveEvent(self, e):
        if self.field.grip and self.hand.holding:
            self.field.pull(self._at(e)) if e.buttons() & Left else self.field.let_go()

    def mouseReleaseEvent(self, e):
        if e.button() == Left and self.hand.holding:
            self.field.let_go()

    def hideEvent(self, e):
        if vars(self) and self.hand.holding:        # empty when Python is throwing it away
            self.field.let_go()
        super().hideEvent(e)

    def _move(self, low: int, high: int) -> None:
        """One step by key or wheel."""
        gesture, part = self.hand.step(), self.page.bench.project.now.parts[self.part]
        if part:
            self.page.hold(part.uid)
            self.page.edit(self.page.bench.project.set_range, self.part, low, high, gesture)


class Block(Held, QWidget):
    """A part over the keys that play it. Its middle moves it, its ends change where it begins and stops."""
    _steps: tuple = (0, 127), 0, None       # where he began to step it, how far it went from there, and which part it left where

    def __init__(self, field: "Field", part: int):
        super().__init__(field)
        self.part, self.state, self.ink = part, None, Ink()
        self._begin(field)
        self.setMouseTracking(True)
        self.setCursor(Cursor.OpenHandCursor)
        self.hide()

    def set(self, state: State) -> None:
        if state != self.state:
            self.state = state
            keys = between(state.low, state.high)
            self.setAccessibleName(f"Part {self.part + 1}, {state.name}, {keys}" + (", selected" if state.selected else ""))
            self.arrange()

    def restyle(self) -> None:
        self.arrange()

    def resizeEvent(self, e):
        self.arrange()

    def texts(self) -> list[str]:
        return self.ink.texts()

    # placing the words. With less room the facts go first, then the names of the keys, then the sound's name and number

    def arrange(self) -> None:
        if not self.state:
            return
        s, rem = self.state, theme.rem
        self.ink, self._told = Ink(), True
        self._strong, self._soft = (theme.on_select, theme.on_select) if s.selected else (theme.on_block, theme.on_block_soft)
        high, wide = self.height() / rem, self.width()
        self._x, self._right = (pad := max(1., min(1.4 * rem, wide * .07))), wide - pad
        if high >= 7.4:
            full = min(1, (high - 7.4) / 3)
            size, middle = (2.3 + 1.5 * full, 1.95 + .9 * full) if s.selected else (2.1 + .5 * full, 1.95 + 1.2 * full)
            self._name(middle * rem, size)
            self._facts(s.facts, self._x, self._right, (high - 3.4 - (1.12 if any(f.was for f in s.facts) else .95) * full) * rem + .2 * (1 - full) * rem,
                        1.3 - .3 * s.selected, 1.5 + .4 * full)
            self._keys((high - 1.3 - .55 * full) * rem, 1.9, s.more)
        elif high >= 3.4:
            self._name(high * .31 * rem, min(2.2, high * .4))
            self._keys(high * .72 * rem, min(1.9, high * .4), s.facts + s.more)
        else:
            end = self._name(high / 2 * rem, min(1.6, high * .72), with_keys=True)
            self._facts(s.facts + s.more, *end, high / 2 * rem, .8, min(1.6, high * .8), min(1.1, high * .66))
        self.setToolTip("" if self._told else ". ".join((self.accessibleName(), *(
            " ".join(filter(None, (f.words, f.value, f.was and f"was {f.was}"))) for f in s.facts + s.more))))
        self.update()

    def _name(self, middle: float, size: float, with_keys: bool = False) -> tuple[float, float]:
        """The number, the name and the dots. with_keys: its keys too, on the same line. Returns the room that is left."""
        s, rem, ink, room = self.state, theme.rem, self.ink, self._right - self._x
        weight, part, number = (750, .58, str(self.part + 1)) if s.selected else (700, .654, str(self.part + 1))
        thin = size < 1.7                       # on one line the number is nearly as large as the name
        part = .85 if thin else part

        def fonts(size):
            name = theme.font(size, weight, tabular=True)
            name.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -.012 * size * rem)
            return theme.font(size * part, 600, tabular=True), name

        def gap(size):
            return min(.8, .3 * size) * rem

        def wide(size):
            a, b = fonts(size)
            return width_of(number, a) + gap(size) + width_of(s.name, b)

        dots, need = min(1.6, size * .75) * rem, wide(size)
        with_dots = need + dots + .2 * rem <= room + min(.3 * rem, self._x)       # the dots have some air of their own
        if need > room:
            size = max(min(1.05, size), size * room / need - .02)
        a, b = fonts(size)
        begin = self._x + width_of(number, a) + gap(size)
        end = begin
        if self._right - begin > 2.2 * rem:
            line = QFontMetricsF(b)
            base = middle + (line.ascent() - line.descent()) / 2
            small = QFontMetricsF(a)
            ink.text(self._x, base - (small.ascent() - small.descent()) / 2, number, a, self._strong)
            text = line.elidedText(s.name, Qt.TextElideMode.ElideRight, self._right - begin + 1)
            end = ink.text(begin, middle, text, b, self._strong)
            self._told &= text == s.name
        else:
            self._told = False                  # only the number, as large as fits
            for size in (1.2, 1.05, .9, .75, .6):
                a = theme.font(size, 700)
                if width_of(number, a) <= self.width() and QFontMetricsF(a).height() <= self.height():
                    ink.text((self.width() - width_of(number, a)) / 2, middle, number, a, self._strong)
                    break
        right = self._right
        if with_dots:
            right += min(.3 * rem, self._x)
            ink.dots(QRectF(right - dots, middle - dots / 2 + .05 * rem, dots, dots), self._soft)
            right -= dots + .4 * rem
        if with_keys:
            keys = Fact("", between(s.low, s.high), between(self._note(s.low_was, s.low), self._note(s.high_was, s.high))
                        if s.low_was or s.high_was else "")
            for keys in (keys, keys._replace(was="")):
                big = min(1.1, size * .85)
                need = ink.wide(keys, big, big, names=True)
                if right - need > end + .8 * rem:
                    ink.fact(right - need, middle, keys, big, min(1.6, self.height() / rem * .8), self._strong, self._soft, big, names=True)
                    right -= need + .5 * rem * bool(keys.was)
                    break
                self._told = False
            else:
                right = end
        return end + .8 * rem, right - .8 * rem

    @staticmethod
    def _note(was: str, now: int) -> int:
        return words.parse(None, LOW, was) if was else now

    def _facts(self, facts: tuple[Fact, ...], x: float, right: float, middle: float, gap: float, high: float = 1.9, size: float = 1.2,
               names: bool = False) -> None:
        gap *= theme.rem
        kept = fitting(facts, right - x, size, gap)
        self._told &= len(kept) == len(facts)
        for fact in kept:
            x = self.ink.fact(x, middle, fact, min(size, 1.15) if fact.was else size, high, self._strong, self._soft, names=names)
            x += gap + bool(fact.was) * Ink.PAD * theme.rem

    def _keys(self, middle: float, high: float, facts: tuple[Fact, ...]) -> None:
        """Its lowest key at the left, its highest at the right, and what else there is room for between them."""
        s, rem, ink = self.state, theme.rem, self.ink
        ends = Fact("", words.note(s.low), s.low_was), Fact("", words.note(s.high), s.high_was)
        plain = tuple(end._replace(was="") for end in ends)
        for pair, big in (ends, 1.5), (plain, 1.5), (plain, 1.15), (plain, .95):
            low, top = (ink.wide(end, 1.15, big, names=True) for end in pair)
            if low + top + .7 * rem <= self._right - self._x:
                break
            self._told = False
        else:
            return
        x = ink.fact(self._x, middle, pair[0], 1.15, high, self._strong, self._soft, big, names=True)
        ink.fact(self._right - top, middle, pair[1], 1.15, high, self._strong, self._soft, big, names=True)
        side = ink.PAD * rem
        x += .8 * rem + side * bool(pair[0].was)
        self._facts(facts, x + side * bool(facts and facts[0].was), self._right - top - (.8 + bool(pair[1].was) * .5) * rem - side, middle, 1, high, 1.15, names=True)

    # what he does

    def _which(self, at: QPointF) -> str:
        """The end under the mouse, or the whole block."""
        near = min(.7 * theme.rem, self.width() / 4)
        return "low" if at.x() < near else "high" if at.x() > self.width() - near else "all"

    def mousePressEvent(self, e):
        if e.button() == Left:
            which = self._which(e.position())
            self.page.bench.select(self.part)
            self.field.take(self, which, self._at(e))

    def mouseMoveEvent(self, e):
        if not e.buttons():
            self.setCursor(Cursor.OpenHandCursor if self._which(e.position()) == "all" else Cursor.SizeHorCursor)
        super().mouseMoveEvent(e)

    def enterEvent(self, e):
        self.field.update()

    leaveEvent = enterEvent

    def wheelEvent(self, e):
        e.ignore()                              # turning the wheel over the page should not move a sound

    def nudge(self, steps: int) -> None:
        """Counted from where he began, as in a drag, so as many steps back bring it there again."""
        self.page.bench.select(self.part)
        part, at = self.page.bench.part, tuple(sorted((self.state.low, self.state.high)))
        begun, gone, left = self._steps
        if left != (part and part.uid, at):     # the first step, or something else changed its keys meanwhile
            begun, gone = at, 0
        now = shifted(*begun, gone + steps)
        end = begun[1] < 127                    # an end that was all the way out does not say how far it went
        self._steps = begun, now[end] - begun[end], (part and part.uid, now)
        self._move(*now)

    def jump(self, value: int) -> None:
        self.nudge(127 if value else -127)

    def keyPressEvent(self, e):
        if e.key() in ENTER and self.page.enter():
            return
        if e.key() in ENTER or e.key() == Key.Key_Space and not self.state.selected:
            self.show_ring()
            self.page.bench.select(self.part)
        elif not self.step_key(e):
            super().keyPressEvent(e)

    def paintEvent(self, e):
        p, over = QPainter(self), self.field.over(self)
        if over:                                # words belong to their plate, and that lies under the block he pulls
            p.setClipRegion(QRegion(self.rect()).subtracted(QRegion(over.translated(-self.pos()))))
        self.ink.paint(p)
        inset = theme.px(.35)
        if self.page.aimed_at(self.part):
            theme.ring(p, self.rect().adjusted(1, 1, -1, -1), .2)
        if self.ring and self.hasFocus():
            theme.ring(p, self.rect().adjusted(inset, inset, -inset, -inset), .15)


class End(Held, QWidget):
    """What he takes hold of to change where the selected part begins or stops."""

    def __init__(self, field: "Field", which: str):
        super().__init__(field)
        self.which, self.value = which, 0
        self._begin(field)
        self.setCursor(Cursor.SizeHorCursor)
        self.hide()

    def cap(self) -> QRect:
        rim = theme.px(.3)
        return self.rect().adjusted(rim, rim, -rim, -rim)

    def set(self, part: int, value: int, x: float, row: QRectF) -> None:
        """Over the end of its block, x is where that is."""
        rim, wide = theme.px(.3), theme.px(1.3)
        high = min(theme.px(3.8), round(row.height()) - theme.px(.2))
        left = round(x) - theme.px(.55 if self.which == "low" else .75)
        box = QRect(left - rim, round(row.center().y() - high / 2) - rim, wide + 2 * rim, high + 2 * rim)
        if box != self.geometry():
            self.setGeometry(box)
        if (part, value) != (self.part, self.value) or not self.accessibleName():
            self.part, self.value = part, value
            self.setAccessibleName(f"{words.label(None, LOW if self.which == 'low' else HIGH)}, {words.note(value)}")

    def mousePressEvent(self, e):
        if e.button() == Left:
            self.field.take(self, self.which, self._at(e))

    def nudge(self, steps: int) -> None:
        self.jump(max(0, min(127, self.value + steps)))

    def jump(self, value: int) -> None:
        project = self.page.bench.project
        low, high = (project.get(self.part, k) for k in (LOW, HIGH))
        self._move(*((value, high) if self.which == "low" else (low, value)))

    def keyPressEvent(self, e):
        if not self.step_key(e):
            super().keyPressEvent(e)

    def paintEvent(self, e):
        p, cap = QPainter(self), QRectF(self.cap())
        theme.cap(p, cap, "end" if cap.height() >= 2.4 * theme.rem else "small")
        if self.underMouse() or self.hand.holding:
            theme.ring(p, cap.adjusted(-1, -1, 1, 1), .25, theme.select_edge)
        if self.ring and self.hasFocus():
            theme.ring(p, self.rect(), .3)


class Place(NamedTuple):
    """Where something can be dropped. words: what to say about it, the longest first. row None: on the keyboard itself."""
    low: int
    high: int
    row: int | None
    words: tuple[str, ...]


class Grip(NamedTuple):
    """What he holds with the mouse, and how it was when he took it."""
    by: Held
    uid: int
    which: str
    x: float
    low: int
    high: int
    gesture: object


class Field(Part, QWidget):
    """The well with the blocks. It draws their plates, so that shadows fall over the neighbors."""

    def __init__(self, page: "KeyMapPage"):
        super().__init__(page)
        self.page = page
        self.blocks = [Block(self, i) for i in range(16)]
        self.ends = {which: End(self, which) for which in ("low", "high")}
        self.rows: dict[int, int] = {}          # by the part's own id
        self.count = 2                          # how many rows there is room for
        self.on: dict[int, tuple[int, int]] = {}
        self.place: Place | None = None         # the open place he is invited to
        self.aim: Place | None = None           # where the thing he drags would go
        self.grip: Grip | None = None
        self.up = False                         # he has pulled the block up to the cards
        self._last: int | None = None

    # where things are

    def inner(self) -> QRect:
        pad = theme.px(PAD)
        return self.rect().adjusted(pad, 0, -pad, 0)

    def row_box(self, row: int) -> QRectF:
        inner, count = QRectF(self.inner()), self.count
        gap = theme.px(.4 if count <= 4 else .25 if count <= 8 else .12)
        high = (inner.height() - gap * (count + 1)) / count
        bottom = inner.bottom() - gap - row * (high + gap)
        return QRectF(inner.x(), round(bottom) - int(high), inner.width(), int(high))       # all as high, or their letters would differ

    def across(self, place: float) -> float:
        """The pixel for a place counted in white keys."""
        inner = self.inner()
        return inner.x() + inner.width() * max(0, min(WHITES, place)) / WHITES

    def span_box(self, row: int, low: int, high: int) -> QRect:
        """Where a range lies. It stops at the edge of the keyboard, whatever its numbers are."""
        box = self.row_box(row)
        low, high = sorted((low, high))
        left, right = round(self.across(edge(low))), round(self.across(edge(high + 1)))
        least = theme.px(.4)                    # a range beyond the last key is a sliver at the edge
        if right - left < least:
            left = max(self.inner().x(), min(left, self.inner().right() + 1 - least))
            right = max(right, left + least)
        return QRect(left, round(box.y()), right - left, round(box.height()))

    def place_box(self) -> QRectF:
        return QRectF(self.span_box(self.place.row, self.place.low, self.place.high))

    def gaps(self, row: int) -> list[tuple[int, int]]:
        """The keys no block uses in this row."""
        at, out = FIRST, []
        for low, high in sorted(seen(*self.on[part]) for part, r in self._row_of.items() if r == row):
            if low > high:
                continue
            if low > at:
                out.append((at, low - 1))
            at = max(at, high + 1)
        return out + [(at, LAST)] if at <= LAST else out

    def zone(self, note: int, low: int = FIRST, high: int = LAST) -> tuple[int, int]:
        """The keys around this one, up to the nearest place where a sound begins or stops."""
        for a, b in self.on.values():
            for start in (a, b + 1):
                if low < start <= note:
                    low = start
                elif note < start <= high:
                    high = start - 1
        return low, high

    def whole(self, low: int, high: int) -> tuple[int, int]:
        """The range a new part gets: the same as the one it lies over, and with all the keys also those the QS7 does not have."""
        chosen = self.page.bench.selected
        for part in sorted(self.on, key=lambda p: p != chosen):
            if seen(*self.on[part]) == (low, high):
                return self.on[part]
        return (0, 127) if (low, high) == (FIRST, LAST) else (low, high)

    def neighbor(self, low: int, high: int) -> str:
        """The name of the part that a sound here would be layered with, if there is one to name."""
        parts, chosen = self.page.bench.project.now.parts, self.page.bench.selected
        over = [p for p, (a, b) in self.on.items() if a <= low and b >= high]
        return parts[chosen if chosen in over else over[0]].name if chosen in over or len(over) == 1 else ""

    def _find_place(self) -> Place | None:
        """An open place for the invitation: over the selected part, else beside it, else anywhere."""
        bench = self.page.bench
        if bench.first_empty() is None:
            return None
        mine, me = self._row_of.get(bench.selected), self.on.get(bench.selected)
        me = me and seen(*me)
        found = []
        for row in range(self.count):
            for low, high in self.gaps(row):
                rank = 2 - (row == mine)
                if me and row != mine and low <= me[1] and high >= me[0]:
                    rank, low, high = 0, max(low, me[0]), min(high, me[1])
                wide = edge(high + 1) - edge(low)
                if wide >= 2:
                    found.append((rank, abs(row - (mine or 0)), -wide, row, low, high))
        if not found:
            return None
        *_, row, low, high = min(found)
        name, start = self.neighbor(low, high), "Drop a sound here"
        way = f"layer it with {name}" if name else "play it on all the keys" if (low, high) == (FIRST, LAST) else f"play it from {between(low, high)}"
        return Place(low, high, row, (f"{start} to {way}", way[0].upper() + way[1:], start, ""))

    # drawing it again

    def refresh(self, states: dict[int, State]) -> None:
        parts, page = self.page.bench.project.now.parts, self.page
        self.on = {i: tuple(sorted((s.low, s.high))) for i, s in states.items()}
        spans = {parts[i].uid: self.on[i] for i in states}
        if not (page.held in spans and all(uid in self.rows for uid in spans)):     # nothing changes rows while he holds it
            self.rows = pack(spans, self.rows, self._last)
        self._row_of = {i: self.rows[parts[i].uid] for i in states}
        self.count = max(2, *(row + 1 for row in self._row_of.values())) if states else 2
        self.place = self._find_place()
        for i, block in enumerate(self.blocks):
            if i in states:
                block.set(states[i])
            if block.isVisibleTo(self) != (i in states):
                block.setVisible(i in states)
        self.arrange()

    def settle(self, uid: int | None) -> None:
        """The part he moved last keeps its row, the others make room."""
        self._last = uid

    def arrange(self) -> None:
        if not self.on and not self.place:
            self.update()
        for part in self.on:
            box = self.span_box(self._row_of[part], *self.on[part])
            if box != self.blocks[part].geometry():
                self.blocks[part].setGeometry(box)
        chosen = self.page.bench.selected
        for which, end in self.ends.items():
            if chosen in self.on:
                state, box = self.blocks[chosen].state, self.blocks[chosen].geometry()
                end.set(chosen, self.on[chosen][which == "high"], box.x() if which == "low" else box.right() + 1, QRectF(box))
            if end.isVisibleTo(self) != (chosen in self.on):
                end.setVisible(chosen in self.on)
        if chosen in self.on:
            for top in (self.blocks[chosen], *self.ends.values()):
                top.raise_()
        self.update()

    def resizeEvent(self, e):
        if self.on:
            self.arrange()

    def over(self, block: Block) -> QRect | None:
        """What the selected block hides of another one, while he pulls it across."""
        chosen = self.page.bench.selected
        if block.part == chosen or chosen not in self.on:
            return None
        hidden = self.blocks[chosen].geometry()
        return hidden if hidden.intersects(block.geometry()) else None

    def order(self) -> None:
        """Tab goes from the selected block to its two ends."""
        chosen = self.page.bench.selected
        QWidget.setTabOrder(self.blocks[chosen], self.ends["low"])
        QWidget.setTabOrder(self.ends["low"], self.ends["high"])

    # pulling

    def take(self, by: Held, which: str, at: QPointF) -> None:
        part = self.page.bench.project.now.parts[by.part]
        if part is None:
            return
        gesture = by.hand.take()
        self.page.hold(part.uid)
        low, high = sorted((part.get(LOW), part.get(HIGH)))
        self.grip, self.up = Grip(by, part.uid, which, at.x(), low, high, gesture), False
        if which == "all":
            by.setCursor(Cursor.ClosedHandCursor)
        by.update()

    def pull(self, at: QPointF) -> None:
        by, uid, which, x, low, high, gesture = self.grip
        page, project = self.page, self.page.bench.project
        part = project.now.parts[by.part]
        if part is None or part.uid != uid:
            return self.let_go()
        way = (at.x() - x) * WHITES / self.inner().width()
        self.up = which == "all" and at.y() + self.y() <= page.shelf.geometry().bottom()
        if self.up:
            pass                                # its keys stay as they were
        elif which == "all":
            begins = seen(low, high)[0]
            low, high = shifted(low, high, nearest(EDGES[begins] + way, 0, 128) - begins)
        elif which == "low":
            place, start = max(0, EDGES[low]) + way, seen(low, high)[0]
            key = nearest(place, FIRST, LAST)
            low = 0 if place < -OVER else low if key == start else key
        else:
            place, start = min(WHITES, EDGES[high + 1]) + way, seen(low, high)[1] + 1
            key = nearest(place, FIRST + 1, LAST + 1)
            high = 127 if place > WHITES + OVER else high if key == start else key - 1
        if (low, high) != (part.get(LOW), part.get(HIGH)) and (self.up or (low, high) != self.grip[4:6] or part.get(LOW) <= part.get(HIGH)):
            page.edit(project.set_range, by.part, low, high, gesture)
        page.shelf.glow(self.up)
        low, high = sorted(project.get(by.part, k) for k in (LOW, HIGH))
        if self.up:
            page.readout.say("Only the computer plays it", self.across((edge(low) + edge(high + 1)) / 2))
        else:
            text = {"low": words.note(low), "high": words.note(high), "all": between(low, high)}[which]
            left, right = (max(0, min(WHITES, place)) for place in (edge(low), edge(high + 1)))
            page.readout.say(text, self.across({"low": left, "high": right, "all": (left + right) / 2}[which]))

    def let_go(self) -> None:
        grip, up = self.grip, self.up
        self.grip, self.up = None, False
        if not grip:
            return
        page, project = self.page, self.page.bench.project
        page.readout.hide()
        page.shelf.glow(False)
        if grip.which == "all":
            grip.by.setCursor(Cursor.OpenHandCursor)
        part = project.now.parts[grip.by.part]
        grip.by.hand.end()                      # and the rows settle
        if up and part and part.uid == grip.uid:
            gesture = object()
            page.edit(project.set, grip.by.part, KEYS, 0, None, gesture)
            page.edit(project.set, grip.by.part, COMPUTER, 1, None, gesture)

    # drawing

    def paintEvent(self, e):
        p, inner, wide = QPainter(self), self.inner(), theme.px(.1)
        theme.well(p, inner)
        for note in range(36, LAST, 12):
            p.fillRect(round(self.across(edge(note)) - wide / 2), inner.y(), wide, inner.height(), theme.line)
        dropping = self.page.dropping
        if self.place and not dropping:
            self._paint_place(p, self.place, theme.soft)
        for block in sorted((self.blocks[i] for i in self.on), key=lambda b: b.state.selected):
            s, hover = block.state, block.underMouse() or self.grip and self.grip.by is block
            base = (theme.select_high if hover else theme.select) if s.selected else theme.block_high if hover else theme.block if s.on else theme.high
            theme.plate(p, block.geometry(), base, s.selected)
        if self.aim and self.aim.row is not None:
            self._paint_place(p, self.aim, theme.text)

    def _paint_place(self, p: QPainter, place: Place, color: QColor) -> None:
        box = QRectF(self.span_box(place.row, place.low, place.high))
        wide, half = theme.px(.1), theme.px(.1) / 2
        p.save()
        pen = QPen(color, wide, Qt.PenStyle.CustomDashLine, Qt.PenCapStyle.FlatCap)
        pen.setDashPattern([3, 2])
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(box.adjusted(half, half, -half, -half))
        p.restore()
        rem, thin = theme.rem, box.height() < 2.2 * theme.rem
        font = theme.font(.95 if thin else 1.15, 550, tabular=True)
        icon, gap, pad = (1.1 if thin else 1.38) * rem, .6 * rem, .5 * rem
        room = box.width() - 2 * pad - icon - gap - .3 * rem
        text = next((t for t in place.words if width_of(t, font) <= room), "")
        wide = icon + (gap + width_of(text, font) if text else 0)
        high = min(2.38 * rem, box.height() - 4)
        sign = QRectF(round(box.center().x() - wide / 2 - pad), round(box.center().y() - high / 2), round(wide + 2 * pad), round(high))
        if sign.width() < box.width():
            p.fillRect(sign, theme.well_base)
            IconPainter.paint(p, "plus", QRectF(sign.x() + pad, sign.y(), icon, sign.height()), color)
            write(p, QRectF(sign.x() + pad + icon + gap, sign.y(), room, sign.height()), text, font, color)


class Keyboard(Part, QWidget):
    """The QS7's 76 keys. Those of the selected part are blue. Pressing one plays it on the QS7."""

    def __init__(self, page: "KeyMapPage"):
        super().__init__(page)
        self.page = page
        self.low, self.high = 1, 0              # what is blue: nothing yet
        self.at = 60                            # where the arrow keys are
        self.hovered = self.down = None
        self.aim: tuple[int, int] | None = None
        self.setMouseTracking(True)
        self.setFocusPolicy(Focus.StrongFocus)

    def set(self, low: int, high: int, name: str) -> None:
        told = f"QS7 keyboard, 76 keys, E0 to G6. {name} plays {between(low, high)}." if name else "QS7 keyboard, 76 keys, E0 to G6."
        if (low, high, told) != (self.low, self.high, self.accessibleName()):
            self.low, self.high = low, high
            self.setAccessibleName(told)
            self.update()

    def deck(self) -> QRectF:
        """The keys without their names."""
        pad = theme.px(PAD)
        return QRectF(pad, 0, self.width() - 2 * pad, self.height() - theme.px(2.4))

    def key_box(self, note: int) -> QRectF:
        deck = self.deck()
        one, x = deck.width() / WHITES, deck.x() + deck.width() * edge(note) / WHITES
        return QRectF(x, 0, one * BLACK_WIDE, deck.height() * BLACK_HIGH) if is_black(note) else QRectF(x, 0, one, deck.height())

    def note_at(self, at: QPointF) -> int | None:
        if not self.deck().contains(at):
            return None
        notes = sorted(range(FIRST, LAST + 1), key=is_black, reverse=True)
        return next((n for n in notes if self.key_box(n).contains(at)), None)

    def light(self, aim: tuple[int, int] | None) -> None:
        if aim != self.aim:
            self.aim = aim
            self.update()

    # playing

    def _hover(self, note: int | None) -> None:
        if note != self.hovered:
            self.hovered = note
            can = note is not None and self.page.can_play(note)
            self.setCursor(Cursor.PointingHandCursor if can else Cursor.ArrowCursor)
            self.setToolTip("" if note is None or can else self.page.why_not(note))
            self.update()

    def press(self, note: int | None) -> None:
        if note != self.down:
            self.down = note
            if note is not None:
                self.at = note
                self.page.play(note)
            self.update()

    def mousePressEvent(self, e):
        if e.button() == Left:
            self.press(self.note_at(e.position()))

    def mouseMoveEvent(self, e):
        note = self.note_at(e.position())
        self._hover(note)
        if e.buttons() & Left:
            self.press(note)

    def mouseReleaseEvent(self, e):
        self.down = None
        self.update()

    def leaveEvent(self, e):
        self._hover(None)

    def focusInEvent(self, e):
        if e.reason() in BY_KEY and not self.low <= self.at <= self.high and self.low <= self.high:
            self.at = max(FIRST, min(LAST, self.low))
        super().focusInEvent(e)

    def keyPressEvent(self, e):
        ways = {Key.Key_Left: -1, Key.Key_Down: -1, Key.Key_Right: 1, Key.Key_Up: 1, Key.Key_PageUp: 12, Key.Key_PageDown: -12,
                Key.Key_Home: -127, Key.Key_End: 127}
        if e.key() in ENTER and self.page.enter():
            return
        if e.key() in ways:
            self.at = max(FIRST, min(LAST, self.at + ways[e.key()]))
            self.setAccessibleDescription(words.note(self.at))
        elif e.key() in ENTER or e.key() == Key.Key_Space:
            if not e.isAutoRepeat():
                self.page.play(self.at)
        else:
            return super().keyPressEvent(e)
        self.show_ring()

    # drawing

    def paintEvent(self, e):
        p, deck, thin = QPainter(self), self.deck(), theme.rem * .075
        p.setRenderHint(AA)
        p.fillRect(deck, theme.key_line)
        ivory, blue = QColor(theme.white_key), QColor(theme.select)
        ivory.setAlphaF(.86)
        blue.setAlphaF(.8)
        by_key = self.ring and self.hasFocus()
        pointed = self.down or self.hovered or (self.at if by_key else None)
        for note in sorted(range(FIRST, LAST + 1), key=is_black):
            box, on = self.key_box(note), self.low <= note <= self.high
            if is_black(note):
                p.fillRect(box, theme.select if on and note in (self.low, self.high) else theme.black_key)     # the white ones tell the rest
            else:
                p.fillRect(box, ivory)
                if on:
                    p.fillRect(box, blue)
                if note > FIRST:
                    p.fillRect(QRectF(box.x() - thin / 2, 0, thin, deck.height()), theme.key_line)
            if note == self.down:
                p.fillRect(box, theme.fill if on else black(.2))
            elif note == pointed:
                p.fillRect(box, white(.22) if on or is_black(note) else black(.12))
        p.fillRect(QRectF(deck.x(), theme.px(.1), deck.width(), theme.px(1.1)), fade(theme.px(.1), theme.px(1.2), (0, black(.5)), (1, black(0))))
        p.setPen(QPen(theme.key_line, 2 * thin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(deck)
        if self.aim:
            left, right = self.key_box(self.aim[0]).left(), deck.x() + deck.width() * edge(self.aim[1] + 1) / WHITES
            theme.ring(p, QRectF(left, 0, right - left, deck.height()), .1)
        if by_key:
            theme.ring(p, self.key_box(self.at).adjusted(1, 1, -1, -1), .1, theme.text if self.low <= self.at <= self.high else theme.select)
        self._names(p, deck, pointed)

    def _names(self, p: QPainter, deck: QRectF, pointed: int | None) -> None:
        font, middle, one = theme.font(1.1, 650, narrow_zero=True), deck.bottom() + 1.11 * theme.rem, deck.width() / WHITES
        line = QRectF(0, middle - theme.rem, 0, 2 * theme.rem)
        for note in (FIRST, *range(36, LAST, 12), LAST):
            name = words.note(note)
            wide = width_of(name, font)
            x = deck.x() + one * (edge(note) + .5) - wide / 2
            write(p, line.translated(x, 0), name, font, theme.text)
            if note == 60:
                write(p, line.translated(x + wide + .4 * theme.rem, 0), "middle C", theme.font(1, 550), theme.soft)
        if pointed is not None:
            name, wide = words.note(pointed), width_of(words.note(pointed), font) + .7 * theme.rem
            x = max(deck.x(), min(deck.right() - wide, self.key_box(pointed).center().x() - wide / 2))
            box = QRectF(x, middle - .75 * theme.rem, wide, 1.5 * theme.rem)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(theme.text)
            p.drawRoundedRect(box, .15 * theme.rem, .15 * theme.rem)
            write(p, box, name, font, theme.low, Align.AlignHCenter)


class Readout(QWidget):
    """The key under his hand while he drags, or what a drop would do."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.text = ""
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def say(self, text: str, x: float) -> None:
        """x is a place in the field. Just under the top of the keys, where nothing is hidden."""
        field, keys = self.parentWidget().field, self.parentWidget().keys
        wide, high = round(width_of(text, self._font()) + 1.4 * theme.rem), theme.px(2.2)
        left, right = field.x() + field.inner().x(), field.x() + field.inner().right() + 1
        self.setGeometry(max(left, min(right - wide, round(field.x() + x - wide / 2))), keys.y() + theme.px(.5), wide, high)
        if text != self.text:
            self.text = text
            self.setAccessibleName(text)
        self.update()
        self.show()
        self.raise_()

    @staticmethod
    def _font() -> QFont:
        return theme.font(1.35, 700, narrow_zero=True)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(AA)
        p.setPen(QPen(theme.low, theme.thin(.1)))
        p.setBrush(theme.text)
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), .2 * theme.rem, .2 * theme.rem)
        write(p, self.rect(), self.text, self._font(), theme.low, Align.AlignHCenter)


# --- the selected part

class Reading(NumberBox):
    """The number over a slider. It stands on the metal, and becomes a box when he goes to it to type."""
    PAD = .45

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setAlignment(Align.AlignRight)
        self.textEdited.connect(lambda text: self._arrange())

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self._arrange()

    def _arrange(self) -> None:
        pad, body = theme.px(self.PAD), self.body()
        self._words, self._stacked = [], False
        wide = max(theme.px(3.2), math.ceil(width_of(self.text(), self._font())) + 2 * pad + 4)
        self._box = QRect(body.right() + 1 - min(wide, body.width()), body.y(), min(wide, body.width()), body.height())
        room = self.rect()
        self.setTextMargins(self._box.x() - room.x(), self._box.y() - room.y(), room.right() - self._box.right() + pad - 2, room.bottom() - self._box.bottom())
        self.setFont(self._font())
        colors = self.palette()
        colors.setColor(QPalette.ColorRole.Text, theme.text)
        colors.setColor(QPalette.ColorRole.Highlight, theme.select)
        colors.setColor(QPalette.ColorRole.HighlightedText, theme.on_select)
        self.setPalette(colors)

    def paintEvent(self, e):
        p, pad, amber = QPainter(self), theme.px(self.PAD), self.was is not None
        old, small = f"was {shown(self.as_text(self.was))}" if amber else "", theme.font(1.1, 550, tabular=True)
        if self.hasFocus():                     # what he types is not saved or changed yet, so only the old value is amber
            theme.number_box(p, self._box)
            box = QRectF(self._box)
            box.setLeft(max(0, self._box.x() - .3 * theme.rem - width_of(old, small) - 2 * pad))
            box.setRight(self._box.x() - .3 * theme.rem)
            if amber:
                theme.amber(p, box)
                write(p, box, *squeeze(old, small, box.width() - pad), theme.on_changed, Align.AlignHCenter)
            QLineEdit.paintEvent(self, e)
            return theme.ring(p, self._box, .2) if self.ring else None
        text, font, end = shown(self.text()), self._font(), self._box.right() + 1 - pad
        if amber:
            wide = width_of(text, font) + .45 * theme.rem + width_of(old, small)
            box = QRectF(max(0, end - wide - pad), self._box.y(), 0, self._box.height())
            box.setRight(end + pad)
            theme.amber(p, box)
            write(p, box.adjusted(0, 0, -pad, 0), old, small, theme.on_changed, Align.AlignRight)
            end -= width_of(old, small) + .45 * theme.rem
        elif self.underMouse():
            theme.number_box(p, self._box)
        write(p, QRectF(0, self._box.y(), end, self._box.height()), text, font, theme.on_changed if amber else theme.text, Align.AlignRight)


class Head(Panel):
    """The blue sheet with the name of the part he is working on."""

    def paintEvent(self, e):
        super().paintEvent(e)
        QPainter(self).fillRect(0, self.height() - theme.px(.1), self.width(), theme.px(.1), theme.select_edge)


class Warning_(Part, QWidget):
    """A sign and a short sentence, for something he should know."""

    def __init__(self, text: str, parent: QWidget):
        super().__init__(parent)
        self.text = text
        self.setAccessibleName(text)

    def paintEvent(self, e):
        p, font = QPainter(self), theme.font(1.1, 650, tabular=True)
        icon = theme.px(1.15)
        text, font = squeeze(self.text, font, self.width() - icon - theme.px(.4))
        x = self.width() - width_of(text, font)
        IconPainter.paint(p, "warning", QRectF(x - icon - theme.px(.4), 0, icon, self.height()), theme.text)
        write(p, QRectF(x, 0, self.width() - x, self.height()), text, font, theme.text)


SLIDERS = {VOLUME: 99, PAN: 6, SEND: 99}        # how far each slider goes


class OwnReading(LeavesBox, Reading):
    pass


class OwnSlider(Leaves, Slider):
    pass


class KeyMapPage(Panel):
    def __init__(self, bench, window):
        super().__init__(parent=window)
        self.bench, self.window_ = bench, window
        self.kind: str | None = None
        self.held: int | None = None            # the id of the part whose keys he is moving
        self.dropping = False                   # something is being dragged over the page
        self._target: tuple | None = None
        self._project = self._asked = self._followed = self._filter = self._chosen = None
        self._own_kind = False                  # he has picked a kind himself
        self._later = QTimer(self, singleShot=True, interval=120)
        self._later.timeout.connect(lambda: self._show_changes())
        self.setAcceptDrops(True)
        self._make_library()
        self._make_middle()
        self._make_part()
        self._show_kind()

    def _make_library(self) -> None:
        left = self.left = Panel(edges="right", parent=self)
        self.title = Label("Library", 1.4, 700, parent=left)
        self.count = Label("", color=theme.soft, align=Align.AlignRight, parent=left)
        self.find = Find(self._to_list, left)
        self.kinds = {name: Kind(name, self.choose_kind, left) for name in KINDS}
        for kind in self.kinds.values():
            kind.beside = self._next_kind
        self.kind_name = Label("", 1.4, 700, parent=left)
        self.kind_count = Label("", color=theme.soft, align=Align.AlignRight, parent=left)
        self.list = Sounds(lambda key: drag.carry_sound(self.bench.library.get(*key)), left)
        self.list.setAccessibleName("Sounds")
        self.nothing = Lines(left, 1.05)
        self.hint = Lines(left)
        self.find.textChanged.connect(self._search)
        self.list.chosen.connect(lambda key: self.bench.hear(self.bench.library.get(*key)))
        self.list.opened.connect(lambda key: self.use(self.bench.library.get(*key), self.bench.selected))

    def _make_middle(self) -> None:
        self.heading = Label("Put sounds where you play them", 1.75, 700, spacing=-.01, parent=self)
        self.used = Label("", color=theme.soft, align=Align.AlignRight, parent=self)
        self.add = Button("Add a part", "plus", on_click=lambda: self.choose_for(self.bench.first_empty()), parent=self)
        shelf = self.shelf = Shelf("low", parent=self)
        self.shelf_title = Label("Played by computer only", 1.25, 700, parent=shelf)
        self.shelf_say = Label("Drag one down onto the keys and the QS7 keys play it too.", 1.05, color=theme.soft, align=Align.AlignRight, parent=shelf)
        self.shelf_empty = Label("", 1.1, color=theme.soft, parent=shelf)
        self.cards = [Card(self, i, shelf) for i in range(16)]
        self.field_title = Label("Played by QS7 keys and computer", 1.25, 700, parent=self)
        self.field_say = Label("Drag a block to move it. Drag an end to change its keys.", 1.05, color=theme.soft, align=Align.AlignRight, parent=self)
        self.field = Field(self)
        self.blocks, self.low_end, self.high_end = self.field.blocks, self.field.ends["low"], self.field.ends["high"]
        self.keys = Keyboard(self)
        self.readout = Readout(self)

    def _make_part(self) -> None:
        side = self.side = Panel(edges="left", parent=self)
        self.head = Head("select", soft=True, parent=side)
        self.name = Label("", 2.1, 700, theme.on_select, spacing=-.01, parent=self.head)
        self.origin = Label("", color=theme.on_select, parent=self.head)
        self.sliders: dict[str, Slider] = {}
        self.readings: dict[str, Reading] = {}
        self.steps: dict[str, Stepper] = {}
        self.labels: dict[str, Label] = {}
        for key in (*SLIDERS, OCTAVE, STEPS, LOW, HIGH):
            name, top = words.label(None, key), words.field(None, key)["max"]
            self.labels[key] = Label(name, parent=side)
            how = 0, lambda raw, key=key: words.text(None, key, raw), lambda typed, key=key: words.parse(None, key, typed), 0, top
            if key in SLIDERS:
                Box, Line = (Reading, Slider) if key == VOLUME else (OwnReading, OwnSlider)
                how = *how[:-1], top if key == VOLUME else SLIDERS[key]
                box = self.readings[key] = Box(*how, parent=side).fit(height=1.62)
                slider = self.sliders[key] = Line(0, SLIDERS[key], 0, bipolar=key == PAN, ticks=7 if key == PAN else 0, parent=side)
                parts = box, slider
            else:
                parts = (self.steps.setdefault(key, Stepper(*how, parent=side)),)
            for part in parts:
                part.setAccessibleName(name)
                part.changed.connect(lambda raw, gesture, key=key: self.change(key, raw, gesture))
            if key in (LOW, HIGH):
                parts[0].released.connect(self.release)
        self.sliders[PAN].home = self.sliders[PAN].away = self.readings[PAN].away = 3
        for what, *both in ("effect send", self.sliders[SEND], self.readings[SEND]), ("pan", self.sliders[PAN], self.readings[PAN]):
            for control in both:
                control.setToolTip(f"Type own to use the {words.OWN} {what}")
        self.played = Label("Played by", parent=side)
        self.silent = Warning_("Nothing plays this part.", side)
        self.by_keys, self.by_computer = Switch("QS7 keys", parent=side), Switch("Computer", parent=side)
        for switch, key in (self.by_keys, KEYS), (self.by_computer, COMPUTER):
            switch.setAccessibleName(words.label(None, key))
            switch.changed.connect(lambda on, gesture, key=key: self.change(key, on, gesture))
        self.open_sound = Button("Open the sound", strong=True, on_click=lambda: self.window_.go("Sound"), parent=side)
        self.empty = Label("There is no sound in this part yet.", color=theme.soft, parent=side)
        self.choose = Button("Choose a sound", strong=True, on_click=lambda: self.choose_for(self.bench.selected), parent=side)
        self.changes = ChangesPanel("Changed since the last save", side)
        self.changes.put_back.connect(lambda: self.edit(self.bench.project.revert_all))
        self._for_a_part = [*self.sliders.values(), *self.readings.values(), *self.steps.values(), *self.labels.values(),
                            self.played, self.by_keys, self.by_computer, self.open_sound]

    # what he does

    def edit(self, do: Callable, *a) -> None:
        """Change the project. What cannot be done is said in a sentence."""
        try:
            do(*a)
        except ProjectError as e:
            self.bench.said.emit(str(e))
        except IndexError:
            pass

    def change(self, key: str, raw: int, gesture: object) -> None:
        part = self.bench.part
        if part:
            if key in (LOW, HIGH):
                self.hold(part.uid)
            self.edit(self.bench.project.set, self.bench.selected, key, raw, None, gesture)

    def hold(self, uid: int) -> None:
        """He is moving this part's keys. Until release() no block changes rows."""
        self.held = uid

    def release(self) -> None:
        if self.held is not None:
            self.field.settle(self.held)
            self.held = None
            self.refresh()

    def choose_for(self, part: int | None) -> None:
        if part is not None:
            self.window_.choose_sound(part)

    def use(self, sound: Sound | None, part: int) -> None:
        """Put a sound in a part, unless it is there already with what he changed inside it."""
        if sound and not self.bench.has(part, sound):
            self.edit(self.bench.put, sound, part)

    def enter(self) -> bool:
        """Enter, from wherever the keys are: put the sound he is trying in the part he is working on."""
        if not self.bench.hearing:
            return False
        self.use(self.bench.hearing, self.bench.selected)
        return True

    def _to_list(self) -> None:
        self.list.setFocus(Qt.FocusReason.TabFocusReason)
        if self.list.key is None:
            QApplication.sendEvent(self.list, QKeyEvent(QEvent.Type.KeyPress, Key.Key_Down, Qt.KeyboardModifier.NoModifier))

    def _search(self, text: str) -> None:
        """In the kind he picked, or in all of them if he did not pick one."""
        if text and not self._own_kind:
            self.kind = None
            self._show_kind()
        self._follow_kind(self.bench.part)
        self._list()

    def choose_kind(self, name: str) -> None:
        self.kind, self._own_kind = None if self.kind == name else name, True
        self._show_kind()
        self._list()

    def _next_kind(self, kind: Kind, way: int) -> None:
        kinds = list(self.kinds.values())
        kinds[(kinds.index(kind) + way) % len(kinds)].setFocus(Qt.FocusReason.TabFocusReason)

    def _follow_kind(self, part: Used | None) -> None:
        """Until he picks a kind or looks for a name, the list shows the kind of sound he is working on."""
        sound = part and self.bench.library.get(part.bank, part.number)
        if sound and not self._own_kind and not self.find.text():
            self.kind = sound.kind
            self._show_kind()

    def _show_kind(self) -> None:
        stop = self.kind or KINDS[0]
        for name, kind in self.kinds.items():
            kind.setChecked(name == self.kind)
            kind.setFocusPolicy(Focus.TabFocus if name == stop else Focus.NoFocus)

    # playing the keys on the screen

    def why_not(self, note: int) -> str:
        part = self.bench.part
        if self.bench.hearing:
            return ""
        if why := self.bench.silent_because():
            return why.replace("in the Key map", "at the right")
        low, high = part.get(LOW), part.get(HIGH)
        return "" if low <= note <= high else f"{part.name} plays {between(low, high)}"

    def can_play(self, note: int) -> bool:
        return not self.why_not(note)

    def play(self, note: int) -> None:
        part = self.bench.part
        if self.can_play(note):
            self.bench.session.play(self.bench.heard_part, (note,), .6)
        elif part and self.bench.silent_because():
            self.bench.said.emit(self.why_not(note) + ".")

    # dropping sounds and cards

    def _aim(self, mime, at: QPoint) -> tuple[str, Callable | None, Place | None, int | None, float]:
        """What a drop here would do: the words, how (None: it cannot), the place, the part under it, and where to say it."""
        bench, field = self.bench, self.field
        sound, card = drag.carried_sound(mime, bench.library), drag.carried_part(mime)
        parts, new = bench.project.now.parts, bench.first_empty()
        if card is not None and parts[card] is None or sound is None and card is None:
            return "", None, None, None, 0
        in_field, on_shelf = field.mapFrom(self, at), self.shelf.geometry().contains(at)
        over = next((i for i, w in enumerate(self.cards if on_shelf else self.blocks)
                     if w.isVisibleTo(self) and QRect(w.mapTo(self, QPoint()), w.size()).contains(at)), None)
        middle = field.inner().center().x()
        if over is not None and sound:
            there, spot = parts[over], self.cards[over] if on_shelf else self.blocks[over]
            x = field.mapFrom(self, spot.mapTo(self, spot.rect().center())).x()
            if (there.bank, there.number) == (sound.bank, sound.number):
                return f"Part {over + 1} already has {there.name}", None, None, over, x
            return f"Use it in part {over + 1} instead of {there.name}", lambda: self.use(sound, over), None, over, x
        if on_shelf and card is not None:
            return "", None, None, None, 0
        if sound and new is None:
            on_keys = field.geometry().contains(at) or self.keys.geometry().contains(at)
            return ("All 16 parts are in use" if on_keys or on_shelf else ""), None, None, None, middle
        if on_shelf:
            return "Only the computer plays it", lambda: self._add(sound, new, 0, 127, False), None, None, middle
        place = field.place
        if over is not None:                    # a card on a block: the same keys
            low, high = field.on[over]
            row = None
        elif field.geometry().contains(at):
            if not (place and place.row is not None and field.place_box().contains(in_field)):
                row = next((r for r in range(field.count) if field.row_box(r).contains(in_field)), None)
                note = bisect_right(EDGES, (in_field.x() - field.inner().x()) * WHITES / field.inner().width()) - 1
                gap = row is not None and next((g for g in field.gaps(row) if g[0] <= note <= g[1]), None)
                if not gap:
                    return "", None, None, None, 0
                place = Place(*field.zone(note, *gap), row, ("",))
            row = place.row
            low, high = field.whole(place.low, place.high)
        elif (note := self.keys.note_at(QPointF(self.keys.mapFrom(self, at)))) is not None:
            row, (low, high) = None, field.whole(*field.zone(note))
        else:
            return "", None, None, None, 0
        a, b = seen(low, high)
        name = field.neighbor(a, b)
        told = "All the keys" if (low, high) == (0, 127) else between(low, high)
        text = f"{told}, layered with {name}" if name else told
        do = (lambda: self._put_on_keys(card, low, high)) if card is not None else (lambda: self._add(sound, new, low, high, True))
        return text, do, Place(a, b, row, (told, "")), over, field.across((edge(a) + edge(b + 1)) / 2)

    def _add(self, sound: Sound, part: int, low: int, high: int, keys: bool) -> None:
        self.edit(self.bench.project.add, part, sound, low, high, keys)
        self.bench.select(part)

    def _put_on_keys(self, part: int, low: int, high: int) -> None:
        gesture = object()
        self.edit(self.bench.project.set, part, KEYS, 1, None, gesture)
        self.edit(self.bench.project.set_range, part, low, high, gesture)
        self.bench.select(part)

    def aimed_at(self, part: int) -> bool:
        return self._target is not None and self._target[3] == part

    def _show_aim(self, target: tuple | None) -> None:
        before, self._target = self._target, target
        text, do, place, over, x = target or ("", None, None, None, 0)
        self.dropping = target is not None
        self.field.aim = place if place and place.row is not None else None
        self.keys.light(place and (place.low, place.high))
        self.shelf.glow(bool(do) and place is None and over is None)
        self.field.update()
        for part in {before and before[3], over} - {None}:
            self.cards[part].update()
            self.blocks[part].update()
        if text:
            self.readout.say(text, x)
        else:
            self.readout.hide()

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(drag.SOUND) or e.mimeData().hasFormat(drag.PART):
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        target = self._aim(e.mimeData(), e.position().toPoint())
        self._show_aim(target)
        e.setDropAction(Qt.DropAction.CopyAction)
        e.setAccepted(target[1] is not None)

    def dragLeaveEvent(self, e):
        self._show_aim(None)

    def dropEvent(self, e):
        do = self._aim(e.mimeData(), e.position().toPoint())[1]
        self._show_aim(None)
        if do:
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()
            do()

    # drawing it all again

    def refresh(self) -> None:
        bench, project = self.bench, self.bench.project
        part, parts = bench.part, project.now.parts
        if project is not self._project:
            self._project, self.held, self.field.rows, self._own_kind = project, None, {}, False
            self.kind = self._chosen = None
            self._show_kind()
        chosen = bench.selected, part and part.uid
        if chosen != self._chosen:
            self._chosen = chosen
            self._follow_kind(part)
            for hand in [w.hand for w in (*self.sliders.values(), *self.readings.values(), *(s.box for s in self.steps.values()), *self.field.ends.values())]:
                if not hand.holding:
                    hand.end()                  # what he does to the next part is a step of its own
            self.field.order()
        changes = project.changes()
        self._list()
        self._middle(changes)
        self._part(part)
        if self.held is not None and len(changes) > 8:
            self._later.start()                 # a long list takes too long to place at every key he crosses
        else:
            self._show_changes(changes)
        count = sum(p is not None for p in parts)
        self.used.set_text(f"{count} of 16 parts used" if count < 16 else "All 16 parts are used")
        self.add.setEnabled(count < 16)
        self.add.setToolTip("" if count < 16 else "The QS7 plays 16 parts at most, and all are used")

    def _show_changes(self, changes: list[Change] | None = None) -> None:
        project = self.bench.project
        self._later.stop()
        self.changes.set_rows([(ch.where, ch.what, f"{ch.old} to {ch.new}", lambda ch=ch: self.edit(project.revert, ch))
                               for ch in (project.changes() if changes is None else changes)])

    def _list(self) -> None:
        """The sounds of the kind he chose, or that he looks for. Made again only when something in it is different."""
        bench, find = self.bench, self.find.text()
        library, hearing, part = bench.library, bench.hearing, bench.part
        used: dict[tuple[int, int], list[str]] = {}
        for i, p in enumerate(bench.project.now.parts):
            if p:
                used.setdefault((p.bank, p.number), []).append(str(i + 1))
        filtered = find, self.kind, id(library.sounds)
        asked = filtered, hearing and (hearing.bank, hearing.number), tuple((k, tuple(v)) for k, v in used.items())
        if asked != self._asked:
            self._asked, rows, bank = asked, [], None
            sounds = library.find(find, self.kind)
            for s in sounds:
                if s.bank != bank:
                    bank = s.bank
                    rows.append(Row(f"{c.BANKS[bank]} bank", heading=True))
                at = used.get((s.bank, s.number), [])
                note = "trying it" if s == hearing else f"in use, part{'s' * (len(at) > 1)} {', '.join(at)}" if at else ""
                rows.append(Row(s.name, f"{s.number:03d}", note, (s.bank, s.number)))
            self.list.set_rows(rows)
            self.count.set_text(f"{len(library.sounds)} sounds")
            self.kind_name.set_text(self.kind or "All sounds")
            self.kind_count.set_text(f"{len(sounds)} sound{'s' if len(sounds) != 1 else ''}")
            self._head(self.kind_name, self.kind_count, 17.43)
            others = len(library.find(find)) if not sounds and self.kind else 0
            self.nothing.set_text("" if sounds else f"No {self.kind} sound has that name or number. The other kinds have {others}." if others
                                  else "No sound has that name or number.")
            self.nothing.setVisible(not sounds)
        mine = part and (part.bank, part.number)
        followed = filtered, id(bench.project), part and part.uid, mine
        if followed != self._followed:
            another, self._followed = not self._followed or self._followed[0] != filtered, followed
            if another:
                self.list.verticalScrollBar().setValue(0)
            if not hearing:
                self.list.select(mine)
        where = f"part {bench.selected + 1}"
        self.hint.set_text(f"Trying {hearing.name}. Click it again to stop. Enter puts it in {where}." if hearing
                           else "Click a sound to hear it on the QS7. Drag it onto a part to use it.")

    def _middle(self, changes: list[Change]) -> None:
        """Every part, on a card or as a block, with the old value of what he changed."""
        bench, parts = self.bench, self.bench.project.now.parts
        was: dict[tuple[int, str], str] = {}
        more: dict[int, list[Fact]] = {}
        for ch in changes:
            if ch.layer is None and ch.key:
                was[ch.part, ch.key] = ch.old
            elif ch.key:
                more.setdefault(ch.part, []).append(Fact(f"Sound {ch.layer + 1} {ch.what[0].lower()}{ch.what[1:]}", ch.new, ch.old))
            elif ch.what == SOUND:
                more.setdefault(ch.part, []).append(Fact("Sound", "", ch.old))
            elif ch.what == ADDED:
                more.setdefault(ch.part, []).append(Fact("New part", "", ch.old))
            elif ch.what == MOVED:
                more.setdefault(ch.part, []).append(Fact("Part", ch.new, ch.old))
        states, cards = {}, []
        for i, part in enumerate(parts):
            if part is None:
                continue
            fact = lambda key, word="": Fact(word or words.label(None, key), words.text(None, key, part.get(key)), was.get((i, key), ""))
            tuning = [fact(key) for key, zero in ((OCTAVE, 2), (STEPS, 12)) if part.get(key) != zero or (i, key) in was]
            off = [] if part.on else [Fact("", "Off")]
            if part.get(KEYS):
                quiet = [] if part.get(COMPUTER) else [Fact("Computer", "off", was.get((i, COMPUTER), ""))]
                facts = (*off, *map(fact, (VOLUME, PAN, SEND)), *tuning, *quiet)
                states[i] = State(part.name, part.get(LOW), part.get(HIGH), was.get((i, LOW), ""), was.get((i, HIGH), ""),
                                  i == bench.selected, part.on, facts, tuple(more.get(i, ())))
            else:
                silent = [] if part.get(COMPUTER) else [Fact("", "Nothing plays it")]
                cards.append(i)
                self.cards[i].set(part.name, (*off, *silent, fact(VOLUME), *tuning), i == bench.selected)
        self.field.refresh(states)
        chosen = bench.part
        self.keys.set(*((chosen.get(LOW), chosen.get(HIGH), chosen.name) if chosen else (1, 0, "")))
        shown_now = [card.part for card in self.cards if card.isVisibleTo(self.shelf)]
        if cards != shown_now or not self._placed:
            for card in self.cards:
                card.setVisible(card.part in cards)
            self.arrange()
        self.shelf_say.setVisible(bool(cards))
        self.shelf_empty.set_text("" if cards else "Drag a block up here and only the computer plays it." if states else "No parts yet.")

    def _part(self, part: Used | None) -> None:
        """The column at the right."""
        project, at = self.bench.project, self.bench.selected
        there = part is not None
        if self._there is not there:
            self._there = there
            for w in self._for_a_part:
                w.setVisible(there)
            self.choose.setVisible(not there)
            self.empty.setVisible(not there)
        self.silent.setVisible(there and not part.get(KEYS) and not part.get(COMPUTER))
        if not there:
            self.name.set_text(f"Part {at + 1}")
            self.origin.set_text("Empty")
            return
        self.name.set_text(part.name)
        self.origin.set_text(f"Part {at + 1}, {part.origin}" + ("" if part.on else ", off in the Mixer"))
        for controls in (self.sliders, self.readings, self.steps):
            for key, control in controls.items():
                control.set_value(part.get(key))
                control.was = project.was(at, key)
        self.by_keys.set_value(part.get(KEYS))
        self.by_computer.set_value(part.get(COMPUTER))

    # placing

    _placed = False
    _there: bool | None = None                  # whether the column at the right shows a part

    def restyle(self) -> None:
        super().restyle()
        self.arrange()

    def resizeEvent(self, e):
        self.arrange()

    def arrange(self) -> None:
        if self.width() < 200 or not hasattr(self, "changes"):
            return
        self._placed = True
        px, wide, high = theme.px, self.width(), self.height()
        left = round(max(px(16.8), min(px(22), wide * .175)))
        right = round(max(px(18.8), min(px(22.9), wide * .195833)))
        self.left.setGeometry(0, 0, left, high)
        self.side.setGeometry(wide - right, 0, right, high)
        self._arrange_library(left - px(.1), high)
        self._arrange_middle(left, wide - left - right, high)
        self._arrange_part(right, high)

    def _arrange_library(self, wide: int, high: int) -> None:
        px, pad = theme.px, theme.px(1.2)
        self._head(self.title, self.count, 1)
        self.find.setGeometry(pad, px(3.38), wide - 2 * pad, px(2.3))
        cells = iter(self.kinds.values())
        for row, across in enumerate((3, 3, 2, 3, 2)):
            top, bottom = px(6.5 + 1.95 * row), px(6.5 + 1.95 * (row + 1))
            for i in range(across):
                x = wide * i // across
                next(cells).setGeometry(x, top, wide * (i + 1) // across - x, bottom - top)
        self._head(self.kind_name, self.kind_count, 17.43)
        y = px(19.65)
        here = self.list.currentIndex()
        in_sight = here.isValid() and self.list.viewport().rect().intersects(self.list.visualRect(here))
        self.list.setGeometry(0, y, wide, high - y - px(3.95))
        if in_sight:
            self.list.scrollTo(here)            # the message line made the list lower, and he is on its last row
        self.nothing.setGeometry(pad, y + px(1), wide - 2 * pad, px(5))
        self.hint.setGeometry(pad, high - px(3.95) + px(.7), wide - 2 * pad, px(3))

    def _head(self, name: Label, count: Label, top: float) -> None:
        """A name at the left and a count at the right, over a part of the library."""
        px, pad, wide = theme.px, theme.px(1.2), self.left.width() - theme.px(.1)
        need = min(name.sizeHint().width() + 2, wide - 2 * pad)
        name.setGeometry(pad, px(top), need, px(1.68))
        count.setGeometry(pad + need, px(top + .1), wide - 2 * pad - need, px(1.68))

    def _arrange_middle(self, x: int, wide: int, high: int) -> None:
        px, rim, pad = theme.px, theme.rim, theme.px(PAD)
        inner = wide - 2 * pad
        add = self.add.sizeHint()
        self.add.setGeometry(x + wide - pad - add.width() + rim, (px(3.9) - add.height()) // 2, add.width(), add.height())
        self.heading.setGeometry(x + pad, 0, min(self.heading.sizeHint().width() + 2, inner), px(3.9))
        used = self.heading.geometry().right() + px(1)
        self.used.setGeometry(used, 0, self.add.x() + rim - px(.9) - used, px(3.9))

        cards = [card for card in self.cards if card.isVisibleTo(self.shelf)]
        across, rows, card_high, gap = shelf_grid(len(cards))
        body = rows * card_high + (rows - 1) * gap
        self.shelf.setGeometry(x, px(3.9), wide, px(3 + body + .95 + .05))
        self._say(self.shelf_title, self.shelf_say, pad, px(.85), inner)
        self.shelf_empty.setGeometry(pad, px(3), inner, px(4.2))
        between_cards, top = px(.6), px(3)
        for i, card in enumerate(cards):
            at, row = i % across, i // across
            one = (inner - between_cards * (across - 1)) / across
            a, b = round(pad + at * (one + between_cards)), round(pad + at * (one + between_cards) + one)
            y = top + px(row * (card_high + gap))
            card.setGeometry(a - rim, y - rim, b - a + 2 * rim, px(card_high) + 2 * rim)

        y = self.shelf.geometry().bottom() + 1
        self._say(self.field_title, self.field_say, x + pad, y + px(.9), inner)
        y += px(2.9)
        keys = px(10.7)
        self.field.setGeometry(x, y, wide, high - keys - y)
        self.keys.setGeometry(x, high - keys, wide, keys)
        self.field.arrange()

    @staticmethod
    def _say(title: Label, say: Label, x: int, y: int, wide: int) -> None:
        need = min(title.sizeHint().width() + 2, wide)
        title.setGeometry(x, y, need, theme.px(1.5))
        gap = theme.px(1)
        say.setGeometry(x + need + gap, y + theme.px(.08), max(0, wide - need - gap), theme.px(1.5))

    def _arrange_part(self, wide: int, high: int) -> None:
        px, rim, line = theme.px, theme.rim, theme.px(.1)
        pad = line + px(1.2)
        inner = wide - pad - px(1.2)
        self.head.setGeometry(line, 0, wide - line, px(5.23))
        self.name.setGeometry(px(1.2), px(.75), inner, px(2.31))
        self.origin.setGeometry(px(1.2), px(3.06), inner, px(1.32))
        y = 5.93
        for key, slider in self.sliders.items():
            label, reading = self.labels[key], self.readings[key]
            need = label.sizeHint().width() + 2
            label.setGeometry(pad, px(y + .1), need, px(1.62))
            over = px(Reading.PAD) + rim
            reading.setGeometry(pad + need + px(.4), px(y) - rim, inner - need - px(.4) + over, px(1.62) + 2 * rim)
            tall = slider.sizeHint().height()
            slider.setGeometry(pad - slider.inset, px(y + 2.37) - tall // 2, inner + 2 * slider.inset, tall)
            y += 3.77
        half = (inner - px(1)) // 2
        for i, (key, stepper) in enumerate(self.steps.items()):
            x, top = pad + i % 2 * (inner - half), y + i // 2 * 4.22
            self.labels[key].setGeometry(x, px(top), half, px(1.32))
            stepper.setGeometry(x - rim, px(top + 1.57) - rim, half + 2 * rim, px(2.1) + 2 * rim)
        need = self.played.sizeHint().width() + 2
        self.played.setGeometry(pad, px(25.78), need, px(1.32))
        self.silent.setGeometry(pad + need + px(.3), px(25.78), inner - need - px(.3), px(1.32))
        for i, switch in enumerate((self.by_keys, self.by_computer)):
            size = switch.sizeHint()
            switch.setGeometry(pad + i * (inner - half) - rim, px(27.35) - rim, min(size.width(), half + 2 * rim), size.height())
        self.open_sound.setGeometry(pad - rim, px(29.6) - rim, inner + 2 * rim, px(2.6) + 2 * rim)
        self.empty.setGeometry(pad, px(6.2), inner, px(1.5))
        self.choose.setGeometry(pad - rim, px(8.4) - rim, inner + 2 * rim, px(2.6) + 2 * rim)
        self.changes.setGeometry(line + px(.5), px(33.2), wide - line - px(1), high - px(33.2))

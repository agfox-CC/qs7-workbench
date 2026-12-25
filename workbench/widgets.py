"""The shared parts he touches: buttons, sliders, faders, number boxes, switches, lists.

Every control keeps theme.rim of room around what it draws, for its shadow and its focus ring: place it that much larger.
Sizes are in rem and can be changed for one control with fit(). set_value() is always silent. changed(value, gesture) carries
the same gesture object from press to release, and for wheel, key and plus or minus steps less than 0.6 seconds apart.
"""
from __future__ import annotations

import math
import time
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from PySide6.QtCore import QAbstractListModel, QEvent, QMimeData, QModelIndex, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QDrag, QFont, QFontMetricsF, QKeySequence, QPainter, QPainterPath, QPalette, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QApplication, QFrame, QLineEdit, QListView, QScrollArea, QSizePolicy,
                               QStyledItemDelegate, QWidget)
from shiboken6 import isValid

from . import caps
from .theme import AA, theme, white

Left, Key, Reason = Qt.MouseButton.LeftButton, Qt.Key, Qt.FocusReason
BY_KEY = (Reason.TabFocusReason, Reason.BacktabFocusReason, Reason.ShortcutFocusReason)
NOT_HIS_DOING = (Reason.ActiveWindowFocusReason, Reason.PopupFocusReason, Reason.MenuBarFocusReason)
STEPS = {Key.Key_Up: 1, Key.Key_Right: 1, Key.Key_Down: -1, Key.Key_Left: -1, Key.Key_PageUp: 10, Key.Key_PageDown: -10}
ENTER = (Key.Key_Return, Key.Key_Enter)
FINE = .2           # how much of the mouse's way counts while Shift is held
TOGETHER = 600      # milliseconds: wheel and key steps closer than this are one undo step


def shown(text: str) -> str:
    """A true minus sign in front of a number. The hyphen in a key name such as C-2 stays."""
    return re.sub(r"(?<!\w)-(?=\d)", "\u2212", text)


def width_of(text: str, font: QFont) -> float:
    return QFontMetricsF(font).horizontalAdvance(text)


def squeeze(text: str, font: QFont, room: float) -> tuple[str, QFont]:
    """Text that fits: a little smaller first, then cut short with dots."""
    size = font.pixelSize()
    for smaller in range(size, max(1, math.ceil(size * .8)) - 1, -1):
        font.setPixelSize(smaller)
        if width_of(text, font) <= room:
            return text, font
    return QFontMetricsF(font).elidedText(text, Qt.TextElideMode.ElideRight, max(0, room)), font


def write(painter: QPainter, box: QRect | QRectF, text: str, font: QFont, color: QColor, align=Qt.AlignmentFlag.AlignLeft) -> None:
    """One line of text, in the middle of the box from top to bottom."""
    painter.setFont(font)
    painter.setPen(color)
    painter.drawText(QRectF(box), int(align | Qt.AlignmentFlag.AlignVCenter | Qt.TextFlag.TextSingleLine | Qt.TextFlag.TextDontClip), text)


# --- icons

class IconPainter:
    """Icons drawn with a pen, because the font has none. On a sheet of 24 by 24."""
    SHAPES = {
        "undo": "M8.5 5 L4 9.5 L8.5 14 M4.5 9.5 H14 A9 9.5 10 10 90 -180 H11",
        "redo": "M15.5 5 L20 9.5 L15.5 14 M19.5 9.5 H10 A5 9.5 10 10 90 180 H13",
        "plus": "M12 5 V19 M5 12 H19",
        "minus": "M5 12 H19",
        "search": "O10.5 10.5 6.5 M15.5 15.5 L20.5 20.5",
        "grip": "M8.5 5 H8.51 M15.5 5 H15.51 M8.5 12 H8.51 M15.5 12 H15.51 M8.5 19 H8.51 M15.5 19 H15.51",
        "check": "M3.5 12.6 L9 18.2 L20.5 6",
        "warning": "M12 4 L21 19.5 H3 Z M12 10 V14 M12 16.8 H12.01",
        "star": "M12 3.5 L14.6 9.1 L20.7 9.8 L16.2 14 L17.4 20.1 L12 17 L6.6 20.1 L7.8 14 L3.3 9.8 L9.4 9.1 Z",
        "play": "M8 5 L18.5 12 L8 19 Z",
        "stop": "M7 7 H17 V17 H7 Z",
        "chevron": "M9 5.5 L15.5 12 L9 18.5",
        "chevron_down": "M5.5 9 L12 15.5 L18.5 9",
        "swap": "M7.5 4.5 L3.5 8.5 L7.5 12.5 M4 8.5 H20 M16.5 11.5 L20.5 15.5 L16.5 19.5 M20 15.5 H4",
        "slide": "M7 7 L2 12 L7 17 M17 7 L22 12 L17 17 M2.5 12 H21.5",
        "close": "M6 6 L18 18 M18 6 L6 18",
        "folder": "M3.5 19 V5.5 H9.5 L12 8.5 H20.5 V19 Z",
        "pencil": "M4.5 19.5 L6 14.5 L16 4.5 L19.5 8 L9.5 18 Z M13.5 7 L17 10.5",
        "trash": "M4.5 7 H19.5 M9.5 7 V4 H14.5 V7 M6.5 7 L7.5 20 H16.5 L17.5 7 M10.5 11 V16 M13.5 11 V16",
    }
    SHAPES["star_off"] = SHAPES["star"]
    SOLID = ("star", "play", "stop")
    _paths: dict[str, QPainterPath] = {}

    @classmethod
    def _path(cls, name: str) -> QPainterPath:
        if name not in cls._paths:
            path, words = QPainterPath(), re.findall(r"[A-Z]|-?[\d.]+", cls.SHAPES[name])
            while words:
                letter = words.pop(0)
                n = []
                while words and not words[0].isalpha():
                    n.append(float(words.pop(0)))
                at = path.currentPosition()
                match letter:
                    case "M": path.moveTo(*n)
                    case "L": path.lineTo(*n)
                    case "H": path.lineTo(n[0], at.y())
                    case "V": path.lineTo(at.x(), n[0])
                    case "A": path.arcTo(*n)
                    case "O": path.addEllipse(QPointF(n[0], n[1]), n[2], n[2])
                    case "Z": path.closeSubpath()
            cls._paths[name] = path
        return cls._paths[name]

    @classmethod
    def paint(cls, painter: QPainter, name: str, box: QRect | QRectF, color: QColor) -> None:
        """In the middle of the box, as large as fits."""
        path, box = cls._path(name), QRectF(box)
        size = min(box.width(), box.height())
        painter.save()
        painter.setRenderHint(AA)
        painter.translate(box.center() - QPointF(size / 2, size / 2))
        painter.scale(size / 24, size / 24)
        painter.setPen(QPen(color, 3.4 if name == "grip" else 2.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(color if name in cls.SOLID else Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        painter.restore()


# --- what they share

class Part:
    """Its own sizes, the focus ring, and following the window. Goes in front of a Qt class."""
    rems: dict[str, float] = {}
    ring = False                # the ring shows when he got here by key, not by mouse

    def fit(self, **rems: float):
        """Other sizes for this one control, in rem. Their names are at the top of its class."""
        self.rems = {**self.rems, **rems}
        self.restyle()
        return self

    def restyle(self) -> None:
        """The window changed size, and every rem with it."""
        self.updateGeometry()
        self.update()

    def px(self, name: str) -> int:
        return theme.px(self.rems[name])

    def body(self) -> QRect:
        """What is drawn, without the room for shadow and ring."""
        return self.rect().adjusted(theme.rim, theme.rim, -theme.rim, -theme.rim)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def focusInEvent(self, e):
        if e.reason() not in NOT_HIS_DOING:
            self.ring = e.reason() in BY_KEY
        super().focusInEvent(e)
        self.update()

    def focusOutEvent(self, e):
        if e.reason() not in NOT_HIS_DOING:
            self.ring = False
        super().focusOutEvent(e)
        self.update()

    def show_ring(self) -> None:
        self.ring = True
        self.update()

    def draw_ring(self, painter: QPainter) -> None:
        if self.ring and self.hasFocus():
            theme.ring(painter, self.rect())


class Hand(QObject):
    """Makes the gesture objects: one from press to release, or one for as long as steps keep coming."""
    at_work: "Hand | None" = None       # the one with a gesture going on

    def __init__(self, part: QWidget, ended: Callable[[], None]):
        super().__init__(part)
        self.gesture = self._last = None
        self.holding = False
        self._ended = ended
        self.quiet = QTimer(self, singleShot=True, interval=TOGETHER)
        self.quiet.timeout.connect(self.end)

    def take(self, again: bool = False) -> object:
        """The mouse took hold. again: the second click of a double click belongs to the first."""
        self.end()
        self.gesture = self._last if again and self._last else object()
        self.holding, Hand.at_work = True, self
        return self.gesture

    def step(self) -> object:
        """One turn of the wheel or one press of a key."""
        self.gesture, Hand.at_work = self.gesture or object(), self
        if not self.holding:
            self.quiet.start()
        return self.gesture

    def end(self) -> None:
        if self.gesture:
            self.quiet.stop()
            self._last, self.gesture, self.holding = self.gesture, None, False
            self._ended()


def hands_on() -> bool:
    """He is in the middle of a drag, or of steps that belong together."""
    hand = Hand.at_work
    return QApplication.mouseButtons() != Qt.MouseButton.NoButton or hand is not None and isValid(hand) and hand.gesture is not None


class Stepping(Part):
    """Wheel and step keys, the same for everything with a number. Needs low, high, nudge() and jump()."""
    _turned = 0

    def wheelEvent(self, e):
        way = e.angleDelta().y() or e.angleDelta().x()
        if way * self._turned < 0:
            self._turned = 0
        self._turned += way                 # fine wheels send less than a whole step at a time
        steps = int(self._turned / 120)
        self._turned -= steps * 120
        if steps:
            finish_typing()                 # or that number comes back later, over what he sets now
            self.nudge(steps)
        e.accept()

    def step_key(self, e) -> bool:
        """Do what the key says. False: not one of ours."""
        if e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier):
            return False
        if e.key() in STEPS:
            self.nudge(STEPS[e.key()])
        elif e.key() in (Key.Key_Home, Key.Key_End):
            self.jump(self.low if e.key() == Key.Key_Home else self.high)
        else:
            return False
        self.show_ring()
        return True


class Ranged(Stepping):
    """One number from low to high. A stored number outside that is shown as it is, and only changes when he moves it."""
    home: int | None = None     # where a double click goes
    _was: int | None = None

    def _begin(self, low: int, high: int, value: int) -> None:
        self.low, self.high, self.value = low, high, value
        self.hand = Hand(self, self.released.emit)

    @property
    def was(self) -> int | None:
        """The last saved value when it is different, for the amber."""
        return self._was

    @was.setter
    def was(self, value: int | None) -> None:
        if value != self._was:
            self._was = value
            self.show_value()

    def held(self, value: float) -> float:
        return max(self.low, min(self.high, value))

    def seen(self, value: int) -> float:
        """Where in the range a stored number is shown, and where a pull or a step begins."""
        return self.held(value)

    def set_value(self, value: int) -> None:
        if value != self.value:
            self.value = value
            self.show_value()

    def show_value(self) -> None:
        self.setAccessibleDescription(str(self.value))
        self.update()

    def nudge(self, steps: int) -> None:
        self._go(self.seen(self.value) + steps, self.hand.step())

    def jump(self, value: int) -> None:
        self._go(value, self.hand.step())

    def go_home(self) -> None:
        gesture = self.hand.take(again=True)
        self._go(self.home, gesture)

    def _go(self, value: int, gesture: object) -> None:
        value = self.held(value)
        if value != self.held(self.value):
            self.value = value
            self.show_value()
            self.changed.emit(value, gesture)


class Leaves:
    """Goes in front of a control for something a part can leave to its sound: the number after the top, "sound's own".
    Turning and pulling never get there. He types it, or takes it from a menu. away: where it is shown and where steps begin
    from there, or None for the top, where the first step only gets to the top itself."""
    away: int | None = None

    def seen(self, value: int) -> float:
        return super().seen(value) if value <= self.high or self.away is None else self.away

    def nudge(self, steps: int) -> None:
        if self.value > self.high and self.away is None:
            self.jump(self.high)
        else:
            super().nudge(steps)

    def _go(self, value: int, gesture: object) -> None:
        value = max(self.low, min(self.high, value))
        if value != self.value:
            self.value = value
            self.show_value()
            self.changed.emit(value, gesture)


class LeavesBox(Leaves):
    """The same for a number box, where he can type it."""

    def nudge(self, steps: int) -> None:
        self.commit()                           # a step begins at what he typed, not at "own"
        super().nudge(steps)

    def held(self, value: float) -> float:
        return value if value == self.high + 1 else super().held(value)


# --- buttons

def finish_typing() -> None:
    """A click on a button takes a half typed number with it, as leaving the box does."""
    box = QApplication.focusWidget()
    if isinstance(box, NumberBox):
        box.commit()


class Press(Part, QAbstractButton):
    """Something to press, whatever it looks like. A click leaves the keys where they are, so that Space still plays the part."""

    def __init__(self, text: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setText(text)
        self.setAccessibleName(text)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, e):
        finish_typing()
        super().mousePressEvent(e)

    def keyPressEvent(self, e):
        if e.key() in ENTER:
            if not e.isAutoRepeat():
                self.show_ring()
                self.click()
        else:
            super().keyPressEvent(e)


class Button(Press):
    """Stands up from the panel and goes down while pressed. strong: the one main thing to do."""
    rems = dict(height=2.1, pad=.75, gap=.45, size=1.05, icon=1.26)
    weight = 600

    def __init__(self, text: str, icon: str | None = None, strong: bool = False, 
                 on_click: Callable[[], None] | None = None, parent: QWidget | None = None):
        super().__init__(text, parent)
        if icon and icon not in IconPainter.SHAPES:
            raise KeyError(icon)
        self.icon_name = icon
        if strong:
            self.rems, self.weight = {**self.rems, "height": 2.6, "size": 1.2, "icon": 1.44}, 700
        if on_click:
            self.clicked.connect(lambda: on_click())

    def sizeHint(self) -> QSize:
        wide = 2 * (self.px("pad") + theme.thin(.08) + theme.rim)
        if self.text():
            wide += math.ceil(width_of(self.text(), theme.font(self.rems["size"], self.weight, tabular=True)))
        if self.icon_name:
            wide += self.px("icon") + (self.px("gap") if self.text() else 0)
        return QSize(wide, self.px("height") + 2 * theme.rim)

    def paintEvent(self, e):
        p = QPainter(self)
        if not self.isEnabled():
            p.setOpacity(.45)
        self.paint_face(p)
        self.paint_words(p, theme.text)
        p.setOpacity(1)
        self.draw_ring(p)

    def paint_face(self, p) -> None:
        theme.raised(p, self.body(), theme.btn_high if self.underMouse() and self.isEnabled() else theme.btn, self.isDown())

    def paint_words(self, p, color) -> None:
        body, icon = self.body(), self.px("icon") if self.icon_name else 0
        if self.isDown():
            body.translate(0, 1)
        gap = self.px("gap") if icon and self.text() else 0
        font = theme.font(self.rems["size"], self.weight, tabular=True)
        text, font = squeeze(self.text(), font, body.width() - icon - gap - theme.px(.3))
        wide = width_of(text, font)
        x = body.x() + (body.width() - icon - gap - wide) / 2
        if icon:
            IconPainter.paint(p, self.icon_name, QRect(round(x), body.y(), icon, body.height()), color)
        write(p, QRectF(x + icon + gap, body.y(), wide, body.height()), text, font, color)


class IconButton(Button):
    """Only an icon, flat until the mouse is on it. tip says what it does."""
    rems = dict(height=1.75, pad=0, gap=0, size=1, icon=1.32)

    def __init__(self, icon: str, tip: str, on_click: Callable[[], None] | None = None, parent: QWidget | None = None):
        super().__init__("", icon, on_click=on_click, parent=parent)
        self.setAccessibleName(tip)
        self.setToolTip(tip)
        self.color = theme.soft

    def sizeHint(self) -> QSize:
        return QSize(self.px("height") + 2 * theme.rim, self.px("height") + 2 * theme.rim)

    def set_icon(self, name: str) -> None:
        self.icon_name = name
        self.update()

    def paint_face(self, p) -> None:
        if self.isDown() or (self.underMouse() and self.isEnabled()):
            theme.raised(p, self.body(), theme.btn, self.isDown())

    def paint_words(self, p, color) -> None:
        super().paint_words(p, self.color)


class OnOff(Part, QAbstractButton):
    """On or off, at the press, like on a mixer."""
    changed = Signal(int, object)
    rems = dict(height=2.05, pad=.4, size=1)
    _at_press = False

    def __init__(self, text: str, on: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.setText(text)
        self.setAccessibleName(text)
        self.setCheckable(True)
        self.setChecked(on)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)            # after a click, Space still plays the part
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    @property
    def value(self) -> int:
        return int(self.isChecked())

    def set_value(self, on: int) -> None:
        self.setChecked(bool(on))

    def _flip(self) -> None:
        self.setChecked(not self.isChecked())
        self.changed.emit(self.value, object())

    def mousePressEvent(self, e):
        finish_typing()
        super().mousePressEvent(e)
        if e.button() == Left:
            self._at_press = True
            self._flip()

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        self._at_press = False

    def nextCheckState(self):
        if not self._at_press:
            self._flip()

    def keyPressEvent(self, e):
        if e.key() in ENTER:
            if not e.isAutoRepeat():
                self.show_ring()
                self.click()
        else:
            super().keyPressEvent(e)


class Toggle(OnOff):
    """On, Solo: a button that stays in."""

    def sizeHint(self) -> QSize:
        wide = width_of(self.text(), theme.font(self.rems["size"], 700, tabular=True)) + 2 * (self.px("pad") + theme.rim)
        return QSize(math.ceil(wide), self.px("height") + 2 * theme.rim)

    def paintEvent(self, e):
        p, on = QPainter(self), self.isChecked()
        if not self.isEnabled():
            p.setOpacity(.45)
        base = theme.btn_high if self.underMouse() else theme.btn
        theme.raised(p, self.body(), base, on or self.isDown(), theme.text if on else None, shine=False)
        font = theme.font(self.rems["size"], 700 if on else 600, tabular=True)
        text, font = squeeze(self.text(), font, self.body().width() - theme.px(.2))
        write(p, self.body(), text, font, theme.text, Qt.AlignmentFlag.AlignHCenter)
        self.draw_ring(p)


class Switch(OnOff):
    """A small sliding switch with its words beside it."""
    rems = dict(height=1.6, gap=.5, size=1.05)

    def sizeHint(self) -> QSize:
        wide = theme.px(2.2) + self.px("gap") + width_of(self.text(), theme.font(self.rems["size"], 600, tabular=True)) + 2 * theme.rim
        return QSize(math.ceil(wide) + 1, self.px("height") + 2 * theme.rim)

    def paintEvent(self, e):
        p, body = QPainter(self), self.body()
        if not self.isEnabled():
            p.setOpacity(.45)
        track = QRect(body.x(), body.center().y() + 1 - theme.px(1.2) // 2, theme.px(2.2), theme.px(1.2))
        theme.switch(p, track, self.isChecked(), self.underMouse() and self.isEnabled())
        words = body.adjusted(track.width() + self.px("gap"), 0, 0, 0)
        write(p, words, *squeeze(self.text(), theme.font(self.rems["size"], 600, tabular=True), words.width()), theme.text)
        self.draw_ring(p)


# --- sliders and faders

class Capped(Ranged, QWidget):
    """A white cap on a track. The cap stays under the mouse where he took hold of it."""
    changed = Signal(int, object)
    released = Signal()

    def __init__(self, low: int, high: int, value: int, parent: QWidget | None = None):
        super().__init__(parent)
        self._begin(low, high, value)
        self._aim: float | None = None      # where the mouse has pulled the value, not yet rounded or held to the range
        self._at = 0.0
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def track(self) -> tuple[float, float]:
        """Where low and high are, along the way the cap moves."""
        raise NotImplementedError

    def along(self, value: float) -> float:
        start, end = self.track()
        return start + (end - start) * (self.seen(value) - self.low) / max(1, self.high - self.low)

    def pixels_per_step(self) -> float:
        start, end = self.track()
        return max(.01, abs(end - start) / max(1, self.high - self.low))

    def _mouse(self, e) -> float:
        raise NotImplementedError

    def mousePressEvent(self, e):
        if e.button() != Left or not self.body().contains(e.position().toPoint()):
            return e.ignore()                   # the rim around it is not the slot
        self.hand.take()
        self._at = self._mouse(e)
        if self.cap().adjusted(-2, -2, 2, 2).contains(e.position()):
            self._aim = self.seen(self.value)
        else:
            start, end = self.track()
            self._aim = self.held(self.low + (self._at - start) / ((end - start) or 1) * (self.high - self.low))
            self._go(round(self._aim), self.hand.gesture)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Left and self.home is not None:
            self._aim = None
            self.go_home()
        else:
            self.mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._aim is None:
            return
        if not e.buttons() & Left:
            return self.let_go()
        at = self._mouse(e)
        start, end = self.track()
        step = (at - self._at) / ((end - start) or 1) * (self.high - self.low)
        self._at = at
        if e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self._aim = self.held(self.held(self._aim) + step * FINE)
        else:
            self._aim += step
        if round(max(self.low, min(self.high, self._aim))) != round(self.seen(self.value)):     # a click that shakes a little is still a click
            self._go(round(self._aim), self.hand.gesture)

    def mouseReleaseEvent(self, e):
        if e.button() == Left:
            self.let_go()

    def let_go(self) -> None:
        self._aim = None
        self.hand.end()

    def hideEvent(self, e):
        if vars(self):                          # empty when Python is throwing it away
            self.let_go()
        super().hideEvent(e)

    def keyPressEvent(self, e):
        if not self.step_key(e):
            super().keyPressEvent(e)

    def draw_cap(self, p, style: str) -> None:
        cap = self.cap()
        theme.cap(p, cap, style)
        if self.underMouse() or self._aim is not None:
            wide = theme.thin(.12)
            theme.ring(p, cap.adjusted(-wide, -wide, wide, wide), .25, theme.select_edge)


class Slider(Capped):
    """Side to side. bipolar: the blue grows from the middle. ticks: how many marks from end to end, 1 marks the middle.
    small: the size in the mixer strips. The track begins and ends .inset pixels inside the widget, so the cap has room."""
    selected = False            # it sits on blue

    def __init__(self, low: int, high: int, value: int, bipolar: bool = False, ticks: int = 0, small: bool = False,
                 parent: QWidget | None = None):
        super().__init__(low, high, value, parent)
        self.bipolar, self.ticks, self.small = bipolar, ticks, small
        self.setCursor(Qt.CursorShape.SizeHorCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def _cap_size(self) -> tuple[int, int]:
        """Even numbers, so the line is in the exact middle."""
        wide, high = caps.SMALL.get(theme.look, (.6, 1)) if self.small else caps.SLIDER.get(theme.look, (.8, 1.36))
        return 2 * theme.px(wide / 2), 2 * theme.px(high / 2)

    @property
    def inset(self) -> int:
        return self._cap_size()[0] // 2 + theme.rim

    def sizeHint(self) -> QSize:
        return QSize(theme.px(8), self._cap_size()[1] + 2 * theme.rim)

    def minimumSizeHint(self) -> QSize:
        return QSize(theme.px(4), self.sizeHint().height())

    def track(self) -> tuple[float, float]:
        return self.inset, self.width() - self.inset

    def _mouse(self, e) -> float:
        return e.position().x()

    def cap(self) -> QRectF:
        wide, high = self._cap_size()
        return QRectF(round(self.along(self.value)) - wide // 2, self.height() // 2 - high // 2, wide, high)

    def paintEvent(self, e):
        p = QPainter(self)
        if not self.isEnabled():
            p.setOpacity(.45)
        start, end = (int(x) for x in self.track())
        middle, at = self.height() // 2, round(self.along(self.value))
        if theme.look != "flat":
            self._paint_channel(p, start, end, middle, at)
            return
        thick = 2 * theme.px(.1)
        p.fillRect(start, middle - thick // 2, end - start, thick, theme.slot_sel if self.selected else theme.slot)
        p.fillRect(start, middle + thick // 2, end - start, theme.thin(.05), white(.16))
        if self.ticks:
            high, half = theme.px(.35 if self.small else .4), theme.rem * .04
            color = theme.line if self.small else theme.on_select if self.selected else theme.soft
            p.setRenderHint(AA)
            for i in range(self.ticks):
                x = start + (end - start) * (i / (self.ticks - 1) if self.ticks > 1 else .5)
                p.fillRect(QRectF(QPointF(max(start, x - half), middle - high), QPointF(min(end, x + half), middle + high)), color)
            p.setRenderHint(AA, False)
        zero = round((start + end) / 2) if self.bipolar else start
        thick = 2 * theme.px(.15 if self.small else .2)
        p.fillRect(min(zero, at), middle - thick // 2, abs(at - zero), thick, theme.select_edge if self.selected else theme.fill)
        if self.was is not None:
            wide, high = theme.px(.24), self._cap_size()[1] * 3 // 4
            p.fillRect(round(self.along(self.was)) - wide // 2, middle - high // 2, wide, high, theme.changed)
        self.draw_cap(p, "small" if self.small else "slider")
        self.draw_ring(p)

    def _paint_channel(self, p, start: int, end: int, middle: int, at: int) -> None:
        half, over = theme.px(.28 if self.small else .36), theme.px(.3)
        color = theme.on_select if self.selected else theme.edge if self.small else theme.soft
        for i in range(self.ticks):
            x = start + (end - start) * (i / (self.ticks - 1) if self.ticks > 1 else .5)
            p.fillRect(QRectF(x - theme.rem * .02, middle - half - theme.px(.14), theme.thin(.05), 2 * (half + theme.px(.14))), color)
        p.setRenderHint(AA)
        caps.channel(theme, p, QRectF(start - over, middle - half, end - start + 2 * over, 2 * half), True,
                     theme.slot_sel if self.selected else None)
        thick = 2 * theme.px(.09 if self.small else .12)
        zero = (start + end) / 2 if self.bipolar else start - over / 2
        caps.slot(theme, p, QRectF(start - over / 2, middle - thick / 2, end - start + over, thick),
                  QRectF(min(zero, at), middle - thick / 2, abs(at - zero), thick), theme.select_edge if self.selected else theme.fill, True)
        if self.was is not None:
            wide, high = theme.px(.24), self._cap_size()[1] * 3 // 4
            p.fillRect(round(self.along(self.was)) - wide // 2, middle - high // 2, wide, high, theme.changed)
        self.draw_cap(p, "small" if self.small else "slider")
        self.draw_ring(p)


class Fader(Capped):
    """Up and down in its own sunken box, with the scale beside it. Switched off with setEnabled(False) it is an empty slot."""
    selected = False            # its strip is the one he is working on

    def __init__(self, low: int, high: int, value: int, parent: QWidget | None = None):
        super().__init__(low, high, value, parent)
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

    def sizeHint(self) -> QSize:
        return QSize(theme.px(5.35) + 2 * theme.rim, theme.px(14) + 2 * theme.rim)

    def minimumSizeHint(self) -> QSize:
        return QSize(theme.px(4.8) + 2 * theme.rim, theme.px(6))

    def track(self) -> tuple[float, float]:
        ends = (.8, 1) if theme.look == "flat" else (1.3, 1.3)
        return self.height() - theme.rim - theme.px(ends[0]), theme.rim + theme.px(ends[1])

    def _mouse(self, e) -> float:
        return e.position().y()

    def cap(self) -> QRectF:
        wide, high = caps.FADER.get(theme.look, (2.6, 1.5))
        half_w, half_h = theme.px(wide / 2), theme.px(high / 2)
        return QRectF(self.width() // 2 - half_w, round(self.along(self.value)) - half_h, 2 * half_w, 2 * half_h)

    def paintEvent(self, e):
        p, empty = QPainter(self), not self.isEnabled()
        theme.well(p, self.body(), theme.well_low if empty else theme.well_sel if self.selected else theme.well_base)
        x, half = self.width() // 2, theme.px(1.3)
        bottom, top = self.track()
        for value in {self.low, self.high, *range(self.high // 10 * 10, self.low, -10)}:
            p.fillRect(x - half, round(self.along(value)), 2 * half, theme.thin(.05), theme.line)
        if not empty:
            font, line = theme.font(.88, 550, tabular=True), theme.px(1)
            for value in {self.low, self.high, *(v for v in range(self.low, self.high) if v % 20 == 0 and self.high - v > 10)}:
                box = QRectF(0, self.along(value) - line / 2, x - theme.px(1.45), line)
                write(p, box, str(value), font, theme.soft, Qt.AlignmentFlag.AlignRight)
        wide, over = 2 * theme.px(.15), theme.px(.3 if theme.look == "flat" else .7)
        slot = QRectF(x - wide // 2, top - over, wide, bottom - top + 2 * over)
        p.setRenderHint(AA)
        p.setPen(Qt.PenStyle.NoPen)
        if theme.look != "flat":
            caps.channel(theme, p, slot.adjusted(-theme.px(.6), -theme.px(.3), theme.px(.6), theme.px(.3)), False)
            lit = None if empty else QRectF(slot.left(), self.along(self.value), wide, slot.bottom() - self.along(self.value))
            caps.slot(theme, p, slot, lit, theme.fill, False)
            slot = QRectF()
        for box, color in ((slot.translated(0, theme.thin(.05)), white(.16)), (slot, theme.slot)):
            p.setBrush(color)
            p.drawRoundedRect(box, wide / 2, wide / 2)
        if not empty:
            p.setBrush(theme.fill)
            slot.setTop(self.along(self.value))
            p.drawRoundedRect(slot, wide / 2, wide / 2)
            if self.was is not None:
                old = QRectF(x - half, round(self.along(self.was)) - theme.px(.2), 2 * half, 2 * theme.px(.2))
                edge = theme.thin(.06)
                p.fillRect(old, theme.edge)
                p.fillRect(old.adjusted(edge, edge, -edge, -edge), theme.changed)
            self.draw_cap(p, "fader")
        self.draw_ring(p)


# --- numbers

class NumberBox(Ranged, QLineEdit):
    """Type and press Enter, or turn the wheel, or use the arrows. Leaving the box keeps what he typed, Esc does not.
    When .was is set it turns amber and says the old value: beside the number, under it when narrow, and always in the tooltip.
    label: words inside the widget, left of the box, as in the mixer strips. The box is then rems["width"] wide."""
    changed = Signal(int, object)
    released = Signal()
    rems = dict(width=4.0, height=2.1, size=1.35)
    bare = False                # part of a Stepper, which draws the frame
    _tip = ""

    def __init__(self, value: int, text: Callable[[int], str], parse: Callable[[str], int | None], low: int, high: int,
                 label: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.as_text, self.parse, self.label = text, parse, label
        self._box, self._words, self._clicked = QRect(), [], False
        self._begin(low, high, value)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setFrame(False)
        self.setStyleSheet("QLineEdit{border:0;padding:0;background:transparent}")
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.setAcceptDrops(False)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(label)
        self.show_value()

    def sizeHint(self) -> QSize:
        wide = self.px("width") + 2 * theme.rim
        if self.label:
            wide += math.ceil(width_of(f"{self.label} ", theme.font(.9, 550, tabular=True))) + 2 * theme.px(.14)
        return QSize(wide, (theme.px(2.7) if self.label else self.px("height")) + 2 * theme.rim)

    def minimumSizeHint(self) -> QSize:
        return QSize(theme.px(2.2) + 2 * theme.rim, self.sizeHint().height())

    def restyle(self) -> None:
        super().restyle()
        self._arrange()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._arrange()

    def show_value(self) -> None:
        text = self.as_text(self.value)
        if not self.isModified():
            self.setText(text)
            if self.hasFocus():
                self.selectAll()
        self.setAccessibleDescription(text)
        self._show_tip()
        self._arrange()
        self.update()

    def setToolTip(self, text: str) -> None:
        """What the number is for. The old value goes above it."""
        self._tip = text
        self._show_tip()

    def _show_tip(self) -> None:
        super().setToolTip("\n".join(filter(None, ("" if self.was is None else f"Was {self.as_text(self.was)}", self._tip))))

    def box_rect(self) -> QRect:
        """The sunken box itself."""
        return self._box

    def _arrange(self) -> None:
        """Where the box goes and where the words go: (place, text, size in rem, side)."""
        body, was = self.body(), "" if self.was is None else f"was {shown(self.as_text(self.was))}"
        Right, Middle = Qt.AlignmentFlag.AlignRight, Qt.AlignmentFlag.AlignHCenter
        self._words = []
        self._stacked = False
        if self.bare:
            self._box = self.rect()
        else:
            self._box = QRect(body)
            self._box.setHeight(min(self.px("height"), body.height()))
            self._box.moveTop(body.y() + (body.height() - self._box.height()) // 2)
        if self.label:
            pad = theme.px(.14)
            self._box.moveRight(body.right() - pad)
            self._box.setLeft(self._box.right() + 1 - self.px("width"))
            words = QRect(body.x() + pad, body.y(), self._box.x() - body.x() - 2 * pad, body.height())
            if was:
                line, middle = theme.px(1.05), words.center().y() + 1
                self._words = [(QRect(words.x(), middle - line, words.width(), line), self.label, .88, Qt.AlignmentFlag.AlignLeft),
                               (QRect(words.x(), middle, words.width(), line), was, .9, Qt.AlignmentFlag.AlignLeft)]
            else:
                self._words = [(words, self.label, .88, Qt.AlignmentFlag.AlignLeft)]
        elif was and not self.bare:
            pad = theme.px(.15)
            self._box = body.adjusted(pad, pad, -pad, -pad)
            number = width_of(shown(self.text()), self._font()) + theme.px(.6)
            for size, gap, end in ((1.1, .6, .55), (.95, .35, .2)):
                words = math.ceil(width_of(was, theme.font(size, 550, tabular=True)))
                left = self._box.width() - words - theme.px(gap) - theme.px(end)
                if left >= number:
                    self._box.setWidth(min(left, self.px("width") + theme.px(.6)))
                    beside = QRect(self._box.right() + 1 + theme.px(gap), body.y(), words, body.height())
                    self._words = [(beside, was, size, Qt.AlignmentFlag.AlignLeft)]
                    break
        if was and not self._words:             # too narrow for that: the old value goes under the new one
            self._stacked = True
            low = self._box.height() * 42 // 100
            self._words = [(QRect(self._box.x(), self._box.bottom() + 1 - low, self._box.width(), low - theme.px(.05)), was, .8, Middle)]
        room = self.rect()
        box = self._box
        self.setTextMargins(box.x() - room.x(), box.y() - room.y(), room.right() - box.right(), room.bottom() - box.bottom())
        self.setFont(self._font())
        colors = self.palette()
        colors.setColor(QPalette.ColorRole.Text, theme.text if self.was is None else theme.on_changed)
        colors.setColor(QPalette.ColorRole.Highlight, theme.select)
        colors.setColor(QPalette.ColorRole.HighlightedText, theme.on_select)
        self.setPalette(colors)

    def _font(self) -> QFont:
        return theme.font(self.rems["size"], 700, tabular=True)

    def paintEvent(self, e):
        p, amber = QPainter(self), self.was is not None
        if not self.isEnabled():
            p.setOpacity(.45)
        if self.bare:
            p.fillRect(self._box, theme.changed_high if amber else theme.well_low)
            if not amber:
                theme.sunk_edge(p, self._box)
        else:
            if amber and not self._stacked:
                theme.amber(p, self.body(), .2)
            theme.number_box(p, self._box, amber)
        color = theme.on_changed if amber else theme.text
        typing = self.hasFocus()
        for place, text, size, side in self._words:
            if not (typing and self._stacked):
                quiet = theme.soft if self.label and not amber else color
                write(p, place, *squeeze(text, theme.font(size, 550, tabular=True), place.width()), quiet, side)
        if typing:
            super().paintEvent(e)
        else:
            place = QRect(self._box)
            if self._stacked:
                place.setHeight(place.height() * 68 // 100)
            font = self._font()
            if self._stacked:
                font.setPixelSize(round(font.pixelSize() * .82))
            write(p, place, *squeeze(shown(self.text()), font, place.width() - theme.px(.2)), color, Qt.AlignmentFlag.AlignHCenter)
        if not self.bare:
            self.draw_ring(p)

    # typing

    def commit(self) -> None:
        """Take what he typed, if it says anything."""
        if not self.isModified():
            return
        try:
            value = self.parse(self.text().strip().replace("\u2212", "-"))
        except ValueError:
            value = None
        self.setModified(False)
        if value is not None and self.held(value) != self.value:
            gesture = self.hand.take()
            self.value = self.held(value)
            self.show_value()
            self.changed.emit(self.value, gesture)
            self.hand.end()
        else:
            self.show_value()

    def nudge(self, steps: int) -> None:
        self.commit()
        super().nudge(steps)

    def event(self, e):
        # Undo belongs to the program and Esc to the window, except in the middle of typing.
        if e.type() == QEvent.Type.ShortcutOverride:
            if self.isModified() and e.key() == Key.Key_Escape:
                e.accept()
                return True
            if not self.isModified() and (e.matches(QKeySequence.StandardKey.Undo) or e.matches(QKeySequence.StandardKey.Redo)):
                e.ignore()
                return False
        return super().event(e)

    def keyPressEvent(self, e):
        typing = self.isModified()
        if e.key() in ENTER:
            self.commit()
            self.selectAll()
        elif e.key() == Key.Key_Escape and typing:
            self.setModified(False)
            self.show_value()
        elif e.key() in (Key.Key_Escape, Key.Key_Space):
            self.commit()
            e.ignore()                          # for the window: back to the project, and play the part
        elif e.key() in (Key.Key_Left, Key.Key_Right) or typing and e.key() in (Key.Key_Home, Key.Key_End) or not self.step_key(e):
            super().keyPressEvent(e)

    def focusInEvent(self, e):
        super().focusInEvent(e)
        if e.reason() in NOT_HIS_DOING and not self.isModified():
            self.selectAll()                    # a list or another window was open, and what he types now still replaces the number
        self._tell_frame()

    def focusOutEvent(self, e):
        self.commit()
        super().focusOutEvent(e)
        self.deselect()
        self._tell_frame()

    def show_ring(self) -> None:
        super().show_ring()
        self._tell_frame()

    def _tell_frame(self) -> None:
        if self.bare:
            self.parentWidget().update()

    def mousePressEvent(self, e):
        self._clicked = e.button() == Left and not self.isModified()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        if self._clicked and not self.hasSelectedText():
            self.selectAll()                    # ready to type over the number
        self._clicked = False

    def mouseDoubleClickEvent(self, e):
        if e.button() == Left and self.home is not None:
            self.commit()
            self.go_home()
            self.hand.end()
        else:
            super().mouseDoubleClickEvent(e)


class _StepButton(QAbstractButton):
    """Minus or plus. Steps at the press and keeps going while held. Not a stop for Tab: the arrow keys in the box do the same."""

    def __init__(self, icon: str, step: Callable[[], None], parent: QWidget):
        super().__init__(parent)
        self.icon_name = icon
        self.setAutoRepeat(True)
        self.setAutoRepeatDelay(400)
        self.setAutoRepeatInterval(60)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pressed.connect(step)

    def paintEvent(self, e):
        p = QPainter(self)
        if self.isDown():
            p.fillRect(self.rect(), theme.well_low)
        elif self.underMouse() and self.isEnabled():
            p.fillRect(self.rect(), white(.05))
        size = theme.px(1)
        box = QRect(0, 0, size, size)
        box.moveCenter(self.rect().center())
        IconPainter.paint(p, self.icon_name, box, theme.text)


class Stepper(Part, QWidget):
    """Minus, a number box, plus. Everything a NumberBox has: value, was, home, set_value. The box itself is .box."""
    changed = Signal(int, object)
    released = Signal()

    def __init__(self, value: int, text: Callable[[int], str], parse: Callable[[str], int | None], low: int, high: int,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.box = NumberBox(value, text, parse, low, high, parent=self)
        self.box.bare = True
        self.box.changed.connect(self.changed)
        self.box.released.connect(self.released)
        self.minus = _StepButton("minus", lambda: self.box.nudge(-1), self)
        self.plus = _StepButton("plus", lambda: self.box.nudge(1), self)
        self.setFocusProxy(self.box)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    value = property(lambda self: self.box.value)
    was = property(lambda self: self.box.was, lambda self, value: setattr(self.box, "was", value))
    home = property(lambda self: self.box.home, lambda self, value: setattr(self.box, "home", value))

    def set_value(self, value: int) -> None:
        self.box.set_value(value)

    def setAccessibleName(self, name: str) -> None:
        super().setAccessibleName(name)
        self.box.setAccessibleName(name)
        self.minus.setAccessibleName(f"{name} down")
        self.plus.setAccessibleName(f"{name} up")

    def sizeHint(self) -> QSize:
        return QSize(theme.px(7.6) + 2 * theme.rim, theme.px(2.1) + 2 * theme.rim)

    def minimumSizeHint(self) -> QSize:
        return QSize(theme.px(6.6) + 2 * theme.rim, self.sizeHint().height())

    def restyle(self) -> None:
        super().restyle()
        self._arrange()

    def resizeEvent(self, e):
        self._arrange()

    def _arrange(self) -> None:
        edge, side = theme.thin(.08), theme.px(1.96)
        inner = self.body().adjusted(edge, edge, -edge, -edge)
        self.minus.setGeometry(inner.x(), inner.y(), side, inner.height())
        self.plus.setGeometry(inner.right() + 1 - side, inner.y(), side, inner.height())
        self.box.setGeometry(inner.adjusted(side, 0, -side, 0))

    def paintEvent(self, e):
        p = QPainter(self)
        theme.raised(p, self.body())
        if self.box.ring and self.box.hasFocus():
            theme.ring(p, self.rect())


# --- words

class Label(Part, QWidget):
    """One line of text that keeps to its own room: a little smaller when it must, then cut with dots and whole in the tooltip.
    tabular=False for key names, where E0 must not read as the letter O. spacing: between letters, as part of the letter size."""

    def __init__(self, text: str = "", size: float = 1.1, weight: int = 550, color: QColor | None = None, align=Qt.AlignmentFlag.AlignLeft,
                 tabular: bool = True, spacing: float = 0, parent: QWidget | None = None):
        super().__init__(parent)
        self.rems = {"size": size}
        self.text, self.weight, self.color = "", weight, color or theme.text
        self.align, self.tabular, self.spacing = align, tabular, spacing
        self._fitted = None
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.set_text(text)

    def set_text(self, text: str) -> None:
        if text != self.text:
            self.text = text
            self.setAccessibleName(text)
            self.restyle()

    def restyle(self) -> None:
        self._fitted = None
        super().restyle()
        self.setToolTip("" if self.fitted()[0] == shown(self.text) else self.text)

    def resizeEvent(self, e):
        self.restyle()

    def _font(self) -> QFont:
        font = theme.font(self.rems["size"], self.weight, self.tabular)
        if self.spacing:
            font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, self.spacing * self.rems["size"] * theme.rem)
        return font

    def fitted(self) -> tuple[str, QFont]:
        """What is drawn, and in which size."""
        if self._fitted is None:
            self._fitted = squeeze(shown(self.text), self._font(), self.width())
        return self._fitted

    def sizeHint(self) -> QSize:
        return QSize(math.ceil(width_of(shown(self.text), self._font())), theme.px(1.2 * self.rems["size"]))

    def minimumSizeHint(self) -> QSize:
        return QSize(min(theme.px(2), self.sizeHint().width()), self.sizeHint().height())

    def paintEvent(self, e):
        write(QPainter(self), self.rect(), *self.fitted(), self.color, self.align)


class Chip(Part, QWidget):
    """Amber: changed since the last save. was adds the old value in lighter letters."""
    rems = dict(height=1.6, size=1.12, pad=.38, least=1.6)

    def __init__(self, text: str = "", was: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.text = self.was = ""
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.set_text(text, was)

    def set_text(self, text: str, was: str = "") -> None:
        if (text, was) != (self.text, self.was):
            self.text, self.was = text, was
            self.setAccessibleName(" ".join((text, was)).strip())
            self.restyle()

    def restyle(self) -> None:
        super().restyle()
        self.setToolTip("" if self.width() >= self.sizeHint().width() else self.accessibleName())

    def resizeEvent(self, e):
        self.restyle()

    def _parts(self) -> list[tuple[str, QFont]]:
        parts = [(shown(self.text), theme.font(self.rems["size"], 700, tabular=True))]
        if self.was:
            parts.append((f" {shown(self.was)}", theme.font(self.rems["size"] * .85, 550, tabular=True)))
        return parts

    def sizeHint(self) -> QSize:
        wide = math.ceil(sum(width_of(*part) for part in self._parts())) + 2 * self.px("pad")
        return QSize(max(wide, self.px("least")), self.px("height"))

    def paintEvent(self, e):
        p, parts = QPainter(self), self._parts()
        theme.amber(p, self.rect())
        room = self.width() - 2 * self.px("pad")
        widths = [width_of(*part) for part in parts]
        if len(parts) == 1:
            parts = [squeeze(*parts[0], room)]
            widths = [width_of(*parts[0])]
        x = self.px("pad") + max(0, room - sum(widths)) / 2
        for (text, font), wide in zip(parts, widths):
            write(p, QRectF(x, 0, wide, self.height()), text, font, theme.on_changed)
            x += wide


# --- surfaces

class Panel(Part, QWidget):
    """A piece of brushed metal. base: "ground", "low", "high" or "select". light and soft as in theme.brushed.
    edges: sides with a dividing line, such as "left top". changed: the amber outline instead."""

    def __init__(self, base: str = "ground", light: bool = False, soft: bool = False, edges: str = "", changed: bool = False,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.base, self.light, self.soft, self.edges, self.changed_edge = base, light, soft, edges.split(), changed
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, not changed)

    def moveEvent(self, e):
        super().moveEvent(e)
        self.update()                           # the metal stays where it is, so what this piece shows of it changes

    def paintEvent(self, e):
        p, box = QPainter(self), self.rect()
        if self.changed_edge:
            theme.changed_frame(p, box)
            return
        theme.brushed(p, box, getattr(theme, self.base), self.light, self.soft)
        wide = theme.px(.1)
        for side in self.edges:
            line = {"left": (0, 0, wide, box.height()), "right": (box.width() - wide, 0, wide, box.height()),
                    "top": (0, 0, box.width(), wide), "bottom": (0, box.height() - wide, box.width(), wide)}[side]
            p.fillRect(*line, theme.edge)


class FloatingBar(QWidget):
    """The scroll bar of a list: a light thumb over the rows. The wheel and the keys of the list scroll too."""

    def __init__(self, area: QAbstractItemView | QScrollArea):
        super().__init__(area)
        self.bar = area.verticalScrollBar()
        area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._grip = None
        self.bar.valueChanged.connect(self.update)
        self.bar.rangeChanged.connect(self.place)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.place()

    def place(self) -> None:
        area, wide = self.parentWidget(), theme.px(1.05)
        self.setGeometry(area.width() - wide, 0, wide, area.height())
        self.setVisible(self.bar.maximum() > 0)
        self.raise_()

    def thumb(self) -> QRectF:
        whole = self.bar.maximum() + self.bar.pageStep()
        high = max(theme.px(2), self.height() * self.bar.pageStep() / max(1, whole))
        top = (self.height() - high) * self.bar.value() / max(1, self.bar.maximum())
        return QRectF(self.width() - theme.px(.85), top, theme.px(.5), high)

    def mousePressEvent(self, e):
        y, thumb = e.position().y(), self.thumb()
        if thumb.top() <= y <= thumb.bottom():
            self._grip = y - thumb.top()
        else:
            self.bar.setValue(self.bar.value() + (self.bar.pageStep() if y > thumb.top() else -self.bar.pageStep()))

    def mouseMoveEvent(self, e):
        if self._grip is not None:
            self.bar.setValue(round((e.position().y() - self._grip) / max(1, self.height() - self.thumb().height()) * self.bar.maximum()))

    def mouseReleaseEvent(self, e):
        self._grip = None

    def wheelEvent(self, e):
        QApplication.sendEvent(self.bar, e)

    def paintEvent(self, e):
        p, thumb = QPainter(self), self.thumb()
        p.setRenderHint(AA)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(theme.text if self.underMouse() or self._grip is not None else theme.soft)
        p.drawRoundedRect(thumb, thumb.width() / 2, thumb.width() / 2)


class UndoButton(Button):
    """The Undo beside one change. It takes back the change it stood beside when he pressed it: the press takes a half typed
    number along, and that may put another change here."""
    settled = Signal()                          # he let go, whatever came of it
    rems = {**Button.rems, "height": 1.95, "pad": .48, "gap": .35}

    def __init__(self, parent: QWidget):
        super().__init__("Undo", "undo", on_click=self._take_back, parent=parent)
        self.setMouseTracking(True)
        self.take_back: Callable[[], None] = lambda: None
        self._pressed: Callable[[], None] | None = None

    @property
    def held(self) -> bool:
        return self._pressed is not None

    def mousePressEvent(self, e):
        if e.button() == Left:
            self._pressed = self.take_back
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        if e.button() == Left:
            self._pressed = None
            self.settled.emit()

    def _let_go(self) -> None:
        if vars(self) and self.held:            # empty when Python is throwing it away
            self._pressed = None
            self.setDown(False)
            self.settled.emit()

    # the release may never come, when another program gets in front meanwhile
    def mouseMoveEvent(self, e):
        super().mouseMoveEvent(e)
        if not e.buttons() & Left:
            self._let_go()

    def event(self, e):
        if e.type() == QEvent.Type.WindowDeactivate:
            self._let_go()
        return super().event(e)

    def hideEvent(self, e):
        super().hideEvent(e)
        self._let_go()

    def _take_back(self) -> None:
        do, self._pressed = self._pressed or self.take_back, None
        do()

    def focusInEvent(self, e):
        super().focusInEvent(e)
        area = self.parentWidget()
        while area and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area and e.reason() in BY_KEY:       # a list it is in shows it, also when he comes from outside the list
            area.ensureWidgetVisible(self.parentWidget(), 0, 0)


# --- what changed

class _ChangeRow(QWidget):
    """One change: where, what, old to new, and its own Undo."""
    _inset = 0                  # how far in the line above it begins
    _placed: tuple = ()         # what it was last arranged for, and how high it came out

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.where = Label(size=.95, color=theme.soft, parent=self)
        self.what, self.chip = Label(size=1.12, weight=650, parent=self), Chip(parent=self)
        self.undo = UndoButton(self)

    def set(self, where: str, what: str, chip: str, undo: Callable[[], None]) -> None:
        self.where.set_text(where)
        self.what.set_text(what)
        self.chip.set_text(chip)
        self.undo.take_back = undo
        self.undo.setAccessibleName(f"Undo {where}, {what}, {chip}")

    def arrange(self, width: int, broad: bool) -> int:
        """Place everything in this width and return the height. broad: old and new in their own column."""
        same = width, broad, theme.rem, self.chip.sizeHint(), self.what.sizeHint()
        if self._placed[:5] != same:
            self._placed = *same, self._place(width, broad)
        return self._placed[5]

    def _place(self, width: int, broad: bool) -> int:
        px, rim, chip, undo = theme.px, theme.rim, self.chip.sizeHint(), self.undo.sizeHint()
        self._inset = rim if broad else 0
        if broad:
            high, left, right = px(2.8), rim, width - undo.width()
            slot = right + rim - px(6.35)                        # where the column with the chips begins
            wide = min(chip.width(), (right - left) * 6 // 10)
            x = slot if slot + wide <= right - px(.2) else right - px(.3) - wide
            line = px(1.2)
            self.where.setGeometry(left, high // 2 - line, x - left - px(.4), line)
            self.what.setGeometry(left, high // 2, x - left - px(.4), line)
            self.chip.setGeometry(x, (high - chip.height()) // 2 + 1, wide, chip.height())
        else:
            left, right = px(.55), width - px(.45) - undo.width() + rim
            room, what = right + rim - px(.2) - left, self.what.sizeHint()
            own_line = what.width() + px(.4) + chip.width() > room
            y = px(.35)
            self.where.setGeometry(left, y, room, px(1.14))
            y += px(1.24)
            self.what.setGeometry(left, y - px(.08), room if own_line else what.width(), chip.height())
            if own_line:
                y += px(1.65)
            self.chip.setGeometry(left if own_line else left + what.width() + px(.4), y, min(chip.width(), room), chip.height())
            high = y + chip.height() + px(.4)
        self.undo.setGeometry(right, (high - undo.height() + theme.thin(.05)) // 2, undo.width(), undo.height())
        self.resize(width, high)
        return high

    def paintEvent(self, e):
        QPainter(self).fillRect(self._inset, 0, self.width() - 2 * self._inset, theme.thin(.05), theme.line)


class ChangesPanel(Part, QWidget):
    """What is different from the last save. From 22 rem wide it is the mixer's panel, narrower the key map's.
    put_back is sent by "Put it all back"."""
    put_back = Signal()

    def __init__(self, title: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.title = Label(title, size=1.2, weight=700, parent=self)
        self.count = Chip(parent=self).fit(size=1.2)
        self.nothing = Label("Nothing has changed.", color=theme.soft, parent=self)
        self.area = QScrollArea(self)
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.area.setWidget(QWidget())
        for layer in (self.area.viewport(), self.area.widget()):
            layer.setAutoFillBackground(False)
        self.bar = FloatingBar(self.area)
        self._late: Sequence | None = None                  # the rows to show once he lets go of an Undo
        self.rows = [self._row()]                           # the first one now, so that Tab comes to it before the button under it
        self.back = Button("Put it all back", "undo", on_click=self.put_back.emit, parent=self)
        self._used = 0
        self._frame = QRect()
        self.set_rows([])

    def _row(self) -> _ChangeRow:
        row = _ChangeRow(self.area.widget())
        row.undo.settled.connect(lambda: self._late is not None and self.set_rows(self._late))
        return row

    def set_rows(self, rows: Sequence[tuple[str, str, str, Callable[[], None]]]) -> None:
        """Rows that are already there are kept, so this is cheap enough to call while he drags."""
        self._late = rows if any(row.undo.held for row in self.rows) else None
        if self._late is not None:
            return                                          # or Undo slides away under his mouse
        moved = len(rows) != self._used
        if any(row.undo.hasFocus() for row in self.rows[len(rows):]):   # or Qt hands the keys to "Put it all back"
            (self.rows[len(rows) - 1].undo if rows else self.window()).setFocus(Reason.TabFocusReason)
        while len(self.rows) < len(rows):
            self.rows.append(self._row())
            QWidget.setTabOrder(self.rows[-2].undo, self.rows[-1].undo)
            QWidget.setTabOrder(self.rows[-1].undo, self.back)
        for row, what in zip(self.rows, rows):
            before = row.chip.sizeHint().width(), row.what.sizeHint().width()
            row.set(*what)
            moved |= before != (row.chip.sizeHint().width(), row.what.sizeHint().width())
        for i, row in enumerate(self.rows):
            row.setVisible(i < len(rows))
        self._used = len(rows)
        self.count.set_text(str(len(rows)))
        self.count.setVisible(bool(rows))
        self.back.setVisible(bool(rows))
        self.nothing.setVisible(not rows)
        if moved:
            self.restyle()

    def sizeHint(self) -> QSize:
        return QSize(theme.px(18), theme.px(2.6 + 3.6 * max(1, min(self._used, 3)) + 3))

    def minimumSizeHint(self) -> QSize:
        return QSize(theme.px(15), theme.px(10))

    def restyle(self) -> None:
        super().restyle()
        self._arrange()

    def resizeEvent(self, e):
        self._arrange()

    def _arrange(self) -> None:
        px, rim, width = theme.px, theme.rim, self.width()
        broad = width >= 22 * theme.rem
        left, top = (px(1.2), px(.65)) if broad else (px(.7), px(.55))
        count = self.count.sizeHint()
        title = min(self.title.sizeHint().width(), width - 2 * left - count.width() - px(.5))
        self.title.setGeometry(left, top, title, count.height())
        self.count.setGeometry(left + title + px(.5), top, count.width(), count.height())
        y = px(2.6 if broad else 2.5)
        self.nothing.setGeometry(left, y, width - 2 * left, px(1.6))
        side = left - rim if broad else px(.15)
        inner = width - 2 * side
        rows, back = self.rows[:self._used], self.back.sizeHint()
        def stack(wide):
            y = 0
            for row in rows:
                row.move(0, y)
                y += row.arrange(wide, broad)
            self.area.widget().resize(wide, y)
            return y
        high = stack(inner)
        if broad:
            self.back.setGeometry(width - side - back.width(), self.height() - px(.95) + rim - back.height(), back.width(), back.height())
            room = self.back.y() + rim - px(.55) - y
            self._frame = self.rect()
        else:
            room = self.height() - y - px(.15) - (px(.8) + back.height() if rows else 0)
            if high > room:
                high = stack(inner - px(.75))                   # beside the scroll bar
            end = y + (min(high, room) if rows else px(2)) + px(.15)
            self._frame = QRect(0, 0, width, end)
            under = end + (self.height() - end - back.height()) // 2
            self.back.setGeometry(px(.7) - rim, under, width - 2 * px(.7) + 2 * rim, back.height())
        self.area.setGeometry(side, y, width - side - px(.1), max(0, min(high, room)))
        self.bar.place()

    def paintEvent(self, e):
        p = QPainter(self)
        theme.changed_frame(p, self._frame, amber=bool(self._used))
        if self._used and self._frame.height() == self.height():
            left = theme.px(1.2)
            p.fillRect(left, self.back.y() + theme.rim - theme.px(.55), self.width() - 2 * left, theme.thin(.05), theme.line)


# --- lists

@dataclass(frozen=True)
class Row:
    """One line of a List. key is what the signals carry. star: None for no star."""
    text: str
    number: str = ""
    note: str = ""
    key: object = None
    heading: bool = False
    star: bool | None = None


class _Rows(QAbstractListModel):
    rows: Sequence[Row] = ()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.AccessibleTextRole):
            row = self.rows[index.row()]
            return row.text if role == Qt.ItemDataRole.DisplayRole else " ".join(filter(None, (row.number, row.text, row.note)))

    def flags(self, index):
        if not index.isValid() or self.rows[index.row()].heading:
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsDragEnabled


class _RowPainter(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(10, self.parent().px("row"))

    def paint(self, p, option, index):
        part: List = self.parent()
        row, box = index.model().rows[index.row()], option.rect
        current = index == part.currentIndex() and not row.heading
        hover = part.hovered == index.row() and not row.heading
        color = theme.on_select if current else theme.text
        if current or hover:
            p.fillRect(box, theme.select if current else theme.high)
        if not row.heading:
            p.fillRect(box.x(), box.y(), box.width(), theme.thin(.05), theme.line)
        left = box.x() + part.px("left")
        if row.heading:
            write(p, box.adjusted(theme.px(1.2), theme.px(.1), 0, 0), row.text, theme.font(1, 600, tabular=True), theme.soft)
            return
        if part.drag:
            size = theme.px(1)
            IconPainter.paint(p, "grip", QRect(left, box.y(), size, box.height()), color if current else theme.soft)
            left += size
        weight = 750 if current else part.weight
        if row.number:
            font = theme.font(part.rems["size"], weight if part.outline else 550, tabular=True)
            write(p, QRect(left, box.y(), part.px("number"), box.height()), row.number, font, color)
            left += part.px("number")
        right = part.star_rect(box).left() if row.star is not None else box.right() - theme.px(1.4)
        if row.note:
            font = theme.font(1, 550, tabular=True)
            wide = min(math.ceil(width_of(row.note, font)), (right - left) // 2)
            write(p, QRect(right - wide, box.y(), wide, box.height()), *squeeze(row.note, font, wide), color if current else theme.soft)
            right -= wide + theme.px(.5)
        text, font = squeeze(row.text, theme.font(part.rems["size"], weight, tabular=True), right - left)
        write(p, QRect(left, box.y(), right - left, box.height()), text, font, color)
        if row.star is not None:
            IconPainter.paint(p, "star" if row.star else "star_off", part.star_rect(box), theme.text if row.star else theme.soft)
        if current and part.outline:
            theme.ring(p, box, 0, theme.select_edge)
        if current and part.ring and part.hasFocus():
            theme.ring(p, box.adjusted(1, 1, -1, 0), .1)


class List(Part, QListView):
    """Rows in a sunken box. drag: gives what a row carries when he pulls it out, and puts the six dots on every row.
    chosen: he clicked a row, or came to it with the arrows. opened: double click or Enter. starred: the star, or the * key.
    outline: a line around the row he is on, as in the list of parts."""
    chosen = Signal(object)
    opened = Signal(object)
    starred = Signal(object)
    rems = dict(row=1.6, size=1.1, number=2.5, left=.15)
    weight = 600
    outline = False
    hovered = -1
    _pressed = 0.0, 0                           # when a row of any list was pressed last, and how far it was from the list's end

    @staticmethod
    def second_click_in_the_last(high: float) -> bool:
        """He may be in the middle of a double click on a row this close to the end of its list, which moves when the list gets
        lower or higher."""
        when, left = List._pressed
        return left < high and time.monotonic() - when <= QApplication.doubleClickInterval() / 1000

    def __init__(self, drag: Callable[[object], QMimeData | None] | None = None, parent: QWidget | None = None):
        super().__init__(parent)
        self.drag, self._high = drag, self.px("row")
        self._silent = self._starring = self._landed = False
        self._lit: object = None                # the row that was lit before he pressed another
        self._model = _Rows(self)
        self.setModel(self._model)
        self.setItemDelegate(_RowPainter(self))
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setUniformItemSizes(True)
        self.setMouseTracking(True)
        self.setDragEnabled(drag is not None)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.viewport().setAutoFillBackground(False)
        self.bar = FloatingBar(self)
        self.clicked.connect(self._click)
        self.doubleClicked.connect(self._open)

    def set_rows(self, rows: Sequence[Row]) -> None:
        """Stays on the same key and at the same place when it can. Silent."""
        rows = tuple(rows)
        if rows == self._model.rows:
            return
        key, place = self.key, self.verticalScrollBar().value()
        self._model.beginResetModel()
        self._model.rows = rows
        self._model.endResetModel()
        self.select(key, follow=False)
        self.verticalScrollBar().setValue(place)
        self.bar.place()

    @property
    def key(self) -> object:
        """The row he is on, or None."""
        index = self.currentIndex()
        return self._model.rows[index.row()].key if index.isValid() else None

    def select(self, key: object, follow: bool = True) -> None:
        """Go to a row without a word. follow: scroll to it."""
        i = next((i for i, row in enumerate(self._model.rows) if row.key == key and not row.heading), -1) if key is not None else -1
        self._silent = True
        auto = self.hasAutoScroll()
        self.setAutoScroll(follow)
        self.setCurrentIndex(self._model.index(i, 0))
        self.setAutoScroll(auto)
        self._silent = False
        self.viewport().update()

    def star_rect(self, box: QRect) -> QRect:
        size = theme.px(1.2)
        return QRect(box.right() - theme.px(1.3) - size, box.y() + (box.height() - size) // 2, size, size)

    def restyle(self) -> None:
        bar, was, self._high = self.verticalScrollBar(), self._high, self.px("row")
        place = bar.value() / was if was else 0
        super().restyle()
        if was and was != self._high:
            self.doItemsLayout()
            bar.setValue(round(place * self._high))     # the same rows, also when they got higher or lower
        else:
            self.scheduleDelayedItemsLayout()
        self.bar.place()

    def sizeHint(self) -> QSize:
        return QSize(theme.px(16), self.px("row") * 8)

    def minimumSizeHint(self) -> QSize:
        return QSize(theme.px(8), self.px("row") * 3)

    # what he does

    def _on_star(self, at: QPoint) -> object | None:
        index = self.indexAt(at)
        row = self._model.rows[index.row()] if index.isValid() else None
        if row and row.star is not None and self.star_rect(self.visualRect(index)).adjusted(-3, -3, 3, 3).contains(at):
            return row.key

    def mousePressEvent(self, e):
        row = self.visualRect(self.indexAt(e.position().toPoint()))
        List._pressed = time.monotonic(), self.viewport().height() - row.bottom() - 1
        key = self._on_star(e.position().toPoint())
        self._starring = key is not None
        if self._starring:
            if e.button() == Left:
                self.starred.emit(key)
            return
        if e.button() != Left:
            return
        self._lit, self._landed = self.key, False
        self._silent = True                     # said at the release, so that dragging a sound does not play it
        super().mousePressEvent(e)
        self._silent = False

    def mouseReleaseEvent(self, e):
        if self._starring or e.button() != Left:
            return
        super().mouseReleaseEvent(e)
        if not self._landed:                    # he let go somewhere else, so nothing was chosen
            self.select(self._lit, follow=False)

    def mouseDoubleClickEvent(self, e):
        if self._on_star(e.position().toPoint()) is not None:
            return self.mousePressEvent(e)
        self._starring = False
        self._silent = True
        super().mouseDoubleClickEvent(e)
        self._silent = False

    def mouseMoveEvent(self, e):
        self._hover(self.indexAt(e.position().toPoint()).row())
        if not (self._starring and e.buttons()):    # his click on a star is only for the star
            super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        self._hover(-1)
        super().leaveEvent(e)

    def _hover(self, row: int) -> None:
        if row != self.hovered:
            self.hovered = row
            self.viewport().update()

    def _click(self, index: QModelIndex) -> None:
        self._landed = True
        if not self._model.rows[index.row()].heading:
            self.chosen.emit(self._model.rows[index.row()].key)

    def _open(self, index: QModelIndex) -> None:
        if not self._model.rows[index.row()].heading:
            self.opened.emit(self._model.rows[index.row()].key)

    def currentChanged(self, current, previous):
        super().currentChanged(current, previous)
        self.viewport().update()
        if current.isValid() and not self._silent:
            self._landed = True                 # also when he slid here with the button down
            self.chosen.emit(self._model.rows[current.row()].key)

    def keyPressEvent(self, e):
        index = self.currentIndex()
        self.show_ring()
        if index.isValid() and e.key() in ENTER:
            self._open(index)
        elif e.key() == Key.Key_Space:
            e.ignore()                          # for the window: it plays the sound he is trying, or the part
        elif index.isValid() and e.text() == "*":
            if self._model.rows[index.row()].star is not None:
                self.starred.emit(self.key)
        elif e.key() in (Key.Key_Home, Key.Key_End) or not index.isValid() and e.key() in (Key.Key_Down, Key.Key_Up):
            sounds = [i for i, row in enumerate(self._model.rows) if not row.heading]
            if sounds:
                self.setCurrentIndex(self._model.index(sounds[-1 if e.key() in (Key.Key_End, Key.Key_Up) else 0], 0))
        else:
            super().keyPressEvent(e)

    def show_ring(self) -> None:
        super().show_ring()
        self.viewport().update()

    def startDrag(self, actions):
        key = self.key
        load = self.drag(key) if self.drag and key is not None else None
        if load is None:
            return
        row = self.visualRect(self.currentIndex())
        picture = QPixmap((row.size() * self.devicePixelRatioF()))
        picture.setDevicePixelRatio(self.devicePixelRatioF())
        self.viewport().render(picture, QPoint(), row)
        carry = QDrag(self)
        carry.setMimeData(load)
        carry.setPixmap(picture)
        carry.setHotSpot(self.viewport().mapFromGlobal(self.cursor().pos()) - row.topLeft())
        self._landed = carry.exec(Qt.DropAction.CopyAction) != Qt.DropAction.IgnoreAction
        if not self._landed:
            self.select(self._lit, follow=False)

    # drawing

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self.viewport().update()                # the box stays, only the rows move

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.bar.place()

    def paintEvent(self, e):
        p = QPainter(self.viewport())
        theme.well(p, self.viewport().rect().adjusted(0, 0, 0, -theme.thin(.06)))
        p.end()
        super().paintEvent(e)

"""Questions and short messages, drawn inside the window so they look and behave the same on every computer."""
from __future__ import annotations

import time
from typing import Callable

from PySide6.QtCore import QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QPainter, QTextLayout, QTextOption
from PySide6.QtWidgets import QApplication, QLineEdit, QMenu, QWidget
from shiboken6 import isValid

from .theme import black, theme
from .widgets import Button, IconPainter, Label


def paragraph(painter: QPainter | None, text: str, font, color, x: float, y: float, width: float) -> float:
    """Lines of text broken to this width. Returns the height; draws them when there is a painter."""
    high = 0.0
    for part in text.split("\n"):
        layout = QTextLayout(part, font)
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)       # a folder's name can be longer than the line
        layout.setTextOption(option)
        layout.beginLayout()
        while (line := layout.createLine()).isValid():
            line.setLineWidth(width)
            line.setPosition(QRectF(0, high, 1, 1).topLeft())
            high += line.height() * 1.15
        layout.endLayout()
        if painter:
            painter.setPen(color)
            layout.draw(painter, QRectF(x, y, 1, 1).topLeft())
    return high


def menu_style() -> str:
    px = theme.px
    return (f"QMenu{{background:{theme.high.name()};border:{theme.thin(.1)}px solid {theme.edge.name()};padding:{px(.4)}px 0}}"
            f"QMenu::item{{color:{theme.text.name()};padding:{px(.4)}px {px(1.6)}px {px(.4)}px {px(1.1)}px}}"
            f"QMenu::item:selected{{background:{theme.select.name()};color:{theme.on_select.name()}}}"
            f"QMenu::item:disabled{{color:{theme.edge.name()}}}"
            f"QMenu::separator{{height:{theme.thin(.05)}px;background:{theme.line.name()};margin:{px(.35)}px 0}}")


def menu(parent: QWidget, items: list[tuple[str, Callable] | None]) -> QMenu:
    """A menu of (words, what it does). None is a dividing line."""
    m = QMenu(parent)
    m.setStyleSheet(menu_style())
    m.setFont(theme.font(1.08, 600))
    m.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    for item in items:
        if item is None:
            m.addSeparator()
        else:
            m.addAction(item[0]).triggered.connect(lambda _=False, do=item[1]: do())
    return m


class Field(QLineEdit):
    """One line to type in, sunk like the number boxes."""

    def __init__(self, text: str = "", hint: str = "", parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setPlaceholderText(hint)
        self.setAccessibleName(hint)
        self.setFrame(False)
        self.restyle()

    def restyle(self) -> None:
        self.setFont(theme.font(1.15, 600))
        self.setStyleSheet(f"QLineEdit{{background:transparent;color:{theme.text.name()};padding:0 {theme.px(.7)}px;"
                           f"selection-background-color:{theme.select.name()};placeholder-text-color:{theme.soft.name()}}}")

    def paintEvent(self, e):
        p = QPainter(self)
        theme.number_box(p, self.rect().adjusted(theme.rim, theme.rim, -theme.rim, -theme.rim))
        if self.hasFocus():
            theme.ring(p, QRectF(self.rect()).adjusted(theme.rim, theme.rim, -theme.rim, -theme.rim))
        p.end()
        super().paintEvent(e)


class Ask(QWidget):
    """A question over the whole window. Enter gives the first answer. Esc gives the one that does nothing, or else the last."""

    def __init__(self, parent: QWidget, title: str, text: str, answers: list[tuple[str, Callable | None]], field: str | None = None,
                 hint: str = ""):
        super().__init__(parent)
        self.title, self.text = title, text
        self.field = Field(field, hint, self) if field is not None else None
        self.buttons = []
        for i, (words, do) in enumerate(answers):
            self.buttons.append(Button(words, strong=i == 0, on_click=lambda do=do: self.answer(do), parent=self))
        self.last = None if any(do is None for _, do in answers) else answers[-1][1]
        self._back = parent.window().focusWidget()
        if self.field:
            self.field.returnPressed.connect(self.buttons[0].click)
            self.field.selectAll()
        self.setGeometry(parent.rect())
        self.show()
        self.raise_()
        (self.field or self.buttons[0]).setFocus()

    def answer(self, do: Callable | None) -> None:
        text = self.field.text().strip() if self.field else None
        self.hide()
        self.deleteLater()
        if self._back and isValid(self._back):      # it may have been a button of the question before
            self._back.setFocus()
        if do:
            do(text) if self.field else do()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.answer(None if self.field else self.last)
        e.accept()          # nothing typed here may reach the page underneath

    def focusNextPrevChild(self, forward: bool) -> bool:
        stops = [w for w in (self.field, *self.buttons) if w]
        at = next((i for i, w in enumerate(stops) if w.hasFocus()), 0)
        stops[(at + (1 if forward else -1)) % len(stops)].setFocus(Qt.FocusReason.TabFocusReason)
        return True

    def mousePressEvent(self, e):
        e.accept()

    def restyle(self) -> None:
        self.arrange()

    def resizeEvent(self, e):
        self.arrange()

    def arrange(self) -> None:
        px, rim, pad, gap = theme.px, theme.rim, theme.px(1.6), theme.px(.3)
        sizes = [b.sizeHint() for b in self.buttons]
        needs = sum(s.width() for s in sizes) + gap * (len(sizes) - 1) - 2 * rim        # as wide as its answers, within reason
        wide = max(px(34), min(needs + 2 * pad, px(48), self.width() - px(4)))
        inner = wide - 2 * pad
        rows, room = [[]], 0
        for button, size in zip(self.buttons, sizes):
            if rows[-1] and room + size.width() - 2 * rim > inner:
                rows, room = [*rows, []], 0
            rows[-1].append((button, size))
            room += size.width() + gap
        highs = [max(size.height() for _, size in row) for row in rows]
        self._title_high = paragraph(None, self.title, theme.font(1.5, 700), None, 0, 0, inner)
        self._text_high = paragraph(None, self.text, theme.font(1.12, 550), None, 0, 0, inner) if self.text else 0
        high = pad + self._title_high + px(.6) + self._text_high + px(1.2) + (px(3.4) if self.field else 0) + sum(highs) - 2 * rim + pad
        self.box = QRect((self.width() - wide) // 2, int((self.height() - high) * .42), wide, int(high))
        y = self.box.y() + pad + self._title_high + px(.6) + self._text_high + px(1.2)
        if self.field:
            self.field.setGeometry(self.box.x() + pad - theme.rim, int(y), inner + 2 * theme.rim, px(2.6))
            y += px(3.4)
        y -= rim
        for row, high in zip(rows, highs):
            x = self.box.x() + pad - rim
            for button, size in row:
                button.setGeometry(x, int(y) + (high - size.height()) // 2, size.width(), size.height())
                x += size.width() + gap
            y += high

    def paintEvent(self, e):
        p, pad = QPainter(self), theme.px(1.6)
        p.fillRect(self.rect(), black(.55))
        theme.brushed(p, self.box, theme.high, light=True)
        p.setPen(theme.edge)
        p.drawRect(self.box)
        x, y, inner = self.box.x() + pad, self.box.y() + pad, self.box.width() - 2 * pad
        paragraph(p, self.title, theme.font(1.5, 700), theme.text, x, y, inner)
        if self.text:
            paragraph(p, self.text, theme.font(1.12, 550), theme.soft, x, y + self._title_high + theme.px(.6), inner)


class Notice(QWidget):
    """One sentence near the bottom of the window that goes away by itself. The mouse goes through it, to what is behind it."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.text = ""
        self.above: QWidget | None = None       # it stays over this one
        self._timer = QTimer(self, singleShot=True, timeout=self.hide)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hide()

    def say(self, text: str) -> None:
        self.text = text
        self.setAccessibleName(text)
        self.place()
        self.show()
        self.raise_()
        self._timer.start(max(4000, 70 * len(text)))

    def restyle(self) -> None:
        self.place()

    def place(self) -> None:
        px, room = theme.px, self.parentWidget()
        inner = min(px(46), room.width() - px(6))
        font = theme.font(1.15, 650)
        lines = paragraph(None, self.text, font, None, 0, 0, inner)
        if lines < px(1.9):
            from .widgets import width_of
            inner = min(inner, int(width_of(self.text, font)) + 2)
        wide, high = inner + px(2.4), int(lines) + px(1.2)
        floor = self.above.y() if self.above else room.height()
        self.setGeometry((room.width() - wide) // 2, floor - high - px(1.4), wide, high)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), theme.text)
        paragraph(p, self.text, theme.font(1.15, 650), theme.low, theme.px(1.2), theme.px(.6), self.width() - theme.px(2.4))


class Strip(QWidget):
    """A line over the parts for something that lasts: trouble with the QS7, or that he is hearing something else."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.icon, self.trouble = "warning", True
        self.words = Label(size=1.15, weight=650, parent=self)
        self.button = Button("", parent=self).fit(height=1.9)
        self.button.pressed.connect(lambda: setattr(self, "_pressed", time.monotonic()))
        self.button.clicked.connect(self._clicked)
        self.do: Callable = lambda: None
        self._pressed, self._done = 0.0, (0.0, "")          # when he pressed it, and what it did last

    def _clicked(self) -> None:
        when, said = self._done
        if said not in ("", self.button.text()) and self._pressed - when <= QApplication.doubleClickInterval() / 1000:
            return                                          # the second click of two, and the button became another one
        self._done = time.monotonic(), self.button.text()
        self.do()

    def second_click(self) -> bool:
        """He may be in the middle of a double click on the button."""
        return time.monotonic() - self._pressed <= QApplication.doubleClickInterval() / 1000

    def set(self, text: str, button: str, do: Callable, trouble: bool | None) -> None:
        """trouble: something is wrong. False: he is hearing something else. None: only good to know."""
        self.trouble, self.icon, self.do = trouble, "warning" if trouble else "slide" if trouble is None else "play", do
        self.words.color = theme.on_select if trouble is False else theme.text
        self.words.set_text(text)
        self.button.show()
        self.button.setText(button)
        self.button.setAccessibleName(button)
        self.arrange()
        self.update()

    def clear(self) -> None:
        """Over, but its place is still kept for a moment."""
        self.words.set_text("")
        self.button.hide()
        self.update()

    def restyle(self) -> None:
        self.arrange()

    def resizeEvent(self, e):
        self.arrange()

    def arrange(self) -> None:
        px, hint = theme.px, self.button.sizeHint()
        self.words.setGeometry(px(3), 0, self.width() - px(4.4) - hint.width(), self.height())
        self.button.setGeometry(self.width() - hint.width() - px(1), (self.height() - hint.height()) // 2, hint.width(), hint.height())

    def paintEvent(self, e):
        if not self.words.text:
            return
        p, px = QPainter(self), theme.px
        theme.brushed(p, self.rect(), theme.select if self.trouble is False else theme.high, soft=self.trouble is False)
        if self.trouble:
            p.fillRect(0, 0, px(.4), self.height(), theme.changed)
        IconPainter.paint(p, self.icon, QRect(px(1.1), 0, px(1.4), self.height()), theme.changed if self.trouble else theme.text)
        p.fillRect(0, 0, self.width(), theme.thin(.1), theme.edge)

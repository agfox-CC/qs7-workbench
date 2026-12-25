"""The sixteen parts along the bottom of the window, the same on every page: click one to work on it, drop a sound on one to use it."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QFontMetricsF, QPainter
from PySide6.QtWidgets import QAbstractButton, QWidget

from .drag import carried_part, carried_sound
from .theme import theme
from .widgets import Panel, Part, write

Key, Reason = Qt.Key, Qt.FocusReason
HIGH = 2.9                      # rem, the whole strip


class Chip(Part, QAbstractButton):
    """One part: its number and the name of its sound."""

    def __init__(self, at: int, strip: "PartStrip"):
        super().__init__(strip)
        self.at, self.strip = at, strip
        self.name, self.quiet, self.moved, self.offer = None, False, False, ""
        self.setCheckable(True)
        self.setAcceptDrops(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def show_part(self, name: str | None, on: bool, silent: bool, moved: bool, selected: bool) -> None:
        looks = name, on, silent, moved, selected
        if looks == getattr(self, "_looks", None):
            return
        self._looks = looks
        self.name, self.quiet, self.moved = name, not on or silent, moved
        self.setChecked(selected)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus if selected else Qt.FocusPolicy.NoFocus)
        state = "".join([", off" if not on else ", silent while another is solo" if silent else "", ", changed since the last save" if moved else ""])
        said = f"Part {self.at + 1}, {name or 'empty'}{state}"
        self.setAccessibleName(said)
        self.setToolTip(f"{said}\nDouble-click to {'open its sound' if name else 'choose a sound'}")
        self.update()

    def fitting(self, text: str) -> str:
        font = theme.font(.95, 650)
        return QFontMetricsF(font).elidedText(text, Qt.TextElideMode.ElideRight, self.body().width() - 2 * theme.px(.45))

    # what he does

    def nextCheckState(self) -> None:
        pass                                    # which one is lit follows the bench, not the click

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.isDown() and self.rect().contains(e.position().toPoint()):
            self.strip.pick(self.at)
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.strip.open(self.at)

    def keyPressEvent(self, e):
        to = {Key.Key_Left: self.at - 1, Key.Key_Right: self.at + 1, Key.Key_Home: 0, Key.Key_End: 15}.get(e.key())
        if to is not None and not e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            to = max(0, min(15, to))
            self.strip.pick(to, by_key=True)
        elif e.key() in (Key.Key_Return, Key.Key_Enter):
            self.strip.window_.enter() or self.strip.open(self.at)
        else:
            e.ignore()                          # Space plays the part, and that is the window's

    def dragEnterEvent(self, e):
        self.offer = self.strip.offer(self.at, e.mimeData())
        self.update()
        if self.offer:
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragLeaveEvent(self, e):
        self.offer = ""
        self.update()

    def dropEvent(self, e):
        if self.offer:
            self.offer = ""
            self.update()
            if self.strip.take(self.at, e.mimeData()):
                e.acceptProposedAction()
            else:
                e.setDropAction(Qt.DropAction.IgnoreAction)     # then the list it came from goes back to its own row
                e.ignore()

    # drawing

    def paintEvent(self, e):
        p, px, box = QPainter(self), theme.px, self.body()
        chosen, hot = self.isChecked(), self.underMouse() or bool(self.offer)
        if self.name or chosen or hot:
            base = (theme.select_high if hot else theme.select) if chosen or self.offer else theme.btn_high if hot else theme.btn
            theme.raised(p, box, base, self.isDown())
        else:
            theme.well(p, box)
        room = QRectF(box).adjusted(px(.45), 0, -px(.45), 0)
        strong = theme.on_select if chosen or self.offer else theme.text if self.name and not self.quiet else theme.soft
        soft = theme.on_select if chosen or self.offer else theme.soft
        if self.name or self.offer:
            write(p, QRectF(room.x(), box.y() + px(.12), room.width(), px(1.05)), str(self.at + 1), theme.font(.9, 700, tabular=True), soft)
            write(p, QRectF(room.x(), box.y() + px(1.05), room.width(), px(1.2)), self.offer or self.fitting(self.name), theme.font(.95, 650), strong)
        else:
            write(p, room, str(self.at + 1), theme.font(1.05, 650, tabular=True), strong, Qt.AlignmentFlag.AlignHCenter)
        if self.moved and not self.offer:
            p.fillRect(QRectF(room.right() - px(1.1), box.y() + px(.42), px(1.1), px(.3)), theme.changed)
        if chosen:
            p.fillRect(QRectF(box.x(), box.y(), box.width(), theme.thin(.15)), theme.select_edge)
        self.draw_ring(p)


class PartStrip(Panel):
    def __init__(self, bench, window: QWidget):
        super().__init__("low", edges="top", parent=window)
        self.bench, self.window_ = bench, window
        self.setAccessibleName("Parts")
        self.chips = [Chip(at, self) for at in range(16)]

    def refresh(self) -> None:
        bench, project = self.bench, self.bench.project
        for at, (chip, part, old) in enumerate(zip(self.chips, project.now.parts, project.saved.parts)):
            silent = bool(part and bench.solo and part.uid not in bench.solo)
            chip.show_part(part and part.name, part is None or part.on, silent, part != old, at == bench.selected)

    # what he does

    def pick(self, part: int, by_key: bool = False) -> None:
        """Work on this part. While he is picking a sound, it is for this part from now on."""
        window = self.window_
        if not by_key:
            window.setFocus(Reason.MouseFocusReason)        # a number half typed goes to the part it was typed for
        if window.choosing:
            window.choosing = part, window.choosing[1]
        self.bench.select(part)
        if by_key:
            self.chips[part].setFocus(Reason.TabFocusReason)

    def open(self, part: int) -> None:
        self.bench.select(part)
        if self.bench.part:
            self.window_.go("Sound")
        else:
            self.window_.choose_sound(part)

    def offer(self, part: int, mime) -> str:
        """What letting go here would do, in a word or two. Empty: it cannot be dropped here."""
        parts, moving = self.bench.project.now.parts, carried_part(mime)
        if carried_sound(mime, self.bench.library):
            return "Replace" if parts[part] else "Add here"
        if moving is not None and moving != part and parts[moving]:
            return "Swap" if parts[part] else "Move here"
        return ""

    def take(self, part: int, mime) -> bool:
        """False: nothing came of it."""
        sound, moving = carried_sound(mime, self.bench.library), carried_part(mime)
        if sound and self.window_.view == "Library":
            return self.window_.pages["Library"].drop(sound, part)      # there it may also be the way to end the picking
        elif sound:
            if self.bench.has(part, sound):
                return False
            self.bench.put(sound, part)
        elif moving is not None:
            self.bench.project.move(moving, part)
            self.bench.select(part)
        return True

    # drawing

    def restyle(self) -> None:
        super().restyle()
        self.arrange()

    def resizeEvent(self, e):
        self.arrange()

    def arrange(self) -> None:
        px, rim = theme.px, theme.rim
        gap, top, each = px(.18), px(.1) + px(.3) - rim, self.width() / 16      # each stands under its strip in the Mixer
        for i, chip in enumerate(self.chips):
            x, end = round(i * each) + gap - rim, round((i + 1) * each) - gap + rim
            chip.setGeometry(x, top, end - x, self.height() - top - px(.3) + rim)

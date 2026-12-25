"""The Library page: all 640 sounds. Find one, try it on the QS7, see what is in it, and put it in a part."""
from __future__ import annotations

import collections
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QMimeData, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QDrag, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import QApplication, QButtonGroup, QStyledItemDelegate, QWidget

from qs7 import codec as c
from qs7 import words
from qs7.library import KINDS, Sound, wave_groups, wave_name
from qs7.session import Status

from ..dialogs import Field
from ..drag import carried_sound, carry_sound
from ..graphs import MiniEnvelope
from ..theme import AA, fade, theme, white
from ..widgets import ENTER, Button, IconButton, IconPainter, Label, List, Panel, Part, Press, Row, Switch, shown, squeeze, width_of, write
from .backup import Backups, Progress, Text, away

Left, Right, Middle = Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignRight, Qt.AlignmentFlag.AlignHCenter
Key = Qt.Key
FACTS = ("Level/Volume", "Filter/Frequency", "Pitch/Semitone")
ENVELOPE = tuple(f"Amp Env/{name}" for name in ("Attack", "Decay", "Sustain", "Release"))


def bank_name(bank: int) -> str:
    return c.BANKS[bank]


def in_use(parts: list[int]) -> str:
    """Where a sound is, with the numbers on the screen."""
    if not parts:
        return ""
    if len(parts) == 1:
        return f"in use, part {parts[0]}"
    return f"in use, parts {parts[0]} and {parts[1]}" if len(parts) == 2 else f"in use, {len(parts)} parts"


# --- the left side

class Find(Field):
    """Where he types. Enter or the arrow down goes on to the list."""
    onward = Signal()

    def __init__(self, parent: QWidget):
        super().__init__("", "Find a sound", parent)
        self.clear_it = IconButton("close", "Empty the search", self._empty, self).fit(height=1.5, icon=1.0)
        self.clear_it.setFocusPolicy(Qt.FocusPolicy.NoFocus)        # Esc does it by key
        self.clear_it.hide()
        self.textChanged.connect(lambda text: self.clear_it.setVisible(bool(text)))

    def _empty(self) -> None:
        self.clear()
        self.setFocus()

    def event(self, e):
        # Undo belongs to the project, not to these letters.
        if e.type() == QEvent.Type.ShortcutOverride and (e.matches(QKeySequence.StandardKey.Undo) or e.matches(QKeySequence.StandardKey.Redo)):
            e.ignore()
            return False
        return super().event(e)

    def restyle(self) -> None:
        px = theme.px
        self.setFont(theme.font(1.1, 550, tabular=True))
        self.setStyleSheet(f"QLineEdit{{background:transparent;color:{theme.text.name()};padding:0 {px(2)}px 0 {px(2.45)}px;"
                           f"selection-background-color:{theme.select.name()};placeholder-text-color:{theme.soft.name()}}}")
        self._place()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._place()

    def _place(self) -> None:
        if hasattr(self, "clear_it"):
            size = self.clear_it.sizeHint()
            self.clear_it.setGeometry(self.width() - theme.rim - theme.px(.15) - size.width(), (self.height() - size.height()) // 2,
                                      size.width(), size.height())

    def keyPressEvent(self, e):
        if e.key() == Key.Key_Down or e.key() in ENTER:
            self.onward.emit()
        else:
            super().keyPressEvent(e)

    def paintEvent(self, e):
        p, rim, px = QPainter(self), theme.rim, theme.px
        box = QRectF(self.rect()).adjusted(rim, rim, -rim, -rim)
        thin = theme.thin(.08)
        p.setRenderHint(AA)
        p.setPen(QPen(theme.box_edge, thin))
        p.setBrush(theme.low)
        p.drawRoundedRect(box.adjusted(thin / 2, thin / 2, -thin / 2, -thin / 2), px(.2), px(.2))
        IconPainter.paint(p, "search", QRectF(box.x() + px(.7), box.y(), px(1.3), box.height()), theme.soft)
        if self.hasFocus():
            theme.ring(p, box)
        p.end()
        super(Field, self).paintEvent(e)


class Cell(Press):
    """One choice out of several that lie side by side. count: how many sounds it shows."""
    count: int | None = None

    def __init__(self, text: str, parent: QWidget):
        super().__init__(text, parent)
        self.setCheckable(True)

    def set_count(self, count: int) -> None:
        if count != self.count:
            self.count = count
            self.setAccessibleName(f"{self.text()}, {count} sounds")
            self.update()

    def paintEvent(self, e):
        p, px, box, on = QPainter(self), theme.px, self.rect(), self.isChecked()
        if on:
            p.fillRect(box, theme.select)
            theme.sunk_edge(p, box)
        else:
            p.fillRect(box, theme.btn_high if self.underMouse() and self.isEnabled() else theme.btn)
            p.fillRect(box, fade(0, box.height(), (0, white(.07)), (1, white(0))))
            p.fillRect(0, 0, box.width(), theme.thin(.06), theme.btn_light)
        thin = theme.thin(.05)
        p.fillRect(box.width() - thin, 0, thin, box.height(), theme.btn_edge)
        p.fillRect(0, box.height() - thin, box.width(), thin, theme.btn_edge)
        if on:
            theme.ring(p, QRectF(box), 0, theme.select_edge)
        if not self.isEnabled():
            p.setOpacity(.45)
        color = theme.on_select if on else theme.text
        font = theme.font(1.05, 750 if on else 600, tabular=True)
        if self.count is None:
            write(p, box, *squeeze(self.text(), font, box.width() - px(.4)), color, Middle)
        else:
            number = theme.font(1, 550, tabular=True)
            wide = int(width_of(str(self.count), number)) + 1
            write(p, box.adjusted(0, 0, -px(.7), 0), str(self.count), number, color if on else theme.soft, Right)
            write(p, box.adjusted(px(.7), 0, 0, 0), *squeeze(self.text(), font, box.width() - wide - px(1.8)), color)
        p.setOpacity(1)
        if self.ring and self.hasFocus():
            theme.ring(p, QRectF(box).adjusted(1, 1, -1, -1), .1)


def one_of(buttons, parent: QWidget) -> QButtonGroup:
    """Only one is on. Tab goes to that one, the arrow keys to the others."""
    group = QButtonGroup(parent)
    for b in buttons:
        group.addButton(b)
        b.toggled.connect(lambda on, b=b: turned(b, on))
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def turned(b, on: bool) -> None:
        b.setFocusPolicy(Qt.FocusPolicy.TabFocus if on else Qt.FocusPolicy.NoFocus)
        if on and any(other.hasFocus() for other in group.buttons() if other is not b):
            b.setFocus(Qt.FocusReason.TabFocusReason)       # the arrows go on from the one he clicked
    return group


# --- the list

@dataclass(frozen=True)
class SoundRow(Row):
    bank: str = ""
    kind: str = ""
    used: str = ""


class _SoundPainter(QStyledItemDelegate):
    """Dots, number, name, where it is used, bank, kind, star."""

    def sizeHint(self, option, index):
        return QSize(10, self.parent().px("row"))

    def paint(self, p, option, index):
        part, px = self.parent(), theme.px
        row, box = index.model().rows[index.row()], option.rect
        current = index == part.currentIndex()
        if current or part.hovered == index.row():
            p.fillRect(box, theme.select if current else theme.high)
        p.fillRect(box.x(), box.y(), box.width(), theme.thin(.05), theme.line)
        color, quiet = (theme.on_select,) * 2 if current else (theme.text, theme.soft)
        x, high = box.x() + px(.5), box.height()
        IconPainter.paint(p, "grip", QRect(x, box.y(), px(1), high), quiet)
        x += px(1.35)
        name, small = theme.font(1.1, 750 if current else 600, tabular=True), theme.font(1.05, 550, tabular=True)
        write(p, QRect(x, box.y(), px(2.6), high), row.number, theme.font(1.1, 550, tabular=True), color)
        x += px(2.7)
        write(p, QRect(x, box.y(), px(10), high), *squeeze(row.text, name, px(10)), color)
        star = part.star_rect(box)
        kind = star.x() - px(1) - px(5.6)
        bank = kind - px(5.4)
        x += px(10.8)
        write(p, QRect(x, box.y(), bank - x, high), *squeeze(row.used, small, bank - x - px(.6)), color)
        write(p, QRect(bank, box.y(), px(5), high), *squeeze(row.bank, small, px(5)), quiet)
        write(p, QRect(kind, box.y(), px(5.6), high), *squeeze(row.kind, small, px(5.6)), quiet)
        IconPainter.paint(p, "star" if row.star else "star_off", star, theme.text if row.star else quiet)
        if current and part.ring and part.hasFocus():
            theme.ring(p, QRectF(box).adjusted(1, 1, -1, 0), .1)


class SoundList(List):
    def __init__(self, drag: Callable[[object], QMimeData | None], parent: QWidget):
        super().__init__(drag, parent)
        self.setItemDelegate(_SoundPainter(self))
        self.setAccessibleName("Sounds")


# --- the right side

class Name(Panel):
    """The sound he is on, large and blue. It can be dragged onto a part."""

    def __init__(self, parent: QWidget):
        super().__init__("select", soft=True, parent=parent)
        self.sound: Sound | None = None
        self.name = Label("", 2.6, 700, theme.on_select, spacing=-.01, parent=self)
        self.origin = Label("", 1.1, 550, theme.on_select, parent=self)
        for label in (self.name, self.origin):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self._from: QPoint | None = None

    def set(self, sound: Sound) -> None:
        self.sound = sound
        self.name.set_text(sound.name or "No name")
        self.origin.set_text(f"{sound.origin}, {sound.kind}")
        self.setAccessibleName(f"{self.name.text}, {self.origin.text}")

    def mousePressEvent(self, e):
        self._from = e.position().toPoint() if e.button() == Qt.MouseButton.LeftButton else None

    def mouseReleaseEvent(self, e):
        self._from = None

    def mouseMoveEvent(self, e):
        far = self._from is not None and (e.position().toPoint() - self._from).manhattanLength()
        if self.sound and far and far >= QApplication.startDragDistance():
            self._from = None
            carry = QDrag(self)
            carry.setMimeData(carry_sound(self.sound))
            carry.setPixmap(self._picture())
            carry.setHotSpot(QPoint(theme.px(1), theme.px(1.2)))
            carry.exec(Qt.DropAction.CopyAction)

    def _picture(self) -> QPixmap:
        """What he sees under the mouse on the way."""
        px, sharp = theme.px, self.devicePixelRatioF()
        picture = QPixmap(QSize(px(14), px(2.8)) * sharp)
        picture.setDevicePixelRatio(sharp)
        picture.fill(Qt.GlobalColor.transparent)
        p, box = QPainter(picture), QRect(px(.3), px(.2), px(13.4), px(2.2))
        theme.plate(p, box, selected=True)
        write(p, box.adjusted(px(.9), 0, 0, 0), *squeeze(self.name.text, theme.font(1.3, 700), px(11.6)), theme.on_select)
        p.end()
        return picture

    def paintEvent(self, e):
        super().paintEvent(e)
        p, px = QPainter(self), theme.px
        p.fillRect(0, self.height() - px(.1), self.width(), px(.1), theme.select_edge)
        IconPainter.paint(p, "grip", QRect(self.width() - px(2.6), px(1.05), px(1.6), px(1.6)), theme.on_select)


class Layer(Part, QWidget):
    """One of the four layers inside the sound: what it plays and the shape of its volume. Only to look at."""

    def __init__(self, i: int, parent: QWidget):
        super().__init__(parent)
        self.i, self.wave, self.group, self.values = i, "", "", ()
        self.curve = MiniEnvelope(theme.layers[i], self)

    def set(self, sound: Sound) -> None:
        start = c.SOUND_BITS[self.i]

        def raw(key: str) -> int:
            f = words.field(self.i, key)
            return c.get(sound.data, start + f["bit"], f["bits"])
        self.group, self.values = "", ()
        if raw("Voice/Sound Type"):
            self.wave = "Drum kit"          # whether a kit is on or off, and what is in it, is not mapped
        elif not raw("Voice/Sound Enable"):
            self.wave = "Off"
        else:
            group, sample = raw("Voice/Sample Group"), raw("Voice/Sample")
            self.wave = wave_name(group, sample) if sample else "No waveform"
            self.group = wave_groups()[group][0] if sample and group < len(wave_groups()) else ""
            self.values = tuple((words.label(self.i, key), words.text(self.i, key, raw(key))) for key in FACTS)
            self.curve.set(*(raw(key) for key in ENVELOPE))
        self.curve.setVisible(bool(self.values))
        self.setAccessibleName(", ".join(filter(None, (f"Sound {self.i + 1}", self.wave, self.group, *(" ".join(v) for v in self.values)))))
        self.update()

    def restyle(self) -> None:
        super().restyle()
        self._place()

    def resizeEvent(self, e):
        self._place()

    def _place(self) -> None:
        if hasattr(self, "curve"):
            top = theme.px(11.4)
            self.curve.setGeometry(theme.px(.8) - theme.rim, top, self.width() - theme.px(1.6) + 2 * theme.rim, self.height() - top - theme.px(.5))

    def paintEvent(self, e):
        p, px = QPainter(self), theme.px
        left, wide, off = px(.8), self.width() - px(1.6), self.wave == "Off"
        if self.i:
            p.fillRect(0, 0, theme.thin(.05), self.height(), theme.line)
        theme.swatch(p, left, px(1.5), None if off else theme.layers[self.i])
        write(p, QRect(left + px(1.9), px(.75), wide, px(1.5)), f"Sound {self.i + 1}", theme.font(1.25, 700, tabular=True), theme.text)
        write(p, QRect(left, px(2.4), wide, px(1.4)), *squeeze(self.wave, theme.font(1.15, 550 if off else 650, tabular=True), wide),
              theme.soft if off else theme.text)
        write(p, QRect(left, px(3.7), wide, px(1.3)), self.group, theme.font(1, 550), theme.soft)
        y, row = px(5.3), px(1.55)
        for name, value in self.values:
            p.fillRect(left, y, wide, theme.thin(.05), theme.line)
            write(p, QRect(left, y, wide, row), name, theme.font(1.05, 550), theme.soft)
            write(p, QRect(left, y, wide, row), shown(value), theme.font(1.2, 700, tabular=True), theme.text, Right)
            y += row
        if self.values:
            write(p, QRect(left, px(10.1), wide, px(1.3)), "Volume envelope", theme.font(1, 550), theme.soft)


class Tile(Press):
    """One of the 16 parts. A click makes it the part to use, a sound dropped on it goes there. drop says whether it did."""

    def __init__(self, i: int, takes: Callable[[QMimeData], Sound | None], drop: Callable[[Sound, int], bool], parent: QWidget):
        super().__init__("", parent)
        self.i, self.takes, self.drop, self.name, self.same, self.over = i, takes, drop, None, False, False
        self.setCheckable(True)
        self.setAcceptDrops(True)

    def set(self, name: str, same: bool) -> None:
        """same: it has the sound he is looking at."""
        if (name, same) != (self.name, self.same):
            self.name, self.same = name, same
            self.setAccessibleName(f"Part {self.i + 1}, {name or 'empty'}" + (", has this sound" if same else ""))
            self.update()

    def dragEnterEvent(self, e):
        if self.takes(e.mimeData()):
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()
            self._hover(True)

    def dragLeaveEvent(self, e):
        self._hover(False)

    def dropEvent(self, e):
        self._hover(False)
        if sound := self.takes(e.mimeData()):
            if self.drop(sound, self.i):
                e.setDropAction(Qt.DropAction.CopyAction)
                e.accept()
            else:
                e.setDropAction(Qt.DropAction.IgnoreAction)     # then the list goes back to its own row
                e.ignore()

    def _hover(self, over: bool) -> None:
        self.over = over
        self.update()

    def paintEvent(self, e):
        p, px, box, on = QPainter(self), theme.px, self.body(), self.isChecked()
        color, quiet = (theme.on_select,) * 2 if on else (theme.text, theme.soft)
        if on or self.name:
            theme.raised(p, box, theme.select if on else theme.btn_high if self.underMouse() else theme.btn, self.isDown(),
                         theme.select_edge if on else None, shine=not on)
        else:
            theme.ring(p, QRectF(box), .2, theme.text if self.underMouse() else theme.line)
        if self.over:
            p.setRenderHint(AA)
            p.setPen(QPen(theme.text, theme.thin(.14), Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(box).adjusted(2, 2, -2, -2), px(.15), px(.15))
        write(p, box.adjusted(px(.6), 0, 0, 0), str(self.i + 1), theme.font(1.1, 550, tabular=True), quiet)
        x, right = box.x() + px(2.4), box.right() - px(.5)
        if self.same:
            note = theme.font(1, 550, tabular=True)
            wide = int(width_of("this sound", note)) + 1
            write(p, QRect(right - wide, box.y(), wide, box.height()), "this sound", note, quiet)
            IconPainter.paint(p, "check", QRect(right - wide - px(1.25), box.y(), px(1), box.height()), quiet)
            right -= wide + px(1.35)
        font = theme.font(1.1, 700 if on else 650 if self.name else 550, tabular=True)
        write(p, QRect(x, box.y(), right - x, box.height()), *squeeze(self.name or "empty", font, right - x), color if self.name else quiet)
        self.draw_ring(p)


# --- the page

class LibraryPage(Panel):
    def __init__(self, bench, window):
        super().__init__(parent=window)
        self.bench, self.window_, self.job = bench, window, Backups.of(bench)
        library, soft = bench.library, theme.soft

        self.heading, self.whole = Label("Library", 1.4, 700, parent=self), Label("", 1.1, color=soft, align=Right, parent=self)
        self.find = Find(self)
        self.banks = {bank: Cell("All banks" if bank is None else bank_name(bank), self) for bank in (None, *range(len(c.BANKS)))}
        self.kinds = {kind: Cell(kind or "All kinds", self) for kind in (None, *KINDS)}
        self._groups = [one_of(cells.values(), self) for cells in (self.banks, self.kinds)]
        for cells in (self.banks, self.kinds):
            cells[None].setChecked(True)
        self.only, self.stars = Switch("Only favorites", parent=self), Label("", 1.1, color=soft, align=Right, parent=self)
        self.note = Switch("Play a note when I pick a sound", bool(bench.settings.get("note", True)), parent=self)
        self.try_says = Text(size=1.0, parent=self)
        self.user_title, self.user_says = Label("User sounds", 1.2, 700, parent=self), Text(size=1.0, parent=self)
        self.read = Button("Read my User sounds again", on_click=self.job.start, parent=self)
        self.progress, self.read_why = Progress(self), Text(size=1.0, parent=self)

        self.title, self.count = Label("", 1.75, 700, spacing=-.01, parent=self), Label("", 1.1, color=soft, align=Right, parent=self)
        self.cancel = Button("Cancel", on_click=self._cancel, parent=self)
        self.list = SoundList(lambda key: carry_sound(self.by[key]) if key in self.by else None, self)
        self.none = Label("", 1.2, 650, align=Middle, parent=self.list)
        self.reset = Button("Show all sounds", on_click=self._reset, parent=self.list)

        self.who = Name(self)
        self.star = IconButton("star_off", "Make it a favorite", self._star, self.who)
        self.star.color = theme.on_select
        self.hear = Button("Hear it", "play", on_click=self._hear, parent=self.who)
        self.layers = [Layer(i, self) for i in range(4)]
        self.use = Button("", strong=True, on_click=lambda: self._use(self.on), parent=self)
        self.add = Button("Add it as a new part", "plus", on_click=self._add, parent=self).fit(height=2.6, size=1.15)
        self.why = Text(size=1.0, parent=self)
        self.parts_title = Label("Parts", 1.25, 700, parent=self)
        self.parts_says = Label("Drag the sound onto a part, or click the part to use.", 1.05, color=soft, align=Right, parent=self)
        self.tiles = [Tile(i, lambda mime: carried_sound(mime, library), self.drop, self) for i in range(16)]
        self._groups.append(one_of(self.tiles, self))

        self.by: dict[tuple[int, int], Sound] = {}      # every sound by bank and number
        self.on: tuple[int, int] | None = None          # the one he is on
        self._looked = False                            # he picked it himself
        self._arrived = True
        self._came_for: tuple | None = None
        self._project = self._sounds = self._drawn = None
        self._wanted: tuple = ()

        self.find.textChanged.connect(lambda: self.refresh())
        self.find.onward.connect(self._to_the_list)
        for group in self._groups[:2]:
            group.buttonClicked.connect(lambda: self.refresh())
        self.only.changed.connect(lambda *_: self.refresh())
        self.note.changed.connect(lambda on, _: (bench.remember(note=bool(on)), self.report()))
        self.list.chosen.connect(self._pick)
        self.list.opened.connect(self._use)
        self.list.starred.connect(lambda key: bench.star(self.by[key]))
        for tile in self.tiles:
            tile.clicked.connect(lambda _=False, i=tile.i: self._aim(i))
        self.why.middle = True
        self.job.moved.connect(lambda: self.isVisible() and self.report())
        QShortcut(QKeySequence.StandardKey.Find, self, activated=self._search)

    @property
    def sound(self) -> Sound | None:
        return self.by.get(self.on)

    @property
    def target(self) -> int:
        """The part the main button is about."""
        return self.window_.choosing[0] if self.window_.choosing else self.bench.selected

    def _trying(self) -> bool:
        heard = self.bench.hearing
        return heard is not None and (heard.bank, heard.number) == self.on

    def _unheard(self) -> str:
        """Why no sound can be tried now. While the program is still connecting it can, it arrives a moment later."""
        report = self.bench.report
        if self.job.done is not None:
            return "A backup is being made."
        return "" if report.status is Status.CONNECTING else away(report)

    def _has(self, part: int, sound: Sound | None) -> bool:
        """Exactly this sound, not one that was changed since."""
        p = self.bench.project.now.parts[part]
        return bool(p and sound and (p.bank, p.number, p.program) == (sound.bank, sound.number, sound.data))

    # drawing it again

    def showEvent(self, e):
        super().showEvent(e)
        self._arrived = True
        self.list.setFocus(Qt.FocusReason.OtherFocusReason)

    def refresh(self) -> None:
        sounds, project, choosing = self.bench.library.sounds, self.bench.project, self.window_.choosing
        if sounds is not self._sounds:
            self._sounds, self.by = sounds, {(s.bank, s.number): s for s in sounds}
            self.whole.set_text(f"{len(sounds)} sounds")
        if project is not self._project:
            self._project, self._looked = project, False
        came, self._came_for = choosing is not None and self._came_for is None, choosing
        parts = tuple((p.bank, p.number) if p else None for p in project.now.parts)
        self._start_at(parts[self.target], came)
        self._show_rows(parts)
        if came and parts[self.target] and self.on not in self._shown:     # what the part has now is where he starts
            self._reset()
            return
        self._show_title()
        self._show_sound()
        self._show_parts(parts)
        self.report()
        if self._arrived and self.isVisible():
            self._arrived = False
            index = self.list.currentIndex()
            if index.isValid():
                self.list.scrollTo(index, self.list.ScrollHint.PositionAtCenter)

    def _start_at(self, there: tuple[int, int] | None, came: bool) -> None:
        """Until he picks one himself, the sound to look at is the one in the part he is working on."""
        if there in self.by and (came or self._arrived and not self._looked):
            self.on = there
        elif self.on not in self.by:
            self.on = next(iter(self.by), None)

    def _show_rows(self, parts: tuple) -> None:
        """Builds the rows only when something in them is different."""
        library, text = self.bench.library, self.find.text()
        kind = next(kind for kind, cell in self.kinds.items() if cell.isChecked())
        bank = next(bank for bank, cell in self.banks.items() if cell.isChecked())
        wanted = text, kind, bank, self.only.value, parts, library.favorites, library.sounds
        if len(wanted) == len(self._wanted) and all(a is b or a == b for a, b in zip(wanted[:-1], self._wanted)) and wanted[-1] is self._wanted[-1]:
            self._mark()
            return
        self._wanted = wanted
        used = collections.defaultdict(list)
        for i, key in enumerate(parts):
            used[key].append(i + 1)
        found = library.find(text, None, bank, bool(self.only.value))
        counts = collections.Counter(s.kind for s in found)
        for k, cell in self.kinds.items():
            n = len(found) if k is None else counts[k]
            cell.set_count(n)
            cell.setEnabled(n > 0 or k is None or k == kind)
        self.banks[0].setEnabled((0, 0) in self.by)
        self.stars.set_text(str(len(library.favorites)))
        rows = []
        for s in found:
            if kind in (None, s.kind):
                key = s.bank, s.number
                where = in_use(used[key]) if key in used else ""
                rows.append(SoundRow(s.name or "No name", f"{s.number:03d}", ", ".join(filter(None, (bank_name(s.bank), s.kind, where))), key,
                                     star=key in library.favorites, bank=bank_name(s.bank), kind=s.kind, used=where))
        self._shown = {row.key for row in rows}
        self.list.set_rows(tuple(rows))
        self._mark()
        asked, self._asked = self._asked, wanted[:4]
        if asked != self._asked:                # another search or filter begins at its first sound, or at the one he is on
            index = self.list.currentIndex()
            self.list.scrollTo(index, self.list.ScrollHint.PositionAtCenter) if index.isValid() else self.list.scrollToTop()
        self._scope = self._name_scope(kind, bank)
        self.count.set_text(f"{len(rows)} sound{'' if len(rows) == 1 else 's'}")
        self.none.setVisible(not rows)
        self.reset.setVisible(not rows)
        if not rows:
            self.none.set_text(f"No sound here fits \u201c{text}\u201d." if text else
                               "No favorites yet. Click the star beside a sound." if self.only.value and not library.favorites else "No sound fits all of that.")

    _shown: set = set()
    _asked: tuple = ()
    _scope = ""

    def _mark(self) -> None:
        if self.list.key != self.on:
            self.list.select(self.on)

    def _name_scope(self, kind: str | None, bank: int | None) -> str:
        where = "" if bank is None else f"{bank_name(bank)} bank"
        what = f"{kind}, favorites" if kind and self.only.value else kind or ("Favorites" if self.only.value else "")
        return f"{what} in the {where}" if what and where else what or where or ("Sounds found" if self.find.text().strip() else "All sounds")

    def _show_title(self) -> None:
        choosing = self.window_.choosing
        title = f"Pick a sound for part {choosing[0] + 1}" if choosing else self._scope
        back = f"Cancel, back to {choosing[1]}" if choosing else "Cancel"
        if (title, back) != (self.title.text, self.cancel.text()):
            self.title.color = theme.on_select if choosing else theme.text
            self.title.set_text(title)
            self.cancel.setText(back)
            self.cancel.setAccessibleName(back)
            self.arrange()
        if choosing and not self.cancel.isVisibleTo(self) or not choosing and self.cancel.isVisibleTo(self):
            self.arrange()
        self.cancel.setVisible(bool(choosing))
        self.add.setVisible(not choosing)
        self.count.setVisible(not choosing)

    def _show_sound(self) -> None:
        sound = self.sound
        if sound and sound is not self._drawn:
            self._drawn = sound
            self.who.set(sound)
            for layer in self.layers:
                layer.set(sound)
        star = self.on in self.bench.library.favorites
        self.star.set_icon("star" if star else "star_off")
        tip = "Take it out of the favorites" if star else "Make it a favorite"
        self.star.setToolTip(tip)
        self.star.setAccessibleName(tip)

    def _show_parts(self, parts: tuple) -> None:
        sound, at, now = self.sound, self.target, self.bench.project.now.parts
        for i, (tile, p) in enumerate(zip(self.tiles, now)):
            tile.set(p.name if p else "", p is not None and parts[i] == self.on)
            if i == at:
                tile.setChecked(True)
        p, has, full = now[at], self._has(at, sound), None not in now
        text = f"Put it in part {at + 1}" + (f", {p.name}" if p else "")
        self.use.setText(text)
        self.use.setAccessibleName(text)
        self.use.setEnabled(sound is not None and (not has or self.window_.choosing is not None))
        self.add.setEnabled(sound is not None and not full)
        if has:
            why = f"Part {at + 1} already has this sound."
        elif p and parts[at] == self.on:
            why = f"Part {at + 1} has this sound, but changed. This puts in the one from the Library."
        elif p:
            why = f"It takes the place of {p.name}. Part {at + 1} keeps its volume, pan and keys."
        else:
            why = f"Part {at + 1} is empty."
        if full and not self.window_.choosing:
            why += " All 16 parts are in use, so there is no room for a new one."
        self.why.set_text(why)

    def report(self) -> None:
        """What the QS7 has to do with it: trying a sound, and reading the User bank."""
        gone, unheard = away(self.bench.report), self._unheard()
        trying, busy = self._trying(), self.job.done is not None
        self.hear.icon_name = "stop" if trying else "play"
        self.hear.setText("Stop" if trying else "Hear it")
        self.hear.setAccessibleName("Stop trying it" if trying else "Hear it on the QS7")
        self.hear.setEnabled(trying or not unheard)
        self.hear.setToolTip("" if trying else unheard)
        self.hear.update()
        self.try_says.set_text(f"{unheard} A click only shows the sound." if unheard else
                               f"A click {'plays it on the QS7' if self.note.value else 'puts it on the keys'}. Another click or Esc stops it.")
        whence = self.bench.library.user_from
        self.user_says.set_text(f"From {whence}." if whence else "There are no User sounds yet. They come from a backup.")
        words = "Read my User sounds again" if whence else "Read my User sounds"
        if words != self.read.text():
            self.read.setText(words)
            self.read.setAccessibleName(words)
            self.arrange()
        self.read.setEnabled(not gone and not busy)
        if busy != self.progress.isVisibleTo(self):
            self.progress.setVisible(busy)
            self.arrange()                      # the words go under the bar, or back into its place
        if busy:
            self.progress.set(self.job.done)
        self.read_why.set_text(f"Making a backup, {self.job.done:.0%}." if busy else gone or self.job.problem and f"No backup was made. {self.job.problem}"
                               or "This makes a new backup first, in about half a minute.")

    # what he does

    def show_sound(self, key: tuple[int, int]) -> None:
        """Look at a sound without trying it."""
        self.on, self._looked = key, True
        self.refresh()

    def _pick(self, key: tuple[int, int]) -> None:
        """A click in the list, or the arrows. The same one again stops it."""
        self.on, self._looked = key, True
        if self._trying() or not self._unheard():
            self.bench.hear(self.sound, note=bool(self.note.value))
        else:
            self.refresh()

    def _hear(self) -> None:
        self.bench.hear(None if self._trying() else self.sound)

    def _star(self) -> None:
        if self.sound:
            self.bench.star(self.sound)

    def _use(self, key: tuple[int, int]) -> None:
        """Put it in the part, and go back if he came from another page for it."""
        sound, at = self.by.get(key), self.target
        if sound is None:
            return
        self.on, self._looked = key, True
        if self._has(at, sound):            # nothing will change, so nothing else ends the trying
            if self.bench.hearing:
                self.bench.hear(None)
            if not self.window_.choosing:
                self.bench.said.emit(f"Part {at + 1} already has {sound.name}.")
                return
        self.window_.use_sound(sound)

    def _add(self) -> None:
        at = self.bench.first_empty()
        if self.sound and at is not None:
            self.bench.put(self.sound, at)

    def _aim(self, part: int) -> None:
        """This is the part to use from now on."""
        if self.window_.choosing:
            self.window_.choosing = part, self.window_.choosing[1]
        self.bench.select(part)

    def drop(self, sound: Sound, part: int) -> bool:
        """False: that part has it already, and everything stays as it was."""
        picking = self.window_.choosing and self.window_.choosing[0] == part
        if not picking and self.bench.has(part, sound):
            return False
        self.on, self._looked = (sound.bank, sound.number), True
        self.window_.use_sound(sound) if picking else self.bench.put(sound, part)
        return True

    def _cancel(self) -> None:
        if self.window_.choosing:
            if self.bench.hearing:
                self.bench.hear(None)
            self.window_.go(self.window_.choosing[1])

    def _search(self) -> None:
        self.find.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.find.selectAll()

    def _to_the_list(self) -> None:
        rows = self.list.model().rows
        if rows:
            self.list.setFocus(Qt.FocusReason.OtherFocusReason)
            self.list.show_ring()
            if self.list.key is None:
                self._pick(rows[0].key)

    def _reset(self) -> None:
        """Every sound again."""
        self.find.blockSignals(True)
        self.find.clear()
        self.find.clear_it.hide()
        self.find.blockSignals(False)
        self.only.set_value(0)
        for cells in (self.banks, self.kinds):
            cells[None].setChecked(True)
        self._arrived = True
        self.refresh()

    # Esc stops the trying first, which the window does. Then it empties the search, then it cancels the picking.

    def _escape(self) -> Callable[[], None] | None:
        bench = self.bench
        if bench.hearing or bench.hearing_saved or bench.solo:
            return None
        if self.find.hasFocus() and self.find.text():
            return self.find.clear
        return self._cancel if self.window_.choosing else None

    def escape(self) -> bool:
        """Esc from the window, when the keys are somewhere else."""
        do = self._escape()
        if do:
            do()
        return do is not None

    def event(self, e):
        if e.type() == QEvent.Type.ShortcutOverride and e.key() == Key.Key_Escape and self._escape():
            e.accept()
            return True
        return super().event(e)

    def keyPressEvent(self, e):
        if not (e.key() == Key.Key_Escape and self.escape()):
            super().keyPressEvent(e)

    # where everything is

    def restyle(self) -> None:
        super().restyle()
        self.arrange()

    def resizeEvent(self, e):
        self.arrange()

    def _columns(self) -> tuple[int, int]:
        """Where the list begins and where it ends."""
        return theme.px(16.8), self.width() - min(theme.px(42), self.width() * 3 // 8)

    def arrange(self) -> None:
        px, rim, high = theme.px, theme.rim, self.height()
        a, b = self._columns()
        pad, edge = px(1.2), px(.1)

        def button(w: Button, x: int, y: int, wide: int | None = None) -> None:
            """What is painted has its corner at x, y."""
            hint = w.sizeHint()
            w.setGeometry(x - rim, y - rim, wide + 2 * rim if wide else hint.width(), hint.height())

        def grid(cells: list[Cell], columns: int, y: int) -> int:
            row, wide = px(1.95), a - edge
            for i, cell in enumerate(cells):
                x, end = (wide * (i % columns + k) // columns for k in (0, 1))
                cell.setGeometry(x, y + i // columns * row, end - x, row)
            return y + -(-len(cells) // columns) * row

        inner = a - edge - 2 * pad
        self.heading.setGeometry(pad, px(.95), px(6), px(1.7))
        self.whole.setGeometry(pad + px(6), px(1.05), inner - px(6), px(1.7))
        self.find.setGeometry(pad - rim, px(3.4) - rim, inner + 2 * rim, px(2.3) + 2 * rim)
        y = grid(list(self.banks.values()), 3, px(6.5))
        y = grid(list(self.kinds.values()), 2, y + px(.7))
        self._lines = [px(6.5), y]
        y += px(.6)
        self.only.setGeometry(pad - rim, y, self.only.sizeHint().width(), self.only.sizeHint().height())
        self.stars.setGeometry(pad + px(10), y, inner - px(10), self.only.height())
        y += self.only.height() + px(.45)
        self._lines.append(y)
        y += px(.45)
        self.note.setGeometry(pad - rim, y, inner + 2 * rim, self.note.sizeHint().height())
        self.try_says.setGeometry(pad, y + self.note.height(), inner, px(4.4))
        y = high - px(12)
        self._lines.append(y)
        self.user_title.setGeometry(pad, y + px(.7), inner, px(1.5))
        self.user_says.setGeometry(pad, y + px(2.3), inner, px(2.9))
        button(self.read, pad, y + px(5.4), inner)
        y += px(8)
        self.progress.setGeometry(pad - rim, y, inner + 2 * rim, self.progress.sizeHint().height())
        self.read_why.setGeometry(pad, y + (self.progress.height() + px(.1) if self.job.done is not None else 0), inner, high - y - px(.2))

        lead, wide = px(3.9), b - a
        hint = self.cancel.sizeHint()
        self.cancel.setGeometry(b - px(1) - hint.width() + rim, (lead - hint.height()) // 2, hint.width(), hint.height())
        note = hint.width() if self.window_.choosing else px(7)
        self.title.setGeometry(a + px(1), 0, wide - note - px(3), lead)
        self.count.setGeometry(b - px(1.4) - px(7), px(.1), px(7), lead)
        here = self.list.currentIndex()
        seen = here.isValid() and self.list.viewport().rect().intersects(self.list.visualRect(here))
        self.list.setGeometry(a, lead, wide, high - lead)
        if seen:
            self.list.scrollTo(here)
        self.none.setGeometry(0, px(5), wide, px(2))
        hint = self.reset.sizeHint()
        self.reset.setGeometry((wide - hint.width()) // 2, px(7.6), hint.width(), hint.height())

        # the sound: name, layers, what to do with it, and the parts. What room is left over makes the rows of parts higher
        x, wide, names = b + edge, self.width() - b - edge, px(6.4)
        self.who.setGeometry(x, 0, wide, names)
        size = self.star.sizeHint().width()
        self.star.setGeometry(wide - px(3) - size, px(1.85) - size // 2, size, size)
        self.who.name.setGeometry(pad, px(.65), wide - pad - px(5.6), px(3.1))
        hint = self.hear.sizeHint()
        hear = max(hint.width(), px(6.6))
        self.hear.setGeometry(wide - px(1) - hear + rim, px(3.75), hear, hint.height())
        self.who.origin.setGeometry(pad, px(4), wide - pad - hear - px(1.8), px(1.5))
        layers = px(14.9)
        for i, layer in enumerate(self.layers):
            start, end = (px(.4) + (wide - px(.8)) * k // 4 for k in (i, i + 1))
            layer.setGeometry(x + start, names, end - start, layers)
        y, inner = names + layers, wide - 2 * pad
        self._actions = QRect(x, y, wide, px(6.3))
        main = (inner - px(.7)) * 6 // 10
        button(self.use, x + pad, y + px(.75), main)
        button(self.add, x + pad + main + px(.7), y + px(.75), inner - main - px(.7))
        self.why.setGeometry(x + pad, y + px(3.65), inner, px(2.6))
        y += self._actions.height()
        self.parts_title.setGeometry(x + pad, y + px(.45), px(6), px(1.6))
        self.parts_says.setGeometry(x + pad + px(6), y + px(.55), inner - px(6), px(1.6))
        y += px(2.3)
        row = min(px(2.6), (high - y - px(.5)) // 8)
        column = (inner - px(.5)) // 2
        for i, tile in enumerate(self.tiles):
            tile.setGeometry(x + pad - rim + i // 8 * (column + px(.5)), y + i % 8 * row, column + 2 * rim, row + min(0, rim))
        self.update()

    _lines: list[int] = []
    _actions = QRect()

    def paintEvent(self, e):
        super().paintEvent(e)
        p, px, thin = QPainter(self), theme.px, theme.thin(.05)
        a, b = self._columns()
        for y in self._lines:
            p.fillRect(0, y, a, thin, theme.line)
        if self.window_.choosing:
            theme.brushed(p, QRect(a, 0, b - a, px(3.9)), theme.select, soft=True)
        theme.brushed(p, self._actions, theme.low)
        for y in (self._actions.y(), self._actions.bottom()):
            p.fillRect(self._actions.x(), y, self._actions.width(), thin, theme.line)
        p.fillRect(a - px(.1), 0, px(.1), self.height(), theme.edge)
        p.fillRect(b, 0, px(.1), self.height(), theme.edge)

"""The Backup page: copies of what the QS7 holds at the left, this project's file and its versions at the right."""
from __future__ import annotations

import datetime
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFontMetricsF, QPainter
from PySide6.QtWidgets import QFrame, QScrollArea, QStyledItemDelegate, QWidget

from qs7 import codec as c
from qs7.library import LibraryError, read_user_bank, saved_on
from qs7.project import Version
from qs7.session import NOT_ANSWERING, PLUG_IN, STOPPED, Report, Status

from ..dialogs import Ask, paragraph
from ..theme import theme
from ..widgets import Button, FloatingBar, IconPainter, Label, List, Panel, Part, Row, squeeze, width_of, write

Right, Middle = Qt.AlignmentFlag.AlignRight, Qt.AlignmentFlag.AlignHCenter
AWAY = {Status.NO_ADAPTER: "The MIDI adapter is not plugged in.", Status.CONNECTING: "Looking for the QS7.",
        Status.NO_ANSWER: "The QS7 is not answering.", Status.BUSY_PORT: "Another program is using the MIDI adapter."}
WHOLE = {c.USER_PROGRAM: 128, c.MIX: 100, c.USER_EFFECTS: 128, c.GLOBAL: 1}


def away(report: Report) -> str:
    """Why nothing can be asked of the QS7 now, or "" when it is there. What to do about it is in the line at the bottom."""
    return AWAY.get(report.status, "")


def past(why: str) -> str:
    """Why something did not work, in words that stay true when the QS7 is back."""
    return ("The MIDI adapter came out in the middle. Try again." if why in (PLUG_IN, STOPPED) else
            "The QS7 did not answer. Try again." if why == NOT_ANSWERING else why)


def short(name: str, most: int) -> str:
    return name if len(name) <= most else name[:most - 1].rstrip() + "..."


def spoken(t: datetime.datetime) -> str:
    return f"{t:%B} {t.day}, {t.year}, {t.hour % 12 or 12}:{t:%M %p}"


def count(n: int, thing: str) -> str:
    return f"{n} {thing}{'' if n == 1 else 's'}"


# --- backups of the QS7, for this page and the Library

@dataclass(frozen=True)
class Kept:
    """One backup file and what can be read from it."""
    path: Path
    order: str          # sorts by age
    when: str
    sounds: int = 0
    mixes: int = 0
    effects: int = 0
    settings: int = 0
    problem: str = ""   # "" when everything is there

    @property
    def practice(self) -> bool:
        return self.path.name.startswith("SIMULATED")

    @property
    def inside(self) -> str:
        if not self.problem:
            return f"{self.sounds} User sounds, {self.mixes} User mixes, {self.effects} effects and the settings"
        if not (self.sounds or self.mixes):
            return self.problem
        return f"{self.problem} {self.sounds} of 128 User sounds and {self.mixes} of 100 User mixes can be read."


def read_backup(path: Path) -> Kept:
    try:
        named = path, *saved_on(path)
        messages = c.split_syx(path.read_bytes())
    except OSError:
        return Kept(path, "", path.name, problem="It cannot be opened.")
    good = [m for m in messages if len(m) > 7 and c.intact(m)]
    found = {op: len({m[6] for m in good if m[5] == op}) for op in WHOLE}
    problem = ("There is nothing from a QS7 in it." if not good else "Damaged." if len(good) < len(messages)
               else "Not a whole backup." if found != WHOLE else "")
    return Kept(*named, *found.values(), problem)


class Backups(QObject):
    """Saves what the QS7 holds as a file, then gives the Library the User sounds in it. There is one for the bench, so both
    pages show the same one at work."""
    moved = Signal()            # it began, got further or ended

    def __init__(self, bench):
        super().__init__(bench)
        self.bench = bench
        self.done: float | None = None      # how much has arrived, 0 to 1. None: not at work
        self.problem = ""                   # why the last one failed
        self._read: dict[tuple, Kept] = {}

    @classmethod
    def of(cls, bench) -> "Backups":
        return bench.findChild(cls) or cls(bench)

    def start(self) -> None:
        if self.done is not None or away(self.bench.report):
            return
        self.done, self.problem = 0.0, ""
        self.bench.begin_backup()
        path = self.bench.root / "backups" / f"QS7-backup-{datetime.datetime.now():%Y-%m-%d-%H%M%S}.syx"
        self.bench.session.backup(path, self.bench.later(self._further), self.bench.later(self._ended))
        self.moved.emit()

    def _further(self, done: float) -> None:
        self.done = done
        self.moved.emit()

    def _ended(self, path: Path | None, problem: str) -> None:
        self.done, self.bench.backing_up = None, False
        if path is None:
            self.problem = past(problem) if problem.endswith(".") else f"The backup could not be saved: {problem}."
            say = f"No backup was made. {self.problem}"
        else:
            say = self._show_in_library(path)
        self.moved.emit()
        self.bench.changed.emit()
        self.bench.said.emit(say)

    def _show_in_library(self, path: Path) -> str:
        kept = read_backup(path)
        try:
            self.bench.library.use_user_bank(read_user_bank(path) or (), source(kept))
        except (LibraryError, OSError):
            return "The backup is saved, but its User sounds could not be read. The Library still shows the ones from before."
        return ("Practice backup saved. The Library shows the sounds of the simulated QS7 until you close the program." if kept.practice
                else "Backup saved. The Library shows the User sounds from it.")

    def files(self) -> list[Kept]:
        """The backups there are, the newest first. A file is only read again when it has changed."""
        now = {}
        for path in (self.bench.root / "backups").glob("*.syx"):
            try:
                stat = path.stat()
            except OSError:
                continue
            key = path.name, stat.st_size, stat.st_mtime_ns
            now[key] = self._read.get(key) or read_backup(path)
        self._read = now
        return sorted(now.values(), key=lambda kept: kept.order, reverse=True)


def source(kept: Kept) -> str:
    """In the words of Library.user_from."""
    return f"the {'practice ' if kept.practice else ''}backup of {kept.when}"


# --- small parts for this page and the Library

class Text(Part, QWidget):
    """A few lines, broken to the width there is. icon: drawn in front of it."""

    def __init__(self, text: str = "", size: float = 1.05, color=None, parent: QWidget | None = None):
        super().__init__(parent)
        self.rems, self.color, self.text, self.icon = {"size": size}, color or theme.soft, "", ""
        self.set_text(text)

    def set_text(self, text: str, icon: str = "") -> None:
        if (text, icon) != (self.text, self.icon):
            self.text, self.icon = text, icon
            self.setAccessibleName(text)
            self.update()

    def _lines(self, painter: QPainter | None, y: float = 0) -> int:
        left = theme.px(1.9) if self.icon else 0
        color = theme.text if self.icon else self.color
        return int(paragraph(painter, self.text, theme.font(self.rems["size"], 550, tabular=True), color, left, y, self.width() - left)) + 1

    def needed(self) -> int:
        """How high it must be in its present width."""
        return self._lines(None)

    def paintEvent(self, e):
        p, high = QPainter(self), self.needed()
        top = max(0, (self.height() - high) // 2) if self.middle else 0
        if self.icon:
            IconPainter.paint(p, self.icon, QRect(0, top, theme.px(1.3), theme.px(1.3)), theme.text)
        self._lines(p, top)

    middle = False              # in the middle of its height, for text beside a button


class Progress(Part, QWidget):
    """How far something is."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.done = 0.0

    def set(self, done: float) -> None:
        if done != self.done:
            self.done = done
            self.setAccessibleName(f"{done:.0%} done")
            self.update()

    def sizeHint(self) -> QSize:
        return QSize(theme.px(12), theme.px(.9) + 2 * theme.rim)

    def paintEvent(self, e):
        p, box = QPainter(self), self.body()
        theme.number_box(p, box)
        edge = theme.thin(.08)
        inner = box.adjusted(edge, edge, -edge, -edge)
        inner.setWidth(round(inner.width() * max(0.0, min(1.0, self.done))))
        p.fillRect(inner, theme.fill)


# --- the parts of this page

class BackupRow(Part, QWidget):
    """One backup: when, what is inside, and its file. Only to read."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.kept: Kept | None = None
        self.in_library = False

    def set(self, kept: Kept, in_library: bool) -> None:
        if (kept, in_library) != (self.kept, self.in_library):
            self.kept, self.in_library = kept, in_library
            self.setAccessibleName(", ".join(filter(None, (kept.when, self.tag(), kept.inside, kept.path.name))))
            self.setToolTip(str(kept.path))
            self.update()

    def tag(self) -> str:
        return ", ".join(filter(None, ("Practice, not your QS7" if self.kept.practice else "", "shown in the Library" if self.in_library else "")))

    def paintEvent(self, e):
        p, px = QPainter(self), theme.px
        p.fillRect(0, self.height() - theme.thin(.05), self.width(), theme.thin(.05), theme.line)
        left, right, line = px(1.2), self.width() - px(1.4), px(1.35)
        top = (self.height() - 2 * line) // 2
        if self.kept.problem:
            IconPainter.paint(p, "warning", QRect(left, top, px(1.2), line), theme.text)
            left += px(1.8)
        for y, (text, size, weight, color), (note, small) in (
                (top, (self.kept.when, 1.15, 650, theme.text), (self.tag(), 1.0)),
                (top + line, (self.kept.inside, 1.05, 550, theme.text if self.kept.problem else theme.soft), (self.kept.path.name, .95))):
            font = theme.font(small, 550, tabular=True)
            note, font = squeeze(note, font, (right - left) * .45)
            wide = int(width_of(note, font)) + 1 if note else 0
            write(p, QRect(right - wide, y, wide, line), note, font, theme.soft)
            room = right - left - (wide + px(1) if wide else 0)
            write(p, QRect(left, y, room, line), *squeeze(text, theme.font(size, weight, tabular=True), room), color)


class Shelf(Part, QScrollArea):
    """The sunken box the backups lie in. Wheel, arrows and Page keys scroll it."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Backups on this computer")
        self.setWidget(QWidget())
        for layer in (self.viewport(), self.widget()):
            layer.setAutoFillBackground(False)
        self.bar = FloatingBar(self)

    def scrollContentsBy(self, dx, dy):
        super().scrollContentsBy(dx, dy)
        self.viewport().update()

    def paintEvent(self, e):
        p = QPainter(self.viewport())
        theme.well(p, self.viewport().rect().adjusted(0, 0, 0, -theme.thin(.06)))
        if self.ring and self.hasFocus():
            theme.ring(p, QRectF(self.viewport().rect()).adjusted(1, 1, -1, -2))


class Facts(Part, QWidget):
    """Names and values, one under the other. A row without a value is left out."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.values: dict[str, str] = {}

    def set(self, values: dict[str, str]) -> None:
        if values != self.values:
            self.values = values
            words = ". ".join(f"{k}: {v}" for k, v in values.items() if v)
            self.setAccessibleName(words)
            self.setToolTip(values.get("Folder", ""))
            self.update()

    def paintEvent(self, e):
        p, line, at = QPainter(self), theme.px(1.5), theme.px(6.4)
        rows = [(k, v) for k, v in self.values.items() if v]
        y = (self.height() - len(rows) * line) // 2
        for name, value in rows:
            write(p, QRect(0, y, at, line), name, theme.font(1.05, 550), theme.soft)
            font, room = theme.font(1.1, 600, tabular=True), self.width() - at
            write(p, QRect(at, y, room, line), QFontMetricsF(font).elidedText(value, Qt.TextElideMode.ElideMiddle, room), font, theme.text)
            y += line


class PartNames(Part, QWidget):
    """The sixteen parts of a version by name, down and then across."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.names: tuple[str, ...] = ()

    def set(self, names: tuple[str, ...]) -> None:
        if names != self.names:
            self.names = names
            self.setAccessibleName(", ".join(f"Part {i + 1} {name or 'empty'}" for i, name in enumerate(names)))
            self.update()

    def paintEvent(self, e):
        p, line, column, number = QPainter(self), self.height() // 4, self.width() // 4, theme.px(1.7)
        for i, name in enumerate(self.names):
            x, y = i // 4 * column, i % 4 * line
            write(p, QRect(x, y, number, line), str(i + 1), theme.font(1.05, 550, tabular=True), theme.soft)
            room = column - number - theme.px(.8)
            font = theme.font(1.05, 650 if name else 550, tabular=True)
            write(p, QRect(x + number, y, room, line), *squeeze(name or "empty", font, room), theme.text if name else theme.soft)


@dataclass(frozen=True)
class VersionRow(Row):
    inside: str = ""
    now: bool = False           # the project is exactly this


class _VersionPainter(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return QSize(10, self.parent().px("row"))

    def paint(self, p, option, index):
        part, px = self.parent(), theme.px
        row, box = index.model().rows[index.row()], option.rect
        current = index == part.currentIndex()
        if current or part.hovered == index.row():
            p.fillRect(box, theme.select if current else theme.high)
        p.fillRect(box.x(), box.bottom() + 1 - theme.thin(.05), box.width(), theme.thin(.05), theme.line)
        color, quiet = (theme.on_select,) * 2 if current else (theme.text, theme.soft)
        left, right, line = box.x() + px(1.2), box.right() - px(1.4), px(1.35)
        y = box.y() + (box.height() - 2 * line) // 2
        note = theme.font(1, 550, tabular=True)
        wide = int(width_of(row.note, note)) + 1
        write(p, QRect(right - wide, y, wide, line), row.note, note, quiet)
        room = right - left - wide - px(1)
        if row.now:
            tag = "what you have now"
            mark = int(width_of(tag, note)) + px(1.5)
            text, font = squeeze(row.text, theme.font(1.15, 750 if current else 650, tabular=True), room - mark - px(1))
            x = left + int(width_of(text, font)) + px(1)
            IconPainter.paint(p, "check", QRect(x, y, px(1), line), quiet)
            write(p, QRect(x + px(1.4), y, mark, line), tag, note, quiet)
        else:
            text, font = squeeze(row.text, theme.font(1.15, 750 if current else 650, tabular=True), room)
        write(p, QRect(left, y, room, line), text, font, color)
        write(p, QRect(left, y + line, right - left, line), *squeeze(row.inside, theme.font(1.05, 550, tabular=True), right - left), quiet)
        if current and part.ring and part.hasFocus():
            theme.ring(p, QRectF(box).adjusted(1, 1, -1, -1), .1)


class VersionList(List):
    """The versions kept, the newest on top. Enter or a double click goes back to one, Delete asks to delete it."""
    unwanted = Signal()
    rems = {**List.rems, "row": 3.3}

    def __init__(self, parent: QWidget):
        super().__init__(parent=parent)
        self.setItemDelegate(_VersionPainter(self))
        self.setAccessibleName("Versions of this project")

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace) and self.currentIndex().isValid():
            self.unwanted.emit()
        else:
            super().keyPressEvent(e)


ALL_OF_IT = ("Reads your User sounds, User mixes, effects and settings out of the QS7 into a new file. "
             "It takes about half a minute and changes nothing in the QS7.")
WHAT_IT_HAD = ("The mix, its 16 sounds and the effects that were on it go back. Your project stays open here. "
               "Press Send the project at the bottom, or change something, and the QS7 has your project again.")


class BackupPage(Panel):
    def __init__(self, bench, window):
        super().__init__(parent=window)
        self.bench, self.window_, self.job = bench, window, Backups.of(bench)
        soft = theme.soft

        self.qs7 = Label("Your QS7", 1.75, 700, spacing=-.01, parent=self)
        self.promise = Label("Nothing on this page changes the sounds stored in it.", 1.05, color=soft, align=Right, parent=self)
        self.make = Button("Make a backup now", strong=True, on_click=self.job.start, parent=self)
        self.make_says, self.progress = Text(parent=self), Progress(self)
        self.kept_title, self.kept_count = Label("Backups on this computer", 1.4, 700, parent=self), Label(color=soft, align=Right, parent=self)
        self.area = Shelf(self)
        self.nothing = Label("No backups yet. The first one is worth making today.", 1.1, color=soft, align=Middle, parent=self.area)
        self.where = Text(size=1.0, parent=self)
        self.back = Button("Put the QS7 back as it was when I started", "undo", on_click=self._put_back, parent=self).fit(height=2.6)
        self.back_says = Text(size=1.0, parent=self)
        self.make_says.middle = self.back_says.middle = True
        self.rows: list[BackupRow] = []
        self._spare: list[BackupRow] = []
        self.putting, self._back_problem = False, ""

        self.title = Label("", 1.75, 700, spacing=-.01, parent=self)
        self.open_now = Label("The project you have open", 1.05, color=soft, align=Right, parent=self)
        self.facts = Facts(self)
        self.versions_title, self.versions_count = Label("Versions", 1.4, 700, parent=self), Label(color=soft, parent=self)
        self.keep = Button("Keep a version now", on_click=window.keep_version, parent=self)
        self.versions = VersionList(self)
        self.no_versions = Label("No versions yet. Keep one before you try something, and you can always come back to it.", 1.1,
                                 color=soft, align=Middle, parent=self.versions)
        self.name, self.when = Label("", 1.4, 700, parent=self), Label("", 1.05, color=soft, align=Right, parent=self)
        self.names = PartNames(self)
        self.restore = Button("Go back to this version", strong=True, on_click=self._restore, parent=self)
        self.delete = Button("Delete", "trash", on_click=self._ask_delete, parent=self).fit(height=2.6)
        self.restore_says = Text(size=1.0, parent=self)
        self.restore_says.middle = True
        self.version: Version | None = None
        self._known: tuple[object, list[Version]] = None, []
        self._counted: tuple = ()

        self.versions.chosen.connect(lambda i: self.pick(bench.project.versions[i]))
        self.versions.opened.connect(lambda i: (self.pick(bench.project.versions[i]), self._restore()))
        self.versions.unwanted.connect(self._ask_delete)
        self.job.moved.connect(self._job_moved)
        self._bands, self._shape = [QRect()] * 3, ()
        self._middle = 0

    # what is on it

    def showEvent(self, e):
        super().showEvent(e)
        self.scan()

    def refresh(self) -> None:
        self.report()
        self._show_file()
        self._show_versions()
        shape = self.title.text, self.name.text, self.when.text, self.versions_count.text, self.version is None
        if shape != self._shape:            # how much room each needs beside the other
            self._shape = shape
            self.arrange()

    def report(self) -> None:
        """What can be done with the QS7 now, and if not, why."""
        report, job = self.bench.report, self.job
        gone, busy, idle = away(report), job.done is not None, report.status is Status.IDLE
        self.make.setEnabled(not gone and not busy and not self.putting)
        self.progress.setVisible(busy)
        if busy:
            self.progress.set(job.done)
            self.make_says.set_text(f"Reading it all out of the QS7, {job.done:.0%}. Do not touch the QS7 meanwhile.")
        elif gone:
            self.make_says.set_text(gone, "warning")
        elif job.problem:
            self.make_says.set_text(f"No backup was made. {job.problem}", "warning")
        else:
            self.make_says.set_text(ALL_OF_IT + (" This is practice mode, so it is only a trial." if report.simulated else ""))
        self.back.setEnabled(not gone and not busy and not idle and not self.putting)
        if gone:
            self.back_says.set_text(gone)
        elif self.putting:
            self.back_says.set_text("Putting it back, then reading it back from the QS7 to be sure.")
        elif idle:
            self.back_says.set_text("The QS7 is as it was when you started. Press Send the project at the bottom, or change something, "
                                    "and it has your project again.", "check")
        elif self._back_problem:
            self.back_says.set_text(self._back_problem, "warning")
        else:
            self.back_says.set_text(WHAT_IT_HAD)

    def _job_moved(self) -> None:
        if self.isVisible():
            self.report()
            self.arrange_make()
            if self.job.done is None:
                self.scan()

    def scan(self) -> None:
        """Look in the folder. Rows that are there already are used again."""
        kept, library = self.job.files(), self.bench.library
        self._spare += self.rows[len(kept):]
        del self.rows[len(kept):]
        while len(self.rows) < len(kept):
            self.rows.append(self._spare.pop() if self._spare else BackupRow(self.area.widget()))
        for row, one in zip(self.rows, kept):
            row.set(one, source(one) == library.user_from)
            row.show()
        for row in self._spare:
            row.hide()
        self.nothing.setVisible(not kept)
        self.kept_count.set_text(f"{len(kept)} kept" if kept else "")
        self.where.set_text(f"They are in {self.bench.root / 'backups'}. Keep a second copy somewhere else.\n"
                            "Putting a backup into the QS7 is not part of this program yet, because that overwrites the sounds stored in it.")
        self.arrange()

    def _show_file(self) -> None:
        project = self.bench.project
        self.title.set_text(project.now.title)
        states = project.now, project.saved
        if not self._counted or any(a is not b for a, b in zip(self._counted, states)):
            self._counted = *states, len(project.changes())
        changes, path = self._counted[2], project.path
        since = (f"{changes}, not saved yet" if changes else "The versions are not saved like this yet" if project.dirty
                 else "None since the last save")
        if path is None:
            self.facts.set({"File": "It has no file yet. Save project makes one.", "Changes": since if project.dirty else ""})
            return
        try:
            saved = spoken(datetime.datetime.fromtimestamp(path.stat().st_mtime))
        except OSError:
            saved = "The file is not there any more. Save project makes it again."
        self.facts.set({"File": path.name, "Folder": str(path.parent), "Last saved": saved, "Changes": since})

    def _show_versions(self) -> None:
        project, (before, known) = self.bench.project, self._known
        versions = project.versions
        if project is not before or len(versions) != len(known) or any(a is not b for a, b in zip(versions, known)):
            kept = project is before and any(v is self.version for v in versions)
            if not kept or any(all(v is not old for old in known) for v in versions):       # gone, or a new one came
                at = next((i for i, v in enumerate(known) if v is self.version), len(versions)) if len(versions) < len(known) else len(versions)
                self.version = versions[min(at, len(versions) - 1)] if versions else None
            self._known = project, list(versions)
        rows = [VersionRow(v.name, key=i, note=_day(v.when), inside=_inside(v), now=v.state == project.now) for i, v in enumerate(versions)]
        self.versions.set_rows(tuple(reversed(rows)))
        self.versions_count.set_text(f"{len(versions)} kept" if versions else "")
        self.no_versions.setVisible(not versions)
        self._show_version()

    def pick(self, version: Version | None) -> None:
        """Show one version below the list. Nothing in the project changes."""
        self.version = version
        self.refresh()

    def _show_version(self) -> None:
        version = self.version
        for w in (self.name, self.when, self.names, self.restore, self.delete, self.restore_says):
            w.setVisible(version is not None)
        at = self._at()
        if at != self.versions.key:
            self.versions.select(at)
        if version is None:
            return
        same = version.state == self.bench.project.now
        self.name.set_text(version.name)
        self.when.set_text(f"Kept on {_day(version.when)}")
        self.names.set(tuple(p.name if p else "" for p in version.state.parts))
        self.restore.setEnabled(not same)
        self.delete.setAccessibleName(f"Delete {version.name}")
        title = version.state.title
        self.restore_says.set_text("This is what you have now." if same else
                                   "Every part goes back to how it was then. It is one step, so Undo brings back what you have now."
                                   if title == self.bench.project.now.title else
                                   f"Every part goes back, and the name to {short(title, 24)}. Undo brings back what you have now.")

    def _at(self) -> int | None:
        return next((i for i, v in enumerate(self.bench.project.versions) if v is self.version), None)

    # what he does

    def _put_back(self) -> None:
        if self.bench.listening:            # or "Send the project" would bring the sound on trial, or one part
            self.bench.back_to_project()
        self.putting, self._back_problem = True, ""
        self.bench.session.put_back(self.bench.later(self._was_put_back))
        self.report()

    def _was_put_back(self, held, why: str) -> None:
        why = past(why)
        self.putting, self._back_problem = False, "" if held else why
        self.report()
        if not held:            # that it worked stands beside the button and on the line at the bottom
            self.bench.said.emit(why)

    def _restore(self) -> None:
        at = self._at()
        if at is None or self.version.state == self.bench.project.now:
            return
        name, before = self.version.name, self.bench.project.now.title
        self.bench.project.restore_version(at)
        title = self.bench.project.now.title
        self.bench.said.emit(f"This is {name} again{'' if title == before else f', and the project is called {title}'}. Undo brings back what you had.")

    def _ask_delete(self) -> None:
        version, project = self.version, self.bench.project
        if version is None:
            return

        def delete() -> None:
            at = next((i for i, v in enumerate(project.versions) if v is version), None)
            if at is not None:
                project.delete_version(at)
        Ask(self.window_, f"Delete {short(version.name, 40)}?", "This cannot be undone. The project and its other versions stay as they are.",
            [("Delete it", delete), ("Cancel", None)])

    # where everything is

    def restyle(self) -> None:
        super().restyle()
        self.arrange()

    def resizeEvent(self, e):
        self.arrange()

    def arrange_make(self) -> None:
        """The words beside the button, with the bar above them while it runs."""
        px, box = theme.px, self._bands[0]
        x = self.make.geometry().right() + px(1.3)
        wide, busy = self._middle - px(1.2) - x, self.job.done is not None
        bar = self.progress.sizeHint().height()
        self.progress.setGeometry(x - theme.rim, box.y() + px(1.6), wide + 2 * theme.rim, bar)
        top = self.progress.geometry().bottom() + px(.3) if busy else box.y() + px(.4)
        self.make_says.middle = not busy
        self.make_says.setGeometry(x, top, wide, box.bottom() - px(.3) - top)

    def arrange(self) -> None:
        px, rim, high = theme.px, theme.rim, self.height()
        half, pad = self.width() // 2, px(1.2)
        self._middle = half
        lead, band, head, foot = px(3.9), px(7), px(3.4), px(12.6)
        top = lead + band + head                                        # where both lists begin
        bottom = high - foot

        def button(b: Button, x: int, y: int) -> int:
            """Its painted left edge at x and its middle at y. Returns where the next thing can begin."""
            hint = b.sizeHint()
            b.setGeometry(x - rim, y - hint.height() // 2, hint.width(), hint.height())
            return x + hint.width() - 2 * rim

        def title(label: Label, note: Label, x: int, wide: int, y: int, height: int) -> None:
            """The note keeps its room, the title is cut short when it must."""
            room = min(label.sizeHint().width(), wide - note.sizeHint().width() - px(1))
            label.setGeometry(x, y, room, height)
            note.setGeometry(x + room + px(1), y + px(.1), max(0, wide - room - px(1)), height)

        inner = half - 2 * pad
        title(self.qs7, self.promise, pad, inner, 0, lead)
        self._bands = [QRect(0, lead, self.width(), band), QRect(0, high - px(7.4), half, px(7.4)), QRect(half, bottom, self.width() - half, foot)]
        button(self.make, pad, lead + band // 2)
        self.arrange_make()
        title(self.kept_title, self.kept_count, pad, inner, lead + band + px(.5), head - px(.9))
        self.where.resize(inner, 0)
        ends = min(bottom, self._bands[1].y() - self.where.needed() - px(.9))       # a long folder name takes a line from the list
        self.area.setGeometry(0, top, half - px(.05), ends - top)
        self._stack()
        self.nothing.setGeometry(0, 0, self.area.width(), px(6))
        self.where.setGeometry(pad, ends + px(.6), inner, self._bands[1].y() - ends - px(.75))
        y = self._bands[1].center().y()
        x = button(self.back, pad, y) + px(1.3)
        self.back_says.setGeometry(x, self._bands[1].y() + px(.3), half - pad - x, self._bands[1].height() - px(.6))

        left, inner = half + pad, self.width() - half - 2 * pad
        title(self.title, self.open_now, left, inner, 0, lead)
        self.facts.setGeometry(left, lead, inner, band)
        hint = self.keep.sizeHint()
        self.keep.setGeometry(self.width() - pad - hint.width() + rim, lead + band + px(.5) + (head - px(.9) - hint.height()) // 2, hint.width(), hint.height())
        title(self.versions_title, self.versions_count, left, inner - hint.width(), lead + band + px(.5), head - px(.9))
        self.versions.setGeometry(half + px(.05), top, self.width() - half - px(.05), (bottom if self.version else high) - top)
        self.no_versions.setGeometry(0, 0, self.versions.width(), px(6))
        title(self.name, self.when, left, inner, bottom + px(.6), px(1.8))
        self.names.setGeometry(left, bottom + px(2.65), inner, px(5.6))
        y = bottom + px(10.4)
        x = button(self.delete, button(self.restore, left, y) + px(.6), y) + px(1.2)
        self.restore_says.setGeometry(x, y - px(1.4), left + inner - x, px(2.8))
        self.update()

    def _stack(self) -> None:
        high, wide = theme.px(3.3), self.area.width()
        for i, row in enumerate(self.rows):
            row.setGeometry(0, i * high, wide, high)
        self.area.widget().resize(wide, len(self.rows) * high)
        self.area.verticalScrollBar().setSingleStep(high)
        self.area.bar.place()

    def paintEvent(self, e):
        super().paintEvent(e)
        p, edge = QPainter(self), theme.px(.1)
        make, back, version = self._bands
        theme.brushed(p, make, theme.low)
        theme.brushed(p, back, theme.low)
        if self.version:
            theme.brushed(p, version, theme.high, light=True)
        for box in (make, back, version)[:3 if self.version else 2]:
            p.fillRect(box.x(), box.y(), box.width(), theme.thin(.05), theme.line)
        p.fillRect(0, make.bottom(), self.width(), theme.thin(.05), theme.line)
        p.fillRect(self._middle - edge // 2, 0, edge, self.height(), theme.edge)


def _day(when: str) -> str:
    """2026-12-24 17:30 in words. Anything else as it stands, a file may hold any text."""
    try:
        return spoken(datetime.datetime.strptime(when, "%Y-%m-%d %H:%M"))
    except ValueError:
        return when


def _inside(version: Version) -> str:
    names = [p.name for p in version.state.parts if p]
    return f"{count(len(names), 'part')}: {', '.join(names)}" if names else "No parts"

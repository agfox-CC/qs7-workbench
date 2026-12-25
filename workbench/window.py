"""The window: top bar, the five pages, the keyboard shortcuts, and everything about files."""
from __future__ import annotations

import math
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QFontMetricsF, QIcon, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import QApplication, QFileDialog, QStackedWidget, QWidget

from qs7.project import Project, parts_on
from qs7.session import Status

from .bench import Bench, file_name
from .dialogs import Ask, Notice, Strip, menu
from .lcd import Lcd
from .pages import PAGES
from .pages.backup import Backups
from .partstrip import HIGH, PartStrip
from .theme import theme
from .widgets import ENTER, Button, IconPainter, List, Panel, Press, finish_typing, hands_on, width_of, write

KIND = "QS7 project (*.qs7project)"
SAYS = {Status.NO_ADAPTER: "No adapter", Status.CONNECTING: "Connecting", Status.SENDING: "Sending", Status.CHECKING: "Checking",
        Status.IN_SYNC: "In sync", Status.DIFFERS: "QS7 differs", Status.NO_ANSWER: "No answer", Status.BUSY_PORT: "Adapter busy",
        Status.IDLE: "Not sending"}
TROUBLE = (Status.NO_ADAPTER, Status.DIFFERS, Status.NO_ANSWER, Status.BUSY_PORT)
KEYS = """Space: play a note on the part you are working on
Esc: stop trying a sound, turn Solo off
Ctrl+Z and Ctrl+Y: undo and redo
Ctrl+S: save.  Ctrl+Shift+S: save as
Ctrl+O: open.  Ctrl+N: new project
Ctrl+1 to Ctrl+5: Key map, Mixer, Sound, Library, Backup
On a fader or number: arrows or wheel for 1, Page Up and Page Down for 10, Home and End for the ends.
Hold Shift while dragging for fine control. Double-click a pan to center it.
The parts along the bottom: click to select, double-click or Enter to open the sound, arrows to go along."""


class Tab(Press):
    """A page's name in the top bar."""

    def __init__(self, text: str, parent: QWidget):
        super().__init__(text, parent)
        self.setCheckable(True)
        self.setAutoExclusive(True)

    def wide(self) -> int:
        return int(width_of(self.text(), theme.font(1.12, 650))) + 2 * theme.px(.7)

    def paintEvent(self, e):
        p, px = QPainter(self), theme.px
        if self.isChecked() or self.underMouse():
            theme.brushed(p, self.rect(), theme.high if self.isChecked() else theme.ground)
        if self.isChecked():
            p.fillRect(0, self.height() - px(.25), self.width(), px(.25), theme.select_edge)
        write(p, QRectF(0, 0, self.width(), self.height()), self.text(), theme.font(1.12, 650), theme.text, Qt.AlignmentFlag.AlignHCenter)
        if self.ring and self.hasFocus():
            theme.ring(p, QRectF(self.rect()).adjusted(2, 2, -2, -px(.25) - 2))


class ProjectName(Press):
    """The project's name. Opens the menu for files."""

    def __init__(self, parent: QWidget):
        super().__init__("", parent)
        self.note = ""
        self.setToolTip("New, open, save as, rename")

    def set(self, title: str, note: str) -> None:
        self.note = note
        self.setText(title)
        self.setAccessibleName(f"Project {title}, {note or 'saved'}")
        self.updateGeometry()

    def wide(self) -> int:
        px = theme.px
        note = int(width_of(self.note, theme.font(.95))) + px(.5) if self.note else 0
        return min(px(20), int(width_of(self.text(), theme.font(1.15, 650))) + 3) + note + px(1.3) + 2 * px(.5)

    def paintEvent(self, e):
        p, px, box = QPainter(self), theme.px, self.rect().adjusted(0, theme.px(.5), 0, -theme.px(.5))
        if self.underMouse() or self.isDown():
            theme.raised(p, box, theme.btn, self.isDown())
        note = int(width_of(self.note, theme.font(.95))) + px(.5) if self.note else 0
        room = self.width() - note - px(1.3) - 2 * px(.5)
        font = theme.font(1.15, 650)
        text = QFontMetricsF(font).elidedText(self.text(), Qt.TextElideMode.ElideRight, room)
        write(p, QRectF(px(.5), 0, room, self.height()), text, font, theme.text)
        write(p, QRectF(px(.5) + room + px(.5), px(.1), note, self.height()), self.note, theme.font(.95), theme.soft)
        IconPainter.paint(p, "chevron_down", QRect(self.width() - px(1.6), 0, px(1.1), self.height()), theme.soft)
        if self.ring and self.hasFocus():
            theme.ring(p, QRectF(box))


class Sync(Press):
    """What the QS7 last reported, and the two lights. A click reads everything back again."""

    def __init__(self, parent: QWidget):
        super().__init__("", parent)
        self.status, self.lamps, self.simulated = Status.CONNECTING, (False, False), False
        self.setToolTip("What you change here is read back at once. Click to check the whole QS7 against the project. "
                        "What was changed on the QS7 itself is put back.")

    def set(self, status: Status, simulated: bool) -> None:
        if (status, simulated) != (self.status, self.simulated):
            self.status, self.simulated = status, simulated
            self.setAccessibleName(f"QS7: {SAYS[status]}")
            self.update()

    def words(self) -> QRectF:
        return QRectF(theme.px(2.2), theme.px(.42), self.width() - theme.px(2.4), theme.px(1.1))

    @staticmethod
    def wide() -> int:
        """Room for the longest thing it can say."""
        return theme.px(2.6) + math.ceil(max(width_of(text, theme.font(.95, 600)) for text in SAYS.values()))

    def light(self, lamps: tuple[bool, bool]) -> None:
        if lamps != self.lamps:
            self.lamps = lamps
            self.update()

    def paintEvent(self, e):
        p, px = QPainter(self), theme.px
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), theme.lcd_frame)
        good = self.status not in TROUBLE
        icon = "check" if self.status is Status.IN_SYNC else "slide" if good else "warning"
        color = theme.text if good else theme.changed
        IconPainter.paint(p, icon, QRect(px(.8), px(.42), px(1.1), px(1.1)), color)
        write(p, self.words(), SAYS[self.status], theme.font(.95, 600), color)
        if self.simulated:
            write(p, QRectF(px(.8), px(1.72), self.width(), px(1.1)), "Practice", theme.font(.95, 600), theme.changed)
        else:
            x = px(.8)
            for word, lit in zip(("In", "Out"), self.lamps):
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(theme.lamp_on if lit else theme.lamp_off)
                p.drawEllipse(QRectF(x, px(2.02), px(.5), px(.5)))
                write(p, QRectF(x + px(.85), px(1.72), px(3), px(1.1)), word, theme.font(.95, 550), theme.soft)
                x += px(.85) + int(width_of(word, theme.font(.95, 550))) + px(.7)
        if self.ring and self.hasFocus():
            theme.ring(p, QRectF(self.rect()).adjusted(2, 2, -2, -2))


class TopBar(Panel):
    """The same on every page."""
    page = Signal(str)

    def __init__(self, window: "Window"):
        super().__init__("low", edges="bottom", parent=window)
        self.project = ProjectName(self)
        self.tabs = {name: Tab(name, self) for name in PAGES}
        for name, tab in self.tabs.items():
            tab.clicked.connect(lambda _=False, name=name: self.page.emit(name))
        make = lambda *a: Button(*a, parent=self).fit(size=1.02)
        self.undo, self.redo = make("Undo", "undo"), make("Redo", "redo")
        self.version, self.save = make("Keep a version"), make("Save project")
        self.sync, self.lcd = Sync(self), Lcd(parent=self)

    def restyle(self) -> None:
        super().restyle()
        self.arrange()

    def resizeEvent(self, e):
        self.arrange()

    def arrange(self) -> None:
        px, high = theme.px, self.height() - theme.px(.1)
        glass = self.lcd.sizeHint()
        self.lcd.setGeometry(self.width() - glass.width() - px(.3), px(.3), glass.width(), high - px(.6))
        self.sync.setGeometry(self.lcd.x() - self.sync.wide(), 0, self.sync.wide(), high)
        right = self.sync.x() - px(.7) + theme.rim
        for button in (self.save, self.version, self.redo, self.undo):
            hint = button.sizeHint()
            right -= hint.width()
            button.setGeometry(right, (high - hint.height()) // 2, hint.width(), hint.height())
            right -= px(.5) - 2 * theme.rim
        x = px(1.2) + int(width_of("QS7 Workbench", theme.font(1.3, 700))) + px(.9)
        tabs = [tab.wide() for tab in self.tabs.values()]
        name = min(self.project.wide(), right - x - sum(tabs) - px(.4))
        self.project.setGeometry(x, 0, name, high)
        x += name + px(.2)
        for tab, wide in zip(self.tabs.values(), tabs):
            tab.setGeometry(x, 0, wide, high)
            x += wide

    def paintEvent(self, e):
        super().paintEvent(e)
        p, px = QPainter(self), theme.px
        p.fillRect(self.sync.x(), 0, self.width(), self.height() - px(.1), theme.lcd_frame)
        write(p, QRectF(px(1.2), 0, px(20), self.height() - px(.1)), "QS7 Workbench", theme.font(1.3, 700), theme.text)


class Window(QWidget):
    def __init__(self, bench: Bench, pages: dict[str, type] = PAGES):
        super().__init__()
        self.bench = bench
        self.setWindowIcon(QIcon(str(Path(__file__).parent / "assets" / "icon.png")))
        self.setMinimumSize(1180, 660)
        self.stack = QStackedWidget(self)
        self.pages: dict[str, QWidget] = {}
        self.view = ""
        for name, page in pages.items():
            self.pages[name] = page(bench, self)
            self.stack.addWidget(self.pages[name])
        self.top = TopBar(self)
        self.strip = Strip(self)
        self.strip.hide()
        self.parts = PartStrip(bench, self)
        self.notice = Notice(self)
        self.notice.above = self.parts
        self._waved_off: Status | None = None
        self._leaving = False
        self._project = bench.project
        self._left: Project | None = None               # work from before a crash that he has not decided about
        bench.asking = self._busy
        self.choosing: tuple[int, str] | None = None    # the part he is picking a sound for, and the page he came from
        self.pick_open: Callable = lambda folder: QFileDialog.getOpenFileName(self, "Open a project", str(folder), KIND)[0]
        self.pick_save: Callable = lambda start: QFileDialog.getSaveFileName(self, "Save the project", str(start), KIND)[0]

        top = self.top
        top.page.connect(self.go)
        top.project.clicked.connect(self.project_menu)
        top.undo.clicked.connect(self.undo)
        top.redo.clicked.connect(self.redo)
        top.version.clicked.connect(self.keep_version)
        top.save.clicked.connect(lambda: self.save())
        top.sync.clicked.connect(bench.send_again)
        bench.changed.connect(self.refresh)
        bench.reported.connect(self.report)
        bench.said.connect(self.notice.say)
        for keys, do in ((QKeySequence.StandardKey.Undo, self.undo), ("Ctrl+Y", self.redo), ("Ctrl+Shift+Z", self.redo),
                         (QKeySequence.StandardKey.Save, self.save), ("Ctrl+Shift+S", self.save_as), (QKeySequence.StandardKey.Open, self.open),
                         (QKeySequence.StandardKey.New, self.new), ("Escape", self.escape),
                         *((f"Ctrl+{i}", lambda n=name: self._busy() or self.go(n)) for i, name in enumerate(self.pages, 1))):
            QShortcut(QKeySequence(keys), self, activated=do)
        self._lights = QTimer(self, interval=80, timeout=lambda: top.sync.light(bench.lamps()))
        self._lights.start()
        self._soon = QTimer(self, singleShot=True, interval=60, timeout=self._show_strip)
        self.go(bench.settings.get("view") if bench.settings.get("view") in self.pages else next(iter(self.pages)))
        self.report()

    def event(self, e):
        if e.type() == QEvent.Type.WindowActivate and vars(self).get("bench"):
            self.bench.session.glance(1)        # he comes back to it, and may have been at the QS7 meanwhile
        return super().event(e)

    # drawing

    def resizeEvent(self, e):
        theme.set_size(self.width(), self.height())
        self.arrange()

    def arrange(self) -> None:
        y, floor = theme.px(3.2), self.height() - theme.px(HIGH)
        self.top.setGeometry(0, 0, self.width(), y)
        self.parts.setGeometry(0, floor, self.width(), self.height() - floor)
        if self.strip.isVisibleTo(self):        # below the page, so that nothing at its top moves when it comes or goes
            floor -= theme.px(2.6)
            self.strip.setGeometry(0, floor, self.width(), theme.px(2.6))
        self.stack.setGeometry(0, y, self.width(), floor - y)
        if self.notice.isVisible():
            self.notice.place()
        for ask in self.findChildren(Ask):
            ask.setGeometry(self.rect())

    def go(self, name: str) -> None:
        """Show a page."""
        if name in self.pages:
            if name != "Library":
                self.choosing = None
            finish_typing()
            keys = QApplication.focusWidget()
            if name != self.view and self.view and keys and self.pages[self.view].isAncestorOf(keys):
                self.setFocus()                 # or they would land on some control or other of the next page
            self.view = name
            self.stack.setCurrentWidget(self.pages[name])
            self.top.tabs[name].setChecked(True)
            self.refresh()

    def choose_sound(self, part: int) -> None:
        """Pick a sound for this part in the Library, then come back here. In the Library itself there is nothing to come back to."""
        if self.view != "Library":
            self.choosing = part, self.view
        elif self.choosing:
            self.choosing = part, self.choosing[1]
        self.bench.select(part)
        self.go("Library")

    def use_sound(self, sound) -> None:
        """Put a sound in the part he is picking for, or else in the one he is working on."""
        part, back = self.choosing or (self.bench.selected, None)
        self.choosing = None
        self.bench.put(sound, part)
        if back:
            self.go(back)

    def focusNextPrevChild(self, forward: bool) -> bool:
        """When what has the keys goes away or is switched off, they come to the window, where Space plays the part.
        Qt would give them to whatever button comes next."""
        at = self.focusWidget()
        if at and at is not self and not (at.isVisible() and at.isEnabled()):
            self.setFocus()
            return True
        return super().focusNextPrevChild(forward)

    def refresh(self) -> None:
        bench, project, top = self.bench, self.bench.project, self.top
        if project is not self._project:
            self._project, self.choosing = project, None        # the part he was picking a sound for was in the other one
        title = project.now.title
        note = "Sample" if bench.sample else "not saved" if bench.unsaved or not project.path else ""
        if (title, note) != (top.project.text(), top.project.note):
            top.project.set(title, note)
            top.arrange()
        self.setWindowTitle(f"{title}{'*' if bench.unsaved else ''} - QS7 Workbench")
        for button, label, word in ((top.undo, project.undo_label, "Undo"), (top.redo, project.redo_label, "Redo")):
            button.setEnabled(label is not None)
            button.setToolTip(f"{word}: {label}" if label else "")
        self._show_strip()
        self._show_display()
        self.parts.refresh()
        self.pages[self.view].refresh()

    def report(self) -> None:
        report = self.bench.report
        if report.status is not self._waved_off:
            self._waved_off = None
        self.top.sync.set(report.status, report.simulated)
        self._show_strip()
        self._show_display()
        page = self.pages[self.view]
        if hasattr(page, "report"):
            page.report()

    def _show_strip(self) -> None:
        bench, report = self.bench, self.bench.report
        there = report.status not in (Status.NO_ADAPTER, Status.NO_ANSWER, Status.BUSY_PORT) and not report.stays
        trouble, idle = report.status in TROUBLE and report.status is not self._waved_off, report.status is Status.IDLE
        if trouble and report.status is Status.DIFFERS:
            self.strip.set(report.text, "Send it again", bench.send_again, True)
        elif trouble:
            later = "" if report.stays else " It is sent as soon as the QS7 is there."
            self.strip.set(f"{report.text} You can keep working.{later}", "Hide this", self.wave_off, True)
        elif bench.hearing and there:
            play = "The simulated QS7 makes no sound." if report.simulated else "Play it on the QS7."
            self.strip.set(f"Trying {bench.hearing.name}, {bench.hearing.origin}. {play} Your project has not changed.",
                           "Back to the project", bench.back_to_project, False)
        elif bench.hearing_saved and there:
            self.strip.set("You are hearing the last save, not what is on the screen.", "Back to now", bench.back_to_project, False)
        elif idle:
            self.strip.set(report.text, "Send the project", bench.send, None)
        shown = bool(trouble or (bench.hearing or bench.hearing_saved) and there or idle)
        if shown != self.strip.isVisibleTo(self):
            moving = List.second_click_in_the_last(theme.px(2.6) if shown else math.inf)      # going away, it may move any row
            if hands_on() or moving or self.strip.second_click():
                # what he holds, turns or clicks twice stays under his hand
                self._soon.start()
                if not shown:
                    self.strip.clear()
                return
            self.strip.setVisible(shown)
            self.notice.above = self.strip if shown else self.parts
            self.arrange()

    def _show_display(self) -> None:
        """Written the way the QS7 writes it, from what it reported."""
        bench, seen = self.bench, self.bench.report.seen
        if bench.report.status in (Status.NO_ADAPTER, Status.NO_ANSWER, Status.BUSY_PORT) or seen is None:
            lines = ("NO QS7", "")
        elif bench.hearing and not bench.report.stays:
            s = bench.hearing
            bank = ("User", "Preset1", "Preset2", "Preset3", "GenMIDI")[s.bank]
            lines = (f"PRG  {bank:7} {s.number:03}", s.name)
        else:
            its_own = bench.report.stays        # not the project
            parts = parts_on(seen.mix) if its_own else sum(p is not None for p in bench.project.now.parts)
            lines = (f"MIX{parts:7} part{'s' if parts != 1 else ' '}", bench.report.mix_name)
        if tuple(line[:16].ljust(16) for line in lines) != self.top.lcd.lines:
            self.top.lcd.set_lines(*lines)

    def wave_off(self) -> None:
        self._waved_off = self.bench.report.status
        self._show_strip()

    # keys that work everywhere

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Space and not e.isAutoRepeat():
            self.bench.play_part()
        elif e.key() in ENTER and not e.isAutoRepeat():
            self.enter()
        else:
            super().keyPressEvent(e)

    def enter(self) -> bool:
        """Enter where nothing has the keys. True: the page did something with it."""
        return getattr(self.pages[self.view], "enter", lambda: False)()

    def escape(self) -> None:
        asks = [a for a in self.findChildren(Ask) if a.isVisible()]
        if asks:
            asks[-1].answer(None if asks[-1].field else asks[-1].last)
        elif not getattr(self.pages[self.view], "escape", lambda: False)() \
                and self.bench.listening:
            self.bench.back_to_project()

    def _busy(self) -> bool:
        """A question is open. Shortcuts wait until it is answered."""
        return any(a.isVisible() for a in self.findChildren(Ask))

    def _no_more_questions(self) -> None:
        """Whatever is asked now, he goes on without answering it."""
        for ask in self.findChildren(Ask):
            if ask.isVisible():
                ask.answer(None)

    def undo(self) -> None:
        if not self._busy():
            self.bench.project.undo()

    def redo(self) -> None:
        if not self._busy():
            self.bench.project.redo()

    # files

    def project_menu(self) -> None:
        items = [("New project", self.new), ("Open...", self.open), *((f"Open {p.stem}", lambda p=p: self.open(p)) for p in self.recent()[:5]),
                 ("Open the sample, House sketch", self.open_sample), ("Start from what the QS7 is playing", self.start_from_qs7), None,
                 ("Rename...", self.rename), ("Save as...", self.save_as), None,
                 ("Versions and backups", lambda: self.go("Backup")), ("Keys and shortcuts", self.show_keys)]
        name = self.top.project
        menu(self, items).popup(name.mapToGlobal(name.rect().bottomLeft()))

    def recent(self) -> list[Path]:
        """The other projects he had open, the last one first."""
        found = dict.fromkeys(map(self.bench.kept_at, self.bench.settings.get("recent", [])))
        return [p for p in found if p.exists() and p != self.bench.project.path]

    def show_keys(self) -> None:
        Ask(self, "Keys and shortcuts", KEYS, [("Close", None)])

    def first_save(self, then: Callable[[], None]) -> None:
        """Do something that closes this project, after asking about work that is not saved."""
        if self._busy():
            return
        finish_typing()
        if not self.bench.unsaved:
            then()
            return
        Ask(self, f"Save {self.bench.project.now.title} first?", "It has changes that are not in its file yet." if self.bench.project.path else "It is not in a file yet.",
            [("Save", lambda: self.save(then)), ("Don't save", then), ("Cancel", None)])

    def save(self, then: Callable[[], None] | None = None) -> None:
        if self._busy():
            return
        finish_typing()
        if not self.bench.project.path:
            self.save_as(then)
        elif self.bench.save():
            self._remember_recent()
            if then:
                then()

    def save_as(self, then: Callable[[], None] | None = None) -> None:
        if self._busy():
            return
        finish_typing()
        folder = self.bench.projects
        try:
            folder.mkdir(exist_ok=True)
        except OSError:
            folder = Path.home()                # he can still choose a place that works
        path = self.pick_save(folder / f"{file_name(self.bench.project.now.title)}.qs7project")
        if not path:
            return
        path = Path(path)

        def save() -> None:
            if self.bench.save(path):
                self._remember_recent()
                if then:
                    then()
        if path.suffix != ".qs7project":        # the save window asked about the name without the ending
            path = path.with_name(path.name + ".qs7project")
            if path.exists() and path != self.bench.project.path:
                Ask(self, f"Replace {path.stem}?", "There is a project with that name already. Its last version stays beside it as a .bak file.",
                    [("Replace it", save), ("Cancel", None)])
                return
        save()

    def _remember_recent(self) -> None:
        path = self.bench.project.path
        if path:
            old = [p for p in self.bench.settings.get("recent", []) if self.bench.kept_at(p) != path]
            self.bench.remember(recent=[self.bench.kept_as(path), *old][:8])

    def open(self, path: Path | None = None) -> None:
        def go() -> None:
            chosen = path or self.pick_open(self.bench.projects if self.bench.projects.exists() else self.bench.root)
            if chosen and self.bench.open(Path(chosen)):
                self._remember_recent()
        self.first_save(go)

    def new(self) -> None:
        self.first_save(self.bench.new)

    def open_sample(self) -> None:
        self.first_save(self.bench.open_sample)

    def start_from_qs7(self) -> None:
        self.first_save(self.bench.start_from_qs7)

    def rename(self) -> None:
        if not self._busy():
            Ask(self, "Name this project", "The QS7's display has room for 10 characters, so a longer name is shortened there.",
                [("Rename", lambda text: text and self.bench.project.rename(text)), ("Cancel", None)], field=self.bench.project.now.title,
                hint="Project name")

    def keep_version(self) -> None:
        if not self._busy():
            finish_typing()
            Ask(self, "Keep this version", "You can come back to it from the Backup page, whatever you change after this.",
                [("Keep it", self._keep), ("Cancel", None)], field=self.bench.project.free_version(), hint="Name for this version")

    def _keep(self, name: str) -> None:
        self.bench.project.keep_version(name)
        self.bench.said.emit("Kept. Save the project to put it in the file.")
        self.refresh()

    # beginning and end

    def begin(self, said: str = "") -> None:
        """What he sees first: work left from a crash, else the last project, else three ways to start.
        What was said just before is said again with anything new, or that would cover it."""
        bench, last = self.bench, self.bench.settings.get("last")
        left = bench.left_over()
        self._left = left
        if left:
            Ask(self, "Bring back your unsaved work?", f"The program did not close properly last time. {left.now.title} had changes that were not saved.",
                [("Bring it back", self._bring_back), ("Keep it for later", self._set_aside)])
        elif last and (path := bench.kept_at(last)).exists() and bench.open(path):
            pass
        elif last and not path.exists():
            bench.new()
            bench.remember(last=last)           # its drive may be back the next time
            bench.said.emit(f"{said} {path.stem} is not in {path.parent} any more, so this is a new project.".strip())
        elif not bench.settings.get("begun"):
            def then(start: Callable) -> Callable:
                return lambda: (bench.remember(begun=True), start())       # only now. Whoever closes the program here is asked again.
            Ask(self, "How do you want to start?", "Nothing here changes the sounds stored in your QS7. A project is kept as a file on this computer.",
                [("Open the sample, House sketch", then(bench.open_sample)), ("Use what the QS7 is playing", then(bench.start_from_qs7)), ("Start empty", then(bench.new))])
        else:
            bench.new()

    def _bring_back(self) -> None:
        left, self._left = self._left, None
        self.bench.use(left, never_saved=left.path is None)

    def _set_aside(self) -> None:
        if self.bench.set_aside(self._left):
            self.begin(self.notice.text)

    def closeEvent(self, e):
        if not self._leaving:
            finish_typing()
            if Backups.of(self.bench).done is not None:
                e.ignore()
                self._no_more_questions()
                Ask(self, "A backup is being made", "It takes about half a minute. If you close the program now, there is no new backup.",
                    [("Keep the program open", None), ("Close without the backup", lambda: self.first_save(self._leave))])
                return
            if self.bench.unsaved:
                e.ignore()
                self._no_more_questions()
                self.first_save(self._leave)
                return
        try:
            if not self._left:                  # not decided yet, so he is asked again next time
                self.bench.forget_copy()
            self.bench.remember(view=self.view, maximized=self.isMaximized(), size=[self.width(), self.height()])
            self._lights.stop()
        finally:
            self.bench.close()
            e.accept()

    def _leave(self) -> None:
        self._leaving = True
        self.close()

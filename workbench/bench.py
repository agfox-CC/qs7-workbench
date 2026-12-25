"""The bench: joins the project, the library and the QS7 for the window.

Pages draw what is here and call it. The QS7 is always sent one thing, target(): the project as it stands,
or, while he listens to something else, that instead. Listening never changes the project.
"""
from __future__ import annotations

import datetime
import json
import os
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QTimer, Signal

from qs7 import codec as c
from qs7.files import replace_text
from qs7.library import Library, LibraryError, Sound
from qs7.project import Part, Project, ProjectError, State
from qs7.session import Report, Session, Status, Target, as_held, differences

ENABLE = c.find_field("mix_channel", "Level", "Enable")
KEEP_EVERY = 5000   # ms between copies kept in case of a crash
PHRASES = {"Bass": (36,), "Drums/Perc": (36, 38, 42), "Synth 1": (60,), "Brass": (60, 64, 67), "Winds": (67,)}


COMPUTER = "Keyboard/MIDI/MIDI In"


def file_name(title: str) -> str:
    """The title without what a file name cannot have."""
    return "".join(ch for ch in title if ch not in '<>:"/\\|?*').strip(" .") or "Project"


def switched(state: State, on: Callable[[Part], bool]) -> bytes:
    """The state's mix with only some of its parts sounding."""
    mix = state.mix
    for i, part in enumerate(state.parts):
        if part and part.on and not on(part):
            mix = c.put(mix, c.CHANNEL_BITS[i] + ENABLE["bit"], 1, 0)
    return mix


class Bench(QObject):
    changed = Signal()       # the project, the selection or what is being heard: draw again
    reported = Signal()      # the QS7 said something new
    said = Signal(str)       # one sentence for him
    _from_qs7 = Signal(object)
    _finished = Signal(object)

    def __init__(self, root: Path, library: Library, open_session: Callable[[Callable[[Report], None]], Session]):
        super().__init__()
        self.root, self.library = root, library
        self.project = Project.empty()
        self.project.listeners.append(self._project_changed)
        self.never_saved = False                    # it came from the QS7 or from before a crash, and is in no file of its own
        self.asking: Callable[[], bool] = lambda: False     # the window says whether a question is open
        self.selected, self.layer = 0, 0
        self._uid: int | None = None                # of the selected part, to go along when it moves
        self.solo: set[int] = set()
        self.backing_up = False             # the QS7 has no time for sounds then
        self.hearing: Sound | None = None
        self._trial = 0                     # the part he hears it in
        self.hearing_saved = False
        self._partly = False                # he listened to something, and the QS7 has not said yet that it has all of it again
        self._arrived = False               # all sounds of this project were on the QS7 since he opened it
        self.sample = False
        self.report = Report(Status.CONNECTING)
        self._from_qs7.connect(self._heard)
        self._finished.connect(lambda work: work())
        self.settings = self._read_settings()
        self.session = open_session(self._from_qs7.emit)
        self._keeper = QTimer(self, interval=KEEP_EVERY, timeout=self.keep_copy)
        self._kept: tuple | None = None
        self._shown = None                      # the state of the project when it was last looked at here

    def start(self) -> None:
        self.session.start()
        self._keeper.start()

    # what he is working on

    @property
    def part(self) -> Part | None:
        return self.project.now.parts[self.selected]

    def select(self, part: int, layer: int | None = None) -> None:
        if part != self.selected:
            self.selected, self.layer = part, 0
        if layer is not None:
            self.layer = layer
        self._uid = self.part.uid if self.part else None
        self.changed.emit()

    def put(self, sound: Sound, part: int) -> None:
        """Use this sound in a part, new or not, and go on with that part."""
        self.selected, self.layer, self._uid = part, 0, None
        self.project.replace(part, sound)
        self.changed.emit()

    def has(self, part: int, sound: Sound) -> bool:
        """Says so when a part has this sound already. Putting it in again would only throw away what he changed in it."""
        there = self.project.now.parts[part]
        same = bool(there and (there.bank, there.number) == (sound.bank, sound.number))
        if same:
            self.said.emit(f"Part {part + 1} already has {there.name}.")
        return same

    def parts_using(self, sound: Sound) -> list[int]:
        return [i for i, p in enumerate(self.project.now.parts) if p and (p.bank, p.number) == (sound.bank, sound.number)]

    def first_empty(self) -> int | None:
        return next((i for i, p in enumerate(self.project.now.parts) if p is None), None)

    def _project_changed(self) -> None:
        """Any edit goes to the QS7, and ends listening to something that is not the project."""
        edited, self._shown = self.project.now is not self._shown, self.project.now
        self.hearing, self.hearing_saved = None, False
        places = {p.uid: i for i, p in enumerate(self.project.now.parts) if p}
        self.solo &= set(places)
        self.selected = places.get(self._uid, self.selected)        # a part he is on may move, also by Undo
        self._uid = self.part.uid if self.part else self._uid
        if edited:
            self.send()
        else:                                   # only saved. He may have something else on the QS7.
            self.session.settle(self.target())
            self.changed.emit()

    def send(self) -> None:
        self._partly |= self.listening
        self.session.show(self.target())
        self.changed.emit()

    def send_again(self) -> None:
        """Whatever is on the QS7, it gets what belongs there now, and that is read back."""
        if self.report.status is Status.DIFFERS:
            self.session.show(self.target())
        self.session.check()

    @property
    def unsaved(self) -> bool:
        """Would closing now lose anything?"""
        return self.project.dirty or self.never_saved

    def use(self, project: Project, sample: bool = False, never_saved: bool = False) -> None:
        """Work on this project from now on."""
        self.project, self.sample, self.never_saved, self._shown = project, sample, never_saved, None
        self.solo.clear()
        self._partly = self._arrived = False
        self.selected = next((i for i, p in enumerate(project.now.parts) if p), 0)
        self.layer, self._uid = 0, None
        self._kept = ("still there",) if self._kept == ("still there",) else None       # a copy that could not be removed
        project.listeners.append(self._project_changed)
        self._project_changed()

    def change_rows(self, part: int | None = None) -> list[tuple]:
        """Rows for a ChangesPanel: everything that differs from the last save, or only what touches one part."""
        return [(ch.where, ch.what, f"{ch.old} to {ch.new}", lambda ch=ch: self.project.revert(ch))
                for ch in self.project.changes() if part is None or ch.part == part]

    def star(self, sound: Sound) -> None:
        try:
            self.library.toggle_favorite(sound)
        except LibraryError as e:
            self.said.emit(str(e))
        self.changed.emit()

    # what the QS7 should be holding

    def _spare(self) -> int:
        """The part a sound is tried in: an empty one if there is one."""
        empty = self.first_empty()
        return self.selected if empty is None else empty

    @property
    def heard_part(self) -> int:
        """The part that sounds: the one he is working on, or the one a sound is being tried in."""
        return self._trial if self.hearing else self.selected

    def target(self) -> Target:
        state = self.project.saved if self.hearing_saved else self.project.now
        if self.hearing:
            at = self._trial
            trial = Project.empty()
            trial.add(at, self.hearing)
            part = trial.now.parts[at]
            mix = bytearray(switched(state, lambda p: False))
            mix[10 + 8 * at:18 + 8 * at] = part.channel
            programs = list(state.programs)
            programs[at] = part.program
            return Target(bytes(mix), tuple(programs), state.effects)
        alone = self.solo & {p.uid for p in state.parts if p}
        return Target(switched(state, lambda p: not alone or p.uid in alone), state.programs, state.effects)

    def hear(self, sound: Sound | None, note: bool = True) -> None:
        """Try a sound on the QS7 without touching the project. None, or the same sound again, goes back."""
        if sound not in (None, self.hearing) and self._must_wait("Sounds can be tried"):
            return
        if sound is None and not (self.hearing or self.hearing_saved):
            return                              # nothing ends, so nothing goes to the QS7
        self.hearing_saved = False
        self.hearing, self._trial = None if sound is None or sound == self.hearing else sound, self._spare()
        self.session.quiet()
        if self.hearing and note:
            self.send()
            self.session.play(self._trial, self._phrase(sound.kind), 1.2)      # waits until the sound has arrived
        else:
            self.send()

    def _must_wait(self, what: str) -> bool:
        """Says so when a backup is being made. Until it is done the QS7 would go on playing what it has now."""
        if self.backing_up:
            self.said.emit(f"A backup is being made. {what} when it is done.")
            self.changed.emit()                 # for the button he pressed
        return self.backing_up

    def hear_saved(self, on: bool) -> None:
        if on and self._must_wait("The last save can be heard"):
            return
        if not on and not (self.hearing or self.hearing_saved):
            self.changed.emit()                 # for the button he pressed
            return
        self.hearing, self.hearing_saved = None, on and self.project.dirty
        self.send()

    def toggle_solo(self, part: int) -> None:
        p = self.project.now.parts[part]
        if p and not self._must_wait("Solo works again"):
            if self.hearing or self.hearing_saved:      # he wants to hear this part, not what he was trying
                self.hearing, self.hearing_saved = None, False
                self.session.quiet()
            self.solo ^= {p.uid}
            self.send()

    @property
    def listening(self) -> bool:
        """The QS7 plays something else than the whole project as it is now."""
        return bool(self.solo or self.hearing or self.hearing_saved)

    def back_to_project(self) -> None:
        self.hearing, self.hearing_saved = None, False
        self.solo.clear()
        self.session.quiet()
        self.send()

    def begin_backup(self) -> None:
        """The QS7 has no time for sounds until it is done. The whole project goes on it first, or it would be left with one part
        when he closes the program meanwhile. If he has something else on it, that stays."""
        if self.listening:
            if self.solo:
                self.said.emit("A backup is being made, so Solo is off now.")
            self.hearing, self.hearing_saved = None, False
            self.solo.clear()
            self.session.quiet()
            self.session.settle(self.target())
            self.changed.emit()
        self.backing_up = True

    @staticmethod
    def _phrase(kind: str) -> tuple[int, ...]:
        return PHRASES.get(kind, (60, 64, 67))

    def play_part(self, layer: int | None = None) -> None:
        """Sound the selected part once, for when his hands are on the mouse. Or the sound he is trying.
        With a layer: on keys where that layer plays too."""
        self.session.glance()
        if self.hearing:
            self.session.play(self.heard_part, self._phrase(self.hearing.kind), 1.2)
            return
        if why := self.silent_because():
            self.said.emit(why + ".")
            return
        low, high = (self.project.get(self.selected, f"Range/{k} Limit") for k in ("Low", "High"))
        sound = self.library.get(self.part.bank, self.part.number)
        if layer is not None:
            ends = [self.project.get(self.selected, f"Amp/Range/{k} Limit", layer) for k in ("Low", "High")]
            if max(low, ends[0]) <= min(high, ends[1]):
                low, high = max(low, ends[0]), min(high, ends[1])
        near = [n + 12 * k for n in self._phrase(sound.kind if sound else "") for k in sorted(range(-10, 11), key=abs)]
        inside = [n for n in near if low <= n <= high]
        chord = {n % 12: n for n in reversed(inside)}       # each note of the phrase in its nearest octave
        notes = tuple(chord.values()) or ((low + high) // 2,)
        self.session.play(self.selected, notes, 1.2)

    def silent_because(self) -> str:
        """Why the selected part would not be heard from here, or nothing."""
        part = self.part
        if part is None:
            return "This part has no sound yet"
        if not part.on:
            return f"{part.name} is switched off in the Mixer"
        if not part.get(COMPUTER):
            return f"Switch on Computer in the Key map to hear {part.name} from here"
        if self.solo and part.uid not in self.solo:
            return f"{part.name} is silent while another part is on Solo"
        return ""

    # what the QS7 reported

    def _heard(self, report: Report) -> None:
        self.report = report
        if report.status is Status.IN_SYNC and not self.session.on_its_way():       # or it is about what was wanted before
            self._partly, self._arrived = self.listening, True
        self.reported.emit()

    def lamps(self) -> tuple[bool, bool]:
        """Whether anything came in or went out just now."""
        now = self.session.now()
        return tuple(t > 0 and now - t < 0.12 for t in self.session.activity)

    def later(self, work: Callable) -> Callable:
        """A callback the session's thread may call. The work happens on the window's thread."""
        return lambda *a: self._finished.emit(lambda: work(*a))

    def start_from_qs7(self) -> None:
        project, state, sent, listening = self.project, self.project.now, as_held(self.target()), self.listening

        def got(held: Target | None, problem: str) -> None:
            if held is None:
                self.said.emit(problem)
                return
            mine = not differences(sent, held)          # nobody picked anything else on the QS7
            if self.project is not project or project.now is not state or self.asking():
                self.said.emit("You went on working while the QS7 was read, so your project stays as it is. "
                               "Choose Start from what the QS7 is playing again when you are ready.")
                return
            if listening and mine:
                self.back_to_project()
                self.said.emit("The QS7 was playing one part of your own project. All of it is on again.")
                return
            title = c.mix_name(held.mix).strip() or "From the QS7"
            self.forget_copy()                          # of what he just said may go
            self.use(Project.from_qs7(title, held.mix, held.programs, held.effects), never_saved=True)
            self.said.emit(f"This is what your QS7 was playing: {title}. Save it to keep it.")
        self.session.fetch(self.later(got))

    # files

    @property
    def projects(self) -> Path:
        return self.root / "projects"

    @property
    def _sample_file(self) -> Path:
        return self.root / "library" / "House sketch.qs7project"

    def _is_sample(self, path: Path) -> bool:
        return Path(path).resolve() == self._sample_file.resolve()

    def open(self, path: Path) -> bool:
        return self.open_sample() if self._is_sample(path) else self._open(path)

    def _open(self, path: Path) -> bool:
        try:
            project = Project.load(path)
        except ProjectError as e:
            self.said.emit(str(e))
            return False
        self.forget_copy()
        self.use(project)
        self.remember(last=self.kept_as(path))
        return True

    def open_sample(self) -> bool:
        """A copy of the sample, with no file of its own, so saving cannot change the sample."""
        if not self._open(self._sample_file):
            return False
        self.project.path, self.sample = None, True
        self.selected = 1               # part 1 is a drum kit, and the inside of that cannot be changed
        self.remember(last="")
        self.changed.emit()
        return True

    def new(self) -> None:
        self.forget_copy()
        self.use(Project.empty())
        self.remember(last="")

    def save(self, path: Path | None = None) -> bool:
        if path and self._is_sample(path):
            self.said.emit("That is the sample itself. Save your project under another name.")
            return False
        try:
            self.project.save(path)
        except ProjectError as e:
            self.said.emit(str(e))
            return False
        self.sample = self.never_saved = False
        self.forget_copy()
        self.remember(last=self.kept_as(self.project.path))
        self.changed.emit()
        title, file = self.project.now.title, self.project.path.stem
        self.said.emit(f"Saved {title}." if file == file_name(title) else f"Saved {title} as {file}.")
        return True

    # a copy in case the program or the PC stops

    @property
    def _copy(self) -> Path:
        return self.projects / ".recovery.qs7project"

    def keep_copy(self) -> None:
        doing = (self.project.now, len(self.project.versions))
        if self.unsaved and doing != self._kept:
            try:
                replace_text(self._copy, json.dumps({"path": self.project.path and self.kept_as(self.project.path) or "", "text": self.project.to_text()}))
                self._kept = doing
            except OSError:
                pass    # the save he asks for reports its own trouble
        elif not self.unsaved and self._kept:
            self.forget_copy()

    def forget_copy(self) -> None:
        """The work is safe elsewhere, or he said he does not want it."""
        try:
            for path in (self._copy, self._copy.with_name(self._copy.name + ".bak")):
                path.unlink(missing_ok=True)
            self._kept = None
        except OSError:
            self._kept = ("still there",)       # held open by another program, so again in the next round

    def left_over(self) -> Project | None:
        """Unsaved work from a run that did not end properly."""
        try:
            kept = json.loads(self._copy.read_text(encoding="utf-8"))
            project = Project.from_text(kept["text"])
            project.path = self.kept_at(kept["path"]) if kept["path"] else None
            return project
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError, ProjectError):
            aside = self.projects / f"Unreadable copy {self._stamp()}.txt"
            try:
                self._copy.replace(aside)
                self.said.emit(f"A copy of unsaved work could not be read. It is kept in the projects folder as {aside.stem}.")
            except OSError:
                pass
            return None

    def set_aside(self, project: Project) -> bool:
        """Put work from before a crash in a file of its own, for later."""
        path = self.projects / f"{file_name(project.now.title)}, unsaved work of {self._stamp()}.qs7project"
        try:
            project.save(path)
        except ProjectError as e:
            self.said.emit(str(e))
            return False
        self.forget_copy()
        self.said.emit(f"Kept in the projects folder as {path.stem}.")
        return True

    @staticmethod
    def _stamp() -> str:
        return f"{datetime.datetime.now():%Y-%m-%d %H%M%S}"

    # small things remembered between runs

    def kept_as(self, path: Path) -> str:
        """How a file is remembered. In the folder of the program only from there on, so that he can move that folder."""
        path, home = Path(path), Path(os.path.abspath(self.root))
        return path.relative_to(home).as_posix() if path.is_relative_to(home) else str(path)

    def kept_at(self, text: str) -> Path:
        """Where that is now. An older version remembered the whole path, which is wrong after a move."""
        path = self.root / text                 # a whole path stays what it is
        here = self.projects / path.name
        return here if path.parent.name == self.projects.name and not path.exists() and here.exists() else path

    @property
    def _settings_file(self) -> Path:
        return self.root / "workbench.json"

    def _read_settings(self) -> dict:
        try:
            found = json.loads(self._settings_file.read_text(encoding="utf-8"))
            return found if isinstance(found, dict) else {}
        except (OSError, ValueError):
            return {}

    def remember(self, **some) -> None:
        self.settings.update(some)
        try:
            replace_text(self._settings_file, json.dumps(self.settings, indent=1))
        except OSError:
            pass

    def close(self) -> None:
        self._keeper.stop()
        if self.listening:
            self._partly = self.report.status not in (Status.IDLE, Status.DIFFERS) and self.session.still_has_it(4.0)
            if self._partly:
                self.back_to_project()                  # or the QS7 is left with one part of it
        if self._partly:                                # also when a save or Esc ended the listening only just now
            self.session.finish(6.0, sounds=self._arrived)      # all sounds of a project he only just opened would take too long
        self.session.close()

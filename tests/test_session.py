"""The session against the simulated QS7. Time only moves when a test lets it, so nothing here depends on luck.

A pass says nothing about the real keyboard."""
import random
import threading
import time

import pytest

from qs7 import codec as c
from qs7 import session as s
from qs7.link import LinkError, check_safe
from qs7.session import Session, Status, Target
from qs7.sim import SimPort

VOLUME, ENABLE, BANK = (c.find_field("mix_channel", *f) for f in (("Level", "Volume"), ("Level", "Enable"), ("Program", "Bank")))
CUTOFF, DETUNE = c.find_field("sound", "Filter", "Frequency"), c.find_field("sound", "Pitch", "Detune")
READS = (c.ASK_EDIT_PROGRAM, c.ASK_EDIT_EFFECTS, c.ASK_MIX, c.SELECT_MODE)
PARTS = ((3, 123), (1, 43), (3, 2), (1, 57), (1, 111), (3, 23), (1, 67), (2, 94))


class Clock:
    """The session's every pause ends here. It moves on only as far as the test allows, and things can be made to
    happen at an exact moment, on the session's own thread."""

    def __init__(self):
        self.t = self.end = 100.0
        self.events, self.free, self.waiting = [], False, False
        self.changed = threading.Condition()

    def now(self):
        return self.t

    def at(self, seconds, happen):
        self.events.append((self.t + seconds, happen))

    def sleep(self, seconds):
        with self.changed:
            while self.t + seconds > self.end and not self.free:
                self.waiting = True
                self.changed.notify_all()
                self.changed.wait(5)
        self.t += seconds
        for event in sorted((e for e in self.events if e[0] <= self.t), key=lambda e: e[0]):
            self.events.remove(event)
            event[1]()

    def run(self, seconds):
        with self.changed:
            self.end, self.waiting = max(self.end, self.t) + seconds, False
            self.changed.notify_all()
            assert self.changed.wait_for(lambda: self.waiting, 10), "the session's thread is gone or stuck"

    def let_go(self):
        with self.changed:
            self.free = True
            self.changed.notify_all()


class Cable:
    """What open_port returns. Once pulled out or closed it stays dead, like a real one."""

    def __init__(self, rig):
        assert not any(cable.live for cable in rig.cables), "two ports open at once"
        self.rig, self.live = rig, True

    def start(self, receive):
        self.receive = receive
        self.rig.sim.start(lambda m: self.live and receive(m))

    def send(self, message):
        self.rig.before_send(message)
        if not self.live:
            raise LinkError("The adapter stopped taking messages (code 5).")
        self.rig.sent.append((self.rig.clock.now(), message))
        self.rig.sim.send(message)

    def close(self):
        self.live = False


class Rig:
    def __init__(self, folder, clock=None, simulated=False, **options):
        self.folder, self.clock = folder, clock or Clock()
        self.sim = SimPort(real=True, now=self.clock.now, **options)
        self.plugged, self.busy = True, False
        self.sent, self.reports, self.cables, self.threads = [], [], [], set()
        self.before_send = lambda m: None
        self.session = Session(self.open, lambda: self.plugged, folder, self.report, simulated,
                               sleep=self.clock.sleep, now=self.clock.now)
        self.session.timeout = 0.004        # real seconds, only spent when the QS7 is silent

    def open(self):
        if self.busy:
            raise LinkError("The adapter would not open (code 2).")
        self.cables.append(Cable(self))
        return self.cables[-1]

    def report(self, report):
        self.threads.add(threading.current_thread())
        self.reports.append(report)

    @property
    def last(self):
        return self.reports[-1]

    @property
    def statuses(self):
        """In order, without repeats."""
        return [r.status for i, r in enumerate(self.reports) if not i or r.status != self.reports[i - 1].status]

    def until(self, ready, limit=20.0):
        end = self.clock.now() + limit
        while not ready():
            assert self.clock.now() < end, f"still {self.last}" if self.reports else "no report at all"
            self.clock.run(0.02)

    def saved(self, answers, many=1):
        """Wait until a backup is over. Its file is written in real time, and the clock here would run far ahead of that."""
        end = time.monotonic() + 20
        while len(answers) < many:
            assert time.monotonic() < end, f"still {self.last}"
            self.clock.run(0.02)
            time.sleep(0.0005)

    def reach(self, status, limit=20.0):
        self.until(lambda: self.reports and self.last.status is status, limit)

    def start(self):
        self.session.start()
        self.reach(Status.IDLE)
        return self

    def show(self, target):
        """Show it and wait until the QS7 is known to have it."""
        self.session.show(target)
        self.clock.run(0.02)
        self.reach(Status.IN_SYNC)
        assert self.holds(target)
        self.sent.clear()

    def holds(self, t):
        return (self.sim.mix == t.mix and all(p is None or c.heard(p) == c.heard(self.sim.edit[i]) for i, p in enumerate(t.programs, 1))
                and t.effects in (None, self.sim.effects[1]))

    def commands(self):
        return [m[5] for _, m in self.sent if m[0] == 0xF0]

    def notes(self):
        return [(t, m) for t, m in self.sent if m[0] & 0xF0 in (0x80, 0x90)]

    def sounding(self):
        """Notes the QS7 was told to start and not told to stop."""
        on = set()
        for m in self.sim.received:
            if m[0] & 0xF0 == 0x90:
                on.add((m[0] & 15, m[1]))
            elif m[0] & 0xF0 == 0x80:
                on.discard((m[0] & 15, m[1]))
            elif m[0] & 0xF0 == 0xB0 and m[1] == 123:           # All Notes Off
                on = {(channel, note) for channel, note in on if channel != m[0] & 15}
        return on

    def alive(self):
        return self.session._thread is not None and self.session._thread.is_alive()

    def unplug(self):
        self.plugged = False
        for cable in self.cables:
            cable.live = False


@pytest.fixture
def rig(tmp_path):
    made = []

    def build(**options):
        made.append(Rig(tmp_path, **options))
        return made[-1]

    yield build
    for r in made:
        r.clock.let_go()
        r.session.close()
        r.unplug()
        assert not r.alive()


def sound(bank, number, _sim=SimPort(real=True)):
    return _sim._sound(bank, number)


def project(*parts, name="HouseSktch", effects=None):
    """A mix of these sounds, each filtered a little differently from the stored one."""
    mix, programs = c.put_name(bytes(138), c.MIX_NAME_BIT, name), [None] * 16
    for i, start in enumerate(c.CHANNEL_BITS):
        for section, key, raw in (("Level", "Volume", 90), ("Level", "Pan", 3), ("Pitch", "Octave", 2), ("Pitch", "Semitone", 12),
                                  ("Range", "High Limit", 127), ("Program", "Bank", 1), ("Program", "Number", i)):
            f = c.find_field("mix_channel", section, key)
            mix = c.put(mix, start + f["bit"], f["bits"], raw)
    for i, (bank, number) in enumerate(parts):
        mix = c.put(mix, c.CHANNEL_BITS[i], 12, 1 << 11 | bank << 7 | number)
        programs[i] = layer(sound(bank, number), CUTOFF, 40 + i)
    return Target(mix, tuple(programs), effects)


def layer(program, f, raw, which=0):
    return c.put(program, c.SOUND_BITS[which] + f["bit"], f["bits"], raw)


def set_part(t, part, f, raw):
    return t._replace(mix=c.put(t.mix, c.CHANNEL_BITS[part] + f["bit"], f["bits"], raw))


def set_layer(t, part, f, raw, which=0):
    return with_program(t, part, layer(t.programs[part], f, raw, which))


def with_program(t, part, program):
    return t._replace(programs=(*t.programs[:part], program, *t.programs[part + 1:]))


def with_sound(t, part, bank, number):
    return with_program(t._replace(mix=c.put(t.mix, c.CHANNEL_BITS[part], 11, bank << 7 | number)), part, sound(bank, number))


def is_volume(m):
    return m[0] == 0xF0 and m[5] == c.EDIT and m[:8] == c.edit_field(1, VOLUME, 0)[:8]


# sending
def test_whole_project_arrives_and_is_in_sync(rig):
    r, t = rig(load_time=0.28), project(*PARTS)
    r.start()
    r.session.show(t)
    r.clock.run(0.02)
    r.reach(Status.IN_SYNC)
    assert r.holds(t)
    assert (r.last.text, r.last.different, r.last.mix_name, r.last.simulated) == ("", (), "HouseSktch", False)
    assert r.last.seen.mix == t.mix and r.last.seen.programs[:8] == tuple(map(c.heard, t.programs[:8]))
    assert r.statuses == [Status.CONNECTING, Status.IDLE, Status.SENDING, Status.CHECKING, Status.IN_SYNC]
    progress = [x.progress for x in r.reports if x.status is Status.SENDING]
    assert progress == sorted(progress) and progress[0] == 0 and progress[-1] > 0.8
    assert r.commands().count(c.MIX) == 1 and r.commands().count(c.EDIT_PROGRAM) == 8     # once each, nothing lost


def test_a_project_shown_before_the_start_is_sent_when_the_qs7_is_ready(rig):
    r, t = rig(), project(*PARTS)
    r.session.show(t)
    r.session.start()
    r.reach(Status.IN_SYNC)
    assert r.holds(t)


def test_fader_drag_sends_few_messages_and_lands_on_last_value(rig):
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    moves = [round(99 * abs((i % 160) - 80) / 80) for i in range(200)] + [37]
    for i, value in enumerate(moves):
        r.clock.at(i * 0.005, lambda v=value: r.session.show(set_part(t, 2, VOLUME, v)))
    r.clock.run(1.05)
    edits = [when for when, m in r.sent if is_volume(m)]
    assert 30 <= len(edits) <= 52 and len(edits) == len(r.sent)
    assert min(b - a for a, b in zip(edits, edits[1:])) >= 0.0199
    assert c.get(r.sim.mix, c.CHANNEL_BITS[2] + VOLUME["bit"], 7) == 37
    assert r.last.status is Status.SENDING
    r.reach(Status.IN_SYNC)
    assert r.commands()[len(edits):] == [c.ASK_MIX]       # only the mix was touched, so only the mix is read


def test_a_filter_drag_edits_the_layer_and_reads_only_that_sound(rig):
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    for i in range(30):
        r.clock.at(i * 0.016, lambda i=i: r.session.show(set_layer(set_layer(t, 1, CUTOFF, i, 1), 1, DETUNE, 60 + i, 2)))
    r.clock.run(0.5)
    r.reach(Status.IN_SYNC)
    assert r.holds(set_layer(set_layer(t, 1, CUTOFF, 29, 1), 1, DETUNE, 89, 2))
    assert set(r.commands()[:-2]) == {c.EDIT} and r.commands()[-2:] == [c.ASK_MIX, c.ASK_EDIT_PROGRAM]


def test_changing_one_parts_sound_leaves_the_others_alone(rig):
    r, t = rig(load_time=0.28), project(*PARTS)
    r.start().show(t)
    new = with_sound(t, 3, 2, 60)
    r.session.show(new)
    r.clock.run(0.02)
    r.reach(Status.IN_SYNC)
    assert r.holds(new)
    out = [m for _, m in r.sent if m[5] in (c.MIX, c.EDIT_PROGRAM, c.EDIT)]
    assert [m[:9] for m in out[:2]] == [c.edit(1, 0, 0, pot, 0, channel=3)[:9] for pot in (0, 1)]
    assert out[2:] == [c.dump(c.EDIT_PROGRAM, 4, sound(2, 60))]


def test_flipping_through_sounds_quickly_ends_on_the_last_one(rig):
    r, t = rig(load_time=0.28), project(*PARTS)
    r.start().show(t)
    for i in range(20):
        r.clock.at(i * 0.07, lambda i=i: r.session.show(with_sound(t, 3, 1 + i % 4, i)))
    r.clock.run(1.4)
    r.reach(Status.IN_SYNC)
    assert r.holds(with_sound(t, 3, 4, 19)) and c.MIX not in r.commands()


def test_edited_program_survives_a_mix_dump(rig):
    r, t = rig(load_time=0.5), project(*PARTS)
    r.start().show(t)
    new = t
    for part in range(16):
        for name in ("Volume", "Effect Level", "Output", "Effect Bus"):
            new = set_part(new, part, c.find_field("mix_channel", "Level", name), 1)
    r.session.show(new)
    r.clock.run(0.02)
    r.reach(Status.IN_SYNC)
    assert r.holds(new) and r.commands().count(c.MIX) == 1 and r.commands().count(c.EDIT_PROGRAM) == 8


def test_renaming_does_not_reload_sounds(rig):
    r, t = rig(), project(*PARTS, name="HouseSktch")
    r.start().show(t)
    r.session.show(t._replace(mix=c.put_name(t.mix, c.MIX_NAME_BIT, "HouseSets")))
    r.clock.run(0.02)
    r.reach(Status.IN_SYNC)
    assert (r.last.mix_name, c.mix_name(r.sim.mix)) == ("HouseSets", "HouseSets")
    assert r.commands() == [c.EDIT] * 3 + [c.ASK_MIX]


def test_a_number_above_the_legal_top_is_sent_whole_and_not_pulled_down(rig):
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    loud = set_part(set_layer(t, 2, CUTOFF, 120), 2, VOLUME, 127)
    for new, dump in ((set_layer(t, 2, CUTOFF, 120), c.EDIT_PROGRAM), (loud, c.MIX), (set_part(loud, 2, BANK, 8), c.MIX)):
        r.session.show(new)     # the last one is a sound on a card
        r.clock.run(0.02)
        r.reach(Status.IN_SYNC)
        assert r.holds(new) and r.commands()[:2] == [c.SELECT_MODE, dump] and r.commands().count(dump) == 1 and c.EDIT not in r.commands()
        r.sent.clear()


def test_many_changes_in_one_sound_go_as_one_dump(rig):
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    fields = [f for f in c.LAYOUT["sound"][1:] if f["max"] > 90]
    for count, expected in ((24, [c.EDIT] * 24), (25, [c.EDIT_PROGRAM])):
        new = t
        for f in fields[:count]:
            new = set_layer(new, 1, f, (c.get(t.programs[1], c.SOUND_BITS[0] + f["bit"], f["bits"]) + 1) % 90)
        r.session.show(new)
        r.clock.run(0.02)
        r.reach(Status.IN_SYNC)
        assert r.holds(new) and [m for m in r.commands() if m != c.SELECT_MODE] == expected + [c.ASK_MIX, c.ASK_EDIT_PROGRAM]
        r.show(t)


@pytest.mark.skipif(not (c.ROOT / "library/factory-sounds.bin").exists(), reason="needs the drum kits of a real QS7")
def test_drum_kits_are_sent_whole(rig):
    r, t = rig(), project(*PARTS)
    kit = next(i for i, s0 in enumerate(c.SOUND_BITS) if c.get(t.programs[0], s0, 1))
    r.start().show(t)
    program = t.programs[0]
    r.session.show(with_program(t, 0, c.put(program, c.SOUND_BITS[kit] + 41, 3, c.get(program, c.SOUND_BITS[kit] + 41, 3) ^ 1)))
    r.clock.run(0.02)
    r.reach(Status.IN_SYNC)
    assert r.commands() == [c.SELECT_MODE, c.EDIT_PROGRAM, c.ASK_MIX, c.ASK_EDIT_PROGRAM]


def test_empty_parts_and_missing_effects_are_left_alone(rig):
    r, t = rig(), project((1, 5))
    r.start()
    r.sim.edit[9], r.sim.effects[1] = sound(4, 1), bytes(range(65))
    r.session.show(t)
    r.clock.run(0.02)
    r.reach(Status.IN_SYNC)
    assert {m[6] for _, m in r.sent if m[5] == c.EDIT_PROGRAM} == {1} and c.EDIT_EFFECTS not in r.commands()
    assert r.last.different == () and r.sim.effects[1] == bytes(range(65))


def test_effects_go_after_the_sounds_and_are_read_back(rig):
    r, t = rig(), project(*PARTS, effects=bytes(range(65)))
    r.start()
    r.sent.clear()
    r.session.show(t)
    r.clock.run(0.02)
    r.reach(Status.IN_SYNC)
    assert r.holds(t) and r.last.seen.effects == t.effects
    assert r.commands()[:11] == [c.SELECT_MODE, c.MIX] + [c.EDIT_PROGRAM] * 8 + [c.EDIT_EFFECTS] and c.ASK_EDIT_EFFECTS in r.commands()
    r.sent.clear()
    r.session.show(set_part(t, 0, VOLUME, 5))
    r.clock.run(2)
    assert r.commands() == [c.EDIT, c.ASK_MIX]
    r.sent.clear()
    r.session.show(t._replace(mix=c.put(t.mix, c.CHANNEL_BITS[12], 11, 3 << 7 | 5)))      # an empty part loads one too
    r.clock.run(2)
    assert c.EDIT_PROGRAM not in r.commands() and r.commands().count(c.EDIT_EFFECTS) == 1
    number, effects = (max(when for when, m in r.sent if m[5] == op) for op in (c.EDIT, c.EDIT_EFFECTS))
    assert effects - number >= 0.2999 and r.last.status is Status.IN_SYNC


def test_loading_gets_the_time_the_real_one_needs(rig):
    r, t = rig(), project(*PARTS)
    r.start()
    r.sent.clear()
    r.session.show(t)
    r.clock.run(5)
    mix, first = (next(when for when, m in r.sent if m[5] == op) for op in (c.MIX, c.EDIT_PROGRAM))
    assert first - mix >= 0.5999
    r.sent.clear()
    r.session.show(with_sound(t, 5, 1, 1))
    r.clock.run(5)
    number, dump = r.sent[1][0], next(when for when, m in r.sent if m[5] == c.EDIT_PROGRAM)
    assert dump - number >= 0.2999


# reading back
def test_someone_pressed_program_on_the_qs7(rig):
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    r.sim.mode = 0
    r.show(set_part(t, 1, VOLUME, 20))
    assert r.sim.mode == 1
    r.sim.mode = 0
    r.show(set_layer(t, 1, CUTOFF, 20))


def test_a_change_does_not_wait_for_the_reading_to_finish(rig):
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    newest = set_part(t, 1, VOLUME, 20)
    r.before_send = lambda m: m[5:7] == bytes([c.ASK_EDIT_PROGRAM, 3]) and r.session.show(newest)
    r.session.check()
    r.clock.run(0.3)
    r.before_send = lambda m: None
    assert r.commands()[:6] == [c.SELECT_MODE, c.ASK_MIX] + [c.ASK_EDIT_PROGRAM] * 3 + [c.EDIT]
    r.reach(Status.IN_SYNC)
    assert r.holds(newest)


def test_check_finds_what_was_changed_on_the_panel_and_puts_it_right(rig):
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    r.sim.edit[4] = layer(r.sim.edit[4], CUTOFF, 3)
    r.clock.run(30)
    assert r.last.status is Status.IN_SYNC and r.sent == []       # nobody asked, so it did not look
    r.session.check()
    r.clock.run(0.3)
    r.reach(Status.IN_SYNC)
    assert r.holds(t)


def test_what_the_qs7_will_not_take_is_named_once_and_does_not_reload_everything_each_time(rig):
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    real = r.sim._sysex

    def stubborn(m):
        real(m)
        r.sim.mix = c.put(r.sim.mix, c.CHANNEL_BITS[1] + VOLUME["bit"], 7, 90)

    r.sim._sysex = stubborn
    r.session.show(set_part(t, 1, VOLUME, 20))
    r.reach(Status.DIFFERS)
    assert r.last.different == ("Part 2 Volume",) and "Part 2 Volume" in r.last.text
    assert r.last.seen.mix == r.sim.mix
    assert r.commands().count(c.MIX) == 1
    r.clock.run(10)
    r.sent.clear()
    r.session.show(set_part(set_part(t, 1, VOLUME, 20), 4, VOLUME, 50))
    r.clock.run(0.02)
    r.reach(Status.DIFFERS)
    assert r.last.different == ("Part 2 Volume",) and r.commands() == [c.EDIT, c.EDIT, c.ASK_MIX]     # one more try, not all of it
    r.sim._sysex = real
    r.session.check()
    r.reach(Status.IN_SYNC)


def test_differences_are_named_in_plain_words():
    t = project(*PARTS, effects=bytes(65))
    assert s.differences(t, t) == ()
    other = with_sound(set_part(t, 0, VOLUME, 3), 3, 2, 9)
    other = set_layer(other, 1, CUTOFF, 9, 2)._replace(effects=bytes(range(65)))
    other = other._replace(mix=c.put_name(other.mix, c.MIX_NAME_BIT, "Else"))
    assert s.differences(t, other) == ("Name on the display", "Part 1 Volume", "Part 4 sound", "Part 2, Sound 3 Filter cutoff", "Effects")
    assert s.differences(t, with_program(t, 1, sound(4, 4))) == ("Part 2 sound",)
    assert s.differences(t, with_program(t, 1, None)._replace(effects=None)) == ()
    assert s.differences(t, t._replace(mix=c.put(t.mix, 77, 1, 1))) == ("Settings of the whole mix",)


def test_every_setting_has_a_name_and_arrives_as_one_edit(rig):
    r, t = rig(), project(*PARTS)
    r.start()
    r.show(t)
    for layer_, fields in ((None, c.LAYOUT["mix_channel"][2:]), (0, c.LAYOUT["sound"][1:])):
        for f in fields:
            start, data = (c.CHANNEL_BITS[1], t.mix) if layer_ is None else (c.SOUND_BITS[0], t.programs[1])
            raw = 1 if c.get(data, start + f["bit"], f["bits"]) != 1 else 0 if f["max"] == 1 else 2
            new = set_part(t, 1, f, raw) if layer_ is None else set_layer(t, 1, f, raw)
            assert len(names := s.differences(t, new)) == 1 and names[0].startswith("Part 2")
            r.session.show(new)
            r.clock.run(0.02)
            r.reach(Status.IN_SYNC)
            assert r.holds(new) and r.commands()[0] == c.EDIT and set(r.commands()[1:]) <= {c.ASK_MIX, c.ASK_EDIT_PROGRAM}
            r.show(t)


def test_idle_means_silence_on_the_cable(rig):
    r = rig()
    r.start().show(project(*PARTS))
    r.clock.run(60)
    assert r.sent == []


# trouble
def test_unplug_mid_send_then_replug(rig):
    r, t = rig(), project(*PARTS)
    r.start()

    def pull(m):
        if m[5:7] == bytes([c.EDIT_PROGRAM, 4]):
            r.before_send = lambda m: None
            r.unplug()

    r.before_send = pull
    r.session.show(t)
    r.reach(Status.NO_ADAPTER)
    assert r.last.text == "Plug in the MIDI adapter."
    r.clock.run(5)
    newest = set_part(t, 0, VOLUME, 11)
    r.session.show(newest)
    r.sim.edit[2] = sound(4, 4)     # the QS7 was off too
    r.plugged = True
    r.reach(Status.IN_SYNC)
    assert r.holds(newest) and len(r.cables) == 2
    assert len(list((r.folder / "backups").rglob("*.syx"))) == 1      # kept once, not again


def test_unplugged_while_idle_is_noticed_and_comes_back(rig):
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    r.unplug()
    r.clock.run(1.1)
    assert r.last.status is Status.NO_ADAPTER
    r.plugged = True
    r.reach(Status.IN_SYNC)


@pytest.mark.parametrize("raises", [True, False])
def test_unplugged_and_back_before_anybody_looked(rig, raises):
    """The port is still open and there again, but nothing goes through it any more."""
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    r.cables[0].send = (lambda m: (_ for _ in ()).throw(LinkError("gone"))) if raises else lambda m: None
    r.session.show(set_part(t, 1, VOLUME, 20))
    r.clock.run(0.02)
    r.reach(Status.IN_SYNC)
    assert r.holds(set_part(t, 1, VOLUME, 20)) and len(r.cables) == 2


def test_a_port_that_opens_but_will_not_start_is_closed_again(rig):
    r = rig()
    real, r.sim.start = r.sim.start, lambda receive: 1 / 0
    r.session.start()
    r.reach(Status.BUSY_PORT)
    assert not r.cables[0].live
    r.sim.start = real
    r.reach(Status.IDLE)


def test_starting_without_an_adapter(rig):
    r = rig()
    r.plugged = False
    r.session.start()
    r.reach(Status.NO_ADAPTER)
    assert r.statuses == [Status.NO_ADAPTER] and r.last.seen is None and r.last.mix_name == ""
    r.plugged = True
    r.reach(Status.IDLE)


def test_a_port_in_use_says_so_and_keeps_trying(rig):
    r = rig()
    r.busy = True
    r.session.start()
    r.reach(Status.BUSY_PORT)
    assert "Another program is using the MIDI adapter" in r.last.text
    r.clock.run(10)
    assert r.statuses == [Status.BUSY_PORT]
    r.busy = False
    r.reach(Status.IDLE)


def test_silent_qs7_says_so_then_recovers(rig):
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    r.sim.silent = True
    r.session.show(set_part(t, 1, VOLUME, 20))
    r.reach(Status.NO_ANSWER)
    assert r.last.text == "The QS7 is not answering. Check that it is on and both MIDI cables are in."
    r.sent.clear()
    r.session.show(set_part(t, 1, VOLUME, 30))
    r.clock.run(10)
    assert set(r.commands()) <= set(READS)          # no edits into the dark
    assert r.last.status is Status.NO_ANSWER and r.statuses.count(Status.NO_ANSWER) == 1     # and no flicker while it tries
    r.sim.silent = False
    r.reach(Status.IN_SYNC)
    assert r.holds(set_part(t, 1, VOLUME, 30))


def test_damaged_replies_are_not_called_silence(rig):
    r = rig()
    r.start().show(project(*PARTS))
    real, r.sim._reply = r.sim._reply, lambda m: r.sim._out(m[:-9] + b"\xF7")
    r.session.check()
    r.reach(Status.NO_ANSWER)
    assert "damaged" in r.last.text
    r.sim._reply = real
    r.reach(Status.IN_SYNC)


def test_a_mistake_in_the_program_is_reported_and_survived(rig, monkeypatch):
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    real = s.differences
    monkeypatch.setattr(s, "differences", lambda *a: 1 / 0)
    r.session.show(set_part(t, 1, VOLUME, 20))
    r.until(lambda: "went wrong" in r.last.text)
    assert "ZeroDivisionError" not in r.last.text
    monkeypatch.setattr(s, "differences", real)
    r.reach(Status.IN_SYNC)
    log = next((r.folder / "logs").glob("*.txt")).read_text()
    assert any(b"ZeroDivisionError" in bytes.fromhex(line.split(" err ")[1]) for line in log.splitlines() if " err " in line)


def test_callbacks_and_the_adapter_check_may_fail(rig):
    r, t = rig(), project(*PARTS)
    r.session.on_report = lambda report: (r.report(report), 1 / 0)
    r.start().show(t)
    r.session.fetch(lambda *a: 1 / 0)
    r.session.present = lambda: 1 / 0
    r.reach(Status.NO_ADAPTER)
    r.session.present = lambda: True
    r.reach(Status.IN_SYNC)


def test_a_target_of_the_wrong_shape_is_refused_where_it_was_made(rig):
    r, t = rig(), project(*PARTS)
    r.start()
    for bad in (t._replace(mix=t.mix[:-1]), t._replace(programs=t.programs[:15]), with_program(t, 0, b"x"), t._replace(effects=b"")):
        with pytest.raises(ValueError):
            r.session.show(bad)


# what was there before
def test_nothing_sent_before_the_old_contents_are_kept(rig):
    r, t = rig(), project(*PARTS)
    files = lambda: list((r.folder / "backups" / "before").glob("*.syx"))
    early = []
    r.before_send = lambda m: files() or early.append(m)
    was = [r.sim.edit[0], r.sim.effects[0], r.sim.mix, *(r.sim.edit[i] for i in range(1, 17)), r.sim.effects[1]]
    r.session.show(t)
    r.session.play(1, [60], 0.1)
    r.session.quiet()
    r.session.start()
    r.reach(Status.IN_SYNC)
    assert early and all(m[0] == 0xF0 and m[5] in READS for m in early)
    kept = c.split_syx(files()[0].read_bytes())
    assert [(m[5], m[6]) for m in kept] == [(2, 0), (8, 0), (0x0E, 100), *((2, i) for i in range(1, 17)), (8, 1)]
    assert [c.data_of(m) for m in kept] == was and all(c.intact(m) for m in kept)
    for m in kept:
        check_safe(m)


def test_a_disk_that_will_not_take_the_old_contents_stops_all_sending(rig, monkeypatch):
    r = rig()
    real = s.write_new
    monkeypatch.setattr(s, "write_new", lambda *a: (_ for _ in ()).throw(OSError(28, "No space left on device")))
    r.session.show(project(*PARTS))
    r.session.start()
    r.until(lambda: r.reports and "No space left" in r.last.text)
    r.clock.run(10)
    assert set(r.commands()) <= set(READS)
    monkeypatch.setattr(s, "write_new", real)
    r.reach(Status.IN_SYNC)


def test_fetch_brings_what_the_qs7_holds_and_sends_nothing_over_it(rig):
    r, t, got = rig(), project(*PARTS), []
    r.start().show(t)
    r.sim.mix = c.put(r.sim.mix, c.CHANNEL_BITS[1] + VOLUME["bit"], 7, 33)      # turned on the panel
    r.sim.edit[3] = layer(r.sim.edit[3], CUTOFF, 77)
    r.sim.mode = 0
    r.session.fetch(lambda *a: got.append((*a, threading.current_thread())))
    r.until(lambda: got)
    target, text, thread = got[0]
    assert text == "" and r.holds(target) and target.effects == r.sim.effects[1]
    assert [p is not None for p in target.programs] == [True] * 8 + [False] * 8
    assert {thread} == r.threads and r.sim.mode == 1
    r.clock.run(5)
    assert r.last.status is Status.DIFFERS and set(r.commands()) <= set(READS)
    r.sent.clear()
    r.show(target)
    r.show(t)
    r.session.fetch(lambda *a: got.append(a))
    r.until(lambda: len(got) == 2)
    r.reach(Status.IN_SYNC)     # nothing had changed this time


def test_fetch_waits_for_changes_still_on_their_way(rig):
    r, t, got = rig(), project(*PARTS), []
    r.start().show(t)
    r.session.show(set_part(t, 1, VOLUME, 20))
    r.session.fetch(lambda *a: got.append(a))
    r.until(lambda: got)
    assert got[0][0].mix == set_part(t, 1, VOLUME, 20).mix
    r.reach(Status.IN_SYNC)


def test_put_back_restores_everything_and_the_next_project_still_works(rig):
    r, t, done = rig(), project(*PARTS, effects=bytes(range(65))), []
    was = dict(r.sim.edit), r.sim.mix, list(r.sim.effects)
    r.start().show(t)
    r.sim.edit[0], r.sim.effects[0] = sound(4, 4), bytes(65)
    r.session.put_back(lambda *a: done.append(a))
    r.until(lambda: done)
    assert done[0][0].mix == was[1] and done[0][1] == ""
    assert (r.sim.edit, r.sim.mix, r.sim.effects) == was
    assert Status.IN_SYNC not in [x.status for x in r.reports[-3:]]     # the project is not what it holds
    r.clock.run(5)
    assert r.last.status is Status.IDLE and (r.sim.edit, r.sim.mix, r.sim.effects) == was
    r.show(t)


def test_put_back_when_nothing_was_sent_and_asked_twice(rig):
    r, done = rig(), []
    was = dict(r.sim.edit), r.sim.mix, list(r.sim.effects)
    r.start()
    for _ in range(2):
        r.session.put_back(lambda *a: done.append(a))
    r.until(lambda: len(done) == 2)
    assert [a[1] for a in done] == ["", ""] and (r.sim.edit, r.sim.mix, r.sim.effects) == was
    assert set(r.commands()) <= set(READS)


def test_a_new_project_wins_from_put_back(rig):
    r, t, done = rig(), project(*PARTS), []
    r.start().show(t)
    r.session.put_back(lambda *a: done.append(a))
    r.clock.run(1)
    r.show(set_part(t, 1, VOLUME, 20))
    assert done[0][0] is None and done[0][1]


@pytest.mark.parametrize("what", ["a change", "the same again"])
def test_what_is_shown_right_after_the_press_wins_from_put_back_too(rig, what):
    """Put back only counted from the moment it began. What he did between the press and that never went out, and the program said
    the QS7 was as before."""
    r, t, done = rig(), project(*PARTS), []
    r.start().show(t)
    newest = set_part(t, 1, VOLUME, 20) if what == "a change" else Target(*t)
    with r.session._lock:                   # the session gets to neither before both are there
        r.session._jobs.append((lambda: None, lambda *a: None))
    r.session.put_back(lambda *a: done.append(a))
    r.session.show(newest)
    r.until(lambda: done)
    r.reach(Status.IN_SYNC)
    assert done[0][0] is None and "changed meanwhile" in done[0][1] and r.holds(newest)


def test_a_save_right_after_the_press_does_not_stop_putting_back(rig):
    """A save is not a wish to have the project on the QS7."""
    r, t, done = rig(), project(*PARTS), []
    was = r.sim.mix
    r.start().show(t)
    r.session.put_back(lambda *a: done.append(a))
    r.session.settle(project(*PARTS, name="Newer"))
    r.until(lambda: done)
    assert done[0][0] and done[0][1] == "" and r.sim.mix == was


def test_backup_saves_the_user_bank_and_brings_the_project_back(rig):
    r, t, seen, done = rig(), project(*PARTS), [], []
    everything = r.sim._send_everything
    r.sim._send_everything = lambda: (everything(), r.sim.edit.update({2: sound(4, 4)}))    # somebody is at the QS7 meanwhile
    r.start().show(t)
    path = r.folder / "backups" / "mine.syx"
    r.session.backup(path, lambda part: seen.append((part, threading.current_thread())), lambda *a: done.append(a))
    r.saved(done)
    assert done == [(path, "")] and len(path.read_bytes()) == 79479
    parts = [part for part, _ in seen]
    assert parts == sorted(parts) and parts[-1] == 1 and {thread for _, thread in seen} == r.threads
    r.clock.run(0.02)
    r.reach(Status.IN_SYNC)
    assert r.holds(t)


def test_a_backup_that_fails_says_why_and_the_session_goes_on(rig):
    r, t, done = rig(lose_in_backup=40), project(*PARTS), []
    r.start().show(t)
    r.session.backup(r.folder / "a.syx", lambda part: None, lambda *a: done.append(a))
    r.saved(done)
    assert done[0][0] is None and "incomplete" in done[0][1] and not (r.folder / "a.syx").exists()
    (r.folder / "there.syx").write_bytes(b"old")
    r.session.backup(r.folder / "there.syx", lambda part: None, lambda *a: done.append(a))
    r.saved(done, 2)
    assert done[1][0] is None and "already exists" in done[1][1] and (r.folder / "there.syx").read_bytes() == b"old"
    r.reach(Status.IN_SYNC)


def test_simulated_files_and_logs_say_so(rig):
    r, done = rig(simulated=True), []
    r.start()
    assert r.last.simulated and [p.name[:10] for p in (r.folder / "backups" / "before").iterdir()] == ["SIMULATED-"]
    r.session.backup(r.folder / "backups" / "mine.syx", lambda part: None, lambda *a: done.append(a))
    r.saved(done)
    assert done[0][0].name == "SIMULATED-mine.syx" and done[0][0].exists()
    assert all("SIMULATED" in str(p) for p in (r.folder / "logs").rglob("*.txt"))


def test_questions_asked_without_a_qs7_get_an_answer(rig):
    r, answers = rig(), []
    r.plugged = False
    r.session.start()
    r.reach(Status.NO_ADAPTER)
    r.session.fetch(lambda *a: answers.append(a))
    r.session.put_back(lambda *a: answers.append(a))
    r.session.backup(r.folder / "a.syx", lambda part: None, lambda *a: answers.append(a))
    r.clock.run(0.1)
    assert answers == [(None, "Plug in the MIDI adapter.")] * 3


@pytest.mark.parametrize("ask", ["fetch", "put_back"])
def test_a_qs7_that_goes_silent_during_a_question_still_gets_it_answered(rig, ask):
    r, t, answers = rig(), project(*PARTS), []
    r.start().show(t)
    r.sim.silent = True
    getattr(r.session, ask)(lambda *a: answers.append(a))
    r.reach(Status.NO_ANSWER)
    assert answers == [(None, r.last.text)]
    r.sim.silent = False
    r.reach(Status.IN_SYNC)
    assert r.holds(t)       # the project again, not the old contents


# notes
def test_notes_are_always_ended(rig):
    r = rig()
    r.start().show(project(*PARTS))
    r.session.play(1, [60, 64, 67], 0.5, velocity=80)
    r.clock.run(0.05)
    assert [m for _, m in r.notes()] == [bytes([0x91, n, 80]) for n in (60, 64, 67)]
    r.clock.run(0.5)
    assert [m[:2] for _, m in r.notes()[3:]] == [bytes([0x81, n]) for n in (60, 64, 67)]
    assert 0.49 <= r.notes()[3][0] - r.notes()[0][0] <= 0.53

    r.session.play(2, [50], 100)
    r.clock.run(0.05)
    r.session.quiet()
    r.session.play(3, [51], 0.2)        # asked for after quiet, so it sounds
    r.clock.run(0.05)
    assert r.sounding() == {(3, 51)} and sum(m[0] & 0xF0 == 0xB0 and m[1:] == bytes([123, 0]) for _, m in r.sent) == 16
    r.clock.run(0.3)
    assert r.sounding() == set()


def test_the_same_note_again_is_not_cut_short_by_the_first(rig):
    r = rig()
    r.start().show(project(*PARTS))
    r.session.play(1, [60], 0.5)
    r.clock.run(0.3)
    r.session.play(1, [60], 0.5)
    r.clock.run(0.4)
    assert [m[0] for _, m in r.notes()] == [0x91, 0x81, 0x91] and r.sounding() == {(1, 60)}
    r.clock.run(0.2)
    assert r.sounding() == set()


@pytest.mark.parametrize("trouble", ["unplug", "silent", "mistake"])
def test_notes_are_ended_after_trouble(rig, monkeypatch, trouble):
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    r.session.play(1, [60, 62], 3)
    r.clock.run(0.05)
    assert r.sounding() == {(1, 60), (1, 62)}
    if trouble == "unplug":
        r.unplug()
        r.reach(Status.NO_ADAPTER)
        assert r.sounding()
        r.plugged = True
    elif trouble == "silent":
        r.sim.silent = True
        r.session.check()
        r.reach(Status.NO_ANSWER)
        r.sim.silent = False
    else:
        real = s.differences
        monkeypatch.setattr(s, "differences", lambda *a: 1 / 0)
        r.session.check()
        r.until(lambda: "went wrong" in r.last.text)
        monkeypatch.setattr(s, "differences", real)
    r.reach(Status.IN_SYNC)
    assert r.sounding() == set()


def test_notes_do_not_wait_for_a_whole_project(rig):
    r, t = rig(), project(*PARTS)
    r.start()
    r.sent.clear()
    r.session.show(t)
    r.session.play(6, [60], 0.2)
    r.clock.run(5)
    order = [m[6] if m[0] == 0xF0 else "on" for _, m in r.sent if m[0] & 0xF0 == 0x90 or m[0] == 0xF0 and m[5] == c.EDIT_PROGRAM]
    assert order[:2] == [7, "on"] and len(order) == 9      # its own sound first, then the note, then the rest


def test_a_sound_is_heard_only_once_it_is_there(rig):
    r, t = rig(load_time=0.28), project(*PARTS)
    r.start().show(t)
    r.session.show(with_sound(t, 3, 2, 60))
    r.session.play(3, [60], 0.2)
    r.session.play(4, [40], 0.2)
    r.clock.run(2)
    kinds = [(m[0], m[5]) if m[0] == 0xF0 else (m[0],) for _, m in r.sent]
    assert kinds.index((0x94,)) < kinds.index((0xF0, c.EDIT_PROGRAM)) < kinds.index((0x93,))


def test_a_note_does_not_wait_forever_for_its_sound(rig):
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    for i in range(60):
        r.clock.at(i * 0.1, lambda i=i: r.session.show(with_sound(t, 3, 1 + i % 4, i)))      # never settles
    r.session.play(3, [60], 0.2)
    r.clock.run(1.9)
    assert not r.notes()
    r.clock.run(0.2)
    assert r.sounding() == {(3, 60)}


def test_notes_are_heard_during_a_drag(rig):
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    for i in range(400):
        r.clock.at(i * 0.005, lambda i=i: r.session.show(set_layer(set_part(t, 1, VOLUME, i % 90), 1, CUTOFF, i % 90)))
    r.clock.run(0.3)
    r.session.play(1, [60], 0.2)
    r.clock.run(0.05)
    assert r.sounding() == {(1, 60)}
    r.clock.run(0.3)
    assert r.sounding() == set()


def test_nonsense_notes(rig):
    r = rig()
    r.start()
    with pytest.raises(ValueError):
        r.session.play(16, [60], 1)
    r.session.play(0, [-1, 128, 60], 0.1, velocity=300)
    r.session.play(1, [61], -5, velocity=0)
    r.clock.run(0.5)
    assert sorted(m for _, m in r.notes() if m[0] & 0xF0 == 0x90) == [bytes([0x90, 60, 127]), bytes([0x91, 61, 1])]
    assert r.sounding() == set() and r.last.status is Status.IDLE


# the thread
def test_its_own_clock_can_tell_two_edits_apart(tmp_path):
    now, steps = Session(None, None, tmp_path, None).now, []
    for _ in range(5):
        a = now()
        while (b := now()) == a:
            pass
        steps.append(b - a)
    assert min(steps) < 0.002


def test_five_hundred_shows_return_at_once_and_the_last_wins(rig):
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    targets = [set_part(t, i % 8, VOLUME, i % 100) for i in range(500)] + [set_part(t, 7, VOLUME, 5)]
    holding, let = threading.Event(), threading.Event()
    r.before_send = lambda m: (holding.set(), let.wait(5))      # the worst moment: stuck half way a message
    r.session.show(targets[0])
    runner = threading.Thread(target=lambda: r.clock.run(3))
    runner.start()
    assert holding.wait(5)
    started = time.perf_counter()
    for target in targets:
        r.session.show(target)
    r.session.check()
    r.session.play(1, [60], 0.1)
    r.session.quiet()
    took = time.perf_counter() - started
    let.set()
    runner.join(10)
    assert took < 0.05
    r.reach(Status.IN_SYNC)
    assert r.holds(targets[-1]) and sum(m[5] == c.EDIT for _, m in r.sent if m[0] == 0xF0) <= 4


def test_reports_come_from_one_thread_and_a_callback_may_show_the_next_target(rig):
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    louder = set_part(t, 1, VOLUME, 20)
    keep = r.session.on_report

    def again(report):
        keep(report)
        if report.status is Status.IN_SYNC and not r.holds(louder):
            r.session.show(louder)

    r.session.on_report = again
    r.session.show(set_part(t, 1, VOLUME, 10))
    r.until(lambda: r.holds(louder))
    r.reach(Status.IN_SYNC)
    assert len(r.threads) == 1 and threading.current_thread() not in r.threads


@pytest.mark.parametrize("moment", ["connecting", "sending", "checking", "idle", "silent", "unplugged"])
def test_close_while_sending_returns_quickly(rig, moment):
    r, t = rig(), project(*PARTS)
    if moment == "connecting":
        r.session.start()
        r.clock.run(0.02)
    else:
        r.start().show(t)
        r.session.play(1, [60], 100)
        r.clock.run(0.03)
        if moment == "sending":
            r.session.show(project(*reversed(PARTS)))
            r.clock.run(1)
            assert r.last.status is Status.SENDING
        elif moment == "checking":
            r.before_send = lambda m: r.last.status is Status.CHECKING and r.session.close()     # from its own thread
            r.session.show(set_part(t, 1, VOLUME, 20))
            r.clock.let_go()
            r.session._thread.join(5)
            assert r.last.status is Status.CHECKING
        elif moment == "silent":
            r.sim.silent = True
            r.session.check()
            r.reach(Status.NO_ANSWER)
        elif moment == "unplugged":
            r.unplug()
            r.reach(Status.NO_ADAPTER)
    r.clock.let_go()
    started = time.perf_counter()
    r.session.close()
    assert time.perf_counter() - started < 0.5
    assert not r.alive() and not any(cable.live for cable in r.cables)
    assert moment == "unplugged" or r.sounding() == set()
    r.session.close()


def test_close_during_a_backup_that_got_stuck(rig):
    r, answers = rig(), []
    r.start()
    r.sim._send_everything = lambda: None
    r.session.timeout = 1.0
    r.session.backup(r.folder / "a.syx", lambda part: None, lambda *a: answers.append(a))
    r.clock.run(0.1)
    r.clock.let_go()
    started = time.perf_counter()
    r.session.close()
    assert time.perf_counter() - started < 0.5 and answers[0][0] is None and not (r.folder / "a.syx").exists()


def test_close_gives_up_on_a_driver_that_hangs(rig):
    r, let = rig(), threading.Event()
    r.start()
    r.before_send = lambda m: let.wait(5)
    r.session.show(project(*PARTS))
    r.clock.let_go()
    time.sleep(0.02)
    started = time.perf_counter()
    r.session.close(timeout=0.05)
    assert time.perf_counter() - started < 0.5
    let.set()


def test_close_before_start(tmp_path):
    Session(lambda: 1 / 0, lambda: True, tmp_path, lambda report: None).close()


def test_every_byte_is_in_the_log_and_moves_the_activity(rig):
    r = rig()
    assert r.session.activity == (0.0, 0.0)
    r.start().show(project(*PARTS))
    r.unplug()
    r.clock.run(1.1)
    r.plugged = True
    r.reach(Status.IN_SYNC)
    r.session.play(1, [60], 0.1)
    r.clock.run(0.5)
    lines = next((r.folder / "logs").glob("*.txt")).read_text().splitlines()
    out = [bytes.fromhex(line.split(" out ")[1]) for line in lines if " out " in line]
    asked = sum(m[0] == 0xF0 and m[5] in (c.ASK_EDIT_PROGRAM, c.ASK_EDIT_EFFECTS, c.ASK_MIX) for m in out)
    assert out == r.sim.received and sum(" in  " in line for line in lines) == asked > 30
    heard, sent = r.session.activity
    assert heard < sent == r.notes()[-1][0]


# everything at random
def anything(rng, t):
    """The next project: mostly a small change, now and then something wild."""
    part, roll = rng.randrange(16), rng.random()
    if roll < 0.35:
        f = rng.choice(c.LAYOUT["mix_channel"][2:])
        return set_part(t, part, f, rng.randint(0, f["max"]))
    if roll < 0.6 and t.programs[part]:
        for _ in range(rng.choice((1, 3, 40))):
            f = rng.choice(c.LAYOUT["sound"][1:])
            t = set_layer(t, part, f, rng.randint(0, f["max"]), rng.randrange(4))
        return t
    if roll < 0.75:
        return with_sound(t, part, rng.randrange(5), rng.randrange(128))
    if roll < 0.8:
        return with_program(t, part, None)
    if roll < 0.85:
        return t._replace(mix=c.put_name(t.mix, c.MIX_NAME_BIT, "".join(rng.choices("ABC def!", k=10))))
    if roll < 0.9:
        return t._replace(effects=rng.choice((None, rng.randbytes(65))))
    if roll < 0.94:
        return with_program(t, part, rng.randbytes(350))
    if roll < 0.97:
        return t._replace(mix=rng.randbytes(138))
    return project(*((rng.randrange(1, 5), rng.randrange(128)) for _ in range(rng.randrange(17))))


@pytest.mark.parametrize("seed", range(4))
def test_random_targets_always_end_in_sync(rig, seed):
    rng, r, t = random.Random(seed), rig(load_time=0.25), project(*PARTS)
    r.start()
    for _ in range(25):
        if rng.random() < 0.3:          # one thing goes wrong at a time, twice in a row it would say DIFFERS
            r.sim.mode = 0
        elif rng.random() < 0.3:
            r.sim.ignore_edits = 1
        for _ in range(rng.choice((1, 1, 5))):
            t = anything(rng, t)
            r.session.show(t)
            r.clock.run(rng.choice((0.01, 0.03, 0.2, 0.7)))
        r.show(t)


def test_no_message_ever_needs_the_override(rig):
    rng, r, t = random.Random(7), rig(), project(*PARTS)
    r.start()
    for _ in range(200):
        t = anything(rng, t)
        r.session.show(t)
        if rng.random() < 0.3:
            r.session.play(rng.randrange(16), rng.sample(range(128), 3), rng.random(), rng.randrange(1, 128))
        r.clock.run(rng.choice((0.01, 0.1, 1.5)))
    r.reach(Status.IN_SYNC)
    assert r.holds(t)
    for m in r.sim.received:
        check_safe(m)
    assert not any("went wrong" in x.text for x in r.reports)


def test_many_threads_at_full_speed(tmp_path):
    """The only test with real time in it, fifty times too fast, to look for races."""
    class Fast(Clock):
        now = staticmethod(lambda: time.perf_counter() * 50)
        sleep = staticmethod(lambda seconds: time.sleep(seconds / 50))

    r, t = Rig(tmp_path, clock=Fast()), project(*PARTS)
    r.session.start()
    final = set_part(t, 7, VOLUME, 1)

    def busy(seed):
        rng = random.Random(seed)
        for _ in range(60):
            r.session.show(anything(rng, t))
            r.session.play(rng.randrange(16), [rng.randrange(128)], 0.3)
            rng.random() < 0.1 and r.session.check()
            rng.random() < 0.05 and r.session.quiet()
            time.sleep(rng.random() / 500)

    threads = [threading.Thread(target=busy, args=(seed,)) for seed in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(10)
    r.session.show(final)
    end = time.monotonic() + 10
    while not (r.last.status is Status.IN_SYNC and r.holds(final) and not r.sounding()) and time.monotonic() < end:
        time.sleep(0.002)
    assert r.holds(final) and r.last.status is Status.IN_SYNC and r.sounding() == set()
    assert not any("went wrong" in x.text for x in r.reports)
    started = time.perf_counter()
    r.session.close()
    assert time.perf_counter() - started < 0.5 and not r.alive()


# found by a review

def test_whatever_goes_out_whole_brings_the_qs7_back_to_the_mix(rig):
    """The QS7 takes whole dumps in Program mode too, and reads them back right, but its keys play something else."""
    r, t = rig(), project(*PARTS, effects=bytes(range(65)))
    r.start().show(t)
    drums = with_program(t, 0, c.put(t.programs[0], c.SOUND_BITS[0] + 100, 5, 9))
    other = project(*PARTS[::-1], name="Another", effects=bytes(65))
    for new in (drums, drums._replace(effects=bytes(65)), other):
        r.sim.mode = 0
        r.show(new)
        assert r.sim.mode == 1
    r.clock.run(5)
    r.session.show(t)
    r.reach(Status.SENDING)
    r.reach(Status.IN_SYNC)
    assert r.commands().count(c.SELECT_MODE) == 1, "once for a whole project, not for every part"
    r.sent.clear()
    r.session.show(set_layer(set_part(t, 1, VOLUME, 20), 1, CUTOFF, 20))
    r.reach(Status.SENDING)
    r.reach(Status.IN_SYNC)
    assert c.SELECT_MODE not in r.commands(), "a fader needs none, and it might cut off what he plays"


def test_a_knob_that_was_still_moving_is_put_right_by_the_next_edit(rig):
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    real, held = r.sim._sysex, set_part(t, 4, VOLUME, 50)

    def turning(m):
        real(m)
        r.sim.mix = c.put(r.sim.mix, c.CHANNEL_BITS[3] + VOLUME["bit"], 7, 49)
    r.sim._sysex = turning
    r.session.show(held)
    r.reach(Status.DIFFERS)
    assert r.last.different == ("Part 4 Volume",) and "Send it again" in r.last.text
    r.sim._sysex = real
    r.sent.clear()
    r.clock.run(20)
    assert r.sent == [], "it does not go on trying by itself"
    r.show(set_part(held, 1, VOLUME, 30))


def test_a_note_whose_end_went_to_an_adapter_that_was_out_is_ended(rig):
    r = rig()
    r.start().show(project(*PARTS))
    r.session.play(1, [60], 0.5)
    r.clock.run(0.1)
    assert r.sounding() == {(1, 60)}
    real, r.sim.send = r.sim.send, lambda m: None       # a driver that says nothing about it
    r.clock.run(0.6)
    r.plugged = False
    r.reach(Status.NO_ADAPTER)
    r.sim.send, r.plugged = real, True
    r.reach(Status.IN_SYNC)
    assert r.sounding() == set()


def test_a_note_asked_for_while_it_connects_again_is_ended(rig):
    r = rig()
    r.start().unplug()
    r.reach(Status.NO_ADAPTER)

    def opening():
        r.session.play(1, [60], 0.5)
        return r.open()
    r.session.open_port, r.plugged = opening, True
    r.reach(Status.IDLE)
    r.clock.run(5)
    assert any(m[0] == 0x91 for _, m in r.notes()) and r.sounding() == set()


def picking(r, numbers):
    """Somebody presses other mixes on the QS7 while its second part is read."""
    numbers = iter(numbers)

    def pick(m):
        if m[0] == 0xF0 and m[5:7] == bytes([c.ASK_EDIT_PROGRAM, 2]) and (n := next(numbers, None)) is not None:
            r.sim.mix_number = n
            r.sim._load_mix()
    r.before_send = pick


def test_another_mix_picked_while_it_reads_does_not_end_as_half_and_half(rig):
    r, got = rig(), []
    r.start()
    picking(r, [7])
    r.session.fetch(lambda *a: got.append(a))
    r.until(lambda: got)
    assert got[0][1] == "" and r.holds(got[0][0]) and r.sim.mix_number == 7
    picking(r, range(20, 60))
    r.session.fetch(lambda *a: got.append(a))
    r.until(lambda: len(got) == 2)
    assert got[1][0] is None and "kept changing" in got[1][1]
    r.clock.run(3)
    assert len(r.cables) == 1 and r.last.status is Status.IDLE


def test_the_first_copy_is_of_one_mix_too(rig):
    r = rig()
    picking(r, [7])
    r.start()
    kept = c.split_syx(next((r.folder / "backups" / "before").glob("*.syx")).read_bytes())
    assert [c.data_of(m) for m in kept[2:]] == [r.sim.mix, *(r.sim.edit[i] for i in range(1, 17)), r.sim.effects[1]]


def test_put_back_says_what_is_left_to_do(rig):
    r, done = rig(), []
    r.start().show(project(*PARTS))
    r.session.put_back(lambda *a: done.append(a))
    r.until(lambda: done)
    r.reach(Status.IDLE)
    assert "press PROGRAM" in r.last.text


def test_a_glance_finds_out_that_the_qs7_was_switched_off_and_on(rig):
    """The program said "In sync" while the QS7 played its own mix."""
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    own = project(*PARTS[::-1], name="Its own")
    r.sent.clear()
    r.session.glance()
    r.clock.run(1)
    assert r.sent == [], "it was read a moment ago"
    r.clock.run(20)
    assert r.commands() == [c.ASK_MIX] and r.last.status is Status.IN_SYNC, "a look asked for too early is made later, once"
    r.sent.clear()
    r.session.glance()
    r.clock.run(20)
    assert r.commands() == [c.ASK_MIX] and r.last.status is Status.IN_SYNC
    r.sim.mix = own.mix
    r.clock.run(20)
    r.sent.clear()
    r.session.glance()
    r.reach(Status.DIFFERS)
    r.clock.run(5)
    assert r.commands() == [c.ASK_MIX] and "Press Send it again" in r.last.text, "it only looks, and sends nothing over it"
    r.session.check()
    r.reach(Status.IN_SYNC)
    assert r.holds(t)


def test_a_glance_at_a_qs7_that_is_off_says_so(rig):
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    r.clock.run(20)
    r.sim.silent = True
    r.session.glance()
    r.reach(Status.NO_ANSWER)
    r.sim.silent = False
    r.reach(Status.IN_SYNC)
    assert r.holds(t)


# he has something else on the QS7 and the program knows it

HIS = project(*PARTS[::-1], name="His mix")


def with_his_mix(r, t):
    """He picked another mix on the QS7, came back, and was told."""
    r.show(t)
    r.clock.run(20)
    r.sim.mix = HIS.mix
    r.session.glance()
    r.reach(Status.DIFFERS)
    r.sent.clear()
    return r.last


def changing(r):
    """Commands sent that change something in the QS7."""
    return [k for k in r.commands() if k not in (c.ASK_EDIT_PROGRAM, c.ASK_EDIT_EFFECTS, c.ASK_MIX, c.SELECT_MODE, c.ASK_ALL)]


def test_the_same_project_settled_again_is_nothing_new(rig):
    """Saving showed the project again, and that wiped out the mix he had on the QS7."""
    r, t = rig(), project(*PARTS)
    r.start()
    told = with_his_mix(r, t)
    r.session.settle(Target(bytes(t.mix), tuple(t.programs), t.effects))
    r.clock.run(5)
    assert changing(r) == [] and r.sim.mix == HIS.mix and r.last == told
    got = []
    r.session.fetch(lambda held, why: got.append(held))
    r.until(lambda: got)
    assert got[0].mix == HIS.mix
    r.session.show(set_part(t, 1, VOLUME, 33))
    r.clock.run(.02)
    r.reach(Status.IN_SYNC)
    assert r.holds(set_part(t, 1, VOLUME, 33)), "a real change still goes out"


@pytest.mark.parametrize("works", [True, False])
def test_after_a_backup_it_still_says_that_the_qs7_holds_something_else(rig, tmp_path, works):
    """It stayed on "Checking" for ever, without the button to send the project."""
    r, t = rig(), project(*PARTS)
    r.start()
    told = with_his_mix(r, t)
    ends, path = [], tmp_path / "backup.syx"
    if not works:
        path.write_bytes(b"there already")
    r.session.backup(path, lambda part: None, lambda *a: ends.append(a))
    r.saved(ends)
    r.clock.run(3)
    assert (ends[0][0] is not None) is works and r.last == told and r.sim.mix == HIS.mix


def test_a_loose_cable_does_not_send_the_project_over_his_mix(rig):
    r, t = rig(), project(*PARTS)
    r.start()
    told = with_his_mix(r, t)
    r.unplug()
    r.reach(Status.NO_ADAPTER)
    assert r.last.stays, "so the window does not promise to send it"
    r.plugged = True
    r.reach(Status.DIFFERS)
    r.clock.run(5)
    assert changing(r) == [] and r.sim.mix == HIS.mix and r.last == told
    r.unplug()
    r.reach(Status.NO_ADAPTER)
    r.session.show(set_part(t, 1, VOLUME, 33))
    r.until(lambda: not r.last.stays)
    r.plugged = True
    r.reach(Status.IN_SYNC)
    assert r.holds(set_part(t, 1, VOLUME, 33)), "but what he does meanwhile is sent"


def test_a_cable_back_with_the_projects_mix_on_the_qs7_goes_on_as_always(rig):
    r, t = rig(), project(*PARTS)
    r.start()
    with_his_mix(r, t)
    r.unplug()
    r.reach(Status.NO_ADAPTER)
    r.sim.mix, r.plugged = t.mix, True
    r.reach(Status.IN_SYNC)
    assert r.holds(t)


def test_start_from_the_qs7_that_fails_once_leaves_his_mix_alone(rig):
    r, t = rig(), project(*PARTS)
    r.start()
    with_his_mix(r, t)
    got, r.sim.silent = [], True
    r.session.fetch(lambda held, why: got.append(held))
    r.until(lambda: got)
    r.sim.silent = False
    r.reach(Status.DIFFERS)
    r.clock.run(5)
    assert got == [None] and r.sim.mix == HIS.mix


def test_the_qs7_brought_back_to_the_project_by_hand_is_found_in_sync(rig):
    """Reading it left the program on "Checking" when he had put the project's mix back himself."""
    r, t = rig(), project(*PARTS)
    r.start()
    with_his_mix(r, t)
    r.sim.mix, got = t.mix, []
    r.session.fetch(lambda held, why: got.append(held))
    r.until(lambda: got)
    r.reach(Status.IN_SYNC)


def test_he_comes_back_soon_after_his_last_change(rig):
    """The look was dropped, and the program went on saying "In sync"."""
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    r.clock.run(7)
    r.sim.mix = HIS.mix
    r.session.glance(1)             # back at the window: nearly at once
    r.clock.run(.5)
    assert r.last.status is Status.DIFFERS
    r.session.check()
    r.clock.run(.02)
    r.reach(Status.IN_SYNC)
    r.clock.run(2)
    r.sim.mix = HIS.mix
    r.session.glance()              # Space: not each time, but not forgotten either
    r.clock.run(3)
    assert r.last.status is Status.IN_SYNC
    r.clock.run(10)
    assert r.last.status is Status.DIFFERS and r.sim.mix == HIS.mix


def test_the_first_project_shown_while_the_qs7_is_read_waits_too(rig):
    """What was just read is not wiped out by a project that came up meanwhile."""
    r, t, got = rig(), project(*PARTS), []
    r.start()
    his = r.sim.mix
    r.before_send = lambda m: r.session.show(t) if m[5:6] == bytes([c.ASK_MIX]) and not r.session._target else None
    r.session.fetch(lambda held, why: got.append(held))
    r.until(lambda: got)
    r.clock.run(3)
    assert r.sim.mix == his and r.last.status is Status.DIFFERS and r.last.stays


# what the check of those fixes found

def test_a_qs7_that_stays_silent_for_a_while_does_not_get_the_project_over_his_mix(rig):
    """The first try to connect again failed, and with that the promise to wait was forgotten."""
    r, t = rig(), project(*PARTS)
    r.start()
    told = with_his_mix(r, t)
    r.unplug()
    r.reach(Status.NO_ADAPTER)
    r.plugged = r.sim.silent = True
    r.reach(Status.NO_ANSWER)
    r.clock.run(8)
    assert r.last.stays, "so the window does not promise to send it"
    r.sim.silent = False
    r.reach(Status.DIFFERS)
    r.clock.run(5)
    assert changing(r) == [] and r.sim.mix == HIS.mix and r.last == told


def test_a_backup_looks_before_it_sends_the_project_again(rig, tmp_path):
    """He had picked another mix on the QS7 and pressed Make a backup now, and the project went over it."""
    r, t, ends = rig(), project(*PARTS), []
    r.start().show(t)
    r.clock.run(20)
    r.sim.mix = HIS.mix
    r.sent.clear()
    r.session.backup(tmp_path / "backup.syx", lambda part: None, lambda *a: ends.append(a))
    r.saved(ends)
    r.reach(Status.DIFFERS)
    r.clock.run(5)
    assert ends[0][0] and changing(r) == [] and r.sim.mix == HIS.mix
    r.session.check()
    r.reach(Status.IN_SYNC)
    assert r.holds(t)


@pytest.mark.parametrize("sent", [True, False])
def test_the_name_of_yet_another_mix_he_picks_is_shown(rig, sent):
    """The display kept the name of the mix before, however often he came back."""
    r, t = rig(), project(*PARTS)
    r.start()
    told = with_his_mix(r, t) if sent else r.last
    r.sim.mix = c.put_name(HIS.mix, c.MIX_NAME_BIT, "The next")
    r.sent.clear()
    r.clock.run(20)
    r.session.glance()
    r.until(lambda: r.last.mix_name == "The next")
    r.clock.run(5)
    assert (r.last.status, r.last.text, r.last.different, r.last.stays) == (told.status, told.text, told.different, True)
    assert changing(r) == []


OTHER = [(1, 43), (2, 44)]


@pytest.mark.parametrize("noticed", [True, False])
def test_when_listening_ends_without_an_edit_his_mix_stays_and_the_project_is_what_goes_out_next(rig, noticed):
    """Catches: he tried a sound, picked a mix on the QS7 and saved. Later the sound he had tried went out, and the program said In sync."""
    r, tried, t = rig(), project(*PARTS), project(*OTHER, name="Mine")
    r.start()
    with_his_mix(r, tried) if noticed else (r.show(tried), r.clock.run(20), r.sent.clear())
    r.sim.mix = HIS.mix
    r.session.settle(t)
    r.reach(Status.DIFFERS)
    r.clock.run(5)
    assert changing(r) == [] and r.sim.mix == HIS.mix and r.last.stays
    r.sim.silent = True
    r.session.glance(0)
    r.reach(Status.NO_ANSWER)
    r.session.check()
    r.sim.silent = False
    r.reach(Status.IN_SYNC)
    assert r.holds(t)


def test_when_listening_ends_and_the_qs7_still_has_it_the_project_goes_out(rig):
    r, t = rig(), project(*OTHER, name="Mine")
    r.start().show(project(*PARTS))
    r.clock.run(20)
    r.session.settle(t)
    r.until(lambda: r.holds(t))
    r.reach(Status.IN_SYNC)


def test_what_was_tried_while_the_qs7_was_away_does_not_arrive_after_a_save(rig):
    r, t = rig(), project(*OTHER, name="Mine")
    r.start()
    with_his_mix(r, t)
    r.sim.silent = True
    r.session.glance(0)
    r.reach(Status.NO_ANSWER)
    r.session.show(project(*PARTS))
    r.session.settle(t)
    r.sim.silent = False
    r.reach(Status.IN_SYNC)
    assert r.holds(t)


def test_after_putting_the_qs7_back_a_save_sends_nothing(rig):
    r, done = rig(), []
    r.start().show(project(*PARTS))
    r.clock.run(20)
    r.session.put_back(lambda *a: done.append(a))
    r.until(lambda: done, 60)
    r.sent.clear()
    r.session.settle(project(*OTHER, name="Mine"))
    r.clock.run(5)
    assert changing(r) == [] and r.last.status is Status.IDLE


def test_showing_the_same_again_goes_over_his_mix(rig):
    """Trying the same sound once more sent nothing, and the test note played his mix."""
    r, t = rig(), project(*PARTS)
    r.start()
    with_his_mix(r, t)
    r.show(t)
    r.reach(Status.IN_SYNC)
    assert r.holds(t)


# found by checking it again

def finishing(r, seconds=30, **how):
    """finish() in a thread of its own, as the window waits for it. Set when it is over."""
    over = threading.Event()
    threading.Thread(target=lambda: (r.session.finish(seconds, **how), over.set()), daemon=True).start()
    return over


def alone(t, part=1):
    """As with Solo on one part."""
    for i in range(16):
        t = t if i == part else set_part(t, i, ENABLE, 0)
    return t


@pytest.mark.parametrize("how", ["saved", "shown", "the same shown over his mix"])
def test_finishing_waits_for_what_was_asked_for_just_before(rig, how):
    """He saved during a trial and closed: nothing of the project had gone out yet, and the sound he tried was all that stayed."""
    r, trial, t = rig(), project(*PARTS), project(*OTHER, name="Mine")
    r.start().show(trial)
    r.clock.run(20)
    if how == "saved":
        r.session.settle(t)
    elif how == "shown":
        r.session.show(t)
    else:
        r.sim.mix, t = HIS.mix, trial
        r.session.show(Target(*trial))
    over = finishing(r)
    assert not over.wait(.1), "nothing has arrived yet"
    r.clock.run(8)
    assert over.wait(5) and r.holds(t) and r.last.status is Status.IN_SYNC


@pytest.mark.parametrize("when", ["in sync", "his mix", "his mix, saved", "put back", "putting back", "still connecting",
                                  "a change during a backup"])
def test_finishing_does_not_wait_when_nothing_is_to_go_out(rig, when):
    """The window stands still meanwhile."""
    r, t, done = rig(), project(*PARTS), []
    if when == "still connecting":
        r.session.show(t)
        r.session.start()
        r.clock.run(.02)
        assert r.session._link and not r.session._before
    else:
        r.start()
        with_his_mix(r, t) if when.startswith("his mix") else r.show(t)
    if when == "his mix, saved":
        r.session.settle(project(*OTHER, name="Mine"))
        r.clock.run(1)
    if when.startswith("put"):
        r.session.put_back(lambda *a: done.append(a))
        r.until(lambda: done if when == "put back" else r.session._putting, 60)
    if when == "a change during a backup":
        r.sim._send_everything = lambda: None               # it goes on and on
        r.session.timeout = 1.0
        r.session.backup(r.folder / "a.syx", lambda part: None, lambda *a: done.append(a))
        r.until(lambda: r.last.text == "Making a backup.")
        r.session.show(set_part(t, 1, VOLUME, 33))
    assert finishing(r).wait(1)
    assert not when.startswith("his mix") or r.sim.mix == HIS.mix


def test_showing_the_same_again_goes_over_a_mix_that_nobody_had_noticed(rig):
    """He opened his project again to get it back. Nothing was sent, and the program said In sync over another mix."""
    r, t = rig(), project(*PARTS)
    r.start().show(t)
    r.clock.run(5)
    r.session.show(Target(*t))
    r.clock.run(3)
    assert r.commands() == [c.ASK_MIX] and r.last.status is Status.IN_SYNC, "one look is enough when it is still there"
    r.sim.mix = HIS.mix
    r.session.show(Target(*t))
    r.until(lambda: r.holds(t))
    r.reach(Status.IN_SYNC)


def test_showing_the_same_again_stops_putting_back(rig):
    """The newest wins. It was put back all the same, and what he had asked for was forgotten."""
    r, t, done = rig(), project(*PARTS), []
    r.start().show(t)
    r.session.put_back(lambda *a: done.append(a))
    r.until(lambda: r.session._putting)
    r.session.show(Target(*t))
    r.until(lambda: done)
    r.reach(Status.IN_SYNC)
    assert done[0][0] is None and r.holds(t)


@pytest.mark.parametrize("then", ["the same sound again", "another save"])
def test_what_comes_while_a_save_looks_at_the_qs7(rig, then):
    """The same sound tried again at that moment never went out, and the program said In sync over his mix for good."""
    r, trial, t, newest = rig(), project(*PARTS), project(*OTHER, name="Mine"), project(*OTHER, name="Newest")
    r.start().show(trial)
    r.clock.run(20)
    r.sim.mix = HIS.mix

    def meanwhile(message):
        if message[5:6] == bytes([c.ASK_MIX]):
            r.before_send = lambda m: None
            r.session.show(Target(*trial)) if then == "the same sound again" else r.session.settle(newest)
    r.before_send = meanwhile
    r.session.settle(t)
    r.clock.run(8)
    if then == "the same sound again":
        assert r.holds(trial) and r.last.status is Status.IN_SYNC, "it was asked for last"
        return
    assert changing(r) == [] and r.sim.mix == HIS.mix and r.last.status is Status.DIFFERS and r.last.stays
    r.session.check()
    r.reach(Status.IN_SYNC)
    assert r.holds(newest)


def test_a_mix_he_picks_during_a_backup_stays_also_right_after_a_change(rig, tmp_path):
    """A change that was sent and not read back yet, and the project went over his mix when the backup was done."""
    r, t, ends = rig(), project(*PARTS), []
    r.start().show(t)
    everything = r.sim._send_everything
    r.sim._send_everything = lambda: (everything(), setattr(r.sim, "mix", HIS.mix))
    r.session.settle(set_part(t, 1, VOLUME, 33))
    r.session.backup(tmp_path / "backup.syx", lambda part: None, lambda *a: ends.append(a))
    r.saved(ends)
    r.clock.run(5)
    assert ends[0][0] and r.sim.mix == HIS.mix and r.last.status is Status.DIFFERS


# found by checking the fixes, 25 December 2026

def test_after_a_backup_what_is_there_already_is_only_read(rig, tmp_path):
    """All of it went out again, first the mix, and that brings the stored sounds. Whoever closed the program then was left with those."""
    r, t, ends = rig(), project(*PARTS), []
    r.start().show(t)
    r.session.backup(tmp_path / "backup.syx", lambda part: None, lambda *a: ends.append(a))
    r.saved(ends)
    r.reach(Status.IN_SYNC)
    assert changing(r) == [] and r.commands().count(c.ASK_EDIT_PROGRAM) == len(PARTS)


@pytest.mark.parametrize("his", [False, True])
def test_a_change_during_a_backup_goes_out_when_it_is_done(rig, tmp_path, his):
    r, t, ends = rig(), project(*PARTS), []
    new, everything = set_layer(set_part(t, 1, VOLUME, 33), 2, CUTOFF, 99), r.sim._send_everything
    r.start().show(t)

    def meanwhile():
        everything()
        r.sim.mix = HIS.mix if his else r.sim.mix
        r.session.show(new)
    r.sim._send_everything = meanwhile
    r.session.backup(tmp_path / "backup.syx", lambda part: None, lambda *a: ends.append(a))
    r.saved(ends)
    r.reach(Status.IN_SYNC)
    assert r.holds(new) and (c.MIX in changing(r)) is his, "all of it only when he had another mix there"


@pytest.mark.parametrize("then", ["nothing else", "a change meanwhile"])
def test_a_backup_begins_with_all_of_it_there_also_when_program_was_pressed(rig, tmp_path, then):
    """The changes got lost in Program mode. That was seen, but the backup began all the same, with one part on."""
    r, t, held, ends = rig(), project(*PARTS), [], []
    newest, everything = set_part(t, 1, VOLUME, 33) if then == "a change meanwhile" else t, r.sim._send_everything
    r.start().show(alone(t))

    def meanwhile(message):
        if message[5:6] == bytes([c.MIX]) and newest is not t:
            r.before_send = lambda m: None
            r.session.show(newest)
    r.before_send = meanwhile
    r.sim._send_everything = lambda: (held.append(r.holds(newest)), everything())
    r.sim.mode = 0
    r.session.settle(t)
    r.session.backup(tmp_path / "backup.syx", lambda part: None, lambda *a: ends.append(a))
    r.saved(ends)
    assert held == [True] and ends[0][0]


def test_finishing_without_the_sounds_waits_until_the_right_parts_are_on(rig):
    """A large project was only just opened, so its sounds take seconds."""
    r, t = rig(), project(*PARTS)
    r.start()
    r.session.show(alone(t))
    r.clock.run(.3)
    r.session.show(t)
    over = finishing(r, sounds=False)
    assert not over.wait(.1), "one part is on"
    r.clock.run(1)
    assert over.wait(5) and r.sim.mix == t.mix and not r.holds(t)


def test_what_is_still_being_sent_needs_no_look(rig):
    """It goes over whatever he has there. Waiting for the look took as long as all of the sending."""
    r, t = rig(), project(*PARTS)
    r.start()
    r.session.show(t)
    r.clock.run(.3)
    assert r.session.still_has_it(1)

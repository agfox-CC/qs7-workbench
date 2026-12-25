import threading
import time
from types import SimpleNamespace

import pytest

from qs7 import codec as c
from qs7.link import Damaged, Link, LinkError, MidiPort, NoReply, RawLog, StoreRefused
from qs7.session import IN_USE


class Port:
    """The cable only: records what goes out, and the test decides what comes back."""

    def __init__(self, answer=None):
        self.sent, self.answer = [], answer

    def start(self, receive):
        self.receive = receive

    def send(self, message):
        self.sent.append(message)
        if self.answer:
            self.answer(self, message)

    def close(self):
        pass


PROGRAM, FX, MIX, GLB = bytes(350), bytes(65), bytes(138), bytes(range(1, 21))


def smuggled():
    """The right length for an edit buffer dump, but it ends early and a Global store follows."""
    outer, inner = c.dump(0x02, 0, PROGRAM), c.dump(0x0A, 0, GLB)
    return outer[:7] + b"\xF7" + inner + outer[8 + len(inner):]


REFUSED = {
    "store user program": c.dump(0x00, 0, PROGRAM),
    "store user effects": c.dump(0x06, 0, FX),
    "store global": c.dump(0x0A, 0, GLB),
    "store mix 0": c.dump(0x0E, 0, MIX),
    "store mix 99": c.dump(0x0E, 99, MIX),
    "mix number above the edit buffer": c.dump(0x0E, 101, MIX),
    "old mix format": c.sysex(0x04, 0, 1, 2),
    "erase flash": c.sysex(0x11, 0),
    "write flash": c.sysex(0x12, 0, 0),
    "unknown command": c.sysex(0x22),
    "edit buffer dump cut short": c.dump(0x02, 0, PROGRAM)[:-9] + b"\xF7",
    "edit buffer number out of range": c.dump(0x02, 17, PROGRAM),
    "effects buffer number out of range": c.dump(0x08, 2, FX),
    "effects buffer dump cut short": c.dump(0x08, 1, FX)[:-9] + b"\xF7",
    "another maker's message": bytes([0xF0, 0x41, 0x10, 0xF7]),
    "a store hidden behind a request": c.sysex(0x0B) + c.dump(0x00, 0, PROGRAM),
    "a store hidden behind a note": bytes([0x90, 60, 100]) + c.dump(0x0A, 0, GLB),
    "a store hidden inside an edit buffer dump": smuggled(),
    "an edit of a setting nobody knows": c.edit(2, 31, 31, 3, 1),
    "an edit in a mode there is not": c.edit(3, 0, 0, 0, 1),
    "a letter of a mix name that has only ten": c.edit(1, 6, 10, 0, 1),
    "a Global setting the program has no business with": c.edit_field(0, c.global_field("General MIDI"), 1),
    "no ending": c.sysex(0x0B)[:-1],
    "reset": b"\xFF",
    "nothing": b"",
}
ALLOWED = {
    "ask for a user program": c.sysex(0x01, 5), "ask for the edit buffer": c.sysex(0x03, 0),
    "ask for Global": c.sysex(0x0B), "ask for everything": c.sysex(0x0C), "select mode": c.sysex(0x0D, 1),
    "ask for a mix": c.sysex(0x0F, 100), "MIDI Program Select": c.edit(0, 0, 5, 0, 1), "Master Pitch": c.edit(0, 0, 0, 2, -4),
    "a letter of a mix name": c.edit(1, 6, 9, 0, 33),
    "program edit buffer": c.dump(0x02, 0, PROGRAM), "effects edit buffer": c.dump(0x08, 1, FX),
    "mix edit buffer": c.dump(0x0E, 100, MIX), "program change": bytes([0xC1, 5]), "bank select": bytes([0xB1, 0, 1]),
}


@pytest.mark.parametrize("what", REFUSED)
def test_anything_that_could_store_is_refused_and_never_reaches_the_cable(what):
    port = Port()
    with pytest.raises(StoreRefused):
        Link(port).send(REFUSED[what])
    assert port.sent == []


@pytest.mark.parametrize("what", ALLOWED)
def test_safe_messages_go_out_unchanged(what):
    port = Port()
    Link(port).send(ALLOWED[what])
    assert port.sent == [ALLOWED[what]]


def test_a_store_goes_out_only_with_the_explicit_override():
    port, message = Port(), c.dump(0x00, 3, PROGRAM)
    Link(port).send(message, allow_store=True)
    assert port.sent == [message]


def test_every_setting_of_a_mix_and_of_a_sound_can_be_edited():
    port = Port()
    link = Link(port)
    for mode, table in ((1, "mix_common"), (1, "mix_channel"), (2, "sound")):
        for f in c.LAYOUT[table]:
            link.send(c.edit_field(mode, f, f.get("max", 1), sound=3, channel=15))
    assert len(port.sent) == sum(len(c.LAYOUT[table]) for table in ("mix_common", "mix_channel", "sound"))


def test_another_global_setting_goes_out_only_when_that_is_said():
    """The QS7 keeps those when it is switched off, unlike everything else a single edit changes."""
    port = Port()
    for f in c.LAYOUT["global"]:
        Link(port).send(c.edit_field(0, f, 1), allow_global=True)
    assert len(port.sent) == len(c.LAYOUT["global"])
    with pytest.raises(StoreRefused):
        Link(port).send(c.edit(0, 31, 0, 0, 1), allow_global=True)


def test_a_port_that_will_not_open_is_explained_to_anybody():
    """It named a program only its maker has."""
    side = SimpleNamespace(get_ports=lambda: ["UM-ONE 0"], open_port=lambda at: 1 / 0)
    port = object.__new__(MidiPort)
    port.wanted = "UM-ONE"
    with pytest.raises(LinkError, match="web page that uses MIDI"):
        port._open(side, "in")
    assert "browser controller" not in IN_USE and "web page that uses MIDI" in IN_USE


def test_reply_is_matched_on_command_and_number():
    wrong, right = c.put_name(PROGRAM, 8, "Wrong"), c.put_name(PROGRAM, 8, "Right")

    def answer(port, _):
        port.receive(c.dump(0x00, 4, wrong))
        port.receive(c.dump(0x02, 5, wrong))
        port.receive(c.dump(0x00, 5, right))

    assert c.program_name(Link(Port(answer)).ask(c.sysex(0x01, 5), 0x00, 5)) == "Right"


def test_reply_arriving_on_the_midi_thread():
    def answer(port, _):
        threading.Timer(0.02, port.receive, [c.dump(0x0A, 0, GLB)]).start()

    assert Link(Port(answer)).ask(c.sysex(0x0B), 0x0A) == GLB


def test_damaged_reply_is_counted_and_asked_for_again():
    good = c.dump(0x0A, 0, GLB)

    def answer(port, _):
        port.receive(good if len(port.sent) > 1 else good[:-4] + b"\xF7")

    link = Link(Port(answer))
    started = time.perf_counter()
    assert link.ask(c.sysex(0x0B), 0x0A, timeout=5) == GLB
    assert (link.damaged, len(link.port.sent)) == (1, 2)
    assert time.perf_counter() - started < 1      # asked again at once, without sitting out the wait


def test_silence_is_reported_quickly():
    started = time.perf_counter()
    with pytest.raises(NoReply):
        Link(Port()).ask(c.sysex(0x0B), 0x0A, timeout=0.02)
    assert time.perf_counter() - started < 1


def test_late_reply_to_an_old_question_is_not_used_for_the_next_one():
    port = Port()
    link = Link(port)
    with pytest.raises(NoReply):
        link.ask(c.sysex(0x01, 1), 0x00, 1, timeout=0.01)
    port.answer = lambda p, m: (p.receive(c.dump(0x00, 1, c.put_name(PROGRAM, 8, "Late"))),
                                p.receive(c.dump(0x00, 2, c.put_name(PROGRAM, 8, "Mine"))))
    assert c.program_name(link.ask(c.sysex(0x01, 2), 0x00, 2)) == "Mine"


def test_playing_reaches_listeners_even_if_one_of_them_fails():
    port, heard = Port(), []
    link = Link(port)
    link.listeners += [lambda m: 1 / 0, heard.append]
    port.receive(bytes([0x91, 60, 100]))
    assert heard == [bytes([0x91, 60, 100])]


def test_raw_log_has_both_directions(tmp_path):
    link = Link(Port(lambda p, m: p.receive(c.dump(0x0A, 0, GLB))), RawLog(tmp_path))
    link.ask(c.sysex(0x0B), 0x0A)
    link.close()
    lines = next(tmp_path.iterdir()).read_text().splitlines()
    assert "out f0 00 00 0e 0e 0b f7" in lines[0] and " in  f0 00 00 0e 0e 0a" in lines[1]


def test_the_message_checked_is_the_message_sent():
    port, message = Port(), bytearray(c.sysex(0x0B))

    class Log:
        def write(self, direction, m):
            message[:] = c.dump(0x00, 0, PROGRAM)

    link = Link(port)
    link.log = Log()
    link.send(message)
    assert port.sent == [c.sysex(0x0B)]


def test_replies_that_keep_arriving_damaged_are_not_called_silence():
    link = Link(Port(lambda p, m: p.receive(c.dump(0x0A, 0, GLB)[:-4] + b"\xF7")))
    with pytest.raises(Damaged, match="damaged"):
        link.ask(c.sysex(0x0B), 0x0A, timeout=5)


def test_global_reply_is_not_confused_with_another_dump():
    def answer(port, _):
        port.receive(c.dump(0x02, 0, PROGRAM))
        port.receive(c.dump(0x0A, 0, GLB))

    assert Link(Port(answer)).ask(c.sysex(0x0B), 0x0A) == GLB


def test_every_command_and_size_only_the_known_safe_ones_pass():
    port = Port()
    link = Link(port)
    for op in range(0x80):
        for size in (7, 8, 9, 10, 11, 12, 31, 83, 166, 408):
            for number in (0, 1, 2, 16, 17, 99, 100, 101, 127):
                message = c.HEADER + bytes([op, number])[:size - 6] + bytes(max(size - 8, 0)) + b"\xF7"
                try:
                    link.send(message)
                except StoreRefused:
                    continue
                assert (op, size) in {(1, 8), (3, 8), (7, 8), (9, 8), (0x0B, 7), (0x0C, 7), (0x0D, 8), (0x0F, 8), (0x10, 11),
                                      (2, 408), (8, 83), (0x0E, 166)}
                assert op != 0x0E or number == 100
    assert port.sent


def test_a_log_that_cannot_be_written_does_not_stop_the_music(tmp_path):
    log = RawLog(tmp_path)

    class Full:
        closed = False

        def write(self, text):
            raise OSError(28, "No space left on device")

        def close(self):
            pass

    log._file.close()
    log._file = Full()
    port = Port(lambda p, m: p.receive(c.dump(0x0A, 0, GLB)))
    assert Link(port, log).ask(c.sysex(0x0B), 0x0A) == GLB
    assert log.failed

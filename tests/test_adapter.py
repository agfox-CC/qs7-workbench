"""Finding the MIDI adapter the QS7 is on, whatever its name is."""
import json

import pytest

from fake_ports import FakePorts
from qs7 import codec as c
from qs7.adapter import Remembered, search
from qs7.keyboard import Setup
from qs7.link import LinkError, find_port
from qs7.sim import SimPort

ASK = c.sysex(c.ASK_GLOBAL)


def look(ports, **options):
    return search(ports, wait=0.02, **options)


class Echo:
    """A virtual cable: everything sent comes back."""

    def start(self, receive):
        self.receive = receive

    def send(self, m):
        self.receive(m)


class Other:
    """A keyboard of another make: it talks, but not like this."""

    def start(self, receive):
        self.receive = receive

    def send(self, m):
        self.receive(bytes([0xF0, 0x41, 0x10, 0x00, 0xF7]))
        self.receive(bytes([0x90, 60, 100]))


# --- looking

def test_the_adapter_that_answers_is_taken_whatever_its_name():
    assert look(FakePorts.one(SimPort(), "UM-ONE")).adapter == ("UM-ONE 0", "UM-ONE 1")


def test_in_and_out_may_have_different_names():
    ports = FakePorts(["MIDISPORT 1x1 In 0"], ["MIDISPORT 1x1 Out 0"], {"MIDISPORT 1x1 Out 0": (SimPort(), "MIDISPORT 1x1 In 0")})
    assert look(ports).adapter == ("MIDISPORT 1x1 In 0", "MIDISPORT 1x1 Out 0")


def test_of_several_outputs_each_is_only_asked_for_its_settings():
    ports = FakePorts(["Small Keys 0", "loopMIDI Port 1", "Other Synth 2", "USB2.0-MIDI 3"],
                      ["loopMIDI Port 0", "Other Synth 1", "Speakers 2", "USB2.0-MIDI 3"],
                      {"loopMIDI Port 0": (Echo(), "loopMIDI Port 1"), "Other Synth 1": (Other(), "Other Synth 2"),
                       "USB2.0-MIDI 3": (SimPort(), "USB2.0-MIDI 3")})
    assert look(ports).adapter == ("USB2.0-MIDI 3", "USB2.0-MIDI 3")
    assert {m for _, m in ports.sent} == {ASK} and len(ports.sent) > 3
    assert not ports.listening                  # and every port is closed again


def test_windows_own_synth_is_never_opened():
    ports = FakePorts.one(SimPort())
    ports.busy = {"Microsoft GS Wavetable Synth 0"}
    found = look(ports)
    assert found.adapter and not found.busy and not any("Microsoft" in name for name, _ in ports.sent)


def test_nothing_plugged_in_is_told_from_a_silent_qs7():
    nothing = look(FakePorts([], ["Microsoft GS Wavetable Synth 0"]))
    assert nothing.adapter is None and nothing.there == ()
    silent = look(FakePorts.one(SimPort(silent=True)))
    assert silent.adapter is None and silent.there == ("UM-ONE",) and not silent.busy


def test_a_port_another_program_has_is_named():
    ports = FakePorts.one(SimPort())
    ports.busy = {"UM-ONE 1"}
    found = look(ports)
    assert found.adapter is None and found.busy == ("UM-ONE",)


def test_a_busy_port_does_not_stop_the_search_on_the_others():
    ports = FakePorts(["Drums 0", "UM-ONE 1"], ["Drums 0", "UM-ONE 1"], {"UM-ONE 1": (SimPort(), "UM-ONE 1")}, busy=["Drums 0"])
    assert look(ports).adapter == ("UM-ONE 1", "UM-ONE 1")


def test_a_midi_system_that_is_away_for_a_moment_counts_as_nothing_plugged_in():
    class Away(FakePorts):
        def names(self):
            raise RuntimeError("no MIDI")
    assert look(Away()).there == ()


def test_answers_that_arrive_damaged_are_said():
    class Bad(SimPort):
        def start(self, receive):
            super().start(lambda m: receive(m[:-4] + b"\xF7"))
    found = look(FakePorts.one(Bad()))
    assert found.adapter is None and found.damaged


def test_the_one_he_had_is_asked_first():
    ports = FakePorts(["A 0", "B 1"], ["A 0", "B 1"], {"A 0": (Other(), "A 0"), "B 1": (SimPort(), "B 1")})
    assert look(ports, first=("B 1", "B 1")).adapter and "A 0" not in {name for name, _ in ports.sent}


# --- names

def test_a_port_is_found_again_when_its_number_has_changed():
    assert find_port(("X", "UM-ONE 1")[1], ["Microsoft GS Wavetable Synth 0", "Small Keys 49 1", "UM-ONE 2"]) == 2
    assert find_port("UM-ONE 1", ["UM-ONE 0", "UM-ONE 1"]) == 1             # two of the same
    assert find_port("UM-ONE 1", ["Fake UM-ONE 1", "UM-ONE mk2 2"]) is None


# --- remembering it

def test_old_files_still_load_and_are_written_as_before(tmp_path):
    path = tmp_path / "config.json"
    path.write_text('{\n "channel": 2,\n "program_select": 1,\n "mix_select": 3\n}')
    before, setup = path.read_text(), Setup.load(path)
    assert setup == Setup() and setup.adapter is None
    setup.save(path)
    assert path.read_text() == before


def test_the_adapter_is_kept_with_the_channel(tmp_path):
    path = tmp_path / "config.json"
    Setup(1, 1, 2, ("UM-ONE 0", "UM-ONE 1")).save(path)
    assert Setup.load(path) == Setup(1, 1, 2, ("UM-ONE 0", "UM-ONE 1"))


@pytest.mark.parametrize("adapter", ["UM-ONE", ["one"], ["a", 3], {"in": "a"}, 7])
def test_a_spoiled_adapter_in_the_file_is_said(tmp_path, adapter):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"channel": 1, "adapter": adapter}))
    with pytest.raises(LinkError, match="cannot be read"):
        Setup.load(path)


def test_finding_the_channel_again_keeps_the_adapter(rig):
    qs7, _ = rig(setup=Setup(9, adapter=("a 0", "a 1")), listen=1)
    assert qs7.find_setup().adapter == ("a 0", "a 1")


# --- in the normal program

def config(folder, adapter=None):
    Setup(1, 1, 2, adapter).save(folder / "config.json")
    return folder / "config.json"


def test_without_a_name_on_file_it_is_the_one_called_usb_midi_and_nothing_is_searched(tmp_path):
    """As the program was before: his own copy has a config.json without an adapter in it."""
    ports = FakePorts(["USB MIDI Interface 0"], ["USB MIDI Interface 1"], {"USB MIDI Interface 1": (SimPort(), "USB MIDI Interface 0")})
    own = Remembered(config(tmp_path), ports)
    assert own.there()
    own.open().close()
    assert ports.opened == [("USB MIDI Interface 0", "USB MIDI Interface 1")]
    other = FakePorts.one(SimPort())
    assert not Remembered(config(tmp_path), other).there() and other.sent == []


def test_the_adapter_on_file_is_opened(tmp_path):
    ports = FakePorts(["UM-ONE 3"], ["UM-ONE 4"], {"UM-ONE 4": (SimPort(), "UM-ONE 3")})
    own = Remembered(config(tmp_path, ("UM-ONE 0", "UM-ONE 1")), ports)
    assert own.there() and ports.sent == []
    own.open()
    assert ports.opened == [("UM-ONE 3", "UM-ONE 4")]


def test_another_adapter_takes_its_place_and_is_remembered(tmp_path):
    path = config(tmp_path, ("UM-ONE 0", "UM-ONE 1"))
    own = Remembered(path, FakePorts.one(SimPort(), "mio"), wait=0.02)
    assert own.there()
    assert Setup.load(path) == Setup(1, 1, 2, ("mio 0", "mio 1"))


def test_without_any_file_it_is_searched(tmp_path):
    own = Remembered(tmp_path / "config.json", FakePorts.one(SimPort(), "mio"), wait=0.02)
    assert own.there() and Setup.load(tmp_path / "config.json").adapter == ("mio 0", "mio 1")


def test_a_search_that_finds_nothing_is_not_repeated_every_second(tmp_path):
    """Another program may want to open those ports meanwhile."""
    time, ports = [0.0], FakePorts.one(SimPort(silent=True), "mio")
    own = Remembered(config(tmp_path, ("UM-ONE 0", "UM-ONE 1")), ports, wait=0.02, now=lambda: time[0])
    counts = []
    for _ in range(60):
        assert not own.there()
        counts.append(len(ports.sent))
        time[0] += 1
    rounds = len(set(counts))
    assert 2 <= rounds <= 6
    ports.ins, ports.outs, ports.wires = ["new 0"], ["new 1"], {"new 1": (SimPort(), "new 0")}
    assert own.there()                          # something was plugged in, so it is looked at right away


def test_a_damaged_file_does_not_keep_the_program_from_starting(tmp_path):
    (tmp_path / "config.json").write_text("{")
    ports = FakePorts(["USB MIDI Interface 0"], ["USB MIDI Interface 1"], {"USB MIDI Interface 1": (SimPort(), "USB MIDI Interface 0")})
    assert Remembered(tmp_path / "config.json", ports).there()
    assert (tmp_path / "config.json").read_text() == "{"


def test_what_was_asked_is_in_the_log(tmp_path):
    Remembered(config(tmp_path, ("UM-ONE 0", "UM-ONE 1")), FakePorts.one(SimPort(), "mio"), wait=0.02).there()
    log = next((tmp_path / "logs").glob("midi-*.txt")).read_text()
    assert f"out {ASK.hex(' ')}" in log and "in  f0 00 00 0e 0e 0a" in log


# --- in the command line tools

@pytest.mark.parametrize("on_file, asked, opened", [
    (None, [], "USB MIDI"), (("UM-ONE 0", "UM-ONE 1"), [], ("UM-ONE 0", "UM-ONE 1")), (("UM-ONE 0", "UM-ONE 1"), ["--port", "mio"], "mio")])
def test_the_tools_use_the_adapter_on_file_unless_told_otherwise(tmp_path, monkeypatch, on_file, asked, opened):
    from qs7 import cli
    config(tmp_path, on_file)
    seen = []

    def port(name):
        seen.append(name)
        raise LinkError("only a test")
    monkeypatch.setattr(cli, "MidiPort", port)
    assert cli.main(["--home", str(tmp_path), *asked, "identify"]) == 2 and seen == [opened]

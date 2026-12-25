import argparse
import json

import pytest

from conftest import ROOT
from qs7 import cli


@pytest.fixture
def run(tmp_path, capsys):
    def go(*args):
        code = cli.main(["--sim", "--home", str(tmp_path), *args])
        return code, capsys.readouterr().out
    return go


@pytest.mark.skipif(not (ROOT / "library/factory-sounds.bin").exists(), reason="needs the sounds of a real QS7")
def test_the_catalog_needs_the_real_keyboard_and_real_sounds(run):
    code, out = run("catalog", "1/0")
    assert code == 2 and "simulated" in out
    code, out = run("catalog", "1/200")
    assert code == 2 and "1/200" in out


def test_the_catalog_in_a_copy_without_sounds_says_what_to_do(run, monkeypatch, tmp_path):
    """Somebody who had just got the program saw a page of Python."""
    monkeypatch.setattr(cli.c, "ROOT", tmp_path)
    code, out = run("catalog")
    assert code == 2 and "Start the QS7 Workbench and let it read them out of your QS7" in out


def test_the_audio_input_is_the_one_from_the_recordings_before(tmp_path):
    """So that it goes on after a restart without being told again, also when Windows has given it a number meanwhile."""
    assert cli.audio_input("Mixer", tmp_path) == "Mixer" and cli.audio_input(None, tmp_path) == ""
    for name, part in (("Line 1 + 2 (Box USB Audio)", "Box USB Audio"), ("Line 1 + 2 (2- Box USB Audio)", "Box USB Audio"), ("Line in", "Line in")):
        (tmp_path / "sounds.jsonl").write_text(json.dumps({"bank": 1, "number": 2, "input": name}) + "\n")
        assert cli.audio_input(None, tmp_path) == part


def test_identify_says_which_channel_and_that_it_is_simulated(run):
    code, out = run("identify")
    assert code == 0 and "SIMULATED" in out and "MIDI Program Select: On" in out


def test_switch_by_bank_and_number(run):
    code, out = run("switch", "prog", "1", "76")
    assert code == 0 and "Tenor Solo" in out and "matches" in out


def test_backup_writes_a_dated_file(run, tmp_path):
    code, out = run("backup")
    assert code == 0 and len(list((tmp_path / "backups").glob("SIMULATED-QS7-*.syx"))) == 1


def test_verify_programs_counts_matches_and_saves_a_report(run, tmp_path):
    code, out = run("verify", "programs", "--banks", "3", "--first", "10", "--last", "19")
    assert code == 0 and "10 of 10 match" in out
    report = next((tmp_path / "reports").iterdir())
    assert report.name.startswith("SIMULATED") and "SIMULATED" in report.read_text(encoding="utf-8")


def test_verify_edits_reports_each_setting(run):
    code, out = run("verify", "edits")
    assert code == 0 and out.count("PASS") == 28 and "FAIL" not in out


def test_verify_stops_early_when_the_keyboard_is_stuck(tmp_path, capsys):
    code = cli.main(["--sim", "--fault", "dead", "--home", str(tmp_path), "verify", "programs"])
    out = capsys.readouterr().out
    assert code == 1 and "Stuck on" in out and " of 5 match" in out


def test_simulated_mix_names_are_never_saved_as_real(run, tmp_path):
    code, out = run("verify", "mixes", "--banks", "1", "--last", "3")
    assert code == 0 and not (tmp_path / "reference").exists()


def test_simulated_find_does_not_touch_the_real_setup(run, tmp_path):
    (tmp_path / "config.json").write_text('{"channel": 5, "program_select": 1, "mix_select": 6}')
    code, out = run("find")
    assert code == 0 and json.loads((tmp_path / "config.json").read_text())["channel"] == 5
    assert json.loads((tmp_path / "SIMULATED-config.json").read_text())["channel"] == 2


def test_find_keeps_a_working_mix_setting_when_mixes_fail_once(tmp_path, capsys):
    (tmp_path / "config.json").write_text('{"channel": 2, "program_select": 1, "mix_select": 3}')
    (tmp_path / "SIMULATED-config.json").write_text('{"channel": 2, "program_select": 1, "mix_select": 3}')
    code = cli.main(["--sim", "--fault", "no-mixes", "--home", str(tmp_path), "find"])
    assert code == 1 and "Mixes did not switch" in capsys.readouterr().out
    assert json.loads((tmp_path / "SIMULATED-config.json").read_text())["mix_select"] == 3


def test_simulated_backup_is_labelled_even_with_a_given_name(run, tmp_path):
    code, _ = run("backup", str(tmp_path / "mine.syx"))
    assert code == 0 and [p.name for p in tmp_path.glob("*.syx")] == ["SIMULATED-mine.syx"]


@pytest.mark.parametrize("command, code", [(["find"], 0), (["backup"], 0), (["identify"], 0), (["switch", "prog", "1", "1"], 2)])
def test_damaged_config_does_not_block_the_command_that_repairs_it(run, tmp_path, command, code):
    (tmp_path / "SIMULATED-config.json").write_text("{")
    got, out = run(*command)
    assert got == code and "cannot be read" in out


def test_unwritable_place_gives_a_plain_message(run, tmp_path):
    (tmp_path / "file").write_text("")
    code, out = run("backup", str(tmp_path / "file" / "b.syx"))
    assert code == 2 and out.strip()


def as_if_real(home, banks, first, last):
    return argparse.Namespace(command="verify", what="mixes", banks=banks, first=first, last=last, record=False, sim=False, home=home)


def test_report_survives_a_damaged_names_file(rig, tmp_path):
    qs7, _ = rig()
    qs7.preset_mixes = {}
    (tmp_path / "reference").mkdir()
    (tmp_path / "reference/preset_mixes.json").write_text("{")
    with pytest.raises(ValueError):
        cli.run_verify(as_if_real(tmp_path, [1], 0, 3), qs7, print)
    assert "P1 Mix 03" in next((tmp_path / "reports").iterdir()).read_text(encoding="utf-8")


def test_mix_names_from_several_part_runs_add_up(rig, tmp_path):
    qs7, _ = rig()
    qs7.preset_mixes = {}
    for banks, first, last in (([1, 2], 0, 3), ([1], 4, 5)):
        assert cli.run_verify(as_if_real(tmp_path, banks, first, last), qs7, print) == 0
    names = json.loads((tmp_path / "reference/preset_mixes.json").read_text(encoding="utf-8"))
    assert names["Preset 1"][:7] == [f"P1 Mix {n:02}" for n in range(6)] + [None]
    assert names["Preset 2"][:5] == [f"P2 Mix {n:02}" for n in range(4)] + [None]


def test_mix_names_are_not_saved_when_the_keyboard_did_not_follow(rig, tmp_path):
    qs7, _ = rig(dead=True)
    qs7.preset_mixes = {}
    assert cli.run_verify(as_if_real(tmp_path, [1], 0, 9), qs7, print) == 1
    assert not (tmp_path / "reference").exists()


def test_key_reaches_the_keyboard_and_failure_sets_the_exit_code(run, tmp_path, capsys):
    code, out = run("switch", "prog", "1", "5", "--key", "-2")
    assert code == 0 and "Key -2" in out
    assert cli.main(["--sim", "--fault", "dead", "--home", str(tmp_path), "switch", "prog", "1", "5"]) == 1
    assert cli.main(["--sim", "--fault", "dead", "--home", str(tmp_path), "find"]) == 1


def test_silent_keyboard_gives_a_plain_message_not_a_traceback(tmp_path, capsys):
    code = cli.main(["--sim", "--fault", "silent", "--home", str(tmp_path), "identify"])
    assert code == 2 and "not answering" in capsys.readouterr().out

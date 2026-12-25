import json

import pytest

from qs7.setlist import Song, load, save


def test_round_trip_in_the_web_versions_format(tmp_path):
    songs = [Song("Faithfully", "prog", 1, 0, -1), Song("Jump", "mix", 0, 42)]
    save(tmp_path / "s.json", songs)
    assert json.loads((tmp_path / "s.json").read_text(encoding="utf-8"))[0] == {"t": "Faithfully", "k": "prog", "b": 1, "n": 0, "s": -1}
    assert load(tmp_path / "s.json") == songs


def test_import_pulls_odd_values_into_range(tmp_path):
    (tmp_path / "s.json").write_text('[{"t":"A","k":"mix","b":9,"n":127,"s":40},{"k":"x","n":"5"},{"t":"C","b":null,"n":"abc"}]')
    assert load(tmp_path / "s.json") == [Song("A", "mix", 4, 99, 12), Song("Song", "prog", 0, 5, 0), Song("C", "prog", 0, 0, 0)]


@pytest.mark.parametrize("text", ['{"t":"A"}', "not json", "[1, 2]", ""])
def test_a_file_that_is_not_a_set_list_is_refused(tmp_path, text):
    (tmp_path / "s.json").write_text(text)
    with pytest.raises(ValueError, match="set list"):
        load(tmp_path / "s.json")


def test_saving_keeps_the_previous_version(tmp_path):
    save(tmp_path / "s.json", [Song("Old")])
    save(tmp_path / "s.json", [Song("New")])
    assert load(tmp_path / "s.json")[0].title == "New"
    assert load(tmp_path / "s.json.bak")[0].title == "Old"

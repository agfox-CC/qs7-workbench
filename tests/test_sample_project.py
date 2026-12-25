"""The sample project House sketch, for everybody who has no copy of it: made from the preset sounds in the Library."""
import pytest

from conftest import ROOT
from qs7 import codec as c, practice, sample
from qs7.library import KINDS, Library
from qs7.project import Project


def keys(part):
    return part.get("Range/Low Limit"), part.get("Range/High Limit")


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    return practice.library(tmp_path_factory.mktemp("library"))


@pytest.fixture
def made(tmp_path, lib):
    path = tmp_path / "library" / "House sketch.qs7project"
    assert sample.write(path, lib)
    return Project.load(path)


def test_eight_parts_from_the_preset_banks_only(made, lib):
    parts = [p for p in made.now.parts if p]
    assert made.now.title == "House sketch" and len(parts) == 8 and made.now.parts[8:] == (None,) * 8
    assert all(p.bank in range(1, 5) and p.program == lib.get(p.bank, p.number).data for p in parts)


def test_it_is_a_split_with_layers_like_the_first_one(made):
    assert [KINDS[p.number // 10] for p in made.now.parts[:4]] == ["Drums/Perc", "Bass", "Piano", "Strings"]
    assert [keys(p) for p in made.now.parts[1:4]] == [(28, 59), (60, 103), (60, 103)]


def test_it_opens_without_changes_to_save(made):
    assert not made.dirty and not made.changes()


def test_one_that_is_there_stays_as_it_is(tmp_path, lib):
    path = tmp_path / "House sketch.qs7project"
    path.write_text("mine")
    assert not sample.write(path, lib) and path.read_text() == "mine"


def test_a_user_bank_is_not_needed(tmp_path, lib):
    presets = Library.of(tmp_path, [s.data for s in lib.sounds if s.bank])
    assert presets.get(0, 0) is None and sample.write(tmp_path / "a.qs7project", presets)


@pytest.mark.skipif(not (ROOT / "library/House sketch.qs7project").exists(), reason="the owner's sample is not here")
def test_it_differs_from_the_owners_only_in_the_two_user_sounds(made):
    own = Project.load(ROOT / "library/House sketch.qs7project")
    for i, (a, b) in enumerate(zip(own.now.parts[:8], made.now.parts[:8])):
        assert keys(a) == keys(b), i
        assert ((a.bank, a.number) == (b.bank, b.number)) == (a.bank != 0), i
        for key in ("Level/Volume", "Level/Pan", "Level/Effect Level", "Pitch/Octave"):
            assert a.get(key) == b.get(key)

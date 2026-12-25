import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


@pytest.fixture
def rig():
    """A simulated QS7 with a controller on it. rig(select=2, ...) sets how the simulated keyboard behaves."""
    from qs7.keyboard import QS7, Setup
    from qs7.link import Link
    from qs7.sim import SimPort
    made = []

    def build(setup=None, **options):
        sim = SimPort(**options)
        link = Link(sim)
        made.append(link)
        return QS7(link, setup or Setup(), sleep=lambda s: None), sim

    yield build
    for link in made:
        link.close()

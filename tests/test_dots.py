"""The numbered dots of the graphs: one for every layer, any of them to take hold of. Offscreen, no QS7."""
import pytest
from PySide6.QtCore import QPointF, QRectF

from workbench import graphs
from workbench.theme import theme

from test_widgets import app, crossed, drag, heard, near, picture, show, turn, usual_size  # noqa: F401 (two are fixtures)

ONE, TWO, THREE, FOUR = theme.layers
SIZES = [(722, 296), (400, 208)]
CUTOFFS = [(24, 99, 0, 60), (50, 50, 50, 50), (0, 0, 0, 0), (99, 99, 99, 99), (24, 27, 30, 21), (96, 99, 90, 93), (2, 0, 5, 9)]
SHAPES = [((0, 25, 43, 10), (0, 27, 51, 10), (0, 31, 61, 58), (0, 60, 20, 10)), ((0, 20, 50, 10),) * 4, ((0, 0, 99, 0),) * 4, ((0, 0, 0, 0),) * 4,
          ((99, 99, 0, 99),) * 4, ((0, 9, 30, 10), (0, 9, 60, 10), (0, 9, 31, 10), (0, 9, 0, 10)), ((99, 99, 99, 99), (0, 0, 0, 0), (50, 50, 50, 50), (0, 99, 1, 0))]


def around(spot, rems):
    return QRectF(spot.x() - rems * theme.rem, spot.y() - rems * theme.rem, 2 * rems * theme.rem, 2 * rems * theme.rem)


def apart(boxes):
    boxes = list(boxes)
    return not any(a.adjusted(1, 1, -1, -1).intersects(b) for i, a in enumerate(boxes) for b in boxes[i + 1:])


class Filter:
    """Stands in for the page: the four cutoffs, and which layer he is working on."""

    def __init__(self, cutoffs, active=1, size=(722, 296), listens=True):
        self.raw, self.active, self.graph = list(cutoffs), active, show(graphs.FilterGraph(), *size)
        self.graph.changed.connect(self.put)
        if listens:
            self.graph.picked.connect(self.pick)
        self.fill()

    def put(self, raw, gesture):
        self.raw[self.active] = raw
        self.fill()

    def pick(self, number):
        self.active = number - 1
        self.fill()

    def fill(self):
        n = self.active
        self.graph.set(self.raw[n], 40, theme.layers[n], f"Sound {n + 1}", n + 1,
                       tuple((i + 1, raw, theme.layers[i]) for i, raw in enumerate(self.raw) if i != n))


class Envelope:
    def __init__(self, shapes, active=1, size=(443, 296), listens=True, numbers=(1, 2, 3, 4)):
        self.raw, self.active, self.numbers = [list(s) for s in shapes], active, numbers
        self.graph = show(graphs.EnvelopeGraph(theme.layers[0]), *size)
        self.graph.changed.connect(self.put)
        if listens:
            self.graph.picked.connect(self.pick)
        self.fill()

    def put(self, name, raw, gesture):
        self.raw[self.active][("attack", "decay", "sustain", "release").index(name)] = raw
        self.fill()

    def pick(self, number):
        self.active = self.numbers.index(number)
        self.fill()

    def fill(self):
        self.graph.set_curves([(f"Sound {n}", theme.layers[n - 1], *raw) for n, raw in zip(self.numbers, self.raw)], self.active, self.numbers)


# the filter

@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("cutoffs", CUTOFFS)
def test_every_layer_has_a_dot_at_its_cutoff_and_none_hides_another(cutoffs, size):
    page = Filter(cutoffs, 1, size)
    graph, dots = page.graph, page.graph.dots()
    assert list(dots) == [1, 3, 4]
    for number, spot in dots.items():
        page_x = graph.plot().left() + graph.plot().width() * (cutoffs[number - 1] + 8) / 111
        assert spot.x() == pytest.approx(page_x, abs=1)             # left and right always tell the truth
        assert QRectF(graph.well()).contains(spot)
    assert apart([around(graph.spot(), 1.2), *(around(s, graphs.DOT) for s in dots.values())])


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("cutoffs", CUTOFFS)
def test_the_words_of_the_filter_stay_clear_of_the_dots(cutoffs, size):
    for active in range(4):
        page = Filter(cutoffs, active, size)
        words, dots = page.graph.labels(), [around(s, graphs.DOT) for s in page.graph.dots().values()]
        assert "cutoff" in words, active
        inside = {k: v for k, v in words.items() if k not in ("at", "bright", "dark")}
        assert not any(box.intersects(dot) for box in inside.values() for dot in dots), active
        image = picture(page.graph)
        assert not crossed(image, words["cutoff"], theme.layers), active


def test_a_dot_is_filled_with_its_layers_color():
    page = Filter((24, 99, 0, 60))
    image = picture(page.graph)
    for number, spot in page.graph.dots().items():
        side = image.pixelColor(round(spot.x() - theme.rem * graphs.DOT * .72), round(spot.y()))
        assert near(side, theme.layers[number - 1], 60), number


def test_taking_another_layers_dot_works_on_that_layer_and_moves_it_in_one_go():
    page = Filter((24, 99, 0, 60))
    said, unit = heard(page.graph), page.graph.plot().width() / 111
    start = page.graph.dots()[4] + QPointF(3, 2)
    drag(page.graph, start, start + QPointF(5 * unit, 30), start + QPointF(10 * unit, -20))
    assert page.active == 3 and page.raw == [24, 99, 0, 70]
    assert len({id(gesture) for _, gesture in said}) == 1


def test_a_click_on_a_dot_only_goes_to_that_layer():
    page = Filter((24, 99, 0, 60))
    said = heard(page.graph)
    drag(page.graph, page.graph.dots()[1])
    assert page.active == 0 and page.raw == [24, 99, 0, 60] and said == []


def test_nothing_moves_when_the_layer_cannot_be_chosen():
    page = Filter((24, 99, 0, 60), listens=False)
    start = page.graph.dots()[4]
    drag(page.graph, start, start + QPointF(60, 0))
    assert page.raw == [24, 99, 0, 60]


def test_the_wheel_over_another_dot_leaves_everything_alone():
    page = Filter((24, 99, 0, 60))
    turn(page.graph, 1, page.graph.dots()[4].toPoint())
    assert page.raw == [24, 99, 0, 60] and page.active == 1


# the envelopes

@pytest.mark.parametrize("size", [(443, 296), (330, 208)])
@pytest.mark.parametrize("shapes", SHAPES)
def test_every_layer_has_a_dot_on_its_envelope_and_none_hides_another(shapes, size):
    for active in range(4):
        page = Envelope(shapes, active, size)
        graph, dots = page.graph, page.graph.dots()
        assert list(dots) == [n for n in (1, 2, 3, 4) if n != active + 1]
        assert apart([around(graph.spot("decay"), graphs.BEND), *(around(s, graphs.DOT) for s in dots.values())]), active
        for number, spot in dots.items():
            assert graph.rect().toRectF().contains(around(spot, graphs.DOT)), (active, number)
        names = graph.labels().values()
        assert not any(n.intersects(around(s, graphs.DOT)) for n in names for s in dots.values()), active


@pytest.mark.parametrize("size", [(443, 296), (330, 208)])
def test_the_name_of_his_own_layer_is_never_under_its_points_or_its_line(size):
    shapes = [*(shape for shapes in SHAPES for shape in shapes), *((a, d, s, 10) for a in (0, 30, 99) for d in (0, 9, 25, 60) for s in (0, 12, 25, 40))]
    for shape in shapes:
        graph = Envelope((shape, (0, 27, 51, 10)), 0, size, numbers=(1, 2)).graph
        name, points = graph._name_at(), [around(graph.spot("decay"), graphs.BEND), around(graph.spot("attack"), .6), around(graph.spot("release"), .6)]
        assert not any(name.intersects(point) for point in points), shape
        assert QRectF(graph.well()).contains(name), shape
        assert not graphs.crosses(graph._corners(graph.curves[0]), name), shape


def test_the_name_of_his_own_layer_stays_in_its_corner_when_there_is_room():
    graph = Envelope(SHAPES[0], 0).graph
    assert graph._name_at().left() < graph.plot().left() + graph.plot().width() * .15 and graph._name_at().center().y() > graph._spot(0, 20).y()


def test_a_dot_sits_on_the_bend_when_there_is_room():
    page = Envelope(SHAPES[0])
    graph = page.graph
    assert (graph.dots()[4] - graph._corners(graph.curves[3])[2]).manhattanLength() < 2


def test_taking_another_envelopes_dot_works_on_that_layer_and_moves_its_bend():
    page = Envelope(SHAPES[0])
    said, unit, up = heard(page.graph), page.graph.unit(), page.graph.plot().height() / 108
    start = page.graph.dots()[4] + QPointF(2, 1)
    drag(page.graph, start, start + QPointF(5 * unit, 0), start + QPointF(10 * unit, -20 * up))
    assert page.active == 3 and page.raw[3] == [0, 70, 40, 10] and page.raw[1] == [0, 27, 51, 10]
    assert len({id(gesture) for *_, gesture in said}) == 1


def test_a_layer_that_is_off_has_no_dot_and_the_numbers_stay_right():
    page = Envelope(SHAPES[0][:2], 0, numbers=(2, 4))
    assert list(page.graph.dots()) == [4]
    drag(page.graph, page.graph.dots()[4])
    assert page.active == 1


def test_the_points_of_the_layer_he_works_on_come_first():
    page = Envelope(((0, 20, 50, 10),) * 4)
    spot = page.graph.spot("decay")
    drag(page.graph, spot, spot + QPointF(5 * page.graph.unit(), 0))
    assert page.active == 1 and page.raw[1][1] == 25


def test_without_numbers_the_graphs_have_no_dots():
    graph = show(graphs.EnvelopeGraph(ONE), 443, 296)
    graph.set_curves([("Sound 1", ONE, 0, 25, 43, 10), ("Sound 2", TWO, 0, 27, 51, 10)], 1)
    assert graph.dots() == {}
    other = show(graphs.FilterGraph(), 722, 296)
    other.set(24, 0, TWO, "Sound 2")
    assert other.dots() == {}


def test_dots_that_have_to_move_slide_along_their_held_part():
    page = Envelope(((0, 20, 50, 10),) * 4, 0)
    graph, dots = page.graph, page.graph.dots()
    peak, bend = graph.spot("attack"), graph.spot("decay")
    assert all(spot.x() > peak.x() + theme.rem for spot in dots.values())       # never on the attack line, where the keys go down
    assert sum(abs(spot.y() - bend.y()) < 1 for spot in dots.values()) >= 2


def test_the_big_number_stands_clear_of_the_other_layers_lines():
    """Where there is room over the lines, it is there and not in a gap cut into one."""
    for active, cutoffs in ((1, (99, 24, 0, 60)), (0, (10, 60, 30, 80)), (2, (99, 24, 0, 60))):
        graph = Filter(cutoffs, active).graph
        box = graph.labels()["cutoff"]
        for i, cutoff in enumerate(cutoffs):
            assert not graphs.crosses(graphs.cutoff_curve(graph.plot(), cutoff), box), (active, i)


def test_a_dot_nearer_than_the_attack_ring_wins(app):
    """In a small window a dot can lie on the attack ring, and pulling it then moved the wrong layer."""
    close = 0
    for a in range(20, 100, 13):
        for d in range(0, 40, 13):
            shapes = ((a, 30, 60, 50), (a - 5, d, 90, 50), (a, d, 80, 50), (a - 10, d, 99, 99))
            e = Envelope(shapes, active=0, size=(230, 120))
            for number, spot in e.graph.dots().items():
                ring = e.graph.spot("attack") - spot
                if (ring.x() ** 2 + ring.y() ** 2) ** .5 > theme.rem * 1.1 or around(e.graph.spot("decay"), .5).contains(spot):
                    continue
                close += 1
                before = [list(raw) for raw in e.raw]
                drag(e.graph, spot, spot + QPointF(0, 20))
                assert e.active == number - 1 and e.raw[0] == before[0], (a, d, number)
                break
    assert close >= 3, "nothing was tried"

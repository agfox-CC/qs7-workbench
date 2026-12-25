"""The Console look of every slider: that it is on, that it can be seen, and that the caps have room."""
import pytest
from PySide6.QtCore import QRectF

from bench_rig import app
from workbench.theme import theme
from workbench.widgets import Fader, Slider


@pytest.fixture(autouse=True)
def screen():
    app()
    theme.set_size(1920, 1080)
    yield
    theme.set_size(1920, 1080)


def shown(w, width, height=None):
    w.resize(width, height or w.sizeHint().height())
    return w.grab().toImage()


def light(image, x, y):
    return image.pixelColor(int(x), int(y)).lightness()


def ridges(levels):
    """How many dark lines there are: places clearly darker than what is on both sides of them."""
    count, high, falling = 0, levels[0], None
    for v in levels[1:]:
        if falling is None:
            high = max(high, v)
            if v < high - 35:
                falling = v
        else:
            falling = min(falling, v)
            if v > falling + 35:
                count, high, falling = count + 1, v, None
    return count


def test_console_is_the_look_in_use():
    assert theme.look == "console"


@pytest.mark.parametrize("size", ((1920, 1080), (1280, 720)))
def test_the_ridges_can_be_seen_on_a_fader(size):
    theme.set_size(*size)
    f = Fader(0, 99, 50)
    image, cap = shown(f, f.sizeHint().width(), theme.px(14)), f.cap()
    x = cap.left() + cap.width() * .3
    assert ridges([light(image, x, y) for y in range(int(cap.top()) + 1, int(cap.bottom()) - 1)]) >= (7 if size[0] == 1920 else 3)


@pytest.mark.parametrize("small", (False, True))
def test_the_ridges_can_be_seen_on_a_slider_too(small):
    s = Slider(0, 99, 50, small=small)
    image, cap = shown(s, 200), s.cap()
    y = cap.top() + cap.height() * .3
    assert ridges([light(image, x, y) for x in range(int(cap.left()) + 1, int(cap.right()) - 1)]) >= 3, "the line and a ridge on each side"


@pytest.mark.parametrize("size", ((1920, 1080), (1280, 720)))
@pytest.mark.parametrize("value", (0, 99, 120))
def test_a_cap_at_the_end_is_not_cut_off(size, value):
    theme.set_size(*size)
    f = Fader(0, 99, value)
    f.resize(f.sizeHint().width(), theme.px(14))
    assert QRectF(f.body()).contains(f.cap())
    for small in (False, True):
        s = Slider(0, 99, value, small=small)
        s.resize(theme.px(6), s.sizeHint().height())
        assert QRectF(s.rect()).contains(s.cap())


@pytest.mark.parametrize("size", ((1920, 1080), (1280, 720), (1180, 660)))
@pytest.mark.parametrize("small", (False, True))
def test_the_blue_level_is_as_bright_on_a_small_slider(size, small):
    theme.set_size(*size)
    s = Slider(0, 99, 70, small=small)
    image, x = shown(s, theme.px(6)), int(s.track()[0] + theme.px(1))
    best = max((image.pixelColor(x, y) for y in range(image.height())), key=lambda c: c.blue() - c.red())
    assert best.blue() >= theme.fill.blue() * .85 and best.blue() - best.red() > 100

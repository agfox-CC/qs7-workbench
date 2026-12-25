"""The parts he touches: where things are drawn, and what the mouse, the wheel and the keys do to them. No window is shown."""
import gc
import os
import pathlib
import re
import subprocess
import sys
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QFocusEvent, QFontMetricsF, QImage, QKeySequence, QMouseEvent, QPainter, QShortcut, QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget

from workbench import graphs, lcd, theme as looks, widgets as w
from workbench.theme import theme

LEFT, NONE, SHIFT = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ShiftModifier
SIZES = [(1920, 990), (1280, 720), (3840, 1529)]
KEY = Qt.Key


@pytest.fixture(scope="session")
def app():
    app = QApplication.instance() or QApplication([])
    looks.load_fonts()
    return app


@pytest.fixture(autouse=True)
def usual_size(app):
    theme.set_size(1920, 1080)
    yield
    for top in app.topLevelWidgets():
        top.close()
        top.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def show(part, width=None, height=None):
    """The part in a shown window of its own, on the panel color. Its size is what it asks for unless told."""
    holder = w.Panel("high")
    part.setParent(holder)
    part.holder = holder                                        # or it would be gone at once
    hint = part.sizeHint()
    part.setGeometry(20, 20, width or hint.width(), height or hint.height())
    holder.resize(part.width() + 40, part.height() + 40)
    holder.show()
    QApplication.processEvents()
    return part


def heard(part):
    """Everything the part says from now on."""
    said = []
    part.changed.connect(lambda *what: said.append(what))
    return said


def mouse(part, kind, at, held=LEFT, keys=NONE):
    kinds = {"press": QEvent.Type.MouseButtonPress, "move": QEvent.Type.MouseMove, "release": QEvent.Type.MouseButtonRelease,
             "double": QEvent.Type.MouseButtonDblClick}
    button = Qt.MouseButton.NoButton if kind == "move" else LEFT
    at = QPointF(at)
    QApplication.sendEvent(part, QMouseEvent(kinds[kind], at, QPointF(part.mapToGlobal(at)), button,
                                             Qt.MouseButton.NoButton if kind == "release" else held, keys))


def drag(part, start, *stops, keys=NONE):
    mouse(part, "press", start, keys=keys)
    for stop in stops:
        mouse(part, "move", stop, keys=keys)
    mouse(part, "release", stops[-1] if stops else start)


def turn(part, notches, at=None):
    at = QPointF(at or part.rect().center())
    QApplication.sendEvent(part, QWheelEvent(at, QPointF(part.mapToGlobal(at)), QPoint(), QPoint(0, round(notches * 120)),
                                             Qt.MouseButton.NoButton, NONE, Qt.ScrollPhase.NoScrollPhase, False))


def picture(part) -> QImage:
    """The part as it looks in its window, with what is behind it."""
    window = part.window()
    return window.grab(QRect(part.mapTo(window, QPoint()), part.size())).toImage()


def near(color, other, slack=12):
    return all(abs(a - b) <= slack for a, b in zip(QColor(color).getRgb()[:3], QColor(other).getRgb()[:3]))


def middle_of(image, color, along_x, at):
    """The middle of a run of one color, looking along one line of the picture."""
    size = image.width() if along_x else image.height()
    hits = [i for i in range(size) if near(image.pixelColor(*((i, at) if along_x else (at, i))), color)]
    assert hits, "that color is not on that line"
    return (hits[0] + hits[-1] + 1) / 2


def middle_of_cap(image, along_x, at):
    """Only the cap is this bright."""
    size = image.width() if along_x else image.height()
    white = [i for i in range(size) if image.pixelColor(*((i, at) if along_x else (at, i))).lightness() > 160]
    return (white[0] + white[-1] + 1) / 2


# --- sizes, fonts, finish

def test_one_rem_follows_the_window():
    theme.set_size(1920, 1080)
    assert theme.rem == 20 and theme.px(2.1) == 42 and theme.px(.01) == 1 and theme.px(0) == 0
    theme.set_size(1920, 990)
    assert theme.rem == pytest.approx(990 / 54)
    theme.set_size(1280, 720)
    assert theme.rem == pytest.approx(720 / 54)
    theme.set_size(1280, 1024)          # tall and narrow: the width decides
    assert theme.rem == pytest.approx(1280 / 96)


def test_parts_grow_with_the_window():
    button = show(w.Button("Undo", icon="undo"))
    before = button.sizeHint()
    theme.set_size(1280, 720)
    assert button.sizeHint().width() < before.width() and button.sizeHint().height() < before.height()


def test_the_six_weights_are_the_real_font(app):
    for weight in (400, 550, 600, 650, 700, 750):
        assert QFontMetricsF(theme.font(5, weight)).horizontalAdvance("House Bass") > 0
        assert theme.font(1, weight).family() == f"QS7 Sofia {weight}"
        assert theme.font(1, weight).exactMatch()


def test_figures_line_up_and_a_key_name_has_a_narrow_zero():
    def wide(text, **how):
        return QFontMetricsF(theme.font(5, 700, **how)).horizontalAdvance(text)
    assert wide("111", tabular=True) == pytest.approx(wide("888", tabular=True))
    assert wide("0", tabular=True, narrow_zero=True) < wide("0", tabular=True)


@pytest.mark.parametrize("base, light, soft", [("high", False, False), ("low", True, False), ("select", False, True), ("ground", False, False)])
def test_the_brushed_sheet_does_not_break_between_panels(base, light, soft):
    """Two panels side by side look the same as one: the texture belongs to the window."""
    def shot(*widths):
        holder = QWidget()
        holder.resize(300, 80)
        x = 0
        for width in widths:
            panel = w.Panel(base, light=light, soft=soft, parent=holder)
            panel.setGeometry(x, 0, width, 80)
            x += width
        holder.show()
        return picture(holder)
    assert shot(300) == shot(130, 170)


def test_the_finish_is_quick_the_second_time():
    fader = show(w.Fader(0, 99, 50), 113, 290)
    picture(fader)
    times = []
    for value in range(100):
        fader.set_value(value)
        start = time.perf_counter()
        fader.repaint()
        times.append(time.perf_counter() - start)
    assert sorted(times)[50] < .004


# --- sliders and faders: the picture tells the truth

@pytest.mark.parametrize("size", [(1920, 1080), *SIZES])
@pytest.mark.parametrize("value", [0, 5, 50, 98, 99])
def test_a_slider_cap_sits_at_its_value(size, value):
    theme.set_size(*size)
    slider = show(w.Slider(0, 99, value), 300)
    start, end = slider.inset, slider.width() - slider.inset
    assert middle_of_cap(picture(slider), True, slider.height() // 2) == pytest.approx(start + (end - start) * value / 99, abs=1)


@pytest.mark.parametrize("size", [(1920, 1080), *SIZES])
@pytest.mark.parametrize("value", [0, 1, 50, 99])
def test_a_fader_cap_sits_at_its_value(size, value):
    theme.set_size(*size)
    fader = show(w.Fader(0, 99, value), theme.px(5.6), theme.px(14))
    top, bottom = theme.rim + theme.px(1.3), fader.height() - theme.rim - theme.px(1.3)     # room for half a cap
    assert middle_of_cap(picture(fader), False, fader.width() // 2 - theme.px(.7)) == pytest.approx(bottom - (bottom - top) * value / 99, abs=1)


def test_a_number_above_the_top_shows_at_the_top_and_stays_what_it_is():
    fader = show(w.Fader(0, 99, 120), 113, 290)
    at_top = show(w.Fader(0, 99, 99), 113, 290)
    said = heard(fader)
    assert picture(fader) == picture(at_top)
    grip = fader.cap().center()
    drag(fader, grip, grip + QPointF(0, 1), grip)               # a shaky click is not a change
    turn(fader, 1)
    QTest.keyClick(fader, KEY.Key_End)
    assert fader.value == 120 and said == []
    turn(fader, -1)
    assert fader.value == 98


# --- dragging, like a console

@pytest.mark.parametrize("make, size, step", [
    (lambda: w.Fader(0, 99, 50), (113, 290), QPointF(0, -1)),
    (lambda: w.Slider(0, 99, 50), (300, None), QPointF(1, 0)),
    (lambda: w.Slider(0, 99, 50, small=True), (120, None), QPointF(1, 0))])
def test_dragging(make, size, step):
    part = show(make(), *size)
    said, ended = heard(part), []
    part.released.connect(lambda: ended.append(1))
    grip = part.cap().center() + step * 4                       # not the middle of the cap
    mouse(part, "press", grip)
    assert said == [] and part.value == 50                      # no jump
    for i in range(1, 41):
        mouse(part, "move", grip + step * i)
        assert abs(QPointF.dotProduct(part.cap().center() + step * 4 - (grip + step * i), step)) <= part.pixels_per_step() / 2 + 1
    assert part.value > 50 and ended == []
    mouse(part, "move", grip + step * 5000)
    assert part.value == 99
    mouse(part, "move", grip + step * 10)                       # back from far outside: under the mouse again
    assert abs(part.value - (50 + 10 / part.pixels_per_step())) <= 1
    mouse(part, "move", grip)
    assert part.value == 50
    mouse(part, "release", grip)
    assert ended == [1] and len({id(gesture) for _, gesture in said}) == 1 and said[0][1] is not None
    mouse(part, "move", grip + step * 30, held=Qt.MouseButton.NoButton)
    assert part.value == 50


def test_a_second_drag_is_a_second_gesture():
    fader = show(w.Fader(0, 99, 50), 113, 290)
    said = heard(fader)
    for _ in range(2):
        grip = fader.cap().center()
        drag(fader, grip, grip + QPointF(0, 20))
    assert len({id(gesture) for _, gesture in said}) == 2


def test_clicking_in_the_slot_moves_the_cap_there():
    fader = show(w.Fader(0, 99, 10), 113, 290)
    said = heard(fader)
    drag(fader, QPointF(fader.width() / 2, 100))
    assert fader.cap().center().y() == pytest.approx(100, abs=2) and len(said) == 1


def test_shift_is_fine_and_does_not_jump():
    fader = show(w.Fader(0, 99, 50), 113, 290)
    grip = fader.cap().center()
    mouse(fader, "press", grip)
    mouse(fader, "move", grip - QPointF(0, 50))
    rough = fader.value
    mouse(fader, "move", grip - QPointF(0, 50), keys=SHIFT)
    assert fader.value == rough
    mouse(fader, "move", grip - QPointF(0, 100), keys=SHIFT)
    assert 2 <= fader.value - rough <= 6 and rough - 50 > 15
    mouse(fader, "release", grip)


def test_only_the_left_button_drags():
    fader = show(w.Fader(0, 99, 50), 113, 290)
    QTest.mouseClick(fader, Qt.MouseButton.RightButton, NONE, QPoint(56, 40))
    assert fader.value == 50


def test_double_click_goes_home():
    pan = show(w.Slider(-3, 3, 2, bipolar=True, ticks=7), 300)
    spot = pan.cap().center()
    mouse(pan, "double", spot)
    mouse(pan, "release", spot)
    assert pan.value == 2                                       # no home set
    pan.home = 0
    said = heard(pan)
    drag(pan, QPointF(20, spot.y()))
    mouse(pan, "double", QPointF(20, spot.y()))
    mouse(pan, "release", QPointF(20, spot.y()))
    assert pan.value == 0 and said[0][1] is said[-1][1]         # both clicks are one undo step


@pytest.mark.parametrize("make", [lambda: w.Fader(0, 99, 50), lambda: w.Slider(0, 99, 50),
                                  lambda: w.NumberBox(50, str, int, 0, 99), lambda: w.Stepper(50, str, int, 0, 99)])
def test_wheel_and_keys(make):
    part = show(make(), 200, 200 if isinstance(part_kind := make(), w.Fader) else None)
    target = getattr(part, "box", part)
    turn(target, 1)
    assert part.value == 51
    turn(target, -3)
    assert part.value == 48
    for key, value in ((KEY.Key_Up, 49), (KEY.Key_PageUp, 59), (KEY.Key_Down, 58), (KEY.Key_PageDown, 48),
                       (KEY.Key_End, 99), (KEY.Key_Up, 99), (KEY.Key_Home, 0), (KEY.Key_PageDown, 0)):
        QTest.keyClick(target, key)
        assert part.value == value, key


def test_a_fine_wheel_adds_up():
    fader = show(w.Fader(0, 99, 50), 113, 290)
    for _ in range(8):
        turn(fader, .25)
    assert fader.value == 52


def test_wheel_steps_close_together_are_one_gesture():
    fader = show(w.Fader(0, 99, 50), 113, 290)
    said, ended = heard(fader), []
    fader.released.connect(lambda: ended.append(1))
    turn(fader, 1)
    QTest.keyClick(fader, KEY.Key_Up)
    assert said[0][1] is said[1][1] and ended == [] and fader.hand.quiet.interval() == 600
    fader.hand.quiet.timeout.emit()                             # 0.6 seconds later
    turn(fader, 1)
    assert ended == [1] and said[2][1] is not said[1][1]


def test_setting_a_value_is_silent():
    parts = [w.Fader(0, 99, 1), w.Slider(0, 99, 1), w.NumberBox(1, str, int, 0, 99), w.Stepper(1, str, int, 0, 99), w.Switch("Computer", True), w.Toggle("Solo", True)]
    for part in parts:
        show(part, 120, 200 if isinstance(part, w.Fader) else None)
        said = heard(part)
        part.set_value(0)
        assert said == [] and part.value == 0


def test_the_old_value_is_marked_in_amber():
    fader = show(w.Fader(0, 99, 20), 113, 290)
    amber = theme.changed
    column = fader.width() // 2 - theme.px(1)
    assert not any(near(picture(fader).pixelColor(column, y), amber) for y in range(fader.height()))
    fader.was = 74
    top, bottom = theme.rim + theme.px(1.3), fader.height() - theme.rim - theme.px(1.3)
    assert middle_of(picture(fader), amber, False, column) == pytest.approx(bottom - (bottom - top) * 74 / 99, abs=1)
    slider = show(w.Slider(0, 99, 20), 340)
    slider.was = 74
    start, end = slider.track()
    assert middle_of(picture(slider), amber, True, slider.height() // 2) == pytest.approx(start + (end - start) * 74 / 99, abs=1)


def test_an_empty_fader_has_no_cap_and_takes_no_mouse():
    fader = show(w.Fader(0, 99, 50), 113, 290)
    fader.setEnabled(False)
    image = picture(fader)
    assert not any(near(image.pixelColor(fader.width() // 2, y), theme.fill) for y in range(image.height()))
    drag(fader, QPointF(56, 100))
    assert fader.value == 50


# --- numbers he types

def signed(text):
    return int(text) + 12 if -12 <= int(text) <= 12 else None


@pytest.fixture
def box():
    return show(w.NumberBox(12, lambda raw: f"{raw - 12:+d}" if raw > 12 else str(raw - 12), signed, 0, 24), 100)


def write(box, text):
    box.setFocus()
    box.selectAll()
    QTest.keyClicks(box, text)


def test_typing_a_number(box):
    said = heard(box)
    write(box, "-5")
    assert said == [] and box.value == 12                       # nothing until Enter
    QTest.keyClick(box, KEY.Key_Return)
    assert box.value == 7 and [v for v, _ in said] == [7] and said[0][1] is not None and box.text() == "-5"


@pytest.mark.parametrize("nonsense", ["", "abc", "999", "-", "--", " ", "1.5", "-999", "\u00bd"])
def test_nonsense_changes_nothing(box, nonsense):
    said = heard(box)
    write(box, nonsense)
    if not nonsense:
        QTest.keyClick(box, KEY.Key_Delete)
    QTest.keyClick(box, KEY.Key_Return)
    assert said == [] and box.value == 12 and box.text() == "0"
    write(box, nonsense)
    turn(box, 1)
    QTest.keyClick(box, KEY.Key_Up)
    assert box.value == 14


def test_a_parser_that_gives_too_much_is_held_to_the_range():
    box = show(w.NumberBox(50, str, int, 0, 99), 100)
    write(box, "250")
    QTest.keyClick(box, KEY.Key_Return)
    assert box.value == 99


def test_escape_puts_the_text_back_and_leaving_keeps_it(box):
    write(box, "9")
    QTest.keyClick(box, KEY.Key_Escape)
    assert box.text() == "0" and box.value == 12
    write(box, "9")
    box.clearFocus()
    assert box.value == 21


def test_the_page_can_not_overwrite_what_he_is_typing(box):
    write(box, "1")
    box.set_value(3)
    assert box.text() == "1"
    QTest.keyClick(box, KEY.Key_Escape)
    assert box.text() == "-9"


def test_typing_the_top_corrects_a_number_above_it():
    box = show(w.NumberBox(120, str, int, 0, 99), 100)
    assert box.text() == "120"
    write(box, "120")
    QTest.keyClick(box, KEY.Key_Return)
    assert box.value == 99
    box.set_value(120)
    QTest.keyClick(box, KEY.Key_Return)                         # he typed nothing
    assert box.value == 120


def test_a_changed_number_is_amber_and_says_what_it_was(box):
    assert not near(picture(box).pixelColor(box.width() // 2, theme.rim + 4), theme.changed_high)
    box.was = 2
    assert near(picture(box).pixelColor(box.box_rect().left() + 4, box.height() // 2), theme.changed_high)
    assert box.toolTip() == "Was -10"
    box.was = None
    assert box.toolTip() == ""


def test_undo_goes_to_the_program_when_he_is_not_typing(box):
    box.setFocus()
    def undo_wanted():
        from PySide6.QtGui import QKeyEvent
        e = QKeyEvent(QEvent.Type.ShortcutOverride, KEY.Key_Z, Qt.KeyboardModifier.ControlModifier)
        e.ignore()
        QApplication.sendEvent(box, e)
        return not e.isAccepted()
    assert undo_wanted()
    QTest.keyClicks(box, "4")
    assert not undo_wanted()


def test_stepper_buttons_step_on_the_press_and_share_a_gesture():
    stepper = show(w.Stepper(5, str, int, 0, 7), 160)
    said = heard(stepper)
    QTest.mousePress(stepper.plus, LEFT)
    assert stepper.value == 6
    QTest.mouseRelease(stepper.plus, LEFT)
    for _ in range(3):
        QTest.mouseClick(stepper.plus, LEFT)
    assert stepper.value == 7 and [v for v, _ in said] == [6, 7] and said[0][1] is said[1][1]
    QTest.mouseClick(stepper.minus, LEFT)
    assert stepper.value == 6


# --- buttons and switches

@pytest.mark.parametrize("make", [lambda f: w.Button("Undo", icon="undo", on_click=f), lambda f: w.IconButton("trash", "Delete this version", on_click=f)])
def test_a_button_works_by_mouse_and_by_key(make):
    clicks = []
    button = show(make(lambda: clicks.append(1)))
    resting = picture(button)
    QTest.mousePress(button, LEFT)
    assert picture(button) != resting and clicks == []          # it goes down at once
    QTest.mouseRelease(button, LEFT)
    QTest.keyClick(button, KEY.Key_Space)
    QTest.keyClick(button, KEY.Key_Return)
    assert clicks == [1, 1, 1] and button.accessibleName()
    button.setEnabled(False)
    QTest.mouseClick(button, LEFT)
    assert len(clicks) == 3


@pytest.mark.parametrize("make", [lambda: w.Toggle("Solo"), lambda: w.Switch("QS7 keys", False)])
def test_a_switch_acts_on_the_press(make):
    switch = show(make())
    said = heard(switch)
    off = picture(switch)
    QTest.mousePress(switch, LEFT)
    assert switch.value == 1 and [v for v, _ in said] == [1]
    QTest.mouseRelease(switch, LEFT)
    assert switch.value == 1 and len(said) == 1 and picture(switch) != off
    QTest.keyClick(switch, KEY.Key_Space)
    QTest.keyClick(switch, KEY.Key_Return)
    assert [v for v, _ in said] == [1, 0, 1] and len({id(g) for _, g in said}) == 3
    switch.click()
    assert switch.value == 0


def test_tab_goes_through_everything_and_shows_where_it_is():
    holder = w.Panel("high")
    column = QVBoxLayout(holder)
    parts = [w.Button("Undo"), w.Slider(0, 99, 5), w.Fader(0, 99, 5), w.NumberBox(5, str, int, 0, 99),
             w.Stepper(5, str, int, 0, 99), w.Switch("Computer", True), w.Toggle("On", True), w.IconButton("grip", "Move part 1"),
             graphs.FilterGraph(), graphs.EnvelopeGraph(theme.layers[0]), w.List()]
    parts[-2].set_curves([("Sound 1", theme.layers[0], 0, 25, 43, 10)], 0)
    parts[-1].set_rows([w.Row("Dance X", number="040", key=1)])
    for part in parts:
        column.addWidget(part)
    holder.resize(500, 1500)
    holder.show()
    holder.activateWindow()
    QApplication.processEvents()
    parts[0].setFocus(Qt.FocusReason.MouseFocusReason)
    plain = picture(parts[0])
    QTest.keyClick(holder.focusWidget(), KEY.Key_Tab)
    for part in parts[1:]:
        target = getattr(part, "box", part)
        assert holder.focusWidget() is target, type(part).__name__
        ringed = picture(part)
        for _ in range(3 if isinstance(part, graphs.EnvelopeGraph) else 1):   # its three points come one by one
            QTest.keyClick(holder.focusWidget(), KEY.Key_Tab)
        if part is not parts[-1]:
            assert picture(part) != ringed, type(part).__name__
    parts[0].setFocus(Qt.FocusReason.TabFocusReason)
    edge = picture(parts[0]).pixelColor(parts[0].width() // 2, 0)
    assert picture(parts[0]) != plain and near(edge, theme.text, 40) and not near(edge, theme.select_edge, 40)


# --- words

@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("name", ["AAAAAAAAAA", "WWWWWWWWWW", "HousePiano"])
def test_a_label_never_runs_over(size, name):
    theme.set_size(*size)
    room = round(size[0] / 16 - theme.px(.7))                   # a name in a mixer strip
    label = show(w.Label(name, size=1.05, weight=750, spacing=-.026), room)
    image = picture(label.parentWidget())
    empty = picture(show(w.Label("", size=1.05), room).parentWidget())
    outside = [(x, y) for x in (*range(0, 19), *range(21 + room, image.width())) for y in range(image.height())]
    assert all(near(image.pixelColor(x, y), empty.pixelColor(x, y), 3) for x, y in outside)
    drawn, font = label.fitted()
    assert QFontMetricsF(font).horizontalAdvance(drawn) <= room
    assert (drawn == name) == (label.toolTip() == "")
    if name == "HousePiano":
        assert drawn == name


def test_a_true_minus_but_a_plain_hyphen_in_a_key_name():
    assert w.shown("-12") == "\u221212" and w.shown("0 to -12") == "0 to \u221212"
    assert w.shown("C-2 to C3") == "C-2 to C3" and w.shown("+1") == "+1"


@pytest.mark.parametrize("size", SIZES)
@pytest.mark.parametrize("width", [17.8, 26])
def test_the_changes_panel(size, width):
    theme.set_size(*size)
    undone, back = [], []
    panel = w.ChangesPanel("Changed since the last save")
    panel.put_back.connect(lambda: back.append(1))
    rows = [("Part 2 House Bass, Sound 2", "Filter cutoff", "0 to 24", lambda: undone.append("cutoff")),
            ("Part 16 WWWWWWWWWW, Sound 4", "Filter envelope release", "WWWWWWWWWW to AAAAAAAAAA", lambda: undone.append("sound"))]
    panel.set_rows(rows)
    show(panel, theme.px(width), theme.px(20))
    shown = [row for row in panel.rows if row.isVisible()]
    assert len(shown) == 2 and shown[0].undo.accessibleName() == "Undo Part 2 House Bass, Sound 2, Filter cutoff, 0 to 24"
    for row in shown:
        parts = [row.where, row.what, row.chip, row.undo]
        for i, one in enumerate(parts):
            assert row.rect().contains(one.geometry())
            for other in parts[i + 1:]:
                assert not one.geometry().adjusted(2, 2, -2, -2).intersects(other.geometry().adjusted(2, 2, -2, -2))
        QTest.mouseClick(row.undo, LEFT)
    QTest.mouseClick(panel.back, LEFT)
    assert undone == ["cutoff", "sound"] and back == [1]
    kept = panel.rows[0]
    panel.set_rows([(rows[0][0], rows[0][1], "0 to 25", rows[0][3])])
    assert panel.rows[0] is kept and kept.chip.text == "0 to 25"  # a drag does not rebuild the panel
    panel.set_rows([])
    assert not panel.back.isVisible()                           # no button that does nothing


@pytest.mark.parametrize("width", [18, 26])
def test_many_changes_scroll(width):
    panel = w.ChangesPanel("Changed since the last save")
    panel.set_rows([(f"Part {i}", "Volume", "0 to 1", lambda: None) for i in range(40)])
    show(panel, theme.px(width), theme.px(15))
    bar = panel.area.verticalScrollBar()
    assert bar.maximum() > 0
    assert panel.back.geometry().bottom() <= panel.height()
    thumb, undo = panel.bar.thumb(), panel.rows[0].undo
    clear = panel.bar.mapTo(panel, thumb.topLeft()).x() - undo.mapTo(panel, QPointF(undo.body().topRight())).x()
    assert clear >= 2 and panel.bar.mapTo(panel, thumb.topRight()).x() < panel.width() - theme.px(.15)     # beside Undo, inside the frame
    panel.rows[1].undo.setFocus(Qt.FocusReason.TabFocusReason)
    for _ in range(6):
        QTest.keyClick(QApplication.focusWidget(), KEY.Key_Tab)
    at = QApplication.focusWidget().mapTo(panel.area, QPoint())
    assert QApplication.focusWidget() is panel.rows[7].undo and 0 <= at.y() < panel.area.height()          # Tab brings the row into view


# --- the list

@pytest.fixture
def sounds():
    rows = [w.Row("User bank", heading=True), w.Row("Dance X", number="040", key="a", star=False),
            w.Row("House Bass", number="043", key="b", note="in use, part 2", star=True), w.Row("Preset 1 bank", heading=True),
            w.Row("BigUpright", number="040", key="c")]
    part = w.List(drag=lambda key: QMimeData())
    part.set_rows(rows)
    return show(part, 330, 400)


def middle_of_row(part, i):
    return part.visualRect(part.model().index(i, 0)).center()


def test_the_list_by_mouse(sounds):
    chosen, opened = [], []
    sounds.chosen.connect(chosen.append)
    sounds.opened.connect(opened.append)
    for i in (2, 2, 0):                                         # again hears it again, a heading is not a sound
        QTest.mouseClick(sounds.viewport(), LEFT, NONE, middle_of_row(sounds, i))
    assert chosen == ["b", "b"] and sounds.key == "b"
    for kind in ("press", "release", "double", "release"):
        mouse(sounds.viewport(), kind, middle_of_row(sounds, 1))
    assert opened == ["a"]


def test_the_list_by_key(sounds):
    chosen, opened = [], []
    sounds.chosen.connect(chosen.append)
    sounds.opened.connect(opened.append)
    sounds.select("b")
    assert chosen == []
    QTest.keyClick(sounds, KEY.Key_Down)                        # over the heading
    QTest.keyClick(sounds, KEY.Key_Up)
    QTest.keyClick(sounds, KEY.Key_Return)
    assert chosen == ["c", "b"] and opened == ["b"]
    QTest.keyClick(sounds, KEY.Key_Home)
    assert sounds.key == "a"
    QTest.keyClick(sounds, KEY.Key_End)
    assert sounds.key == "c"


def test_the_star(sounds):
    starred, chosen = [], []
    sounds.starred.connect(starred.append)
    sounds.chosen.connect(chosen.append)
    row = sounds.visualRect(sounds.model().index(1, 0))
    QTest.mouseClick(sounds.viewport(), LEFT, NONE, sounds.star_rect(row).center())
    assert starred == ["a"] and chosen == []
    sounds.select("b")
    QTest.keyClicks(sounds, "*")
    assert starred == ["a", "b"]


def test_letting_go_over_the_star_still_lets_go(sounds):
    sounds.drag = None
    sounds.setDragEnabled(False)
    star = sounds.star_rect(sounds.visualRect(sounds.model().index(1, 0))).center()
    drag(sounds.viewport(), middle_of_row(sounds, 1), star)
    assert sounds.state() == w.List.State.NoState


def test_the_mouse_over_a_row_only_lights_it(sounds):
    said = []
    sounds.chosen.connect(said.append)
    before = picture(sounds)
    mouse(sounds.viewport(), "move", middle_of_row(sounds, 1), held=Qt.MouseButton.NoButton)
    assert sounds.key is None and said == [] and picture(sounds) != before


def test_dragging_a_row_out(sounds, monkeypatch):
    carried = []
    sounds.drag = lambda key: carried.append(key) or QMimeData()
    monkeypatch.setattr(w.QDrag, "exec", lambda self, *a: carried.append(self.mimeData()))
    chosen = []
    sounds.chosen.connect(chosen.append)
    at = middle_of_row(sounds, 1)
    mouse(sounds.viewport(), "press", at)
    for i in range(1, 6):
        mouse(sounds.viewport(), "move", at + QPoint(i * 6, 0))
    mouse(sounds.viewport(), "release", at + QPoint(30, 0))
    assert carried[0] == "a" and isinstance(carried[1], QMimeData) and chosen == []


def test_new_rows_keep_the_place(sounds):
    sounds.select("b")
    sounds.set_rows([w.Row("New", key="n"), w.Row("House Bass", key="b")])
    assert sounds.key == "b"
    sounds.set_rows([w.Row("New", key="n")])
    assert sounds.key is None


# --- graphs

CURVES = [("Sound 1", theme.layers[0], 0, 25, 43, 10), ("Sound 2", theme.layers[1], 0, 27, 51, 10), ("Sound 3", theme.layers[2], 0, 31, 61, 58)]


def envelope(curves=CURVES, active=1):
    graph = graphs.EnvelopeGraph(theme.layers[1])
    graph.set_curves(curves, active)
    return show(graph, 443, 296)


@pytest.mark.parametrize("a, d, s, r", [(0, 0, 0, 0), (0, 27, 51, 10), (50, 50, 99, 60), (99, 99, 50, 99), (0, 0, 99, 0)])
def test_envelope_points_are_where_the_numbers_say(a, d, s, r):
    graph = envelope([("Sound 2", theme.layers[1], a, d, s, r)], 0)
    plot, unit = graph.plot(), graph.unit()
    zero = plot.left() + plot.width() * 8 / 168
    up, bottom = plot.height() / 108, plot.bottom()
    hold = graph.hold()
    for name, x, y in (("attack", a, 99), ("decay", a + d, s), ("release", hold + r, 0)):
        spot = graph.spot(name)
        assert (spot.x(), spot.y()) == (pytest.approx(zero + x * unit, abs=1), pytest.approx(bottom - y * up, abs=1))
        assert plot.left() <= spot.x() <= plot.right() + 1
    assert a + d <= hold
    image = picture(graph)                                      # and the ring is really drawn there
    spot = graph.spot("release")
    radius = theme.rem * .49
    assert near(image.pixelColor(round(spot.x() - .5), round(spot.y() + radius - .5)), theme.layers[1], 40)


def test_the_look_picture_scale():
    graph = envelope()
    assert graph.hold() == 100 and graph.unit() == pytest.approx(graph.plot().width() / 168)


def test_dragging_the_envelope():
    graph = envelope()
    said = heard(graph)
    unit, up = graph.unit(), graph.plot().height() / 108
    start = graph.spot("decay") + QPointF(3, 2)
    drag(graph, start, start + QPointF(5 * unit, 0), start + QPointF(10 * unit, -20 * up))
    assert graph.values("decay") == 37 and graph.values("sustain") == 71
    assert {name for name, _, _ in said} == {"decay", "sustain"} and len({id(g) for *_, g in said}) == 1
    start = graph.spot("attack")
    drag(graph, start, start + QPointF(12 * unit, 30))
    assert graph.values("attack") == 12 and graph.values("sustain") == 71
    start = graph.spot("release")
    drag(graph, start, start + QPointF(-500, 0))
    assert graph.values("release") == 0
    before = len(said)
    drag(graph, QPointF(graph.plot().right() - 5, graph.plot().top() + 5), QPointF(20, 20))
    assert len(said) == before                                  # nothing there to take hold of


def test_the_envelope_makes_room_for_long_times():
    graph = envelope()
    start = graph.spot("release")
    drag(graph, start, start + QPointF(400, 0))
    assert graph.values("release") > 60 and graph.spot("release").x() <= graph.plot().right()
    start = graph.spot("release")
    drag(graph, start, start + QPointF(400, 0))
    assert graph.values("release") == 99


def test_the_envelope_by_key_and_wheel():
    graph = envelope()
    said = heard(graph)
    graph.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(graph, KEY.Key_Right)
    QTest.keyClick(graph, KEY.Key_Tab)
    QTest.keyClick(graph, KEY.Key_Right)
    QTest.keyClick(graph, KEY.Key_Up)
    QTest.keyClick(graph, KEY.Key_PageDown)
    QTest.keyClick(graph, KEY.Key_Tab)
    QTest.keyClick(graph, KEY.Key_End)
    assert [graph.values(n) for n in ("attack", "decay", "sustain", "release")] == [1, 28, 42, 99]
    graph.set_curves(CURVES, 1)
    count = len(said)
    turn(graph, 2, graph.spot("release").toPoint())
    assert graph.values("release") == 12 and len(said) == count + 1


def test_envelope_labels_do_not_cover_each_other():
    same = [("Sound 1", theme.layers[0], 0, 9, 30, 10), ("Sound 2", theme.layers[1], 0, 9, 60, 10),
            ("Sound 3", theme.layers[2], 0, 9, 31, 10), ("Sound 4", theme.layers[3], 0, 9, 0, 10)]
    for curves in (same, [(n, c, a, d, 99, r) for n, c, a, d, _, r in same], [(n, c, a, d, 0, r) for n, c, a, d, _, r in same]):
        places = list(envelope(curves, 1).labels().values())
        assert len(places) == 3
        for i, one in enumerate(places):
            assert not any(one.intersects(other) for other in places[i + 1:])


def crossed(image, box, colors):
    """Whether a curve of one of these colors runs through the box."""
    part = image.copy(box.toAlignedRect() & image.rect()).convertToFormat(QImage.Format.Format_RGBA8888)
    seen, colors = bytes(part.constBits()), [color.getRgb()[:3] for color in colors]
    return any(all(abs(a - b) <= 24 for a, b in zip(dot, color)) for dot in {seen[i:i + 3] for i in range(0, len(seen), 4)} for color in colors)


@pytest.mark.parametrize("values", [((0, 25, 43, 10), (0, 27, 51, 10), (0, 31, 61, 58)), ((0, 44, 39, 15), (0, 58, 68, 15), (0, 36, 61, 15)),
                                    ((40, 70, 60, 99), (0, 25, 43, 10), (0, 0, 99, 0)), ((0, 30, 50, 10), (0, 30, 52, 10), (0, 30, 48, 10)),
                                    ((0, 20, 0, 5), (0, 40, 99, 30), (90, 99, 99, 99)), ((0, 50, 0, 5), (0, 40, 10, 30), (0, 60, 14, 9))])
def test_envelope_labels_keep_off_the_lines(values):
    for active in range(3):
        graph = envelope([(f"Sound {i + 1}", theme.layers[i], *v) for i, v in enumerate(values)], active)
        image, places = picture(graph), graph.labels()
        assert len(places) == 2
        for name, box in places.items():
            assert not crossed(image, box, theme.layers[:3]), (active, name)


@pytest.mark.parametrize("size", [(722, 296), (400, 208)])
def test_filter_words_keep_off_the_curve(size):
    graph = show(graphs.FilterGraph(), *size)
    for cutoff in (*range(0, 99, 7), 88, 99):
        for was in (None, 0, 40, 95):
            graph.set(cutoff, was, theme.layers[1], "Sound 2")
            places, image = graph.labels(), picture(graph)
            assert "cutoff" in places and (was in (None, cutoff) or "was" in places), (cutoff, was)
            assert not any(crossed(image, places[name], theme.layers[1:2]) for name in ("cutoff", "was") if name in places), (cutoff, was)


@pytest.mark.parametrize("cutoff", [0, 24, 50, 99])
def test_the_filter_point_is_where_the_number_says(cutoff):
    graph = show(graphs.FilterGraph(), 722, 296)
    graph.set(cutoff, None, theme.layers[1])
    plot = graph.plot()
    assert graph.spot().x() == pytest.approx(plot.left() + plot.width() * (cutoff + 8) / 111, abs=1)
    image, spot = picture(graph), graph.spot()
    rim = theme.rem * 1.1                                       # the ring round the point, seen above it
    assert near(image.pixelColor(round(spot.x() - .5), round(spot.y() - rim)), theme.layers[1], 40)


def test_dragging_the_filter():
    graph = show(graphs.FilterGraph(), 722, 296)
    graph.set(24, 0, theme.layers[1])
    said = heard(graph)
    start, unit = graph.spot() + QPointF(8, 5), graph.plot().width() / 111
    drag(graph, start)
    assert said == []
    drag(graph, start, start + QPointF(3 * unit, 40), start + QPointF(10 * unit, -90))
    assert graph.value == 34 and len({id(g) for _, g in said}) == 1
    drag(graph, start + QPointF(10 * unit, 0), start + QPointF(900, 0))
    assert graph.value == 99
    turn(graph, -1)
    QTest.keyClick(graph, KEY.Key_PageDown)
    assert graph.value == 88
    graph.set(120, 0, theme.layers[1])
    assert graph.value == 120 and graph.spot().x() <= graph.plot().right()


@pytest.mark.parametrize("cutoff, was", [(0, 99), (24, 0), (24, 27), (99, 95), (50, 50), (2, 0), (99, 120)])
def test_filter_words_do_not_cover_each_other(cutoff, was):
    graph = show(graphs.FilterGraph(), 722, 296)
    graph.set(cutoff, was, theme.layers[1])
    places = [r for r in graph.labels().values()]
    for i, one in enumerate(places):
        assert graph.rect().toRectF().contains(one)
        assert not any(one.intersects(other) for other in places[i + 1:])


@pytest.mark.parametrize("low, high, first, last", [(28, 59, 0, 32), (60, 127, 32, 76), (0, 127, 0, 76), (0, 10, 0, 0), (28, 28, 0, 1), (103, 103, 75, 76)])
def test_the_key_strip(low, high, first, last):
    strip = show(graphs.KeyStrip(low, high), 107)
    image, y = picture(strip), strip.height() // 2
    blue = [x for x in range(image.width()) if near(image.pixelColor(x, y), theme.fill, 6)]
    left, width = theme.rim, strip.width() - 2 * theme.rim
    if first == last:
        assert not blue
    else:
        assert blue[0] == pytest.approx(left + width * first / 76, abs=1.5)
        assert blue[-1] + 1 == pytest.approx(left + width * last / 76, abs=1.5)


def test_mini_curves_draw():
    small = show(graphs.MiniEnvelope(theme.layers[0]), 137, 68)
    empty = picture(small)
    small.set(0, 25, 43, 10)
    assert picture(small) != empty


# --- the display

def test_the_display_draws_what_it_knows_and_a_space_for_the_rest():
    glass = show(lcd.Lcd())
    def shot(a, b=""):
        glass.set_lines(a, b)
        return picture(glass)
    assert shot("MIX  User     00", "HouseSktch") != shot("MIX  User     01", "HouseSktch")
    assert shot("A\u00e9B") == shot("A B")
    assert shot("X" * 16) == shot("X" * 40)
    assert glass.accessibleName()


# --- icons and the whole lot

def test_every_icon_is_its_own():
    seen = set()
    for name in ("undo", "redo", "plus", "minus", "search", "grip", "check", "warning", "star", "star_off", "play", "stop",
                 "chevron", "swap", "close", "folder", "pencil", "trash"):
        image = QImage(24, 24, QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        w.IconPainter.paint(painter, name, image.rect(), theme.text)
        painter.end()
        seen.add(bytes(image.constBits()))
    assert len(seen) == 18
    with pytest.raises(KeyError):
        w.Button("What", icon="nothing like it")


def test_no_qs7_code_and_no_other_qt_parts():
    for path in pathlib.Path(w.__file__).parent.glob("*.py"):
        if path.stem in ("theme", "widgets", "graphs", "lcd", "gallery"):
            text = path.read_text(encoding="utf-8")
            assert not re.search(r"^\s*(from|import) qs7", text, re.M)
            assert set(re.findall(r"PySide6\.(\w+)", text)) <= {"QtCore", "QtGui", "QtWidgets"}


@pytest.mark.parametrize("scale", ["1", "2"])
def test_the_gallery_draws_itself(tmp_path, scale):
    out = tmp_path / "gallery.png"
    root = pathlib.Path(w.__file__).parent.parent
    done = subprocess.run([sys.executable, "-m", "workbench.gallery", str(out)], cwd=root, capture_output=True, text=True, timeout=60,
                          env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "QT_SCALE_FACTOR": scale})
    assert done.returncode == 0 and not done.stderr, done.stderr
    assert QImage(str(out)).width() == 1920 * int(scale)


@pytest.mark.parametrize("make", [lambda: graphs.EnvelopeGraph(theme.layers[0]), graphs.FilterGraph, lambda: w.Slider(0, 99, 5), lambda: w.Fader(0, 99, 5)])
def test_a_control_thrown_away_while_it_shows_goes_quietly(make, capfd):
    """Python empties the control first and Qt hides it after that. What it does when hidden must not trip over the emptiness."""
    for _ in range(3):
        holder = QWidget()
        part = make()
        part.setParent(holder)
        part.holder = holder                                    # a circle, so Python's cleaner takes them together
        holder.show()
        QApplication.processEvents()
        del part, holder
        gc.collect()
    assert "Error calling" not in capfd.readouterr().err


# what the pages need

class Listening(QWidget):
    """Stands for the window: Space plays the part, Esc stops listening."""

    def __init__(self):
        super().__init__()
        self.keys = []
        for sequence in ("Esc",):
            QShortcut(QKeySequence(sequence), self, lambda: self.keys.append("shortcut Esc"))

    def keyPressEvent(self, e):
        self.keys.append(e.key())


def in_window(*parts):
    window = Listening()
    box = QVBoxLayout(window)
    for part in parts:
        box.addWidget(part)
    window.show()
    window.activateWindow()
    QApplication.processEvents()
    return window


def test_space_in_a_number_is_for_the_window():
    box = w.NumberBox(40, str, int, 0, 99)
    window = in_window(box)
    box.setFocus()
    QTest.keyClick(box, KEY.Key_Space)
    assert window.keys == [KEY.Key_Space] and box.text() == "40" and not box.isModified()


def test_space_plays_the_number_he_has_just_typed():
    """The note was played with the old value while the box showed the new one."""
    box = w.NumberBox(40, str, int, 0, 99)
    window, said = in_window(box), heard(box)
    box.setFocus()
    box.selectAll()
    QTest.keyClicks(box, "45")
    QTest.keyClick(box, KEY.Key_Space)
    assert [value for value, _ in said] == [45] and window.keys == [KEY.Key_Space] and box.text() == "45"


def test_esc_in_a_half_typed_number_puts_the_old_one_back():
    box = w.NumberBox(40, str, int, 0, 99)
    window, said = in_window(box), heard(box)
    box.setFocus()
    box.selectAll()
    QTest.keyClicks(box, "77")
    QTest.keyClick(box, KEY.Key_Escape)
    assert box.text() == "40" and box.value == 40 and said == [] and window.keys == []
    QTest.keyClick(box, KEY.Key_Escape)
    assert window.keys == ["shortcut Esc"], "the second one is for the window"


@pytest.mark.parametrize("make", [lambda: w.Button("Undo"), lambda: w.Toggle("Solo"), lambda: w.Switch("On")])
def test_after_a_click_space_still_plays_the_part(make):
    part, box = make(), w.NumberBox(40, str, int, 0, 99)
    window = in_window(box, part)
    box.setFocus()
    QTest.mouseClick(part, LEFT, pos=part.rect().center())
    assert not part.hasFocus()
    QTest.keyClick(window.focusWidget() or window, KEY.Key_Space)
    assert window.keys == [KEY.Key_Space]
    QTest.keyClick(box, KEY.Key_Tab)
    assert part.hasFocus(), "by Tab he still gets there"


def test_a_press_under_the_fader_does_not_pull_it_to_nothing():
    fader = show(w.Fader(0, 99, 70), height=300)
    said = heard(fader)
    for y in (0, 1, fader.height() - 2, fader.height() - 1):
        drag(fader, QPoint(fader.width() // 2, y))
    for x in (0, fader.width() - 1):
        drag(fader, QPoint(x, fader.height() // 2))
    assert said == [] and fader.value == 70
    drag(fader, QPoint(fader.width() // 2, fader.body().bottom() - 2))
    assert fader.value == 0


def test_the_undo_buttons_come_one_after_the_other_by_tab():
    panel, last = w.ChangesPanel("Changed"), w.Button("After")
    panel.set_rows([("Part 1", "Volume", "1 to 2", lambda: None)])
    window = in_window(panel, last)
    panel.set_rows([(f"Part {i}", "Volume", "1 to 2", lambda: None) for i in range(1, 5)])
    panel.rows[0].undo.setFocus()
    seen = []
    for _ in range(5):
        seen.append(window.focusWidget())
        QTest.keyClick(window.focusWidget(), KEY.Key_Tab)
    assert seen == [*(row.undo for row in panel.rows[:4]), panel.back] and window.focusWidget() is last


def test_a_list_given_the_same_rows_does_not_start_over():
    rows = w.List()
    rows.set_rows([w.Row(1, "One"), w.Row(2, "Two")])
    resets = []
    rows.model().modelReset.connect(lambda: resets.append(1))
    rows.set_rows([w.Row(1, "One"), w.Row(2, "Two")])
    assert resets == []


def test_every_click_in_a_number_is_ready_to_type_over_it():
    """After Enter the box still had the keys, and the next click put the cursor between the digits: 88 became 418."""
    box = w.NumberBox(40, str, int, 0, 99)
    in_window(box)
    said = heard(box)
    for typed in ("41", "52", "63"):
        QTest.mouseClick(box, LEFT, pos=box.rect().center())
        QTest.keyClicks(box, typed)
        QTest.keyClick(box, KEY.Key_Return)
    assert [value for value, _ in said] == [41, 52, 63]
    QTest.mouseClick(box, LEFT, pos=box.rect().center())
    QTest.keyClicks(box, "7")
    QTest.mouseClick(box, LEFT, pos=box.rect().center())        # in the middle of typing a click only moves the cursor
    assert not box.hasSelectedText()


def test_the_list_lights_the_sound_that_is_chosen(sounds):
    """A right click, or a press that slipped off onto another row, lit a sound that was never chosen."""
    chosen = []
    sounds.chosen.connect(chosen.append)
    sounds.select("b")
    view = sounds.viewport()
    QTest.mouseClick(view, Qt.MouseButton.RightButton, NONE, middle_of_row(sounds, 1))
    assert sounds.key == "b"
    sounds.setDragEnabled(False)
    QTest.mousePress(view, LEFT, NONE, middle_of_row(sounds, 1))
    QTest.mouseRelease(view, LEFT, NONE, middle_of_row(sounds, 4))
    assert sounds.key == "b" and chosen == []
    QTest.mouseClick(view, LEFT, NONE, middle_of_row(sounds, 1))
    assert sounds.key == "a" and chosen == ["a"]


@pytest.mark.parametrize("taken", [False, True])
def test_a_sound_he_carried_away_and_let_go_does_not_stay_lit(sounds, monkeypatch, taken):
    sounds.select("b")
    monkeypatch.setattr("workbench.widgets.QDrag.exec", lambda self, *a: Qt.DropAction.CopyAction if taken else Qt.DropAction.IgnoreAction)
    drag(sounds.viewport(), middle_of_row(sounds, 1), middle_of_row(sounds, 1) + QPoint(60, 30))
    assert sounds.key == ("a" if taken else "b")


def test_a_list_he_slides_over_stays_on_the_row_it_chose(sounds):
    """The row went back to the old one while the page worked on the one he slid to."""
    sounds.drag = None
    sounds.setDragEnabled(False)
    chosen = []
    sounds.chosen.connect(chosen.append)
    sounds.select("a")
    foot = sounds.visualRect(sounds.model().index(1, 0)).bottomLeft() + QPoint(60, 0)
    drag(sounds.viewport(), foot, foot + QPoint(0, 3))
    assert chosen and sounds.key == chosen[-1]


def test_a_shaky_click_on_a_star_only_changes_the_star(sounds):
    starred, chosen = [], []
    sounds.starred.connect(starred.append)
    sounds.chosen.connect(chosen.append)
    star = sounds.star_rect(sounds.visualRect(sounds.model().index(1, 0))).center()
    drag(sounds.viewport(), star, star + QPoint(1, 0))
    assert starred == ["a"] and chosen == [] and sounds.key is None


class _OwnSlider(w.Leaves, w.Slider):
    pass


class _OwnBox(w.LeavesBox, w.NumberBox):
    pass


@pytest.mark.parametrize("away", [None, 3])
def test_a_shaky_click_keeps_the_sounds_own(away):
    slider = _OwnSlider(0, 99, 100)
    slider.away = away
    show(slider, 300)
    said, at = heard(slider), slider.cap().center().toPoint()
    drag(slider, at, at + QPoint(1, 0), at)
    assert said == [] and slider.value == 100
    drag(slider, at, at + QPoint(-40 if away is None else 40, 0))
    assert said and slider.value != 100


def test_a_number_typed_over_own_is_taken_before_the_step():
    box = _OwnBox(100, lambda raw: "own" if raw == 100 else str(raw), int, 0, 99)
    in_window(box)
    said = heard(box)
    QTest.mouseClick(box, LEFT, pos=box.rect().center())
    QTest.keyClicks(box, "40")
    turn(box, -1)
    assert [value for value, _ in said] == [40, 39] and box.text() == "39"


def test_a_number_box_keeps_its_own_tip(box):
    box.setToolTip("Type own")
    assert box.toolTip() == "Type own"
    box.was = 2
    assert box.toolTip() == "Was -10\nType own"
    box.was = None
    box.set_value(5)
    assert box.toolTip() == "Type own"


@pytest.mark.parametrize("reason", [Qt.FocusReason.PopupFocusReason, Qt.FocusReason.ActiveWindowFocusReason])
def test_a_number_is_typed_over_also_after_a_list_was_open(reason):
    box = w.NumberBox(60, str, int, 0, 99)
    in_window(box)
    QTest.mouseClick(box, LEFT, pos=box.rect().center())
    for kind in (QEvent.Type.FocusOut, QEvent.Type.FocusIn):
        QApplication.sendEvent(box, QFocusEvent(kind, reason))
    QTest.keyClicks(box, "45")
    QTest.keyClick(box, KEY.Key_Return)
    assert box.value == 45


@pytest.mark.parametrize("left", [0, 2])
def test_undo_by_key_never_leaves_the_keys_on_put_it_all_back(left):
    panel, after = w.ChangesPanel("Changed"), w.Button("After")
    row = lambda i: (f"Part {i}", "Volume", "1 to 2", lambda: None)
    panel.set_rows([row(i) for i in range(left + 1)])
    window = in_window(panel, after)
    panel.rows[left].undo.setFocus(Qt.FocusReason.TabFocusReason)
    panel.set_rows([row(i) for i in range(left)])
    assert window.focusWidget() is (panel.rows[left - 1].undo if left else window)


@pytest.mark.parametrize("called_off", ["slid off", "right button"])
def test_undo_forgets_a_press_that_was_called_off(called_off):
    done = []
    holder = QWidget()
    undo = w.UndoButton(holder)
    undo.resize(undo.sizeHint())
    in_window(holder)
    undo.take_back = lambda: done.append("old")
    if called_off == "slid off":
        drag(undo, undo.rect().center(), QPoint(-50, -50))
    else:
        QTest.mouseClick(undo, Qt.MouseButton.RightButton, pos=undo.rect().center())
    undo.take_back = lambda: done.append("new")
    undo.setFocus()
    QTest.keyClick(undo, KEY.Key_Return)
    assert done == ["new"]

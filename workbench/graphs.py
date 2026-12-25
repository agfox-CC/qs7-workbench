"""The curves he can bend: envelopes and the filter. Also the small ones that only show."""
from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QRegion
from PySide6.QtWidgets import QSizePolicy, QWidget

from .theme import AA, fade, theme
from .widgets import FINE, STEPS, Hand, IconPainter, Key, Left, Part, Ranged, Reason, Stepping, width_of, write

TOP = 99                        # every number here runs from 0 to 99
DOT, BEND, POINT = .7, .85, 1.2     # rem, half as wide as a numbered dot: another layer's, the bend of his own envelope, his own filter
FIRST_KEY, KEYS = 28, 76        # E0, and up to G6
CUTOFF = ((-9, 20.5), (-7, 20.8), (-5, 21.3), (-4, 21.7), (-3, 22.1), (-2, 22.6), (-1, 23.3), (0, 24), (1, 24.9), (2, 25.8), (3, 26.9),
          (4, 28.1), (5, 29.3), (6, 30.6), (8, 33.4), (10, 36.4), (13, 41), (50, 100))   # a low-pass filter around its cutoff, 100 is silence


def held(value: float) -> float:
    return max(0, min(TOP, value))


def faint(color: QColor) -> QColor:
    """For the area under a curve."""
    color = QColor(color)
    color.setAlphaF(.24)
    return color


def joined(points: Sequence[QPointF]) -> QPainterPath:
    path = QPainterPath(points[0])
    for point in points[1:]:
        path.lineTo(point)
    return path


def line(painter: QPainter, points: Sequence[QPointF], color: QColor, rems: float) -> None:
    painter.setPen(QPen(color, rems * theme.rem, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(joined(points))


def crosses(points: Sequence[QPointF], box: QRectF) -> bool:
    """Whether a curve runs through the box, or closer to it than its own thickness."""
    gap = theme.rem * .16
    box = box.adjusted(-gap, -gap, gap, gap)
    for a, b in zip(points, points[1:]):
        a, b = (a, b) if a.x() <= b.x() else (b, a)
        left, right = max(a.x(), box.left()), min(b.x(), box.right())
        if left > right:
            continue
        slope = (b.y() - a.y()) / (b.x() - a.x()) if b.x() > a.x() else 0
        ends = (a.y() + slope * (left - a.x()), a.y() + slope * (right - a.x())) if slope else (a.y(), b.y())
        if min(ends) <= box.bottom() and max(ends) >= box.top():
            return True
    return False


class _Graph(Stepping):
    """The sunken box a curve lies in, with a line of words under it."""

    def _setup(self) -> None:
        self.hand = Hand(self, self.released.emit)
        self._at = QPointF()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def sizeHint(self) -> QSize:
        return QSize(theme.px(22), theme.px(14.7))

    def minimumSizeHint(self) -> QSize:
        return QSize(theme.px(14), theme.px(9))

    def well(self) -> QRect:
        return self.body().adjusted(0, 0, 0, -theme.px(1.9))

    def plot(self) -> QRectF:
        """Where the curve lies: the bottom edge is 0."""
        return QRectF(self.well().adjusted(theme.px(.65), theme.px(.35), -theme.px(.65), -theme.px(.1)))

    def under(self, x: float, wide: float, side=Qt.AlignmentFlag.AlignLeft) -> QRectF:
        """A place for words under the box, starting at x, or around it, and never outside."""
        if side == Qt.AlignmentFlag.AlignHCenter:
            x -= wide / 2
        return QRectF(max(0, min(self.width() - wide, x)), self.plot().bottom() + theme.px(.6), wide, theme.px(1.2))

    def knob(self, painter: QPainter, spot: QPointF, color: QColor, active: bool, hover: bool) -> None:
        """One point he can drag: a ring in the layer's color."""
        radius = theme.rem * .6
        theme.dot_shadow(painter, spot, radius)
        painter.setPen(QPen(color, theme.rem * .22))
        painter.setBrush(theme.btn_high if hover else theme.high)
        painter.drawEllipse(spot, radius - theme.rem * .11, radius - theme.rem * .11)
        if active and self.ring and self.hasFocus():
            self.halo(painter, spot, radius)

    def ball(self, painter: QPainter, spot: QPointF, rems: float, number: int, color: QColor, hover: bool) -> None:
        """A numbered dot in its layer's color, to take hold of."""
        radius = theme.rem * rems
        theme.dot_shadow(painter, spot, radius)
        painter.setPen(QPen(theme.btn_edge, theme.thin(.08)))
        painter.setBrush(fade(spot.y() - radius, spot.y() + radius, (0, color.lighter(132 if hover else 116)), (.5, color.lighter(114) if hover else color),
                              (1, color.darker(100 if hover else 114))))
        painter.drawEllipse(spot, radius, radius)
        size = rems * (1.45 if rems < 1 else 1.25)
        write(painter, QRectF(spot.x() - radius, spot.y() - radius, 2 * radius, 2 * radius), str(number), theme.font(size, 750, tabular=True),
              theme.on_changed, Qt.AlignmentFlag.AlignHCenter)

    def dots(self) -> dict[int, QPointF]:
        """The dots of the other layers: number and middle."""
        return {number: spot for number, spot, _ in self._dots()}

    def _dot_at(self, at: QPointF) -> int | None:
        """The other layer whose dot is here."""
        ways = {number: ((spot - at).x() ** 2 + (spot - at).y() ** 2) ** .5 for number, spot in self.dots().items()}
        nearest = min(ways, key=ways.get, default=None)
        return nearest if nearest and ways[nearest] <= theme.rem * (DOT + .15) else None

    def halo(self, painter: QPainter, spot: QPointF, radius: float) -> None:
        """The focus ring of a round point."""
        painter.setPen(QPen(theme.text, theme.thin(.12)))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(spot, radius + theme.rem * .2, radius + theme.rem * .2)

    def hideEvent(self, e):
        if vars(self):                          # empty when Python is throwing it away
            self.let_go()
        super().hideEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Left:
            self.let_go()


class EnvelopeGraph(_Graph, QWidget):
    """Attack, decay, sustain and release of up to four layers. Three points of the active one can be dragged: the peak is
    the attack, the bend is decay and sustain together, the end is the release. Tab goes from point to point.
    With numbers, every other layer has a dot on its bend. Taking hold of it says picked, and once that layer is the
    active one the same pull goes on with its bend.
    When the times get too long for the picture it zooms out, and in again when they are short."""
    changed = Signal(str, int, object)
    released = Signal()
    picked = Signal(int)
    POINTS = ("attack", "decay", "release")

    def __init__(self, color: QColor, parent: QWidget | None = None):
        super().__init__(parent)
        self.color = color
        self.curves: list[tuple[str, QColor, int, int, int, int]] = []
        self.active: int | None = None
        self.numbers: tuple[int, ...] = ()
        self._over: int | None = None           # the other layer's dot under the mouse
        self.point = 0                          # the one the keys move
        self._taken: str | None = None
        self._aim: dict[str, float] = {}
        self._hover: str | None = None
        self._wide = False
        self._setup()

    def set_curves(self, curves: Sequence[tuple[str, QColor, int, int, int, int]], active: int | None, numbers: Sequence[int] = ()) -> None:
        """Each curve is (name, color, attack, decay, sustain, release). active: which one he can drag, or None.
        numbers: what the dots of the curves say, or nothing for no dots."""
        self.curves, self.active, self.numbers = [tuple(c) for c in curves], active, tuple(numbers)
        if active is not None:
            self.color = self.curves[active][1]
        self._zoom()
        self._describe()
        self.update()

    def values(self, name: str) -> int:
        """The active curve's "attack", "decay", "sustain" or "release"."""
        return self.curves[self.active][2 + ("attack", "decay", "sustain", "release").index(name)]

    def _describe(self) -> None:
        if self.active is not None:
            self.setAccessibleDescription(", ".join(f"{name} {self.values(name)}" for name in ("attack", "decay", "sustain", "release")))

    # where things are

    def _zoom(self) -> None:
        """While he drags it only zooms out, so the point does not swim under the mouse."""
        wide = any(held(a) + held(d) > 100 or held(r) > 60 for _, _, a, d, _, r in self.curves)
        self._wide = wide or self._wide and self._taken is not None

    def hold(self) -> int:
        """Where the key comes up, counted in steps from where it goes down."""
        return 2 * TOP if self._wide else 100

    def unit(self) -> float:
        """Pixels for one step of time."""
        return self.plot().width() * 160 / 168 / (self.hold() + (TOP + 9 if self._wide else 60))

    def _spot(self, time: float, level: float) -> QPointF:
        plot = self.plot()
        return QPointF(plot.left() + plot.width() * 8 / 168 + time * self.unit(), plot.bottom() - level * plot.height() / 108)

    def _corners(self, curve) -> list[QPointF]:
        _, _, a, d, s, r = curve
        a, d, s, r = map(held, (a, d, s, r))
        return [self._spot(0, 0), self._spot(a, TOP), self._spot(a + d, s), self._spot(self.hold(), s), self._spot(self.hold() + r, 0)]

    def spot(self, name: str) -> QPointF:
        """The middle of one of the three points."""
        return self._corners(self.curves[self.active])[{"attack": 1, "decay": 2, "release": 4}[name]]

    def _near(self, at: QPointF) -> str | None:
        if self.active is None:
            return None
        def far(name):
            way = self.spot(name) - at
            return (way.x() ** 2 + way.y() ** 2) ** .5
        name = min(("decay", "attack", "release"), key=far)     # when two lie together the bend wins, it can go anywhere
        if any((spot - at).manhattanLength() < (self.spot(name) - at).manhattanLength() for _, spot, _ in self._dots()):
            return None                         # he is nearer to another layer's dot
        return name if far(name) <= theme.rem * 1.1 else None

    def _dots(self) -> list[tuple[int, QPointF, QColor]]:
        """Each on its bend, or as near to it on its own line as the other dots allow."""
        if not self.numbers or self.active is None:
            return []
        rem, edge, placed = theme.rem, QRectF(self.rect()).adjusted(1, 1, -1, -1), []
        def around(spot, rems):
            return QRectF(spot.x() - rems * rem, spot.y() - rems * rem, 2 * rems * rem, 2 * rems * rem)
        taken = [around(self.spot("decay"), BEND), around(self.spot("attack"), .6), around(self.spot("release"), .6), self._name_at()]
        for i, (number, curve) in enumerate(zip(self.numbers, self.curves)):
            if i == self.active:
                continue
            corners = self._corners(curve)
            bend, falls, holds = corners[2], joined(corners[1:3]), joined(corners[2:4])
            on_it = [(0, bend), *((way, line.pointAtPercent(n / 80)) for way, line in ((1, holds), (3, falls)) for n in range(81))]
            on_it = [spot for _, spot in sorted(on_it, key=lambda one: one[0] * (one[1] - bend).manhattanLength())]    # rather along the held part
            spots = [spot for spot in on_it if edge.contains(around(spot, DOT))] or [bend]
            free = lambda boxes: next((s for s in spots if not any(around(s, DOT).intersects(box) for box in boxes)), None)
            spot = free(taken) or free([taken[0], *taken[4:]]) or spots[0]      # rather over a small point or the name than over a dot
            taken.append(around(spot, DOT))
            placed.append((number, spot, curve[1]))
        return placed

    def _name_at(self) -> QRectF:
        """The active layer's swatch and name, low in the area under its curve. Where its own points or line are in the way
        it goes to the nearest free place."""
        rem, room = theme.rem, QRectF(self.well()).adjusted(4, 2, -4, -2)
        left, middle = self._spot(0, 0).x() + rem * .73, self._spot(0, 8).y() - rem * .64
        name, curve = self.curves[self.active][0], self._corners(self.curves[self.active])
        home = QRectF(left, middle - rem * .7, rem * 1.9 + width_of(name, theme.font(1.1, 700, tabular=True)), rem * 1.4)
        points = [QRectF(at.x() - size * rem, at.y() - size * rem, 2 * size * rem, 2 * size * rem)
                  for at, size in ((self.spot("decay"), BEND), (self.spot("attack"), .6), (self.spot("release"), .6))]
        def free(box):
            return not any(box.intersects(point) for point in points) and not crosses(curve, box)
        if free(home):
            return home
        steps = [(x, y) for x in range(int(self.width() / rem * 2)) for y in range(int(self.height() / rem * 2))]
        steps.sort(key=lambda step: step[0] + 2 * step[1])                  # rather to the side than up
        spots = (home.translated(x * rem / 2, -y * rem / 2) for x, y in steps)
        return next((box for box in spots if room.contains(box) and free(box)), home)

    def _names(self) -> list[tuple[str, QRectF, QColor | None]]:
        """The other layers' names: over or under their line. Where the lines lie too close for that a name goes to a free
        place, with a swatch of its color so it still says which line it means."""
        if self.active is None:
            return []
        plot, high, mine = self.plot(), theme.rem * 1.05, held(self.curves[self.active][4])
        lines, taken, placed = [self._corners(curve) for curve in self.curves], [self._name_at()], []
        knob = QPointF(theme.rem * .6, theme.rem * .6)
        taken += [QRectF(self.spot(n) - knob, self.spot(n) + knob) for n in self.POINTS]
        knob = QPointF(theme.rem * DOT, theme.rem * DOT)
        taken += [QRectF(spot - knob, spot + knob) for _, spot, _ in self._dots()]
        for i, (name, color, _, _, s, _) in sorted(enumerate(self.curves), key=lambda pair: -held(pair[1][4])):
            if i == self.active:
                continue
            wide = width_of(name, theme.font(1, 600, tabular=True))
            x, y = self._spot(self.hold() - 3, held(s)).x() - wide, self._spot(0, held(s)).y()
            near = [QRectF(x, top, wide, high) for top in (y - theme.rem * .22 - high, y + theme.rem * .25)]
            if s <= mine:
                near.reverse()
            free = [QRectF(right - wide, plot.top() + n * high * 1.2, wide, high)
                    for right in (plot.right(), x + wide, x + wide - theme.rem * 6) for n in range(int(plot.height() / high / 1.2))]
            clear = [box for box in near + free if plot.top() - 4 <= box.top() and box.bottom() <= plot.bottom()
                     and not any(box.intersects(other) for other in taken)]
            def room(box):
                return box if box in near else box.adjusted(-theme.rem * 1.9, 0, 0, 0)
            box = next((box for box in clear if not any(crosses(points, room(box)) for points in lines)), clear[0] if clear else near[0])
            taken.append(room(box))
            placed.append((name, box, None if box in near else color))
        return placed

    def labels(self) -> dict[str, QRectF]:
        """Where the other layers' names are."""
        return {name: box for name, box, _ in self._names()}

    # what he does

    def _tell(self, name: str, value: float, gesture: object) -> None:
        value = round(held(value))
        if value != held(self.values(name)):
            curve = list(self.curves[self.active])
            curve[2 + ("attack", "decay", "sustain", "release").index(name)] = value
            self.curves[self.active] = tuple(curve)
            self._zoom()
            self._describe()
            self.update()
            self.changed.emit(name, value, gesture)

    def mousePressEvent(self, e):
        name = self._near(e.position()) if e.button() == Left else None
        other = self._dot_at(e.position()) if e.button() == Left and name is None else None
        if other:
            self.picked.emit(other)
            if self.numbers and self.active is not None and self.numbers[self.active] == other:
                name = "decay"
        if name is None:
            return e.ignore()
        self.point = self.POINTS.index(name)
        self._taken, self._at = name, e.position()
        self._aim = {n: held(self.values(n)) for n in ("attack", "decay", "sustain", "release")}
        self.hand.take()
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        self.update()

    def mouseMoveEvent(self, e):
        if self._taken is None:
            hover = self._near(e.position())
            over = None if hover else self._dot_at(e.position())
            if (hover, over) != (self._hover, self._over):
                self._hover, self._over = hover, over
                self.setCursor(Qt.CursorShape.OpenHandCursor if hover or over else Qt.CursorShape.ArrowCursor)
                self.update()
            return
        if not e.buttons() & Left:
            return self.let_go()
        way, self._at = e.position() - self._at, e.position()
        moves = {self._taken: way.x() / self.unit()}
        if self._taken == "decay":
            moves["sustain"] = -way.y() * 108 / self.plot().height()
        fine = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        for name, step in moves.items():
            self._aim[name] = held(held(self._aim[name]) + step * FINE) if fine else self._aim[name] + step
            self._tell(name, self._aim[name], self.hand.gesture)

    def let_go(self) -> None:
        if self._taken:
            self._taken = None
            self.setCursor(Qt.CursorShape.ArrowCursor)
            self.hand.end()
            self._zoom()
            self.update()

    def leaveEvent(self, e):
        self._hover = self._over = None
        self.update()

    def wheelEvent(self, e):
        name = self._near(e.position())
        if name is None:
            return e.ignore()
        self.point = self.POINTS.index(name)
        super().wheelEvent(e)

    @property
    def _upright(self) -> str:
        """What up and down change at the point the keys are on."""
        return ("attack", "sustain", "release")[self.point]

    low, high = 0, TOP

    def nudge(self, steps: int) -> None:
        self._tell(self._upright, held(self.values(self._upright)) + steps, self.hand.step())

    def jump(self, value: int) -> None:
        self._tell(self._upright, value, self.hand.step())

    def keyPressEvent(self, e):
        if self.active is None:
            super().keyPressEvent(e)
        elif self.point == 1 and e.key() in (Key.Key_Left, Key.Key_Right) and not e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self._tell("decay", held(self.values("decay")) + STEPS[e.key()], self.hand.step())
            self.show_ring()
        elif not self.step_key(e):
            super().keyPressEvent(e)

    def focusInEvent(self, e):
        if e.reason() in (Reason.TabFocusReason, Reason.BacktabFocusReason):
            self.point = 0 if e.reason() == Reason.TabFocusReason else 2
        super().focusInEvent(e)

    def focusNextPrevChild(self, forward):
        """Tab stops at each of the three points before it leaves."""
        point = self.point + (1 if forward else -1)
        if self.active is None or not self.hasFocus() or not 0 <= point <= 2:
            return super().focusNextPrevChild(forward)
        self.point = point
        self.show_ring()
        return True

    # drawing

    def paintEvent(self, e):
        p, plot = QPainter(self), self.plot()
        theme.well(p, self.well())
        p.setRenderHint(AA)
        up = self._spot(self.hold(), 0).x()
        if self.active is not None:
            p.fillPath(joined(self._corners(self.curves[self.active])), faint(self.color))
        p.fillRect(QRectF(up - theme.rem * .04, plot.top(), theme.rem * .08, plot.height()), theme.line)
        p.save()
        p.setClipRect(self.well())
        for i, curve in enumerate(self.curves):
            if i != self.active:
                line(p, self._corners(curve), curve[1], .17)
        if self.active is not None:
            line(p, self._corners(self.curves[self.active]), self.color, .26)
        p.restore()
        for name, box, color in self._names():
            if color:
                theme.swatch(p, box.x() - theme.rem * 1.8, box.center().y(), color)
            write(p, box, name, theme.font(1, 600, tabular=True), theme.text)
        if self.active is not None:
            box = self._name_at()
            theme.swatch(p, box.x(), box.center().y(), self.color)
            write(p, box.adjusted(theme.rem * 1.9, 0, 0, 0), self.curves[self.active][0], theme.font(1.1, 700, tabular=True), theme.text)
            p.setRenderHint(AA)
            for number, spot, color in self._dots():
                self.ball(p, spot, DOT, number, color, number == self._over)
            for name in self.POINTS:
                chosen, hot = name == self.POINTS[self.point], name in (self._hover, self._taken)
                if name == "decay" and self.numbers:
                    self.ball(p, self.spot(name), BEND, self.numbers[self.active], self.color, hot)
                    if chosen and self.ring and self.hasFocus():
                        self.halo(p, self.spot(name), theme.rem * BEND)
                else:
                    self.knob(p, self.spot(name), self.color, chosen, hot)
        font = theme.font(1, 550)
        for words, x in (("Key down", self._spot(0, 0).x()), ("Key up", up)):
            write(p, self.under(x, width_of(words, font)), words, font, theme.soft)


def cutoff_curve(plot: QRectF, cutoff: float) -> list[QPointF]:
    """The filter's curve in a box that runs from -8 to 103 across and from 100 down to 0. Ends where the sound does."""
    def at(x, y):
        return QPointF(plot.left() + plot.width() * (x + 8) / 111, plot.top() + plot.height() * y / 100)
    points = [(cutoff + x, y) for x, y in CUTOFF]
    after = next(i for i, (x, _) in enumerate(points) if x > -8)
    if after:
        (x0, y0), (x1, y1) = points[after - 1:after + 1]
        start = y0 + (y1 - y0) * (-8 - x0) / (x1 - x0)
    else:
        start = 20.0
    return [at(-8, 100), at(-8, start), *(at(x, y) for x, y in points[after:])]


class FilterGraph(_Graph, Ranged, QWidget):
    """The filter cutoff as a picture. The point is dragged left for darker, right for brighter. was: the last saved cutoff, in amber.
    With a number, the other layers have a dot too. Taking hold of one says picked, and once that layer is the one shown
    the same pull goes on with it."""
    changed = Signal(int, object)
    released = Signal()
    picked = Signal(int)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.low, self.high, self.value = 0, TOP, 0
        self.color, self.name = theme.layers[0], ""
        self.number: int | None = None
        self.others: tuple[tuple[int, int, QColor], ...] = ()
        self._over: int | None = None           # the other layer's dot under the mouse
        self._aim: float | None = None
        self._hover = False
        self._setup()

    def set(self, cutoff: int, was: int | None, color: QColor, name: str = "", number: int | None = None,
            others: Sequence[tuple[int, int, QColor]] = ()) -> None:
        """name: whose filter it is, such as "Sound 2". number: what its point says. others: number, cutoff and color of the other layers."""
        self.value, self._was, self.color, self.name, self.number, self.others = cutoff, was, color, name, number, tuple(others)
        self.show_value()

    def sizeHint(self) -> QSize:
        return QSize(theme.px(36), theme.px(14.7))

    def _x(self, cutoff: float) -> float:
        plot = self.plot()
        return plot.left() + plot.width() * (held(cutoff) + 8) / 111

    def _y(self, level: float) -> float:
        """level: 0 at the bottom, 100 at the top."""
        plot = self.plot()
        return plot.bottom() - plot.height() * level / 100

    def spot(self) -> QPointF:
        return QPointF(self._x(self.value), self._y(76))

    def _dots(self) -> list[tuple[int, QPointF, QColor]]:
        """Each at its own cutoff, on its curve. Where another dot is in the way it hangs lower, never to the side."""
        placed = []
        for number, cutoff, color in self.others:
            x, y = self._x(cutoff), self._y(76)
            near = [(self.spot().y(), POINT)] if abs(x - self.spot().x()) < theme.rem * (POINT + DOT + .1) else []
            near += [(spot.y(), DOT) for _, spot, _ in placed if abs(x - spot.x()) < theme.rem * (2 * DOT + .1)]
            for other, size in sorted(near):
                if abs(y - other) < theme.rem * (size + DOT + .1):
                    y = other + theme.rem * (size + DOT + .1)
            placed.append((number, QPointF(x, y), color))
        return placed

    def _on_point(self, at: QPointF) -> bool:
        way = at - self.spot()
        return way.x() ** 2 + way.y() ** 2 <= (theme.rem * 1.35) ** 2

    def mousePressEvent(self, e):
        mine = e.button() == Left and self._on_point(e.position())
        other = self._dot_at(e.position()) if e.button() == Left and not mine else None
        if other:
            self.picked.emit(other)
            mine = self.number == other
        if not mine:
            return e.ignore()
        self._aim, self._at = held(self.value), e.position()
        self.hand.take()
        self.update()

    def mouseDoubleClickEvent(self, e):
        if e.button() == Left and self.home is not None and self._on_point(e.position()):
            self.go_home()
            self.hand.end()
        else:
            self.mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._aim is None:
            hover = self._on_point(e.position())
            over = None if hover else self._dot_at(e.position())
            if (hover, over) != (self._hover, self._over):
                self._hover, self._over = hover, over
                self.setCursor(Qt.CursorShape.SizeHorCursor if hover or over else Qt.CursorShape.ArrowCursor)
                self.update()
            return
        if not e.buttons() & Left:
            return self.let_go()
        step, self._at = (e.position().x() - self._at.x()) * 111 / self.plot().width(), e.position()
        fine = bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        self._aim = held(held(self._aim) + step * FINE) if fine else self._aim + step
        self._go(round(self._aim), self.hand.gesture)

    def let_go(self) -> None:
        self._aim = None
        self.hand.end()
        self.update()

    def leaveEvent(self, e):
        self._hover, self._over = False, None
        self.update()

    def keyPressEvent(self, e):
        if not self.step_key(e):
            super().keyPressEvent(e)

    # drawing

    def _words(self) -> dict[str, tuple[QRectF, list[tuple[str, float, int, QColor]]]]:
        """Every group of words: its place, and its pieces as (text, size, weight, color). A group that would cover another is left out,
        the least important ones first."""
        plot, spot, soft, text = self.plot(), self.spot(), theme.soft, theme.text
        groups = {
            "cutoff": [("Cutoff ", 1.6, 750, text), (str(self.value), 1.6, 750, text)],
            "at": [(str(self.value), 1.15, 700, text)],
            "bright": [("brightest ", 1, 550, soft), (str(TOP), 1.15, 700, text)],
            "dark": [("0", 1.15, 700, text), (" darkest", 1, 550, soft)],
        }
        if self.was is not None:
            groups["was"] = [(f"was {self.was}", 1, 600, text)]
        if self.name:
            groups["name"] = [(self.name, 1.1, 700, text)]
        wide = {name: sum(width_of(t, theme.font(size, weight, tabular=True)) for t, size, weight, _ in pieces)
                for name, pieces in groups.items()}
        rem, big = theme.rem, wide["cutoff"]
        left = spot.x() - rem * 1.7 - big
        corners = (spot.x() + rem * 1.7, spot.y() - rem * 1.96), (left, self._y(80) - rem * 2), (left, self._y(76) + rem * .3)
        if self.others:                         # their lines run on at this height, so over them when there is room
            corners = (spot.x() + rem * 1.7, self._y(80) - rem * 2), (left, self._y(80) - rem * 2), *corners
        options = {"cutoff": [QRectF(x, y, big, rem * 1.76) for x, y in corners],
                   "at": [self.under(self._x(self.value), wide["at"], Qt.AlignmentFlag.AlignHCenter)],
                   "bright": [self.under(self._x(TOP) - wide["bright"], wide["bright"])],
                   "dark": [self.under(self._x(0), wide["dark"])]}
        if self.was is not None:
            x, high = self._x(self.was), rem * 1.05
            options["was"] = [QRectF(left, self._y(level) - high, wide["was"], high) for level in (88, 60, 45, 30, 15)
                              for left in (x + rem * .5, x - rem * .5 - wide["was"])]
        if self.name:
            middle = self._y(8) - rem * .66
            options["name"] = [QRectF(self._x(3), middle - rem * .7, wide["name"] + rem * 1.9, rem * 1.4)]
        room, placed, curve = QRectF(self.well()).adjusted(4, 2, -4, 0), {}, cutoff_curve(plot, held(self.value))
        point = QRectF(spot.x() - rem * 1.3, spot.y() - rem * 1.3, rem * 2.6, rem * 2.6)
        hang = rem * (DOT + .1)
        points = [point, *(QRectF(s.x() - hang, s.y() - hang, 2 * hang, 2 * hang) for _, s, _ in self._dots())]
        if self.others:                         # the dots may be in all the usual places: then wherever there is room, the nearest first
            spread = [QRectF(x * rem * .5 + room.left(), y * rem * .5 + room.top(), big, rem * 1.76)
                      for y in range(int(room.height() / rem * 2)) for x in range(int((room.width() - big) / rem * 2) + 1)]
            spread.sort(key=lambda box: (box.center() - spot).manhattanLength())
            options["cutoff"] += spread
        for name, boxes in options.items():
            for box in boxes:
                inside = name in ("at", "bright", "dark") or (room.contains(box) and not any(box.intersects(one) for one in points)
                                                              and not crosses(curve, box))
                if inside and not any(box.adjusted(-rem * .3, 0, rem * .3, 0).intersects(other) for other, _ in placed.values()):
                    placed[name] = box, groups[name]
                    break
        return placed

    def labels(self) -> dict[str, QRectF]:
        return {name: box for name, (box, _) in self._words().items()}

    def paintEvent(self, e):
        p, plot, spot = QPainter(self), self.plot(), self.spot()
        theme.well(p, self.well())
        p.setRenderHint(AA)
        p.save()
        p.setClipRect(QRectF(self.well()).adjusted(0, 0, 0, -theme.thin(.05)))
        curve, words = cutoff_curve(plot, held(self.value)), self._words()
        p.fillPath(joined(curve), faint(self.color))
        if self.others:
            p.save()
            behind = QRegion(self.rect())
            for name in ("cutoff", "was", "name"):
                if name in words:
                    behind -= QRegion(words[name][0].adjusted(-3, 0, 3, 0).toAlignedRect())
            p.setClipRegion(behind, Qt.ClipOperation.IntersectClip)
            for _, cutoff, color in self.others:
                line(p, cutoff_curve(plot, held(cutoff)), color, .12)
            p.restore()
        if self.was is not None:
            p.save()
            if "cutoff" in words:
                p.setClipRegion(QRegion(self.rect()) - QRegion(words["cutoff"][0].toAlignedRect()), Qt.ClipOperation.IntersectClip)
            dashes = QPen(theme.text, theme.rem * .12)
            dashes.setCapStyle(Qt.PenCapStyle.FlatCap)
            dashes.setDashPattern([.45 / .12, .4 / .12])
            p.setPen(dashes)
            p.drawLine(QPointF(self._x(self.was), plot.top()), QPointF(self._x(self.was), plot.bottom()))
            p.restore()
        line(p, curve, self.color, .26)
        p.restore()
        if self.was is not None and self.was != self.value:
            ends = sorted((self._x(self.was), self._x(self.value)))
            p.fillRect(QRectF(ends[0], plot.bottom() - theme.px(.2), ends[1] - ends[0], theme.px(.5)), theme.changed)
        for name, (box, pieces) in words.items():
            x = box.x()
            if name == "name":
                theme.swatch(p, x, box.center().y(), self.color)
                p.setRenderHint(AA)
                x += theme.rem * 1.9
            for text, size, weight, color in pieces:
                font = theme.font(size, weight, tabular=True)
                write(p, QRectF(x, box.y(), box.width(), box.height()), text, font, color)
                x += width_of(text, font)
        for number, at, color in self._dots():
            self.ball(p, at, DOT, number, color, number == self._over)
        amber, radius = self.was is not None and self.was != self.value, theme.rem * POINT
        hot = self._hover or self._aim is not None
        theme.dot_shadow(p, spot, radius)
        p.setPen(QPen(theme.on_changed if amber else self.color, theme.rem * .22))
        p.setBrush((theme.changed_high if hot else theme.changed) if amber else theme.btn_high if hot else theme.high)
        p.drawEllipse(spot, radius - theme.rem * .11, radius - theme.rem * .11)
        size = theme.rem * 1.4
        middle = QRectF(spot.x() - size / 2, spot.y() - size / 2, size, size)
        if self.number is None:
            IconPainter.paint(p, "slide", middle, theme.on_changed if amber else theme.text)
        elif amber:
            write(p, middle, str(self.number), theme.font(1.5, 750, tabular=True), theme.on_changed, Qt.AlignmentFlag.AlignHCenter)
        else:
            self.ball(p, spot, POINT, self.number, self.color, hot)
        if self.ring and self.hasFocus():
            self.halo(p, spot, radius)


# --- the small ones

class _Mini(Part, QWidget):
    """A curve to look at. It has a line under it and no point to drag."""

    def __init__(self, color: QColor, parent: QWidget | None = None):
        super().__init__(parent)
        self.color, self.numbers = color, None
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set(self, *numbers: int) -> None:
        if numbers != self.numbers:
            self.numbers = numbers
            self.update()

    def sizeHint(self) -> QSize:
        return QSize(theme.px(6.8), theme.px(3.3) + 2 * theme.rim)

    def paintEvent(self, e):
        p, box = QPainter(self), QRectF(self.body())
        p.setRenderHint(AA)
        p.fillRect(QRectF(box.x(), box.bottom() - theme.thin(.05), box.width(), theme.thin(.05)), theme.line)
        if self.numbers is not None:
            curve = self.curve(box)
            p.fillPath(joined(curve), faint(self.color))
            line(p, curve, self.color, .16)

    def curve(self, box: QRectF) -> list[QPointF]:
        raise NotImplementedError


class MiniEnvelope(_Mini):
    """set(attack, decay, sustain, release)."""

    def curve(self, box):
        a, d, s, r = map(held, self.numbers)
        def at(time, level):
            return QPointF(box.x() + time * box.width() / 297, box.bottom() - level * box.height() / TOP)
        return [at(0, 0), at(a, TOP), at(a + d, s), at(198, s), at(198 + r, 0)]


class MiniFilter(_Mini):
    """set(cutoff)."""

    def curve(self, box):
        return cutoff_curve(box, held(self.numbers[0]))


class KeyStrip(Part, QWidget):
    """The QS7's 76 keys as a small bar, with a mark at every C. The keys that play are blue."""

    def __init__(self, low: int, high: int, parent: QWidget | None = None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.set_range(low, high)

    def set_range(self, low: int, high: int) -> None:
        """Key numbers as MIDI counts them, 60 is the middle C. What lies past the ends of the keyboard is not shown."""
        self.low, self.high = low, high
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(theme.px(5.3) + 2 * theme.rim, theme.px(.7) + 2 * theme.rim)

    def paintEvent(self, e):
        p, box = QPainter(self), self.body()
        def x(key):
            return box.x() + box.width() * max(0, min(KEYS, key - FIRST_KEY)) / KEYS
        first, last = round(x(self.low)), round(x(self.high + 1))
        few = first < last <= first + 2                         # one or two keys, which the lines would hide
        p.fillRect(box, theme.white_key)
        if last > first and not few:
            p.fillRect(first, box.y(), last - first, box.height(), theme.fill)
        thin = theme.thin(.05)
        p.save()
        p.setRenderHint(AA)
        p.setPen(QPen(theme.key_line, thin))
        p.drawRect(QRectF(box))
        p.restore()
        for key in range(36, FIRST_KEY + KEYS, 12):
            p.fillRect(QRectF(round(x(key)) - thin / 2, box.y(), thin, box.height()), theme.key_line)
        if few:
            p.fillRect(min(first, box.right() - 1), box.y(), 2, box.height(), theme.fill)

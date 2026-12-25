"""How sliders and faders are made: the channel, the slot and the cap, after the real ones on a QS7.
look: "console" (white, ridges for grip) is the one in use, because it is seen best on the dark panel. "qs7" (black, scooped), "white" (the
QS7's shape in white) and "flat" are the others. Theme.look says which one is used, for every slider at once."""
from __future__ import annotations

import random

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter, QPixmap, QTransform

# sizes of the caps in rem
# how long along the slot and how wide across it, for a slider from side to side: the ridges need a little more length than a plain cap
SLIDER = {"console": (1, 1.36)}
SMALL = {"console": (.72, 1)}
FADER = {"qs7": (1.9, 2.1), "console": (1.9, 1.7), "white": (1.9, 2.1)}
SATIN = {"qs7": ("#7d828c", "#121419", "#23262d", "#6d727c", "#a6acb6", "#33363e", "#565b65", "#0c0e11"),
         "white": ("#ffffff", "#8a909c", "#a9afba", "#dfe2e7", "#ffffff", "#b3b9c3", "#e9ebee", "#8d939f")}
Clip = Qt.ClipOperation.IntersectClip


def _shade(r: QRectF, stops, across: bool = False) -> QLinearGradient:
    g = QLinearGradient(r.topLeft(), r.topRight() if across else r.bottomLeft())
    for at, color in stops:
        g.setColorAt(at, QColor(color))
    return g


def _c(level: int, alpha: int) -> QColor:
    return QColor(level, level, level, alpha)


_streaks: dict[bool, QPixmap] = {}


def streaks(lying: bool) -> QPixmap:
    """The worn floor of the channel: fine lines the way the cap moves. Always the same ones."""
    if lying not in _streaks:
        r, image = random.Random(7), QImage(64, 512, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0)
        p = QPainter(image)
        for _ in range(230):
            x, y, high, a = r.randrange(64), r.randrange(-80, 512), r.randrange(40, 300), r.randrange(10, 46)
            p.fillRect(x, y, 1, high, _c(255, a) if r.random() < .62 else _c(0, a + 16))
        p.end()
        picture = QPixmap.fromImage(image)
        _streaks[lying] = picture.transformed(QTransform().rotate(90)) if lying else picture
    return _streaks[lying]


def channel(theme, painter: QPainter, rect: QRectF, lying: bool, base: QColor | None = None) -> None:
    """The sunken floor the slot is cut into."""
    def draw(p, r):
        k = theme.rem / 20
        theme._round(p, r.adjusted(-.4 * k, 0, .4 * k, 1.1 * k), 2.4 * k, _c(255, 46))
        theme._round(p, r, 2.2 * k, base or QColor("#2a2e37"))
        p.save()
        p.setClipPath(theme._path(r, 2.2 * k), Clip)
        p.drawTiledPixmap(r, streaks(lying))
        p.fillRect(r, _shade(r, ((0, _c(0, 200)), (.4 if lying else .09, _c(0, 30)), (1, _c(0, 0)))))
        if not lying:
            p.fillRect(r, _shade(r, ((0, _c(0, 170)), (.22, _c(0, 10)), (.9, _c(255, 0)), (1, _c(255, 34))), True))
        p.restore()
    theme._keep(painter, ("channel", lying, base.rgba() if base else 0), rect, draw)


def slot(theme, p: QPainter, rect: QRectF, lit: QRectF | None, color: QColor, lying: bool) -> None:
    """The dark cut, and the blue in it as far as the value goes."""
    k = theme.rem / 20
    theme._round(p, rect, 1.3 * k, QColor("#050608"))
    if lit and lit.width() > 0 and lit.height() > 0:
        if min(rect.width(), rect.height()) < 4 * max(k, 1):    # too thin to be round, so all of it is the color
            p.fillRect(lit, color)
            return
        dim = color.darker(135)
        inner = lit.adjusted(0, .8 * k, 0, -.8 * k) if lying else lit.adjusted(.8 * k, 0, -.8 * k, 0)
        theme._round(p, inner, k, _shade(inner, ((0, dim), (.5, color.lighter(112)), (1, dim)), not lying))


def cap(theme, p: QPainter, box: QRectF, look: str, lying: bool, small: bool) -> None:
    """One cap with its shadow. Drawn upright and laid down for a slider that goes side to side."""
    k = theme.rem / 20
    radius = (2 if small else 3) * k
    theme._shadow(p, box, radius, .1 if lying else .16, .18 if lying else .3, .7)
    p.save()
    p.translate(box.center())
    if lying:
        p.rotate(-90)
    w, h = (box.height(), box.width()) if lying else (box.width(), box.height())
    r = QRectF(-w / 2, -h / 2, w, h)
    lip = max(2.2 * k, h * .12)
    grain = QBrush(theme._tile("grain", p.device().devicePixelRatioF()))
    black = QColor("#07080a")
    if look == "console":
        theme._round(p, r, radius, black)
        r = r.adjusted(.7 * k, .7 * k, -.7 * k, -.7 * k)
        p.setClipPath(theme._path(r, radius - .5 * k), Clip)
        p.fillRect(r, _shade(r, ((0, "#ffffff"), (.12, "#e3e6ea"), (.5, "#c4c9d1"), (.88, "#dfe2e7"), (1, "#9096a1"))))
        # Whole dots of the screen, or the ridges blur into gray.
        dot = 1 / p.device().devicePixelRatioF()
        whole = lambda size, least: max(least, round(size / dot)) * dot
        thin, step, y = whole(k, 1), whole(3 * k, 2), whole((4 if h > 24 * k else 3) * k, 2)
        while y + thin + dot <= h / 2 - .7 * k:
            for top in (-y - thin, y):
                p.fillRect(QRectF(-w / 2 + 1.8 * k, top, w - 3.6 * k, thin), QColor(40, 44, 54, 225))
                p.fillRect(QRectF(-w / 2 + 1.8 * k, top + thin, w - 3.6 * k, dot), _c(255, 235))
            y += step
        p.setOpacity(.5)
        p.fillRect(r, grain)
        p.setOpacity(1)
        line, under = QColor("#12151a"), None
    else:
        dark, tone = look == "qs7", SATIN[look]
        theme._round(p, r, radius, black)
        r = r.adjusted(.7 * k, .7 * k, -.7 * k, -.7 * k)
        p.setClipPath(theme._path(r, radius - .5 * k), Clip)
        top, foot = QRectF(r.left(), r.top(), r.width(), lip), QRectF(r.left(), r.bottom() - lip, r.width(), lip)
        scoop = QRectF(r.left(), top.bottom(), r.width(), foot.top() - top.bottom())
        p.fillRect(scoop, _shade(scoop, ((0, tone[1]), (.18, tone[2]), (.55, tone[3]), (.72, tone[4]), (.9, tone[3]), (1, tone[5]))))
        p.fillRect(top, _shade(top, ((0, tone[0]), (1, tone[6]))))
        p.fillRect(foot, _shade(foot, ((0, tone[6]), (1, tone[7]))))
        p.fillRect(QRectF(r.left(), top.bottom() - .4 * k, r.width(), .8 * k), _c(0, 150 if dark else 95))
        p.fillRect(QRectF(r.left(), foot.top() - .4 * k, r.width(), .8 * k), _c(255, 120 if dark else 220))
        p.setOpacity(1 if dark else .75)
        p.fillRect(r, grain)
        p.setOpacity(1)
        line, under = (QColor("#f3f5f8"), _c(0, 150)) if dark else (QColor("#12151a"), _c(255, 230))
    p.fillRect(r, _shade(r, ((0, _c(255, 70)), (.08, _c(255, 0)), (.9, _c(0, 0)), (1, _c(0, 90))), True))
    thick = max(1.0, 1.1 * k)
    p.fillRect(QRectF(r.left(), -thick, r.width(), 2 * thick), line)
    if under:
        p.fillRect(QRectF(r.left(), thick, r.width(), .7 * k), under)
    p.restore()

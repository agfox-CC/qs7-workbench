"""The look, after the QS7 itself: colors, sizes, fonts, and the brushed, sunken and raised surfaces.

Every size is in rem. One rem follows the window, so the whole picture grows and shrinks together.
"""
from __future__ import annotations

import math
import pathlib

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QApplication, QWidget

from . import caps

ASSETS = pathlib.Path(__file__).parent / "assets"
WEIGHTS = (400, 550, 600, 650, 700, 750)
COLORS = {
    "ground": "#22252e", "low": "#17191f", "high": "#2b2f39", "line": "#464c5b", "edge": "#555d70",
    "text": "#e8ebf0", "soft": "#b5bbc6",
    "block": "#353a46", "on_block": "#e8ebf0", "on_block_soft": "#b5bbc6", "block_high": "#414957",
    "btn": "#353a46", "btn_high": "#414957", "btn_edge": "#101115", "btn_light": "#596174",
    "select": "#005780", "select_high": "#00699a", "on_select": "#f3f3ee", "select_edge": "#36bceb",
    "fill": "#009dda", "grab": "#e8ebf0", "grab_mark": "#22252e",
    "well_base": "#1b1e25", "well_sel": "#20242d", "well_low": "#15171c", "well_edge": "#0d0f13",
    "slot": "#07080a", "slot_sel": "#002437", "box_edge": "#7c8598",
    "white_key": "#f3f3ee", "black_key": "#101115", "key_line": "#101115",
    "changed": "#f5a33b", "changed_high": "#ffbb68", "on_changed": "#12151a",
    "lcd": "#a9c957", "lcd_low": "#829d3e", "lcd_dot": "#1b290f", "lcd_idle": "#9fbf50", "lcd_frame": "#080b0c",
    "lamp_on": "#42d477", "lamp_off": "#686f7d",
}
LAYERS = ("#36bceb", "#a99bdd", "#49cf9a", "#e58fb0")
AA = QPainter.RenderHint.Antialiasing
MODE = QPainter.CompositionMode


def load_fonts() -> None:
    """Call once, after the QApplication is made."""
    for weight in WEIGHTS:
        if QFontDatabase.addApplicationFont(str(ASSETS / "fonts" / f"sofia-{weight}.ttf")) < 0:
            raise RuntimeError(f"The font file sofia-{weight}.ttf is missing or damaged.")


def black(strength: float) -> QColor:
    return QColor.fromRgbF(0, 0, 0, strength)


def white(strength: float) -> QColor:
    return QColor.fromRgbF(1, 1, 1, strength)


def fade(top: float, bottom: float, *stops) -> QLinearGradient:
    """A color change from top to bottom."""
    gradient = QLinearGradient(0, top, 0, bottom)
    for at, color in stops:
        gradient.setColorAt(at, QColor(color))
    return gradient


def _blurred(wide: int, high: int, radius: float, sigma: float) -> tuple[QImage, int]:
    """A black box with round corners and soft edges, and how far it spreads past the box. Worked out for one corner and mirrored."""
    pad = math.ceil(3 * sigma)
    root = sigma * math.sqrt(2)
    half_w, half_h = (wide + 1) // 2 + pad, (high + 1) // 2 + pad
    kernel = [math.exp(-i * i / (2 * sigma * sigma)) for i in range(-pad, pad + 1)]
    total = sum(kernel)
    lines = {}

    def line(y):                                                # one row of the box, blurred sideways
        from_edge = min(y, high - 1 - y) + .5
        if from_edge < 0:
            return None
        inset = 0 if from_edge >= radius else radius - math.sqrt(radius * radius - (radius - from_edge) ** 2)
        if inset not in lines:
            lines[inset] = [(math.erf((x - pad + .5 - inset) / root) - math.erf((x - pad + .5 - wide + inset) / root)) / 2 for x in range(half_w)]
        return lines[inset]

    full_w, full_h = wide + 2 * pad, high + 2 * pad
    rows = []
    for y in range(half_h):
        near = [(k, row) for k, i in zip(kernel, range(y - 2 * pad, y + 1)) if (row := line(i))]
        left = [round(255 * sum(k * row[x] for k, row in near) / total) for x in range(half_w)]
        rows.append(bytes(left + left[full_w - half_w - 1::-1]).ljust((full_w + 3) // 4 * 4, b"\0"))
    data = b"".join(rows + rows[full_h - half_h - 1::-1])
    return QImage(data, full_w, full_h, QImage.Format.Format_Alpha8).copy(), pad


class Theme:
    """The colors are attributes: theme.text, theme.changed. The painting calls take a painter and a box, on a widget or on a picture."""

    look = "console"            # how every slider is made, see caps.py

    def __init__(self):
        for name, value in COLORS.items():
            setattr(self, name, QColor(value))
        self.layers = tuple(QColor(c) for c in LAYERS)
        self.rem = 20.0
        self._fonts, self._kept, self._tiles, self._shadows = {}, {}, {}, {}

    # sizes and fonts

    def set_size(self, width: int, height: int) -> None:
        """Follow the window: 54 rem high and never less than 96 rem wide. Every widget with a restyle() hears of it."""
        rem = max(8.0, min(height / 54, width / 96))
        if rem == self.rem:
            return
        self.rem = rem
        for store in (self._fonts, self._kept, self._shadows):
            store.clear()
        if QApplication.instance():
            for widget in QApplication.allWidgets():
                if hasattr(widget, "restyle"):
                    widget.restyle()

    def px(self, rems: float) -> int:
        """Whole pixels, and at least one for anything that is there at all."""
        if rems < 0:
            return -self.px(-rems)
        return max(1, round(rems * self.rem)) if rems else 0

    def thin(self, rems: float) -> int:
        """The width of a line: rounded down, so thin lines stay thin."""
        return max(1, int(rems * self.rem))

    @property
    def rim(self) -> int:
        """Room every raised or sunken widget keeps around what it draws, for its shadow and its focus ring."""
        return self.px(.15)

    def font(self, rems: float, weight: int = 550, tabular: bool = False, narrow_zero: bool = False) -> QFont:
        """tabular: every figure as wide as the next. narrow_zero: for key names, where E0 must not read as the letter O."""
        tabular = tabular and not narrow_zero
        key = rems, weight, tabular
        if key not in self._fonts:
            font = QFont(f"QS7 Sofia {min(WEIGHTS, key=lambda w: abs(w - weight))}")
            font.setPixelSize(self.px(rems))
            font.setHintingPreference(QFont.HintingPreference.PreferVerticalHinting)
            if tabular:
                font.setFeature(QFont.Tag("tnum"), 1)
            self._fonts[key] = font
        return QFont(self._fonts[key])

    # the metal sheet

    def brushed(self, painter: QPainter, rect: QRect, base: QColor, light: bool = False, soft: bool = False) -> None:
        """Brushed metal. The strokes belong to the window, so neighbors look cut from one sheet.
        light: lit from above, for bars and big panels. soft: calmer strokes, for blue. Give the whole panel as rect."""
        painter.fillRect(rect, base)
        corner, room = self._place(painter)
        tile = self._tile("brushed-soft" if soft else "brushed", painter.device().devicePixelRatioF())
        painter.drawTiledPixmap(rect, tile, corner + painter.worldTransform().map(rect.topLeft()))
        if soft:
            painter.fillRect(rect, black(.14))
        if light:
            painter.fillRect(rect, fade(rect.top(), rect.bottom() + 1, (0, white(.045)), (.6, white(0))))
            painter.fillRect(rect.x(), rect.y(), rect.width(), self.thin(.06), white(.16))
        if base == self.ground:
            self._glow(painter, rect, corner + painter.worldTransform().map(QPoint()), room)

    def _glow(self, painter, rect, corner, room) -> None:
        """The light that falls on the middle left of the window."""
        across, high = 90 * self.rem, 34 * self.rem
        gradient = QRadialGradient(0, 0, across)
        gradient.setColorAt(0, white(.055))
        gradient.setColorAt(.7, white(0))
        painter.save()
        painter.setClipRect(rect, Qt.ClipOperation.IntersectClip)
        painter.translate(room.width() * .24 - corner.x(), room.height() * .3 - corner.y())
        painter.scale(1, high / across)
        painter.fillRect(QRectF(-across, -across, 2 * across, 2 * across), gradient)
        painter.restore()

    @staticmethod
    def _place(painter) -> tuple[QPoint, QSize]:
        """Where the thing being painted sits in its window, and how big that window is."""
        device = painter.device()
        if isinstance(device, QWidget):
            return device.mapTo(device.window(), QPoint()), device.window().size()
        return QPoint(), QSize(device.width(), device.height())

    def _tile(self, name: str, sharp: float) -> QPixmap:
        """One dot of the texture is one dot of the screen, whatever the display scaling."""
        if (name, sharp) not in self._tiles:
            tile = QPixmap(str(ASSETS / "textures" / f"{name}.png"))
            tile.setDevicePixelRatio(sharp)
            self._tiles[name, sharp] = tile
        return self._tiles[name, sharp]

    # what is sunk into it and what stands up from it

    def well(self, painter: QPainter, rect: QRect, base: QColor | None = None) -> None:
        """Pebbled plastic, sunk in. For everything that is dragged or listed."""
        base = base or self.well_base

        def draw(p, box):
            r = self.rem * .2
            self._round(p, box.translated(0, self.thin(.06)), r, white(.13))
            self._round(p, box, r, base)
            p.setClipPath(self._path(box, r))
            p.drawTiledPixmap(box.toRect(), self._tile("grain", p.device().devicePixelRatioF()))
            p.setClipping(False)
            self._shadow(p, box, r, .14, .28, .75, inside=True)
            self._outline(p, box, r, self.thin(.05), self.well_edge)
        self._keep(painter, ("well", base.rgba()), rect, draw)

    def raised(self, painter: QPainter, rect: QRect, base: QColor | None = None, down: bool = False,
               edge: QColor | None = None, shine: bool = True) -> None:
        """A button. down: held or switched on, so pushed in. shine: lighter toward the top."""
        base, edge = base or self.btn, edge or self.btn_edge

        def draw(p, box):
            r, b = self.rem * .2, self.thin(.08)
            inner = box.adjusted(b, b, -b, -b)
            if not down:
                self._shadow(p, box, r, .09, .12, .55)
            self._round(p, box, r, edge)
            self._round(p, inner, r - b, base)
            if down:
                self._shadow(p, inner, r - b, .1, .16, .55, inside=True)
            else:
                if shine:
                    self._round(p, inner, r - b, fade(inner.top(), inner.bottom(), (0, white(.07)), (1, white(0))))
                self._top_light(p, inner, r - b, self.thin(.06), self.btn_light)
        self._keep(painter, ("raised", base.rgba(), edge.rgba(), down, shine), rect, draw)

    def number_box(self, painter: QPainter, rect: QRect, changed: bool = False) -> None:
        """Sunk in, never the same as a button. Amber when changed."""
        def draw(p, box):
            r, b = self.rem * .2, self.thin(.08)
            inner = box.adjusted(b, b, -b, -b)
            if not changed:
                self._round(p, box.translated(0, self.thin(.06)), r, white(.14))
            self._round(p, box, r, self.on_changed if changed else self.well_edge)
            self._round(p, inner, r - b, self.changed_high if changed else self.well_low)
            if not changed:
                self._shadow(p, inner, r - b, .1, .16, .55, inside=True)
        self._keep(painter, ("box", changed), rect, draw)

    def cap(self, painter: QPainter, rect: QRectF, style: str = "slider") -> None:
        """What he takes hold of: white with a dark line. style: "slider", "small", "fader", or "end" for the end of a block on the keys."""
        def draw(p, box):
            fader, end = style == "fader", style == "end"
            if self.look != "flat" and not end:
                caps.cap(self, p, box, self.look, not fader, style == "small")
                return
            r = self.rem * {"slider": .16, "small": .12, "fader": .2, "end": .25}[style]
            self._shadow(p, box, r, *{"fader": (.16, .3), "end": (.14, .28)}.get(style, (.1, .18)), .6)
            if end:
                across = QLinearGradient(box.left(), 0, box.right(), 0)
                for at, color in ((0, "#c3c8d2"), (.45, "#ffffff"), (1, "#d5d9e0")):
                    across.setColorAt(at, QColor(color))
                self._round(p, box, r, self.grab_mark)
                b = self.thin(.1)
                self._round(p, box.adjusted(b, b, -b, -b), r - b, across)
                wide = self.thin(.12)
                for x in (box.left() + self.px(.4), box.right() - self.px(.4) - wide):
                    p.fillRect(QRectF(x, box.top() + self.px(.9), wide, box.height() - 2 * self.px(.9)), self.grab_mark)
            elif fader:
                metal = (0, "#ffffff"), (.38, "#d5d9e0"), (.5, "#aeb4c0"), (.62, "#dfe3e9"), (1, "#c3c8d2")
                self._round(p, box, r, fade(box.top(), box.bottom(), *metal))
                self._top_light(p, box, r, self.thin(.05), QColor("#ffffff"))
                p.fillRect(QRectF(box.left(), box.center().y() - self.px(.14) // 2, box.width(), self.px(.14)), self.grab_mark)
            else:
                self._round(p, box, r, fade(box.top(), box.bottom(), (0, "#ffffff"), (1, "#c3c8d2")))
                wide, gap = (2 * self.px(.05), self.px(.22)) if style == "small" else (2 * self.px(.06), self.px(.28))
                p.fillRect(QRectF(box.center().x() - wide / 2, box.top() + gap, wide, box.height() - 2 * gap), self.grab_mark)
        self._keep(painter, ("cap", style, self.look), rect, draw)

    def plate(self, painter: QPainter, rect: QRect, base: QColor | None = None, selected: bool = False) -> None:
        """A block that can be carried around, like the parts on the key map."""
        base = base or (self.select if selected else self.block)

        def draw(p, box):
            r, b = self.rem * .2, self.thin(.2) if selected else 0
            inner = box.adjusted(b, b, -b, -b)
            self._shadow(p, box, r, .16, .3, .55)
            self._round(p, box, r, self.select_edge if selected else base)
            self._round(p, inner, r - b, base)
            shine = ((0, white(.04)), (.55, black(.1)), (1, black(.1))) if selected else ((0, white(.05)), (.45, white(0)), (1, white(0)))
            self._round(p, inner, r - b, fade(inner.top(), inner.bottom(), *shine))
            self._top_light(p, inner, r - b, self.thin(.07), white(.2))
        self._keep(painter, ("plate", base.rgba(), selected), rect, draw)

    def amber(self, painter: QPainter, rect: QRectF, rems: float = .15) -> None:
        """The flat amber behind something changed since the last save."""
        painter.save()
        painter.setRenderHint(AA)
        self._round(painter, QRectF(rect), rems * self.rem, self.changed)
        painter.restore()

    def ring(self, painter: QPainter, rect: QRectF, rems: float = .3, color: QColor | None = None) -> None:
        """Where the keys go. White, because blue already means what he is working on."""
        painter.save()
        painter.setRenderHint(AA)
        self._outline(painter, QRectF(rect), rems * self.rem, self.thin(.12), color or self.text)
        painter.restore()

    def changed_frame(self, painter: QPainter, rect: QRect, amber: bool = True) -> None:
        """The panel that lists changes: the amber outline, or a quiet one when there are none."""
        painter.save()
        painter.setRenderHint(AA)
        self._round(painter, QRectF(rect), self.rem * .2, self.changed if amber else self.line)
        wide = self.thin(.15 if amber else .05)
        self.brushed(painter, rect.adjusted(wide, wide, -wide, -wide), self.high)
        painter.restore()

    def sunk_edge(self, painter: QPainter, rect: QRect) -> None:
        """The shadow along the top of something sunk between other parts."""
        self._keep(painter, ("sunk",), rect, lambda p, box: self._shadow(p, box, 0, .1, .16, .55, inside=True))

    def dot_shadow(self, painter: QPainter, middle: QPointF, radius: float) -> None:
        """The shadow under a round point."""
        radius = round(radius)
        self._keep(painter, ("dot",), QRectF(middle.x() - radius, middle.y() - radius, 2 * radius, 2 * radius),
                   lambda p, box: self._shadow(p, box, radius, .1, .2, .6))

    def glass_shadow(self, painter: QPainter, rect: QRect) -> None:
        """Along the top of the display, which lies behind the panel."""
        self._shadow(painter, QRectF(rect), 0, .12, .22, .45, inside=True)

    def switch(self, painter: QPainter, rect: QRect, on: bool, hover: bool = False) -> None:
        """The sliding part of a switch: filled with the knob to the right when on, hollow when off."""
        def draw(p, box):
            r, b, pad = self.rem * .2, self.thin(.1), self.thin(.12)
            inner = box.adjusted(b, b, -b, -b)
            self._round(p, box, r, self.fill if on else self.grab)
            self._round(p, inner, r - b, self.fill if on else self.well_low)
            self._shadow(p, inner, r - b, .1, .16, .55, inside=True)
            knob = inner.adjusted(pad, pad, -pad, -pad)
            knob.setWidth(self.px(.8))
            if on:
                knob.moveRight(inner.right() - pad)
            self._round(p, knob, self.rem * .08, self.on_block)
            if hover:
                self._outline(p, box, r, b, self.select_edge)
        self._keep(painter, ("switch", on, hover), rect, draw)

    def swatch(self, painter: QPainter, x: float, middle: float, color: QColor | None) -> None:
        """A layer's color, always beside its name. None: hollow, the layer is off."""
        box = QRectF(x, round(middle - self.rem * .2), self.px(1.4), self.px(.4))
        painter.save()
        painter.setRenderHint(AA)
        if color:
            self._round(painter, box, self.rem * .08, color)
        else:
            self._outline(painter, box, self.rem * .08, self.thin(.1), self.soft)
        painter.restore()

    # the tools the finish is made with

    def _keep(self, painter, name, rect, draw) -> None:
        """Draw it once for each size and keep the picture, so moving things only copies."""
        rect = QRectF(rect)
        sharp = painter.device().devicePixelRatioF()
        key = name, rect.width(), rect.height(), sharp
        margin = self.px(.6)
        if key not in self._kept:
            if len(self._kept) > 600:
                self._kept.clear()
            picture = QPixmap(math.ceil((rect.width() + 2 * margin) * sharp), math.ceil((rect.height() + 2 * margin) * sharp))
            picture.setDevicePixelRatio(sharp)
            picture.fill(Qt.GlobalColor.transparent)
            p = QPainter(picture)
            p.setRenderHint(AA)
            draw(p, QRectF(margin, margin, rect.width(), rect.height()))
            p.end()
            self._kept[key] = picture
        painter.drawPixmap(rect.topLeft() - QPointF(margin, margin), self._kept[key])

    @staticmethod
    def _path(box, radius) -> QPainterPath:
        path = QPainterPath()
        path.addRoundedRect(box, max(0, radius), max(0, radius))
        return path

    def _round(self, p, box, radius, brush) -> None:
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(brush)
        p.drawRoundedRect(box, max(0, radius), max(0, radius))

    def _outline(self, p, box, radius, width, color) -> None:
        """A line that stays inside the box."""
        half = width / 2
        p.setPen(QPen(color, width))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(box.adjusted(half, half, -half, -half), max(0, radius - half), max(0, radius - half))

    def _top_light(self, p, box, radius, width, color) -> None:
        """The bright line where light catches the top edge."""
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawPath(self._path(box, radius).subtracted(self._path(box.translated(0, width), radius)))

    def _shadow(self, p, box, radius, drop, blur, strength, inside=False) -> None:
        """A soft shadow under a box, or inside its top edge as if it were sunk in. drop and blur are in rem."""
        sharp = p.device().devicePixelRatioF()
        layer = QImage(p.device().width(), p.device().height(), QImage.Format.Format_ARGB32_Premultiplied)
        layer.setDevicePixelRatio(sharp)
        layer.fill(Qt.GlobalColor.black if inside else Qt.GlobalColor.transparent)
        q = QPainter(layer)
        q.setRenderHint(AA)
        if inside:
            q.setCompositionMode(MODE.CompositionMode_DestinationOut)
        self._soft_box(q, box.translated(0, drop * self.rem), radius, blur * self.rem / 2, sharp)
        q.setCompositionMode(MODE.CompositionMode_DestinationOut)
        shape = self._path(box, radius)
        if inside:
            everything = QPainterPath()
            everything.addRect(QRectF(0, 0, layer.width(), layer.height()))
            shape = everything.subtracted(shape)
        q.fillPath(shape, Qt.GlobalColor.black)
        q.end()
        p.setOpacity(strength)
        p.drawImage(QPointF(0, 0), layer)
        p.setOpacity(1)

    def _soft_box(self, q, box, radius, sigma, sharp) -> None:
        """The blurred box, cut in nine so a small one serves every size."""
        sigma, radius = sigma * sharp, radius * sharp
        reach = 2 * (math.ceil(3 * sigma) + math.ceil(radius)) + 1
        wide, high = round(box.width() * sharp), round(box.height() * sharp)
        key = min(wide, reach), min(high, reach), round(radius, 1), round(sigma, 2)
        if key not in self._shadows:
            self._shadows[key] = _blurred(*key)
        image, pad = self._shadows[key]

        def cuts(size, full, start):
            half = (size + 2 * pad) // 2
            return ((0, half, start - pad, half), (half, 1, start - pad + half, full - size + 1),
                    (half + 1, size + 2 * pad - half - 1, start - pad + half + full - size + 1, size + 2 * pad - half - 1))
        q.save()
        q.setRenderHint(AA, False)
        q.scale(1 / sharp, 1 / sharp)
        for sx, sw, x, w in cuts(key[0], wide, box.x() * sharp):
            for sy, sh, y, h in cuts(key[1], high, box.y() * sharp):
                q.drawImage(QRectF(x, y, w, h), image, QRectF(sx, sy, sw, sh))
        q.restore()


theme = Theme()

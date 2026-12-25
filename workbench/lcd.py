"""The QS7's own display: 5 by 7 dots for every character, dark on green."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QSizePolicy, QWidget

from .theme import AA, theme
from .widgets import Part

_T = """
  0000000000|!00005F0000|"0007000700|#147F147F14|$242A7F2A12|%2313086462|&3649552250|'0005030000|(001C224100|)0041221C00
* 082A1C2A08|+08083E0808|,0050300000|-0808080808|.0060600000|/2010080402|:0036360000|;0056360000|<0814224100|=1414141414
> 0041221408|?0201510906|@324979413E|[007F414100|]0041417F00|_4040404040
0 3E5149453E|100427F4000|24261514946|32141454B31|41814127F10|52745454539|63C4A494930|70171090503|83649494936|9064949291E
A 7E1111117E|B7F49494936|C3E41414122|D7F4141221C|E7F49494941|F7F09090901|G3E4149497A|H7F0808087F|I00417F4100|J2040413F01
K 7F08142241|L7F40404040|M7F020C027F|N7F0408107F|O3E4141413E|P7F09090906|Q3E4151215E|R7F09192946|S4649494931|T01017F0101
U 3F4040403F|V1F2040201F|W3F4038403F|X6314081463|Y0708700807|Z6151494543
a 2054545478|b7F48444438|c3844444420|d384444487F|e3854545418|f087E090102|g0C5252523E|h7F08040478|i00447D4000|j2040443D00
k 7F10284400|l00417F4000|m7C04180478|n7C08040478|o3844444438|p7C14141408|q081414187C|r7C08040408|s4854545420|t043F444020
u 3C4040207C|v1C2040201C|w3C4030403C|x4428102844|y0C5050503C|z4464544C44
"""
FONT: dict[str, list[int]] = {}
for _line in _T.strip("\n").split("\n"):
    for _item in _line.split("|"):
        _hexes = _item[1:].strip()
        FONT[_item[0]] = [int(_hexes[i:i + 2], 16) for i in range(0, 10, 2)]


class Lcd(Part, QWidget):
    """The two lines as the QS7 shows them. A character it does not have shows as a space."""

    def __init__(self, columns: int = 16, parent: QWidget | None = None):
        super().__init__(parent)
        self.columns, self.lines = columns, ("", "")
        self._picture = None
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.set_lines("", "")

    def set_lines(self, a: str, b: str) -> None:
        self.lines = tuple("".join(ch if ch in FONT else " " for ch in line)[:self.columns].ljust(self.columns) for line in (a, b))
        self.setAccessibleName("QS7 display: " + " / ".join(line.strip() for line in self.lines))
        self._picture = None
        self.update()

    def _dot(self) -> float:
        """From one dot to the next. The two lines are 16 dots high with the gap between them."""
        return 2.02 * theme.rem / 16.86

    def sizeHint(self) -> QSize:
        return QSize(round((self.columns * 6 - .14) * self._dot()) + 2 * theme.px(.55), theme.px(2.5))

    def restyle(self) -> None:
        self._picture = None
        super().restyle()

    def resizeEvent(self, e):
        self._picture = None

    def _draw(self) -> QPixmap:
        sharp = self.devicePixelRatioF()
        picture = QPixmap(self.size() * sharp)
        picture.setDevicePixelRatio(sharp)
        picture.fill(theme.lcd)
        p = QPainter(picture)
        p.setRenderHint(AA)
        p.setPen(Qt.PenStyle.NoPen)
        step, edge = self._dot(), theme.thin(.1)
        left = (self.width() - (self.columns * 6 - .14) * step) / 2 + .36 * step
        top = (self.height() - edge - 16.86 * step) / 2 + .5 * step
        for color, wanted in ((theme.lcd_idle, 0), (theme.lcd_dot, 1)):
            p.setBrush(color)
            for r, line in enumerate(self.lines):
                for c, ch in enumerate(line):
                    for x, column in enumerate(FONT[ch]):
                        for y in range(7):
                            if column >> y & 1 == wanted:
                                p.drawRect(QRectF(left + (c * 6 + x) * step, top + (r * 9 + y) * step, .86 * step, .86 * step))
        p.fillRect(0, self.height() - edge, self.width(), edge, theme.lcd_low)
        theme.glass_shadow(p, self.rect())
        p.end()
        return picture

    def paintEvent(self, e):
        if self._picture is None or self._picture.devicePixelRatioF() != self.devicePixelRatioF():
            self._picture = self._draw()
        QPainter(self).drawPixmap(0, 0, self._picture)

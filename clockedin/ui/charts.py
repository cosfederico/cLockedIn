"""Small charts for the dashboards, painted with Qt (no chart library): thin bars on a recessive grid, one axis,
a legend when there is more than one thing to tell apart, and the exact value on hover.

Colours come from the theme: chart_a (blue, the main series, or 'less than the contract'), chart_over (red, 'more than
the contract') and chart_b (orange, the default for negative bars); each validated against chart_a for colour-blind
separation and contrast in light and dark mode."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from clockedin.model import fmt_hours
from clockedin.ui import theme


def _nice_step(span: float, ticks: int = 4, unit: int = 60) -> float:
    """A round step (1, 2, 5, 10, 20, 50… units; minutes by default, so whole hours) giving about `ticks` grid
    lines."""
    for n in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000):
        if span / (n * unit) <= ticks:
            return n * unit
    return span / ticks


class BarChart(QWidget):
    """One bar per category (minutes), optionally a marker per bar (e.g. the contract) and signed values
    (bars above the line in chart_a, below in chart_b). With `over`, the part of a bar above its marker is drawn in
    that colour, so what goes beyond the contract stands out. With `stack`, more values sit on top of each bar."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.labels, self.values, self.markers, self.signed, self.legend = [], [], None, False, []
        self.over: str | None = None
        self.colors = ('chart_a', 'chart_b')
        self.tips: list[str] = []
        self.stack: list[tuple[list[int], str]] = []
        self.unit, self.fmt = 60, fmt_hours
        self.setMinimumHeight(220)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)

    def set_data(self, labels: list[str], values: list[int], markers: list[int] | None = None, signed: bool = False,
                 legend: list[tuple[str, str, str]] | None = None, tips: list[str] | None = None,
                 over: str | None = None, colors: tuple[str, str] = ('chart_a', 'chart_b'),
                 stack: list[tuple[list[int], str]] | None = None, unit: int = 60, fmt=fmt_hours) -> None:
        """legend: (text, 'bar' or 'line', colour token). tips: hover text per bar. over: colour token for the part of
        a bar above its marker. colors: tokens for positive and negative bars. stack: layers (values, colour token)
        drawn on top of the bars, in order. unit and fmt: the axis step unit and labels (minutes as hours by default;
        1 and str for counts)."""
        self.labels, self.values, self.markers, self.signed, self.over = labels, values, markers, signed, over
        self.colors, self.stack, self.unit, self.fmt = colors, stack or [], unit, fmt
        self.legend, self.tips = legend or [], tips or []
        self.update()

    def _plot(self) -> QRectF:
        return QRectF(48, 30 if self.legend else 10, self.width() - 56, self.height() - (30 if self.legend else 10) - 24)

    def _range(self) -> tuple[float, float, float]:
        vals = list(self.values) + list(self.markers or []) + [self._top(i) for i in range(len(self.values))]
        hi, lo = max(vals + [0]), min(vals + [0])
        step = _nice_step(max(hi - lo, self.unit), unit=self.unit)
        return (lo // step) * step if lo < 0 else 0, -(-hi // step) * step if hi > 0 else step, step

    def _top(self, i: int) -> int:
        return self.values[i] + sum(layer[i] for layer, _ in self.stack)

    def _slot(self, i: int, plot: QRectF) -> QRectF:
        w = plot.width() / max(1, len(self.values))
        return QRectF(plot.left() + i * w, plot.top(), w, plot.height())

    def paintEvent(self, _):
        if not self.values:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        plot = self._plot()
        lo, hi, step = self._range()
        y = lambda v: plot.bottom() - (v - lo) / (hi - lo) * plot.height()  # noqa: E731
        small = QFont(self.font())
        small.setPointSizeF(self.font().pointSizeF() * 0.85)
        p.setFont(small)
        v = lo
        while v <= hi + 1e-6:  # recessive grid, labelled in hours
            p.setPen(QPen(theme.color('strong' if v == 0 else 'border'), 1))
            p.drawLine(QPointF(plot.left(), y(v)), QPointF(plot.right(), y(v)))
            p.setPen(theme.color('muted'))
            p.drawText(QRectF(0, y(v) - 8, plot.left() - 6, 16), Qt.AlignRight | Qt.AlignVCenter,
                       self.fmt(int(v), signed=True) if self.signed and v != 0 else self.fmt(int(v)))
            v += step
        for i, value in enumerate(self.values):
            slot = self._slot(i, plot)
            width = min(26.0, slot.width() * 0.5)
            x = slot.center().x() - width / 2
            color = theme.color(self.colors[1] if self.signed and value < 0 else self.colors[0])
            split = self.markers[i] if self.over and self.markers and value > self.markers[i] > 0 else None
            if self._top(i) > value:  # stacked layers, a 2px surface gap between them, the topmost one rounded
                parts = [(value, color)] + [(layer[i], theme.color(token)) for layer, token in self.stack]
                parts = [(n, c) for n, c in parts if n]
                base = 0
                for k, (n, c) in enumerate(parts):
                    gap = 2 if k else 0
                    if k == len(parts) - 1:
                        self._bar(p, x, width, y(base + n), y(base) - gap, c)
                    else:
                        p.fillRect(QRectF(x, y(base + n), width, y(base) - gap - y(base + n)), c)
                    base += n
            elif split is None:
                self._bar(p, x, width, y(value), y(0), color)
            else:  # up to the marker in the main colour, the rest in `over`, a 2px surface gap between them
                p.fillRect(QRectF(x, y(split), width, y(0) - y(split)), color)
                self._bar(p, x, width, y(value), y(split) - 2, theme.color(self.over))
            if self.markers:
                p.setPen(QPen(theme.color('text'), 2))
                p.drawLine(QPointF(x - 5, y(self.markers[i])), QPointF(x + width + 5, y(self.markers[i])))
            p.setPen(theme.color('muted'))
            p.drawText(QRectF(slot.left(), plot.bottom() + 4, slot.width(), 18), Qt.AlignCenter, self.labels[i])
        x = self.width() - 8  # legend, top right, right to left
        metrics = QFontMetricsF(small)
        for text, kind, token in reversed(self.legend):
            w = metrics.horizontalAdvance(text)
            x -= w
            p.setPen(theme.color('muted'))
            p.drawText(QRectF(x, 4, w, 18), Qt.AlignVCenter, text)
            x -= 18
            if kind == 'bar':
                p.setPen(Qt.NoPen)
                p.setBrush(theme.color(token))
                p.drawRoundedRect(QRectF(x, 8, 12, 10), 2, 2)
            else:
                p.setPen(QPen(theme.color(token), 2))
                p.drawLine(QPointF(x, 13), QPointF(x + 12, 13))
            x -= 14
        p.end()

    @staticmethod
    def _bar(p: QPainter, x: float, width: float, end: float, base: float, color: QColor):
        """A bar from `base` to the data `end` (y coordinates): rounded at the data end, square on the base."""
        top, bottom = sorted((end, base))
        if bottom - top < 1:
            return
        p.setPen(Qt.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(QRectF(x, top, width, bottom - top), 4, 4)
        h = min(4, bottom - top)
        p.fillRect(QRectF(x, bottom - h, width, h) if end < base else QRectF(x, top, width, h), color)

    def mouseMoveEvent(self, event):
        plot = self._plot()
        for i in range(len(self.values)):
            if self._slot(i, plot).contains(event.position()) and i < len(self.tips):
                QToolTip.showText(event.globalPosition().toPoint(), self.tips[i], self)
                return
        QToolTip.hideText()


class PieChart(QWidget):
    """A ring of slices in a fixed order (the colour stays with the thing it stands for), the total in the middle and
    a legend that names every slice with its value, in hours or as a percentage (set_percent)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items: list[tuple[str, int, QColor]] = []
        self.percent = False
        self.setMinimumHeight(200)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)

    def set_data(self, items: list[tuple[str, int, QColor]]) -> None:
        self.items = [i for i in items if i[1] > 0]
        self.setFixedHeight(max(200, 28 * len(self.items) + 20))
        self.update()

    def set_percent(self, on: bool) -> None:
        self.percent = on
        self.update()

    def total(self) -> int:
        return sum(m for _, m, _ in self.items)

    def text(self, minutes: int) -> str:
        return f'{minutes / self.total() * 100:.0f}%' if self.percent else fmt_hours(minutes)

    def _ring(self) -> QRectF:
        side = min(self.height() - 16, self.width() * 0.45)
        return QRectF(8, (self.height() - side) / 2, side, side)

    def paintEvent(self, _):
        if not self.items:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        ring, total = self._ring(), self.total()
        angle = 90 * 16  # from 12 o'clock, clockwise
        p.setPen(QPen(theme.color('surface'), 2))  # a thin gap between slices
        for _, minutes, color in self.items:
            span = -round(minutes / total * 360 * 16)
            p.setBrush(color)
            p.drawPie(ring, angle, span)
            angle += span
        hole = ring.adjusted(ring.width() * 0.22, ring.height() * 0.22, -ring.width() * 0.22, -ring.height() * 0.22)
        p.setPen(Qt.NoPen)
        p.setBrush(theme.color('surface'))
        p.drawEllipse(hole)
        big = QFont(self.font())
        big.setPointSizeF(self.font().pointSizeF() * 1.35)
        big.setBold(True)
        p.setFont(big)
        p.setPen(theme.color('text'))
        p.drawText(hole.adjusted(0, -10, 0, -10), Qt.AlignCenter, fmt_hours(total))
        p.setFont(self.font())
        p.setPen(theme.color('muted'))
        p.drawText(hole.adjusted(0, 22, 0, 22), Qt.AlignCenter, self.tr('total'))
        metrics = QFontMetricsF(self.font())
        left = ring.right() + 24
        value_w = max(metrics.horizontalAdvance(self.text(m)) for _, m, _ in self.items) + 4
        top = (self.height() - 28 * len(self.items)) / 2
        for i, (name, minutes, color) in enumerate(self.items):  # legend: swatch, name, value
            y = top + i * 28
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawRoundedRect(QRectF(left, y + 8, 12, 12), 3, 3)
            p.setPen(theme.color('text'))
            name_w = self.width() - left - 22 - value_w - 8
            p.drawText(QRectF(left + 20, y, name_w, 28), Qt.AlignLeft | Qt.AlignVCenter,
                       metrics.elidedText(name, Qt.ElideRight, name_w))
            p.drawText(QRectF(self.width() - value_w - 4, y, value_w, 28), Qt.AlignRight | Qt.AlignVCenter,
                       self.text(minutes))
        p.end()

    def mouseMoveEvent(self, event):
        import math
        ring, pos = self._ring(), event.position()
        dx, dy = pos.x() - ring.center().x(), ring.center().y() - pos.y()
        if not self.items or math.hypot(dx, dy) > ring.width() / 2 or math.hypot(dx, dy) < ring.width() * 0.28:
            QToolTip.hideText()
            return
        clockwise = (90 - math.degrees(math.atan2(dy, dx))) % 360  # degrees from 12 o'clock
        acc, total = 0.0, self.total()
        for name, minutes, _ in self.items:
            acc += minutes / total * 360
            if clockwise <= acc:
                QToolTip.showText(event.globalPosition().toPoint(),
                                  f'{name}: {fmt_hours(minutes)} ({minutes / total * 100:.0f}%)', self)
                return

"""Small charts for the dashboards, painted with Qt (no chart library): thin bars on a recessive grid, one axis,
a legend when there is more than one thing to tell apart, and the exact value on hover.

Colours come from the theme: chart_a (blue, the main series or 'more than the contract') and chart_b (orange,
'less than the contract'); both validated for colour-blind separation and contrast in light and dark mode."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QFont, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from clockedin.model import fmt_hours
from clockedin.ui import theme


def _nice_step(span: float, ticks: int = 4) -> float:
    """A round step in minutes (whole hours, 2, 5, 10, 20, 50 h…) giving about `ticks` grid lines."""
    for hours in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000):
        if span / (hours * 60) <= ticks:
            return hours * 60
    return span / ticks


class BarChart(QWidget):
    """One bar per category (minutes), optionally a marker per bar (e.g. the contract) and signed values
    (bars above the line in chart_a, below in chart_b)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.labels, self.values, self.markers, self.signed, self.legend = [], [], None, False, []
        self.tips: list[str] = []
        self.setMinimumHeight(220)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMouseTracking(True)

    def set_data(self, labels: list[str], values: list[int], markers: list[int] | None = None, signed: bool = False,
                 legend: list[tuple[str, str, str]] | None = None, tips: list[str] | None = None) -> None:
        """legend: (text, 'bar' or 'line', colour token). tips: hover text per bar."""
        self.labels, self.values, self.markers, self.signed = labels, values, markers, signed
        self.legend, self.tips = legend or [], tips or []
        self.update()

    def _plot(self) -> QRectF:
        return QRectF(48, 30 if self.legend else 10, self.width() - 56, self.height() - (30 if self.legend else 10) - 24)

    def _range(self) -> tuple[float, float, float]:
        vals = list(self.values) + list(self.markers or [])
        hi, lo = max(vals + [0]), min(vals + [0])
        step = _nice_step(max(hi - lo, 60))
        return (lo // step) * step if lo < 0 else 0, -(-hi // step) * step if hi > 0 else step, step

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
                       fmt_hours(int(v), signed=self.signed and v != 0))
            v += step
        for i, value in enumerate(self.values):
            slot = self._slot(i, plot)
            width = min(26.0, slot.width() * 0.5)
            x = slot.center().x() - width / 2
            top, bottom = sorted((y(value), y(0)))
            color = theme.color('chart_b' if self.signed and value < 0 else 'chart_a')
            if bottom - top >= 1:
                p.setPen(Qt.NoPen)
                p.setBrush(color)
                p.drawRoundedRect(QRectF(x, top, width, bottom - top), 4, 4)
                square = QRectF(x, bottom - min(4, bottom - top), width, min(4, bottom - top)) if value >= 0 else \
                    QRectF(x, top, width, min(4, bottom - top))
                p.fillRect(square, color)  # rounded only at the data end, square on the baseline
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

    def mouseMoveEvent(self, event):
        plot = self._plot()
        for i in range(len(self.values)):
            if self._slot(i, plot).contains(event.position()) and i < len(self.tips):
                QToolTip.showText(event.globalPosition().toPoint(), self.tips[i], self)
                return
        QToolTip.hideText()


class HBarChart(QWidget):
    """Horizontal bars, one per named thing, value written at the end (single series: one colour, no legend)."""
    ROW = 26

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items: list[tuple[str, int]] = []
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_data(self, items: list[tuple[str, int]]) -> None:
        self.items = items
        self.setFixedHeight(max(1, len(items)) * self.ROW + 8)
        self.update()

    def paintEvent(self, _):
        if not self.items:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        metrics = QFontMetricsF(self.font())
        label_w = min(self.width() * 0.4, max(metrics.horizontalAdvance(n) for n, _ in self.items) + 12)
        value_w = max(metrics.horizontalAdvance(fmt_hours(v)) for _, v in self.items) + 12
        top = max(v for _, v in self.items) or 1
        for i, (name, value) in enumerate(self.items):
            row = QRectF(0, 4 + i * self.ROW, self.width(), self.ROW)
            p.setPen(theme.color('text'))
            p.drawText(QRectF(0, row.top(), label_w - 8, row.height()), Qt.AlignRight | Qt.AlignVCenter,
                       metrics.elidedText(name, Qt.ElideRight, label_w - 8))
            span = (self.width() - label_w - value_w) * value / top
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color('chart_a'))
            p.drawRoundedRect(QRectF(label_w, row.top() + 6, max(span, 2), row.height() - 12), 4, 4)
            p.setPen(theme.color('muted'))
            p.drawText(QRectF(label_w + span + 6, row.top(), value_w, row.height()), Qt.AlignLeft | Qt.AlignVCenter,
                       fmt_hours(value))
        p.end()

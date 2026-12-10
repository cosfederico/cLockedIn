"""Week calendar (plan §7.1): 7 columns, 00-24 h, the expected schedule outlined, time blocks by activity."""
import datetime as dt
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

from clockedin.db import today
from clockedin.ui import theme
from clockedin.docs.build_docx import FULL_ABSENCE, schedule_intervals
from clockedin.fmt import formats
from clockedin.model import DAY, to_interval, to_min
from clockedin.rules import default_kind
from clockedin.ui.day_panel import ACTIVITY_COLORS
from clockedin.ui.month_model import KIND_TEXT, tr, weekday


@dataclass
class Block:
    rect: QRectF
    segment: dict
    day: dt.date


class WeekView(QWidget):
    """Click a block to edit it; double-click an empty spot to add extra hours there; click a day to select it."""
    segment_clicked = Signal(dict)
    add_requested = Signal(object, int)  # date, minute (rounded to 15)
    day_selected = Signal(object)

    HEADER, LEFT = 44, 44

    def __init__(self, conn, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.monday = dt.date.today() - dt.timedelta(days=dt.date.today().weekday())
        self.selected: dt.date | None = None
        self.days: list[dict] = []
        self.blocks: list[Block] = []
        self.setMinimumSize(560, 480)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)

    def set_week(self, day: dt.date, schedule, calendar) -> None:
        self.monday, self.selected = day - dt.timedelta(days=day.weekday()), day
        self.days = []
        for i in range(7):
            d = self.monday + dt.timedelta(days=i)
            row = self.conn.execute('SELECT kind FROM day WHERE date = ?', (d.isoformat(),)).fetchone()
            kind = row['kind'] if row else default_kind(d, schedule, calendar)
            segs = [dict(r) for r in self.conn.execute(
                "SELECT * FROM segment WHERE date = ? AND status != 'rejected' ORDER BY start", (d.isoformat(),))]
            self.days.append({'date': d, 'kind': kind, 'segments': segs,
                              'schedule': schedule_intervals(schedule.standard(d)) if kind == 'workday' else []})
        self.update()

    # --- geometry ----------------------------------------------------------------------------------------
    def _col(self, i: int) -> QRectF:
        w = (self.width() - self.LEFT - 4) / 7
        return QRectF(self.LEFT + i * w, self.HEADER, w, self.height() - self.HEADER - 4)

    def _y(self, minute: int) -> float:
        top, h = self.HEADER, self.height() - self.HEADER - 4
        return top + h * min(max(minute, 0), DAY) / DAY

    def _minute_at(self, y: float) -> int:
        h = self.height() - self.HEADER - 4
        return int((y - self.HEADER) / h * DAY)

    # --- painting ------------------------------------------------------------------------------------------
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        pal = self.palette()
        text, grid = pal.windowText().color(), pal.mid().color()
        fm, now = formats(self.conn), today(self.conn)
        p.setPen(QPen(grid))
        for hour in range(0, 25, 2):
            y = self._y(hour * 60)
            p.drawLine(QPointF(self.LEFT, y), QPointF(self.width() - 4, y))
            p.setPen(QPen(text))
            p.drawText(QRectF(0, y - 8, self.LEFT - 6, 16), Qt.AlignRight | Qt.AlignVCenter, f'{hour:02d}')
            p.setPen(QPen(grid))
        self.blocks = []
        for i, info in enumerate(self.days):
            col, d = self._col(i), info['date']
            if info['kind'] != 'workday':
                p.fillRect(col, QColor(128, 128, 128, 35))
            if d == self.selected:
                sel = theme.color('accent')
                sel.setAlpha(28)
                p.fillRect(col, sel)
            head = QRectF(col.left(), 2, col.width(), self.HEADER - 4)
            font = QFont(self.font())
            font.setBold(d == now)
            p.setFont(font)
            p.setPen(QPen(text))
            label = f'{weekday(d)} {fm.d_short(d)}'
            if info['kind'] in FULL_ABSENCE:
                label += '\n' + tr(KIND_TEXT[info['kind']])
            p.drawText(head, Qt.AlignCenter, label)
            p.setFont(self.font())
            p.setPen(QPen(grid))
            p.drawLine(QPointF(col.left(), self.HEADER), QPointF(col.left(), col.bottom()))
            p.setPen(QPen(text, 1, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            for s, e in info['schedule']:
                p.drawRect(QRectF(col.left() + 2, self._y(s), col.width() - 4, self._y(e) - self._y(s)))
            for seg in info['segments']:
                if seg['end']:
                    a, b = to_interval(seg['start'], seg['end'])
                elif d == now:  # open: up to now
                    n = dt.datetime.now()
                    a, b = to_min(seg['start']), max(n.hour * 60 + n.minute, to_min(seg['start']) + 5)
                else:
                    a, b = to_min(seg['start']), to_min(seg['start']) + 15
                rect = QRectF(col.left() + 6, self._y(a), col.width() - 12, max(3.0, self._y(b) - self._y(a)))
                color = ACTIVITY_COLORS.get(seg['activity'], QColor(120, 120, 120))
                confirmed = seg['status'] == 'confirmed' and seg['end']
                p.setPen(QPen(color.darker(140), 1.5, Qt.SolidLine if confirmed else Qt.DotLine))
                p.setBrush(QBrush(color if confirmed else QColor(color.red(), color.green(), color.blue(), 90)))
                p.drawRoundedRect(rect, 3, 3)
                if rect.height() > 14:
                    p.setPen(QPen(QColor(255, 255, 255)))
                    p.drawText(rect.adjusted(3, 1, -2, 0), Qt.AlignLeft | Qt.AlignTop,
                               f"{fm.t(seg['start'])}–{fm.t(seg['end']) if seg['end'] else '…'}")
                self.blocks.append(Block(rect, seg, d))
        p.end()

    # --- mouse -------------------------------------------------------------------------------------------
    def _day_at(self, x: float) -> dt.date | None:
        for i, info in enumerate(self.days):
            if self._col(i).left() <= x < self._col(i).right():
                return info['date']
        return None

    def mousePressEvent(self, event):
        pos = event.position()
        for b in reversed(self.blocks):
            if b.rect.contains(pos):
                self.day_selected.emit(b.day)
                self.segment_clicked.emit(b.segment)
                return
        d = self._day_at(pos.x())
        if d:
            self.day_selected.emit(d)

    def mouseDoubleClickEvent(self, event):
        pos = event.position()
        d = self._day_at(pos.x())
        if d and pos.y() > self.HEADER and not any(b.rect.contains(pos) for b in self.blocks):
            self.add_requested.emit(d, self._minute_at(pos.y()) // 15 * 15)

    def mouseMoveEvent(self, event):
        hit = next((b for b in self.blocks if b.rect.contains(event.position())), None)
        if hit:
            s = hit.segment
            self.setToolTip(f"{s['start']}–{s['end'] or '…'} · {s['activity']} · {s['source']} · {s['status']}"
                            + (f"\n{s['note']}" if s['note'] else ''))
        else:
            self.setToolTip('')

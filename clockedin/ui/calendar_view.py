"""Week calendar (plan §7.1): 7 columns, 00-24 h, the expected schedule outlined, time blocks by activity."""
import datetime as dt
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QPainter, QPen, QTextLayout
from PySide6.QtWidgets import QSizePolicy, QWidget

from clockedin.db import today
from clockedin.ui import theme
from clockedin.docs.build_docx import FULL_ABSENCE, schedule_intervals
from clockedin.fmt import formats
from clockedin.model import DAY, to_interval, to_min
from clockedin.rules import default_kind
from clockedin.ui.dialogs import ACTIVITIES, ACTIVITY_ICONS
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
    menu_requested = Signal(object, object)  # date, global position: right-click on a day

    HEADER, LEFT = 44, 44

    def __init__(self, conn, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.monday = dt.date.today() - dt.timedelta(days=dt.date.today().weekday())
        self.selected: dt.date | None = None
        self.days: list[dict] = []
        self.blocks: list[Block] = []
        self.pph: float | None = None  # zoom, pixels per hour (None: the whole day fits)
        self.scroll = 0.0
        self.setMinimumSize(560, 480)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMouseTracking(True)

    def set_week(self, day: dt.date, schedule, calendar) -> None:
        self.monday, self.selected = day - dt.timedelta(days=day.weekday()), day
        self.days = []
        for i in range(7):
            d = self.monday + dt.timedelta(days=i)
            row = self.conn.execute('SELECT kind, label FROM day WHERE date = ?', (d.isoformat(),)).fetchone()
            kind = row['kind'] if row else default_kind(d, schedule, calendar)
            segs = [dict(r) for r in self.conn.execute(
                "SELECT * FROM segment WHERE date = ? AND status != 'rejected' ORDER BY start", (d.isoformat(),))]
            self.days.append({'date': d, 'kind': kind, 'label': row and row['label'], 'segments': segs,
                              'schedule': schedule_intervals(schedule.standard(d)) if kind == 'workday' else []})
        self.update()

    # --- geometry: the day is 24 h tall at `pph` pixels per hour, scrolled by `scroll` pixels ---------------
    def _body_h(self) -> float:
        return max(1.0, self.height() - self.HEADER - 4)

    def _fit_pph(self) -> float:
        return self._body_h() / 24

    def _pph(self) -> float:
        return max(self._fit_pph(), self.pph or 0)

    def _max_scroll(self) -> float:
        return max(0.0, self._pph() * 24 - self._body_h())

    def _col(self, i: int) -> QRectF:
        w = (self.width() - self.LEFT - 4) / 7
        return QRectF(self.LEFT + i * w, self.HEADER, w, self._body_h())

    def _y(self, minute: int) -> float:
        return self.HEADER + self._pph() * min(max(minute, 0), DAY) / 60 - self.scroll

    def _minute_at(self, y: float) -> int:
        return int((y - self.HEADER + self.scroll) / self._pph() * 60)

    def set_zoom(self, pph: float, anchor_y: float | None = None) -> None:
        """Pixels per hour (the fit-the-day minimum up to 4 px a minute), keeping the minute under anchor_y still."""
        anchor_y = self.HEADER + self._body_h() / 2 if anchor_y is None else anchor_y
        minute = self._minute_at(anchor_y)
        self.pph = min(max(pph, self._fit_pph()), 240)
        self.scroll = min(max(0.0, minute / 60 * self._pph() - (anchor_y - self.HEADER)), self._max_scroll())
        self.update()

    def scroll_to(self, minute: int) -> None:
        self.scroll = min(max(0.0, minute / 60 * self._pph()), self._max_scroll())
        self.update()

    def wheelEvent(self, event):
        steps = event.angleDelta().y() / 120
        if event.modifiers() & Qt.ControlModifier:  # zoom around the pointer
            self.set_zoom(self._pph() * (1.25 ** steps), event.position().y())
        else:
            self.scroll = min(max(0.0, self.scroll - steps * 60), self._max_scroll())
            self.update()
        event.accept()

    def showEvent(self, event):
        super().showEvent(event)
        if self.pph is None:  # first time: a working day fills the view, from an hour before the first entry
            self.pph = self._body_h() / 14
            starts = [to_min(seg['start']) for info in self.days for seg in info['segments']] + \
                     [s for info in self.days for s, _ in info['schedule']]
            self.scroll_to(max(0, (min(starts) if starts else 8 * 60) - 60))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.scroll = min(self.scroll, self._max_scroll())

    # --- painting ------------------------------------------------------------------------------------------
    def _grid(self) -> tuple[int, int]:
        """(minutes between labelled lines, minutes between faint lines): more detail as you zoom in."""
        pph = self._pph()
        if pph < 28:
            return 120, 0
        if pph < 56:
            return 60, 0
        if pph < 110:
            return 60, 30
        if pph < 180:
            return 60, 15
        return 30, 15

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        text, grid = theme.color('text'), theme.color('border')
        muted = theme.color('muted')
        fm, now = formats(self.conn), today(self.conn)
        body = QRectF(self.LEFT, self.HEADER, self.width() - self.LEFT - 4, self._body_h())
        major, minor = self._grid()
        p.save()
        p.setClipRect(QRectF(0, self.HEADER, self.width(), self._body_h()))
        for i, info in enumerate(self.days):  # day backgrounds
            col = self._col(i)
            if info['kind'] != 'workday':
                p.fillRect(col, QColor(128, 128, 128, 30))
            if info['date'] == self.selected:
                sel = theme.color('accent')
                sel.setAlpha(26)
                p.fillRect(col, sel)
        small = QFont(self.font())
        small.setPointSizeF(self.font().pointSizeF() * 0.85)
        p.setFont(small)
        for minute in range(0, DAY + 1, minor or major):  # grid, finer as you zoom
            y = self._y(minute)
            if not self.HEADER - 1 <= y <= self.height():
                continue
            labelled = minute % major == 0
            p.setPen(QPen(grid, 1, Qt.SolidLine if labelled else Qt.DotLine))
            p.drawLine(QPointF(self.LEFT, y), QPointF(body.right(), y))
            if labelled:
                p.setPen(QPen(muted))
                p.drawText(QRectF(0, y - 8, self.LEFT - 6, 16), Qt.AlignRight | Qt.AlignVCenter,
                           fm.t(minute % DAY) if minute % 60 else f'{minute // 60:02d}')
        self.blocks = []
        for i, info in enumerate(self.days):
            col, d = self._col(i), info['date']
            p.setPen(QPen(grid))
            p.drawLine(QPointF(col.left(), self.HEADER), QPointF(col.left(), col.bottom()))
            p.setPen(QPen(muted, 1, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            for s, e in info['schedule']:
                p.drawRoundedRect(QRectF(col.left() + 2, self._y(s), col.width() - 4, self._y(e) - self._y(s)), 4, 4)
            for seg in info['segments']:
                if seg['end']:
                    a, b = to_interval(seg['start'], seg['end'])
                elif d == now:  # open: up to now
                    n = dt.datetime.now()
                    a, b = to_min(seg['start']), max(n.hour * 60 + n.minute, to_min(seg['start']) + 5)
                else:
                    a, b = to_min(seg['start']), to_min(seg['start']) + 15
                rect = QRectF(col.left() + 5, self._y(a) + 1, col.width() - 10, max(4.0, self._y(b) - self._y(a) - 2))
                self._paint_block(p, rect, seg, fm)
                self.blocks.append(Block(rect, seg, d))
            if d == now:  # the current time
                n = dt.datetime.now()
                y = self._y(n.hour * 60 + n.minute)
                p.setPen(QPen(theme.color('bad'), 2))
                p.drawLine(QPointF(col.left(), y), QPointF(col.right(), y))
                p.setBrush(theme.color('bad'))
                p.drawEllipse(QPointF(col.left() + 1, y), 4, 4)
        p.restore()
        # the header stays put while the hours scroll
        p.fillRect(QRectF(0, 0, self.width(), self.HEADER), theme.color('surface'))
        p.setPen(QPen(grid))
        p.drawLine(QPointF(0, self.HEADER), QPointF(self.width(), self.HEADER))
        for i, info in enumerate(self.days):
            col, d = self._col(i), info['date']
            font = QFont(self.font())
            font.setBold(d == now or d == self.selected)
            p.setFont(font)
            p.setPen(QPen(theme.color('accent') if d == now else text))
            label = f'{weekday(d)} {fm.d_short(d)}'
            if info['kind'] in FULL_ABSENCE:
                label += '\n' + (info['label'] or tr(KIND_TEXT[info['kind']]))
            p.drawText(QRectF(col.left(), 2, col.width(), self.HEADER - 4), Qt.AlignCenter, label)
        if self._max_scroll() > 0:  # a slim position bar on the right
            track = self._body_h()
            length = max(24.0, track * track / (self._pph() * 24))
            top = self.HEADER + (track - length) * self.scroll / self._max_scroll()
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color('strong'))
            p.drawRoundedRect(QRectF(self.width() - 4, top, 3, length), 1.5, 1.5)
        p.end()

    def _paint_block(self, p: QPainter, rect: QRectF, seg: dict, fm):
        """A coloured card: icon and activity on top, then the time, then as much of the note as fits."""
        color = theme.activity_color(seg['activity'])
        confirmed = seg['status'] == 'confirmed' and seg['end']
        fill = QColor(color)
        if not confirmed:
            fill.setAlpha(80)
        p.setPen(QPen(color.darker(130), 1.2, Qt.SolidLine if confirmed else Qt.DashLine))
        p.setBrush(QBrush(fill))
        p.drawRoundedRect(rect, 5, 5)
        p.fillRect(QRectF(rect.left(), rect.top() + 2, 3, rect.height() - 4), color.darker(150))  # accent edge
        ink = theme.ink_on(color) if confirmed else theme.color('text')
        inner = rect.adjusted(7, 2, -4, -2)
        metrics = QFontMetricsF(self.font())
        line = metrics.height()
        if inner.height() < line * 0.8 or inner.width() < 12:
            return
        title = tr(ACTIVITIES.get(seg['activity'], seg['activity']))
        span = f"{fm.t(seg['start'])}–{fm.t(seg['end']) if seg['end'] else '…'}"
        icon_size = int(min(line, 16))
        theme.icon(ACTIVITY_ICONS.get(seg['activity'], 'clock'), ink.name()).paint(
            p, QRectF(inner.left(), inner.top() + (line - icon_size) / 2, icon_size, icon_size).toRect())
        text_left = inner.left() + icon_size + 4
        if seg.get('place_source') == 'location' and inner.width() > 3 * icon_size:  # confirmed by location
            theme.icon('pin', ink.name()).paint(
                p, QRectF(inner.right() - icon_size, inner.top() + (line - icon_size) / 2, icon_size, icon_size).toRect())
            inner.setRight(inner.right() - icon_size - 2)
        bold = QFont(self.font())
        bold.setBold(True)
        p.setPen(QPen(ink))
        one_line = inner.height() < line * 2
        head = f'{title}  {span}' if one_line else title
        p.setFont(bold)
        p.drawText(QRectF(text_left, inner.top(), inner.right() - text_left, line), Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetricsF(bold).elidedText(head, Qt.ElideRight, inner.right() - text_left))
        p.setFont(self.font())
        if one_line:
            return
        y = inner.top() + line
        p.drawText(QRectF(inner.left(), y, inner.width(), line), Qt.AlignLeft | Qt.AlignVCenter,
                   metrics.elidedText(span, Qt.ElideRight, inner.width()))
        y += line
        note = (seg['note'] or '').strip()
        lines = int((inner.bottom() - y) // line)
        if note and lines > 0:
            for i, text in enumerate(_wrap(note, self.font(), inner.width(), lines)):
                p.drawText(QRectF(inner.left(), y + i * line, inner.width(), line), Qt.AlignLeft | Qt.AlignVCenter, text)

    # --- mouse -------------------------------------------------------------------------------------------
    def _day_at(self, x: float) -> dt.date | None:
        for i, info in enumerate(self.days):
            if self._col(i).left() <= x < self._col(i).right():
                return info['date']
        return None

    def mousePressEvent(self, event):
        pos = event.position()
        if pos.y() > self.HEADER:
            for b in reversed(self.blocks):
                if b.rect.contains(pos):
                    self.day_selected.emit(b.day)
                    self.segment_clicked.emit(b.segment)
                    return
        d = self._day_at(pos.x())
        if d:
            self.day_selected.emit(d)

    def contextMenuEvent(self, event):
        d = self._day_at(event.pos().x())
        if d and event.pos().y() > 0:
            self.menu_requested.emit(d, event.globalPos())

    def mouseDoubleClickEvent(self, event):
        pos = event.position()
        d = self._day_at(pos.x())
        if d and pos.y() > self.HEADER and not any(b.rect.contains(pos) for b in self.blocks):
            self.add_requested.emit(d, self._minute_at(pos.y()) // 15 * 15)

    def mouseMoveEvent(self, event):
        pos = event.position()
        hit = next((b for b in self.blocks if b.rect.contains(pos)), None) if pos.y() > self.HEADER else None
        if hit:
            s = hit.segment
            self.setToolTip(f"{tr(ACTIVITIES.get(s['activity'], s['activity']))} · {s['start']}–{s['end'] or '…'}"
                            f" · {s['source']} · {s['status']}"
                            + (f" · {tr('Confirmed by your location')}" if s.get('place_source') == 'location' else '')
                            + (f"\n{s['note']}" if s['note'] else ''))
        else:
            self.setToolTip(tr('Scroll to move through the day, Ctrl+scroll to zoom, double-click to add hours'))


def _wrap(text: str, font: QFont, width: float, max_lines: int) -> list[str]:
    """Lines of `text` wrapped to `width`; the last one that fits ends with … when text is left over."""
    layout = QTextLayout(text.replace('\n', ' '), font)
    layout.beginLayout()
    lines = []
    while True:
        ln = layout.createLine()
        if not ln.isValid():
            break
        ln.setLineWidth(width)
        lines.append(text.replace('\n', ' ')[ln.textStart():ln.textStart() + ln.textLength()])
    layout.endLayout()
    if len(lines) > max_lines:
        rest = ' '.join(lines[max_lines - 1:])
        lines = lines[:max_lines - 1] + [QFontMetricsF(font).elidedText(rest, Qt.ElideRight, width)]
    return [ln.rstrip() for ln in lines]

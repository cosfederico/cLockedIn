"""Side panel for the selected day: intervals with source/status/note, add/edit/delete, a 24 h timeline."""
import datetime as dt

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QKeySequence, QPainter, QPen, QShortcut
from PySide6.QtWidgets import (QHBoxLayout, QHeaderView, QLabel, QMessageBox, QPushButton, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from clockedin import day_edit as de
from clockedin import db
from clockedin.db import today
from clockedin.docs.build_docx import schedule_intervals
from clockedin.fmt import formats
from clockedin.model import DAY, to_interval, to_min
from clockedin.ui import theme
from clockedin.ui.dialogs import ACTIVITIES, SegmentDialog
from clockedin.ui.month_model import weekday



class TimelineBar(QWidget):
    """00-24 h bar: the expected schedule as an outline, work as coloured blocks (open ones up to now)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(46)
        self.blocks: list[tuple[int, int, str, bool]] = []  # start, end, activity, confirmed
        self.schedule: list[tuple[int, int]] = []

    def set_day(self, blocks, schedule):
        self.blocks, self.schedule = blocks, schedule
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        pad = 12  # room for the first/last hour labels
        w, h = self.width() - 1 - 2 * pad, self.height() - 16
        x = lambda m: pad + w * min(m, DAY) / DAY  # noqa: E731  (work past midnight is clipped at 24:00)
        p.setPen(QPen(QColor(200, 200, 200)))
        p.drawRect(QRectF(pad, 0, w, h))
        p.setPen(QPen(QColor(120, 120, 120), 1, Qt.DashLine))
        for s, e in self.schedule:
            p.drawRect(QRectF(x(s), 2, x(e) - x(s), h - 4))
        for s, e, activity, confirmed in self.blocks:
            color = theme.activity_color(activity)
            p.setPen(QPen(color.darker(), 1, Qt.SolidLine if confirmed else Qt.DotLine))
            p.setBrush(QBrush(color if confirmed else color.lighter(160)))
            p.drawRect(QRectF(x(s), 6, max(2.0, x(e) - x(s)), h - 12))
        p.setPen(QPen(QColor(90, 90, 90)))
        for hour in range(0, 25, 3):
            p.drawText(QRectF(x(hour * 60) - 12, h + 1, 24, 14), Qt.AlignCenter, f'{hour}')


class DayPanel(QWidget):
    changed = Signal()

    def __init__(self, conn, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.date: dt.date | None = None
        self.schedule = self.calendar = None
        self.title = QLabel()
        self.title.setObjectName('DayTitle')
        self.title.setWordWrap(True)
        self.bar = TimelineBar()
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels([self.tr('From'), self.tr('To'), self.tr('Activity'), self.tr('Source'),
                                              self.tr('Status'), self.tr('Note')])
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.doubleClicked.connect(self.edit)
        delete = QShortcut(QKeySequence.Delete, self.table, self.delete)
        delete.setContext(Qt.WidgetShortcut)  # only in this list: elsewhere Delete clears the selected day
        buttons = QHBoxLayout()
        self.btn_add, self.btn_edit = QPushButton(self.tr('Add…')), QPushButton(self.tr('Edit…'))
        self.btn_del, self.btn_ok = QPushButton(self.tr('Delete')), QPushButton(self.tr('Confirm'))
        self.btn_ok.setToolTip(self.tr('Accept a proposed or automatically filled interval'))
        for b, slot, icon in ((self.btn_add, self.add, 'add'), (self.btn_edit, self.edit, 'edit'),
                              (self.btn_del, self.delete, 'delete'), (self.btn_ok, self.confirm, 'check')):
            b.setIcon(theme.icon(icon, 'text', 18))
            b.clicked.connect(slot)
            buttons.addWidget(b)
        lay = QVBoxLayout(self)
        lay.addWidget(self.title)
        lay.addWidget(self.bar)
        lay.addWidget(self.table)
        lay.addLayout(buttons)
        self.segments = []

    def show_day(self, date: dt.date, schedule, calendar, summary: str = '') -> None:
        self.date, self.schedule, self.calendar = date, schedule, calendar
        self.segments = list(self.conn.execute('SELECT * FROM segment WHERE date = ? ORDER BY start',
                                               (date.isoformat(),)))
        fm = formats(self.conn)
        self.title.setText(f'<span style="font-size:13pt; font-weight:600">{weekday(date, long=True)} {fm.d(date)}</span><br>{summary}')
        self.table.setRowCount(len(self.segments))
        for i, s in enumerate(self.segments):
            note = (s['note'] or '') + (' 🔒' if s['note_private'] else '')
            for j, text in enumerate((fm.t(s['start']), fm.t(s['end']) if s['end'] else '…', self.tr(ACTIVITIES.get(s['activity'], s['activity'])),
                                      s['source'], s['status'], note)):
                self.table.setItem(i, j, QTableWidgetItem(text))
            if s['place_source'] == 'location':  # the activity cell gets the location badge
                item = self.table.item(i, 2)
                item.setIcon(theme.icon('pin', 'accent', 16))
                item.setToolTip(self.tr('Confirmed by your location'))
        now = today(self.conn)
        now_min = dt.datetime.now().hour * 60 + dt.datetime.now().minute
        blocks = []
        for s in self.segments:
            if s['status'] == 'rejected':
                continue
            if s['end']:
                a, b = to_interval(s['start'], s['end'])
            elif date == now:
                a, b = to_min(s['start']), max(now_min, to_min(s['start']) + 1)
            else:
                continue
            blocks.append((a, b, s['activity'], s['status'] == 'confirmed'))
        self.bar.set_day(blocks, schedule_intervals(schedule.standard(date)))

    def _selected(self):
        rows = {i.row() for i in self.table.selectedIndexes()}
        return self.segments[rows.pop()] if len(rows) == 1 else None

    def add(self):
        if self.date and SegmentDialog(self.conn, self.schedule, self.calendar, self.date, parent=self).exec():
            self.changed.emit()

    def edit(self, *_):
        seg = self._selected()
        if seg and SegmentDialog(self.conn, self.schedule, self.calendar, self.date, seg, parent=self).exec():
            self.changed.emit()

    def delete(self):
        """The selected intervals (Delete key or button), after one confirmation."""
        segs = [self.segments[r] for r in sorted({i.row() for i in self.table.selectedIndexes()})]
        if not segs:
            return
        fm = formats(self.conn)
        what = (self.tr('Delete the interval {a}–{b}?').format(a=fm.t(segs[0]['start']),
                                                              b=fm.t(segs[0]['end']) if segs[0]['end'] else '…')
                if len(segs) == 1 else self.tr('Delete these {n} intervals?').format(n=len(segs)))
        if QMessageBox.question(self, self.tr('Delete'), what) != QMessageBox.Yes:
            return
        with db.origin(self.conn, 'user'):  # one undo step in History
            for s in segs:
                db.delete_segment(self.conn, s['id'])
        self.changed.emit()

    def confirm(self):
        seg = self._selected()
        if seg and seg['status'] != 'confirmed':
            de.confirm_segment(self.conn, seg['id'])
            self.changed.emit()

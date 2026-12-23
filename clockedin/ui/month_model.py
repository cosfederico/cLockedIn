"""Month table: one row per day, columns like the Real document (plan §7.1)."""
import datetime as dt
from dataclasses import dataclass, field

from PySide6.QtCore import QAbstractTableModel, QCoreApplication, QModelIndex, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont

from clockedin import day_edit as de
from clockedin.db import today
from clockedin.docs import build_docx as b
from clockedin.docs.report import month_row
from clockedin.fmt import formats
from clockedin.i18n import N_
from clockedin.model import fmt_hours, to_interval, to_min, total
from clockedin.rules import CONTRACT_KINDS, Calendar, load_schedule
from clockedin.ui.translator import tr_error


def tr(text: str) -> str:
    return QCoreApplication.translate('MonthModel', text)


COLUMNS = [N_('Date'), N_('Morning in'), N_('Morning out'), N_('Afternoon in'), N_('Afternoon out'), N_('Evening in'), N_('Evening out'),
           N_('Hours'), N_('Leave'), N_('Place'), N_('Extra')]
SLOT_COLS = {1: 'm_in', 2: 'm_out', 3: 'a_in', 4: 'a_out'}
PLACE_COL = 9  # read only: the place is what the day's hours say (their activity, office or remote)
PLACES = {'In sede': N_('Office'), 'Remoto': N_('Remote'), 'Ibrido': N_('Hybrid'),
          'Trasferta': N_('Business trip')}  # document value -> UI label
KIND_TEXT = {'ferie': N_('Holiday'), 'festivita': N_('Public holiday'), 'malattia': N_('Sick'), 'absence': N_('Absence'),
             'permesso_full': N_('Leave (full day)')}
WEEKDAYS = [N_('Mon'), N_('Tue'), N_('Wed'), N_('Thu'), N_('Fri'), N_('Sat'), N_('Sun')]
WEEKDAYS_LONG = [N_('Monday'), N_('Tuesday'), N_('Wednesday'), N_('Thursday'), N_('Friday'), N_('Saturday'),
                 N_('Sunday')]


def weekday(d, long: bool = False) -> str:
    return tr((WEEKDAYS_LONG if long else WEEKDAYS)[d.weekday()])


NO_LUNCH = '—'
# translucent tints: readable with light and dark themes, and under the selection colour
# soft tints over the table background, readable in light and dark themes
COLORS = {'missing': QColor(220, 70, 70, 38), 'absence': QColor(90, 140, 230, 30), 'off': QColor(128, 128, 128, 26),
          'proposed': QColor(60, 120, 255, 45), 'autofill': QColor(230, 180, 40, 40)}


@dataclass
class DayRow:
    date: dt.date
    kind: str
    texts: list[str]
    state: str = ''  # '' | missing | absence | off | proposed | autofill
    editable: bool = False
    span: int = 0  # columns the absence label spans from column 1 (whole row, or up to the afternoon)
    raw: dict = field(default_factory=dict)  # column -> stored 'HH:MM' (what the editor shows)
    future: bool = False
    tooltip: str = ''
    segments: list = field(default_factory=list)
    located: bool = False  # the place was confirmed by a location check


def _main_cells(main, date, schedule, t=b.hhmm) -> tuple[list[str], bool]:
    """Morning/afternoon cells ('HH:MM') for the day's main segments; second value = editable inline.
    `t` formats the multi-interval case, which is display only."""
    if not main:
        return [''] * 4, True
    if len(main) > 2:
        ref = b.schedule_intervals(schedule.standard(date) or schedule.reference())
        closed = [to_interval(r['start'], r['end']) for r in main if r['end']]
        m, a, _ = b.split_slots(closed, ref)
        return [*b.pair(m, t=t), *b.pair(a, t=t)], False
    if len(main) == 2:
        m, a = main
        return [m['start'], m['end'] or '', a['start'], a['end'] or ''], True
    one = main[0]
    win = de.lunch_window(schedule, date) or (13 * 60, 14 * 60)
    s = to_min(one['start'])
    if one['end'] and to_interval(one['start'], one['end'])[1] <= win[1]:
        return [one['start'], one['end'], '', ''], True  # morning only
    if s >= win[0]:
        return ['', '', one['start'], one['end'] or ''], True  # afternoon only
    if one['end']:
        return [one['start'], NO_LUNCH, NO_LUNCH, one['end']], True  # through lunch, no break
    return [one['start'], '', '', ''], True  # arrival recorded, still open


class MonthModel(QAbstractTableModel):
    error = Signal(str)
    changed = Signal()

    def __init__(self, conn, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.rows: list[DayRow] = []
        self.year = self.month = 0
        self.now = today(conn)

    # --- loading ---------------------------------------------------------------------------------------
    def load(self, year: int, month: int) -> None:
        self.beginResetModel()
        self.year, self.month = year, month
        self.rows = self._build()
        self.endResetModel()

    def _build(self) -> list:
        self.now = today(self.conn)
        self.schedule, self.calendar = load_schedule(self.conn), Calendar.from_settings(self.conn)
        self.fm = formats(self.conn)
        views = b.load_month(self.conn, self.year, self.month, self.schedule, self.calendar, self.now)
        flags = {}
        for r in self.conn.execute("SELECT date, status, source FROM segment WHERE date BETWEEN ? AND ? AND "
                                   "(status IN ('proposed', 'autofill_pending') OR source = 'autofill')",
                                   (views[0].date.isoformat(), views[-1].date.isoformat())):
            flags.setdefault(r['date'], set()).add(r['status'] if r['status'] != 'confirmed' else r['source'])
        return [self._row(v, flags.get(v.date.isoformat(), set())) for v in views]

    def _row(self, v, flags) -> DayRow:
        ds = de.day_segments(self.conn, v.date, self.schedule)
        fm = self.fm
        texts = [f'{weekday(v.date)} {fm.d_short(v.date)}'] + [''] * 10
        row = DayRow(v.date, v.kind, texts, future=v.date > self.now, segments=ds.main + ds.evening)
        absence = v.kind in b.FULL_ABSENCE
        if absence:
            texts[1] = v.label or tr(KIND_TEXT[v.kind])
            row.state = 'absence'
            closed = [to_interval(r['start'], r['end']) for r in row.segments if r['end']]
            # no work: the label fills the row; with work it covers morning..afternoon, work in the evening columns
            row.span = 4 if closed else len(COLUMNS) - 1
            texts[5:7] = b.pair(sorted(closed), t=fm.t)
        else:
            cells, inline = _main_cells(ds.main, v.date, self.schedule, fm.t)
            for col, value in zip(SLOT_COLS, cells):
                if inline:
                    row.raw[col] = value if value != NO_LUNCH else ''
                texts[col] = fm.t(value) if inline and value and value != NO_LUNCH else value
            evening = [to_interval(r['start'], r['end']) for r in ds.evening if r['end']]
            texts[5:7] = b.pair(evening, t=fm.t)
            row.editable = inline  # future days too: plans, shifts already known
            if v.kind not in CONTRACT_KINDS:
                row.state = 'off'
        has_open = any(r['end'] is None for r in row.segments)
        texts[7] = fmt_hours(total(v.worked)) if v.worked else ''
        texts[8] = fmt_hours(v.permessi) if v.permessi else ''
        texts[9] = (tr(PLACES.get(v.luogo, '')) + (f' · {v.site}' if v.site else '')) if v.luogo else ''
        row.located = v.located
        if not v.future and (v.worked or v.figures.contract) and v.figures.extra:
            texts[10] = fmt_hours(v.figures.extra, signed=True)
        past = v.date < self.now
        no_times = not any(r['end'] for r in ds.main) and v.permessi < v.figures.contract
        if past and v.kind == 'workday' and (no_times or has_open):
            row.state, row.tooltip = 'missing', tr('Clock-out missing') if has_open else tr('No times recorded')
        if 'autofill' in flags:
            row.state, row.tooltip = 'autofill', tr('Filled with the contract schedule')
        if 'autofill_pending' in flags:
            row.state, row.tooltip = 'autofill', tr('Filled automatically: to review')
        if 'proposed' in flags:
            row.state, row.tooltip = 'proposed', tr('Proposed entries to review')
        return row

    # --- Qt model --------------------------------------------------------------------------------------
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return tr(COLUMNS[section])
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        row, col = self.rows[index.row()], index.column()
        if role == Qt.DisplayRole:
            return row.texts[col]
        if role == Qt.EditRole:
            return row.raw.get(col, '')
        if col == PLACE_COL and row.located:
            if role == Qt.DecorationRole:
                from clockedin.ui import theme
                return theme.icon('pin', 'accent', 16)
            if role == Qt.ToolTipRole:
                return tr('Confirmed by your location')
        if role == Qt.BackgroundRole and row.state in COLORS:
            return QBrush(COLORS[row.state])
        if role == Qt.ForegroundRole and row.future:
            return QBrush(QColor(140, 140, 140))
        if role == Qt.FontRole and row.date == self.now:
            f = QFont()
            f.setBold(True)
            return f
        if role == Qt.ToolTipRole and row.tooltip:
            return row.tooltip
        if role == Qt.TextAlignmentRole:
            return int(Qt.AlignVCenter | (Qt.AlignLeft if col == 0 else Qt.AlignHCenter))
        return None

    def flags(self, index):
        f = super().flags(index)
        if not index.isValid():
            return f
        row, col = self.rows[index.row()], index.column()
        if col in SLOT_COLS and row.editable:
            f |= Qt.ItemIsEditable
        return f

    def setData(self, index, value, role=Qt.EditRole):
        if role != Qt.EditRole or not index.isValid():
            return False
        row, col = self.rows[index.row()], index.column()
        try:
            if col in SLOT_COLS:
                if str(value) == self.data(index, Qt.EditRole):
                    return False
                de.set_cell(self.conn, row.date, SLOT_COLS[col], str(value), self.schedule, self.now)
            else:
                return False
        except de.EditError as e:
            self.error.emit(f'{self.fm.d_short(row.date)}: {tr_error(e)}')
            return False
        QTimer.singleShot(0, self.reload)  # don't reset the model while the editor is still closing
        return True

    def reload(self) -> None:
        """Same month, fresh data, updated in place: an editor open in the table (e.g. Tab moved it to the next
        cell) stays valid, which a model reset would destroy."""
        self.rows = self._build()
        self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, len(COLUMNS) - 1))
        self.changed.emit()

    # --- totals ----------------------------------------------------------------------------------------
    def summary(self) -> str:
        r = month_row(self.conn, self.year, self.month, schedule=self.schedule, calendar=self.calendar,
                      now=self.now)
        if r is None:
            return tr('Month not started yet')
        upto = f" ({tr('to')} {self.fm.d_short(r.to_date)})" if r.to_date else ''
        return (f"{tr('Contract')} {fmt_hours(r.contratto)} · {tr('Worked')} {fmt_hours(r.lavorate)} · "
                f"{tr('Leave')} {fmt_hours(r.permessi)} · {tr('Holiday days')} {r.ferie} · "
                f"{tr('Extra')} {fmt_hours(r.extra, signed=True)} · "
                f"{tr('Net')} {fmt_hours(r.netto, signed=True)} · {tr('Office days')} {r.office_days} · "
                f"{tr('Remote days')} {r.remote_days} · {tr('Hybrid days')} {r.hybrid_days}"
                + (f" · {tr('Trip days')} {r.trip_days}" if r.trip_days else '')
                + (f" · {tr('Meal vouchers')} {r.vouchers}" if r.vouchers is not None else '') + upto)

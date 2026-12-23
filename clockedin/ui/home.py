"""Home (the start page): a library of every generated file by year and month, and what to do next.

Left, the library tree (Home, Recent, then years with their months). Right, the selected place:
- Home: greeting, this month at a glance, this month's documents, recent files;
- a year: twelve month tiles with their balance and document state;
- a month: its figures, one card per document (preview, generate, save a copy) and every file with its versions.
"""
import datetime as dt
import html

from PySide6.QtCore import QCoreApplication, QLocale, Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QMenu,
                               QMessageBox,
                               QPushButton,
                               QScrollArea, QSizePolicy, QSplitter, QTableWidget, QTableWidgetItem, QToolButton, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from clockedin.archive import index, store
from clockedin.db import get_setting, today
from clockedin.docs.pdf import find_soffice
from clockedin.docs.report import month_row, place_average
from clockedin.fmt import formats
from clockedin.i18n import N_
from clockedin.model import fmt_hours
from clockedin.ui import doc_actions as da
from clockedin.ui import theme
from clockedin.ui.month_model import weekday
from clockedin.ui.translator import tr_error

MONTHS = [N_('January'), N_('February'), N_('March'), N_('April'), N_('May'), N_('June'), N_('July'), N_('August'),
          N_('September'), N_('October'), N_('November'), N_('December')]
# the month documents: (kind, variant, title, what it is for)
SHEETS = [('contratto', 'employer', N_('Contract sheet'), N_('The hours of your contract, as the employer expects '
                                                             'them, with leave and absences.')),
          ('reale', 'employer', N_('Real sheet'), N_('The hours you actually worked, day by day.')),
          ('dettaglio', 'employer', N_('Extra-hours detail'), N_('Every piece of extra time with its activity, '
                                                                 'for the employer.')),
          ('dettaglio', 'internal', N_('Extra-hours detail (internal)'), N_('The same with sources and evidence: '
                                                                            'for you only.'))]


def tr(text: str) -> str:
    return QCoreApplication.translate('Home', text)


def month_name(m: int) -> str:
    return tr(MONTHS[m - 1])


class Tile(QFrame):
    """A clickable card (a QPushButton would ignore its inner layout when sizing)."""
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('Tile')
        self.setAttribute(Qt.WA_Hover)
        self.setCursor(Qt.PointingHandCursor)

    def mouseReleaseEvent(self, event):
        if self.isEnabled() and event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()


def plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many.format(n=n)


def label(text: str, name: str | None = None, wrap: bool = False) -> QLabel:
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    return lab


def chip(text: str, tone: str) -> QLabel:
    c = QLabel(text)
    c.setObjectName('Chip')
    c.setProperty('tone', tone)
    c.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
    return c


def local_time(utc_text: str) -> dt.datetime:
    return dt.datetime.fromisoformat(utc_text).replace(tzinfo=dt.timezone.utc).astimezone()


def clear(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if w := item.widget():
            w.hide()  # gone now, not when the event loop gets to deleteLater
            w.setParent(None)
            w.deleteLater()
        elif item.layout():
            clear(item.layout())


def stat(value: str, caption: str, tone: str | None = None) -> QWidget:
    w = QWidget()
    lay = QVBoxLayout(w)
    lay.setContentsMargins(0, 0, 18, 0)
    lay.setSpacing(0)
    v = label(value, 'Stat')
    if tone:
        v.setStyleSheet(f'color: {theme.tokens()[tone]}')
    lay.addWidget(v)
    lay.addWidget(label(caption, 'StatLabel'))
    return w


def stats_row(row) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setSpacing(12)
    if row is None:
        lay.addWidget(label(tr('Nothing recorded yet.'), 'Muted'))
    else:
        net = row.netto
        for value, caption, tone in ((fmt_hours(row.lavorate), tr('Worked'), None),
                                     (fmt_hours(row.contratto), tr('Contract'), None),
                                     (fmt_hours(row.permessi), tr('Leave'), None),
                                     (str(row.ferie), tr('Holiday days'), None),
                                     (fmt_hours(row.extra, signed=True), tr('Extra'), 'accent' if row.extra else None),
                                     (fmt_hours(net, signed=True), tr('Balance'),
                                      'good' if net > 0 else 'bad' if net < 0 else None),
                                     (str(row.office_days), tr('Office days'), None),
                                     (str(row.remote_days), tr('Remote days'), None),
                                     (str(row.hybrid_days), tr('Hybrid days'), None),
                                     (str(row.trip_days), tr('Trip days'), None),
                                     (str(row.vouchers), tr('Meal vouchers'), None)):
            if (caption != tr('Trip days') or row.trip_days) and (caption != tr('Meal vouchers')
                                                                   or row.vouchers is not None):
                lay.addWidget(stat(value, caption, tone))  # trips only if any; vouchers only if counted
    lay.addStretch()
    return lay


class HomePage(QWidget):
    def __init__(self, conn, main, parent=None):
        super().__init__(parent)
        self.conn, self.main = conn, main
        self.tree = QTreeWidget()
        self.tree.setObjectName('Library')
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setMinimumWidth(190)
        self.tree.currentItemChanged.connect(lambda cur, _: cur and self.show_place(cur.data(0, Qt.UserRole)))
        self.tree.itemDoubleClicked.connect(self._open_item)
        self.content = QWidget()
        self.content.setObjectName('Canvas')
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(32, 24, 32, 32)
        self.body.setSpacing(14)
        self.scroll = scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(self.content)
        split = QSplitter()
        split.addWidget(self.tree)
        split.addWidget(scroll)
        split.setStretchFactor(1, 1)
        split.setSizes([220, 1000])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(split)
        self.place = ('home',)
        self._lists: dict = {}  # file lists on the page -> their selected documents
        self._gen_buttons: dict = {}  # (kind, variant, year, month) or ('all', year, month) -> button
        self.refresh()

    def update_spinners(self):
        """Generate buttons turn while their sheet is being made in the background."""
        jobs = getattr(getattr(self.main, 'generator', None), 'jobs', set())
        for key, button in self._gen_buttons.items():
            busy = (any(j[2:] == key[1:] for j in jobs) if key[0] == 'all' else
                    any(j[2] == key[1] for j in jobs) if key[0] == 'year' else key in jobs)
            if busy:
                theme.spin(button, 'refresh')
                button.setToolTip(tr('Generating…'))
            else:
                theme.stop_spin(button)

    def _open_item(self, item):
        """Double-click on a month: its timesheet."""
        place = item.data(0, Qt.UserRole)
        if place[0] == 'month':
            self.main.open_month(*place[1:])

    def eventFilter(self, obj, event):
        if event.type() == event.Type.KeyPress and event.key() == Qt.Key_Delete and obj in self._lists:
            self.main.delete_documents(self._lists[obj]())
            return True
        return super().eventFilter(obj, event)

    # --- library tree ------------------------------------------------------------------------------------------
    def refresh(self):
        """Rebuild the tree (keeping the selection) and the page shown."""
        now = today(self.conn)
        counts = {(r[0], r[1]): r[2] for r in self.conn.execute(
            "SELECT year, month, count(*) FROM document WHERE status != 'superato' GROUP BY year, month")}
        first = [r[0] for r in self.conn.execute(
            "SELECT min(substr(date, 1, 4)) FROM day UNION ALL SELECT min(year) FROM document") if r[0]]
        start = min([int(y) for y in first] + [now.year])
        self.tree.blockSignals(True)
        self.tree.clear()
        selected = None

        def add(parent, text, place, icon, bold=False):
            item = QTreeWidgetItem([text])
            item.setData(0, Qt.UserRole, place)
            item.setIcon(0, theme.icon(icon, 'muted', 20))
            if bold:
                f = item.font(0)
                f.setBold(True)
                item.setFont(0, f)
            (parent.addChild(item) if isinstance(parent, QTreeWidgetItem) else self.tree.addTopLevelItem(item))
            nonlocal selected
            if place == self.place:
                selected = item
            return item
        add(self.tree, tr('Home'), ('home',), 'home', True)
        add(self.tree, tr('Recent files'), ('recent',), 'clock', True)
        for y in range(now.year, start - 1, -1):
            yi = add(self.tree, str(y), ('year', y), 'library', True)
            for m in range(12 if y < now.year else now.month, 0, -1):
                n = counts.get((y, m), 0)
                add(yi, month_name(m) + (f'  ·  {n}' if n else ''), ('month', y, m), 'document' if n else 'calendar')
            yi.setExpanded(y == now.year or self.place[1:2] == (y,))
        self.tree.blockSignals(False)
        self.tree.setCurrentItem(selected or self.tree.topLevelItem(0))
        self.show_place(self.place if selected else ('home',))

    def select(self, place: tuple):
        self.place = place
        self.refresh()

    def show_place(self, place):
        self.place = tuple(place)
        self._lists.clear()
        self._gen_buttons.clear()
        clear(self.body)
        kind = self.place[0]
        if kind == 'home':
            self._home()
        elif kind == 'recent':
            self._recent()
        elif kind == 'year':
            self._year(self.place[1])
        else:
            self._month(*self.place[1:])
            self.main.follow_month(*self.place[1:])  # the timesheet shows the month chosen here
        self.body.addStretch()
        self.update_spinners()

    # --- pages --------------------------------------------------------------------------------------------
    def _header(self, title: str, subtitle: str = '') -> QHBoxLayout:
        row = QHBoxLayout()
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(label(title, 'Hero'))
        if subtitle:
            col.addWidget(label(subtitle, 'Muted'))
        row.addLayout(col)
        row.addStretch()
        self.body.addLayout(row)
        return row

    def _home(self):
        now = dt.datetime.now()
        d = today(self.conn)
        name = get_setting(self.conn, 'user.first_name') or ''
        hello = tr('Good morning') if now.hour < 12 else tr('Good afternoon') if now.hour < 18 else tr('Good evening')
        head = self._header(f'{hello}{", " + name if name else ""}',
                            f'{weekday(d, long=True)} {formats(self.conn).d(d)}')
        open_btn = QPushButton(theme.icon('table', 'accent_text', 20), tr('Open timesheet'))
        open_btn.setProperty('accent', True)
        open_btn.clicked.connect(lambda: self.main.open_month(d.year, d.month))
        head.addWidget(open_btn)
        card, lay = self._card()
        lay.addWidget(label(tr('{month} so far').format(month=f'{month_name(d.month)} {d.year}'), 'H2'))
        lay.addLayout(stats_row(month_row(self.conn, d.year, d.month, now=d)))
        self._issues(lay, d.year, d.month)
        self.body.addWidget(card)
        self.body.addWidget(label(tr('Documents for {month}').format(month=month_name(d.month)), 'H2'))
        self._sheet_cards(d.year, d.month)
        recent = list(self.conn.execute('SELECT * FROM document ORDER BY id DESC LIMIT 6'))
        if recent:
            self.body.addWidget(label(tr('Recent files'), 'H2'))
            self.body.addWidget(self._files_table(recent, show_month=True))

    def _recent(self):
        self._header(tr('Recent files'), tr('Everything generated or added, newest first. Double-click to preview.'))
        rows = list(self.conn.execute('SELECT * FROM document ORDER BY id DESC LIMIT 200'))
        if rows:
            self.body.addWidget(self._files_table(rows, show_month=True, height=None))
        else:
            self.body.addWidget(label(tr('No documents yet: open a month and generate its sheets.'), 'Muted'))

    def _year(self, year: int):
        head = self._header(str(year), tr('Choose a month to see and make its documents.'))
        gen = QPushButton(theme.icon('add', 'text', 20), tr('Generate all'))
        gen.setToolTip(tr('Contract, Real and Detail of every month, as Word and PDF'))
        menu = QMenu(gen)
        menu.addAction(theme.icon('sync'), tr('Only new or changed'), lambda: self.main.generate_year(year, True))
        menu.addAction(theme.icon('refresh'), tr('Regenerate all'), lambda: self.main.generate_year(year, False))
        gen.setMenu(menu)
        self._gen_buttons[('year', year)] = gen
        head.addWidget(gen)
        start = self._tracked_from()
        months = {m.month: m for m in index.overview(self.conn, year) if (year, m.month) >= start}
        total = None
        for m in months.values():
            if m.row:
                if total is None:
                    from clockedin.docs.report import ReportRow
                    total = ReportRow(str(year))
                total.add(m.row)
        card, lay = self._card()
        lay.addWidget(label(tr('Year so far'), 'H2'))
        lay.addLayout(stats_row(total))
        self.body.addWidget(card)
        grid = QGridLayout()
        grid.setSpacing(12)
        for m in range(1, 13):
            grid.addWidget(self._tile(year, m, months.get(m)), (m - 1) // 4, (m - 1) % 4)
        self.body.addLayout(grid)
        self._report(year, [months[m] for m in sorted(months) if months[m].row], total)

    def _report(self, year: int, months: list, total):
        """The hours report as a dashboard: how the year went, month by month, and where the extra time went."""
        head = QHBoxLayout()
        self.report_title = label(tr('Hours report'), 'H1')
        head.addWidget(self.report_title)
        head.addStretch()
        for icon, text, slot in (('download', tr('Export CSV…'), lambda: self._export_csv(year, months, total)),
                                 ('pdf', tr('Export PDF…'), lambda: self._export_pdf(year, months, total)),
                                 ('save', tr('Save to archive'), lambda: self._save_report(year))):
            b = QPushButton(theme.icon(icon, 'text', 18), text)
            b.clicked.connect(slot)
            head.addWidget(b)
        self.body.addSpacing(8)
        self.body.addLayout(head)
        if not months:
            self.body.addWidget(label(tr('Nothing recorded yet.'), 'Muted'))
            return
        ins = index.year_insights(self.conn, year)
        card, lay = self._card()
        lay.addWidget(label(tr('Your working days'), 'H2'))
        row = QHBoxLayout()
        row.setSpacing(12)
        for value, caption in self._insights(ins):
            row.addWidget(stat(value, caption))
        row.addStretch()
        lay.addLayout(row)
        self.body.addWidget(card)
        grid = QGridLayout()
        grid.setSpacing(12)
        card, lay = self._card()
        lay.addWidget(label(tr('Hours worked per month'), 'H2'))
        lay.addWidget(self._hours_chart(months))
        grid.addWidget(card, 0, 0)
        card, lay = self._card()
        lay.addWidget(label(tr('Balance per month'), 'H2'))
        lay.addWidget(self._balance_chart(months))
        grid.addWidget(card, 0, 1)
        card, lay = self._card()
        lay.addWidget(label(tr('Office and remote days'), 'H2'))
        row = QHBoxLayout()
        row.setSpacing(12)
        for value, caption in self._place_stats(months):
            row.addWidget(stat(value, caption))
        row.addStretch()
        lay.addLayout(row)
        lay.addWidget(self._place_chart(months))
        grid.addWidget(card, 1, 0)
        card, lay = self._card()
        top = QHBoxLayout()
        top.addWidget(label(tr('Extra hours by activity'), 'H2'))
        top.addStretch()
        if ins.extra_by_activity:
            pie = self._activity_pie(ins)
            seg = QWidget()
            seg.setObjectName('Segment')
            sl = QHBoxLayout(seg)
            sl.setContentsMargins(0, 0, 0, 0)
            sl.setSpacing(0)
            for text, percent in ((tr('Hours'), False), ('%', True)):
                b = QToolButton()
                b.setText(text)
                b.setCheckable(True)
                b.setAutoExclusive(True)
                b.setChecked(not percent)
                b.toggled.connect(lambda on, percent=percent: on and pie.set_percent(percent))
                sl.addWidget(b)
            top.addWidget(seg)
            lay.addLayout(top)
            lay.addWidget(pie)
        else:
            lay.addLayout(top)
            lay.addWidget(label(tr('No extra time this year.'), 'Muted'))
        lay.addStretch()
        grid.addWidget(card, 1, 1)
        card, lay = self._card()
        lay.addWidget(label(tr('Month by month'), 'H2'))
        lay.addWidget(self._report_table(months, total))
        grid.addWidget(card, 2, 0, 1, 2)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        self.body.addLayout(grid)

    # the report's pieces, shared by the page and its PDF
    def _insights(self, ins) -> list[tuple[str, str]]:
        fm = formats(self.conn)
        return [(fm.t(ins.arrival % (24 * 60)) if ins.arrival is not None else '–', tr('Usual clock-in')),
                (fm.t(ins.departure % (24 * 60)) if ins.departure is not None else '–', tr('Usual clock-out')),
                (str(ins.worked_days), tr('Days worked')),
                (fmt_hours(ins.longest_day[1]) if ins.longest_day else '–',
                 tr('Longest day') + (f' ({fm.d_short(ins.longest_day[0])})' if ins.longest_day else '')),
                (str(sum(ins.absence_days.get(k, 0) for k in ('ferie', 'permesso_full'))), tr('Holiday days')),
                (str(ins.absence_days.get('malattia', 0)), tr('Sick days')),
                (fmt_hours(ins.leave_minutes), tr('Leave hours'))]

    @staticmethod
    def _hours_chart(months: list):
        from clockedin.ui.charts import BarChart
        chart = BarChart()
        chart.set_data([month_name(m.month)[:3] for m in months], [m.row.lavorate for m in months],
                       markers=[m.row.contratto for m in months], over='chart_over',
                       legend=[(tr('Worked'), 'bar', 'chart_a'), (tr('Above contract'), 'bar', 'chart_over'),
                               (tr('Contract'), 'line', 'text')],
                       tips=[f'{month_name(m.month)}: {tr("Worked")} {fmt_hours(m.row.lavorate)} · '
                             f'{tr("Contract")} {fmt_hours(m.row.contratto)}' +
                             (f' · {tr("Above contract")} {fmt_hours(m.row.lavorate - m.row.contratto, signed=True)}'
                              if m.row.lavorate > m.row.contratto else '') for m in months])
        return chart

    @staticmethod
    def _balance_chart(months: list):
        from clockedin.ui.charts import BarChart
        chart = BarChart()
        chart.set_data([month_name(m.month)[:3] for m in months], [m.row.netto for m in months], signed=True,
                       colors=('chart_over', 'chart_a'),  # as in Hours worked: red above the contract
                       legend=[(tr('Above contract'), 'bar', 'chart_over'), (tr('Below contract'), 'bar', 'chart_a')],
                       tips=[f'{month_name(m.month)}: {fmt_hours(m.row.netto, signed=True)}' for m in months])
        return chart

    @staticmethod
    def _place_stats(months: list) -> list[tuple[str, str]]:
        """Monthly averages of the office, remote, hybrid and business-trip days (trips only if any)."""
        avg = place_average([m.row for m in months]) or ('–',) * 4
        num = lambda x: QLocale().toString(x, 'f', 1) if x != '–' else x  # noqa: E731  (the system's decimal mark)
        out = [(num(a), caption) for a, caption in zip(avg, (tr('Office days per month'), tr('Remote days per month'),
                                                             tr('Hybrid days per month'), tr('Trip days per month')))]
        return out if any(m.row.trip_days for m in months) else out[:3]

    @staticmethod
    def _place_chart(months: list):
        from clockedin.ui.charts import BarChart
        chart = BarChart()
        chart.set_data([month_name(m.month)[:3] for m in months], [m.row.office_days for m in months],
                       stack=[([m.row.hybrid_days for m in months], 'place_hybrid'),
                              ([m.row.remote_days for m in months], 'act_remote'),
                              ([m.row.trip_days for m in months], 'act_trip')],
                       colors=('act_office', 'act_office'), unit=1, fmt=lambda n, signed=False: str(n),
                       legend=[(tr('Office'), 'bar', 'act_office'), (tr('Hybrid'), 'bar', 'place_hybrid'),
                               (tr('Remote'), 'bar', 'act_remote')]
                       + ([(tr('Business trip'), 'bar', 'act_trip')] if any(m.row.trip_days for m in months) else []),
                       tips=[f'{month_name(m.month)}: {tr("Office")} {m.row.office_days} · {tr("Hybrid")} '
                             f'{m.row.hybrid_days} · {tr("Remote")} {m.row.remote_days}'
                             + (f' · {tr("Business trip")} {m.row.trip_days}' if m.row.trip_days else '')
                             for m in months])
        return chart

    @staticmethod
    def _activity_pie(ins):
        from clockedin.ui.charts import PieChart
        from clockedin.ui.dialogs import ACTIVITIES
        pie = PieChart()
        order = [k for k in theme.ACTIVITY_ORDER if k in ins.extra_by_activity] + \
            [k for k in ins.extra_by_activity if k not in theme.ACTIVITY_ORDER]
        pie.set_data([(tr(ACTIVITIES.get(k, k)), ins.extra_by_activity[k], theme.activity_color(k)) for k in order])
        return pie

    def _report_rows(self, months: list, total) -> tuple[list[str], list[list[str]]]:
        headers = [tr('Month'), tr('Contract'), tr('Worked'), tr('Leave'), tr('Holiday days'), tr('Extra'), tr('Balance'),
                   tr('Office days'), tr('Remote days'), tr('Hybrid days'), tr('Trip days')] + (
                       [tr('Meal vouchers')] if total.vouchers is not None else [])
        rows = [(month_name(m.month) + (f' ({tr("to")} {formats(self.conn).d_short(m.row.to_date)})'
                                        if m.row.to_date else ''), m.row) for m in months] + [(tr('Total'), total)]
        return headers, [[name, fmt_hours(r.contratto), fmt_hours(r.lavorate), fmt_hours(r.permessi),
                          str(r.ferie), fmt_hours(r.extra, signed=True), fmt_hours(r.netto, signed=True), str(r.office_days),
                          str(r.remote_days), str(r.hybrid_days), str(r.trip_days)]
                         + ([str(r.vouchers)] if total.vouchers is not None else []) for name, r in rows]

    def _report_table(self, months: list, total) -> QTableWidget:
        headers, rows = self._report_rows(months, total)
        t = QTableWidget(len(rows), len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().hide()
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setShowGrid(False)
        t.setAlternatingRowColors(True)
        bold = t.font()
        bold.setBold(True)
        for i, cells in enumerate(rows):
            for j, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setTextAlignment((Qt.AlignLeft if j == 0 else Qt.AlignRight) | Qt.AlignVCenter)
                if i == len(rows) - 1:
                    item.setFont(bold)
                t.setItem(i, j, item)
        t.resizeColumnsToContents()
        t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)  # full width: columns spread evenly
        t.setFixedHeight(t.horizontalHeader().height() + sum(t.rowHeight(r) for r in range(t.rowCount())) + 4)
        return t

    def _save_report(self, year: int):
        try:
            path = store.export_report(self.conn, year)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, tr('Hours report'), tr_error(e))
            return
        self.main.statusBar().showMessage(tr('Saved in the archive: ') + str(path), 8000)
        self.main.documents_changed()

    def _export_csv(self, year: int, months: list, total):
        import csv
        from pathlib import Path
        from PySide6.QtWidgets import QFileDialog
        folder = get_setting(self.conn, 'export.last_dir') or str(Path.home() / 'Documents')
        path, _ = QFileDialog.getSaveFileName(self, tr('Export CSV…'), str(Path(folder) / f'hours_{year}.csv'),
                                              'CSV (*.csv)')
        if not path:
            return
        with open(path, 'w', newline='', encoding='utf-8-sig') as f:
            w = csv.writer(f, delimiter=';')
            w.writerow(['month', 'contract_min', 'worked_min', 'leave_min', 'holiday_days', 'extra_min', 'balance_min',
                        'office_days', 'remote_days', 'hybrid_days', 'trip_days', 'meal_vouchers'])
            for m in months:
                r = m.row
                w.writerow([f'{year}-{m.month:02d}', r.contratto, r.lavorate, r.permessi, r.ferie, r.extra,
                            r.netto, r.office_days, r.remote_days, r.hybrid_days, r.trip_days, r.vouchers])
            w.writerow(['total', total.contratto, total.lavorate, total.permessi, total.ferie, total.extra,
                        total.netto, total.office_days, total.remote_days, total.hybrid_days, total.trip_days, total.vouchers])

    def _export_pdf(self, year: int, months: list, total):
        """The whole report (figures, charts and table) as a PDF, always in the light colours."""
        from pathlib import Path
        from PySide6.QtCore import QMarginsF, QUrl
        from PySide6.QtGui import QFont, QImage, QPageLayout, QPageSize, QPdfWriter, QTextDocument
        from PySide6.QtWidgets import QFileDialog
        from clockedin.db import set_setting
        folder = get_setting(self.conn, 'export.last_dir') or str(Path.home() / 'Documents')
        path, _ = QFileDialog.getSaveFileName(self, tr('Export PDF…'), str(Path(folder) / f'hours_report_{year}.pdf'),
                                              'PDF (*.pdf)')
        if not path:
            return
        try:
            open(path, 'wb').close()  # QPdfWriter fails silently, e.g. on a file open in a PDF reader
        except OSError as e:
            QMessageBox.warning(self, tr('Export PDF…'), tr_error(e))
            return
        set_setting(self.conn, 'export.last_dir', str(Path(path).parent))
        doc = QTextDocument()
        ins = index.year_insights(self.conn, year)
        esc = html.escape

        def image(name: str, chart, width: int = 560) -> str:  # fits the A4 text width
            chart.resize(width, chart.minimumHeight())
            img = QImage(width * 2, chart.height() * 2, QImage.Format_ARGB32)
            img.setDevicePixelRatio(2)
            img.fill(theme.color('surface'))
            chart.render(img, renderFlags=QWidget.RenderFlag.DrawChildren)  # no window background
            doc.addResource(QTextDocument.ImageResource, QUrl(name), img)
            return f'<p><img src="{name}" width="{width}"></p>'

        def table(headers, rows, bold_last=False) -> str:
            head = ''.join(f'<th align="{"left" if j == 0 else "right"}">{esc(h)}</th>' for j, h in enumerate(headers))
            body = ''.join('<tr>' + ''.join(
                f'<td align="{"left" if j == 0 else "right"}">{"<b>" if bold_last and i == len(rows) - 1 else ""}'
                f'{esc(c)}{"</b>" if bold_last and i == len(rows) - 1 else ""}</td>' for j, c in enumerate(r)) + '</tr>'
                for i, r in enumerate(rows))
            return f'<table width="100%" cellspacing="0" cellpadding="5" border="0">' \
                   f'<tr style="background:#F3F3F3">{head}</tr>{body}</table>'

        name = ' '.join(filter(None, (get_setting(self.conn, 'user.first_name'), get_setting(self.conn, 'user.surname'))))
        parts = [f'<h1>{esc(tr("Hours report"))} {year}</h1>',
                 f'<p style="color:#666666">{esc(name + " · " if name else "")}{esc(formats(self.conn).d(today(self.conn)))}</p>']
        with theme.light_colors():
            if months:
                headers, rows = self._report_rows(months, total)
                stats = self._insights(ins)
                parts += [f'<h2>{esc(tr("Your working days"))}</h2>',
                          table([c for _, c in stats], [[v for v, _ in stats]]),
                          f'<h2>{esc(tr("Hours worked per month"))}</h2>', image('hours', self._hours_chart(months)),
                          f'<h2>{esc(tr("Balance per month"))}</h2>', image('balance', self._balance_chart(months))]
                places = self._place_stats(months)
                parts += [f'<h2>{esc(tr("Office and remote days"))}</h2>',
                          table([c for _, c in places], [[v for v, _ in places]]),
                          image('places', self._place_chart(months))]
                if ins.extra_by_activity:
                    parts += [f'<h2 style="page-break-before: always">{esc(tr("Extra hours by activity"))}</h2>',
                              image('activity', self._activity_pie(ins), 480)]
                parts += [f'<h2>{esc(tr("Month by month"))}</h2>', table(headers, rows, bold_last=True)]
            else:
                parts.append(f'<p>{esc(tr("Nothing recorded yet."))}</p>')
        doc.setDefaultFont(QFont('Segoe UI', 9))  # not the app's font: its weight differs per theme
        doc.setHtml('<body style="color:#262626">' + ''.join(parts) + '</body>')
        writer = QPdfWriter(path)
        writer.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait, QMarginsF(15, 15, 15, 15),
                                         QPageLayout.Millimeter))
        writer.setTitle(f'{tr("Hours report")} {year}')
        writer.setCreator('cLockedIn')
        doc.print_(writer)
        self.main.statusBar().showMessage(tr('Saved: ') + path, 8000)

    def scroll_to_report(self):
        title = getattr(self, 'report_title', None)
        if title is not None and title.parent() is not None:
            self.body.activate()  # the page was just rebuilt: lay it out before measuring
            self.content.adjustSize()
            bar = self.scroll.verticalScrollBar()
            bar.setValue(min(bar.maximum(), title.mapTo(self.content, title.rect().topLeft()).y() - 16))

    def _tile(self, year: int, m: int, info) -> Tile:
        tile = Tile()
        tile.setMinimumHeight(104)
        tile.setProperty('future', info is None)
        lay = QVBoxLayout(tile)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(2)
        lay.addWidget(label(month_name(m), 'H2'))
        if info is None:
            lay.addWidget(label(tr('Not tracked') if (year, m) < self._tracked_from() else tr('Not started'), 'Faint'))
            tile.setEnabled(False)
            tile.setCursor(Qt.ArrowCursor)
        else:
            net = info.row.netto if info.row else 0
            bal = label(fmt_hours(net, signed=True) + ' ' + tr('balance'), 'Muted')
            lay.addWidget(bal)
            lay.addStretch()
            chips = QHBoxLayout()
            chips.setSpacing(4)
            if info.documents:
                chips.addWidget(chip(plural(info.documents, tr('1 file'), tr('{n} files')),
                                     'good' if not info.stale else 'warn'))
            if info.stale:
                chips.addWidget(chip(tr('out of date'), 'warn'))
            if info.incomplete:
                chips.addWidget(chip(plural(info.incomplete, tr('1 day missing'), tr('{n} days missing')), 'bad'))
            if info.proposals:
                chips.addWidget(chip(tr('{n} to review').format(n=info.proposals), 'info'))
            if not (info.documents or info.incomplete or info.proposals):
                chips.addWidget(chip(tr('no files yet'), 'none'))
            chips.addStretch()
            lay.addLayout(chips)
            tile.clicked.connect(lambda: self.select(('month', year, m)))
        return tile

    def _tracked_from(self) -> tuple[int, int]:
        """The first month with any data: earlier months are not 'missing', they were never tracked here."""
        first = self.conn.execute('SELECT min(d) FROM (SELECT min(date) d FROM segment UNION ALL '
                                  'SELECT min(date) FROM day)').fetchone()[0]
        d = dt.date.fromisoformat(first) if first else today(self.conn)
        return d.year, d.month

    def _month(self, year: int, month: int):
        head = self._header(f'{month_name(month)} {year}', tr('The documents of the month and the data they come from.'))
        gen = QPushButton(theme.icon('add', 'text', 20), tr('Generate all'))
        gen.setToolTip(tr('Contract, Real and Detail, as Word and PDF'))
        gen.clicked.connect(lambda: self.main.generate_all(year, month))
        self._gen_buttons[('all', year, month)] = gen
        head.addWidget(gen)
        edit = QPushButton(theme.icon('edit', 'accent_text', 20), tr('Edit data'))
        edit.setProperty('accent', True)
        edit.clicked.connect(lambda: self.main.open_month(year, month))
        head.addWidget(edit)
        card, lay = self._card()
        lay.addLayout(stats_row(month_row(self.conn, year, month, now=today(self.conn))))
        self._issues(lay, year, month)
        self.body.addWidget(card)
        self._sheet_cards(year, month)
        rows = list(self.conn.execute('SELECT * FROM document WHERE year = ? AND month = ? ORDER BY id DESC',
                                      (year, month)))
        if rows:
            self.body.addWidget(label(tr('All files and versions'), 'H2'))
            self.body.addWidget(self._files_table(rows, height=None))

    def _issues(self, lay, year: int, month: int):
        issues = store.export_issues(self.conn, year, month, tr=tr_error)
        if not issues:
            return
        bar = QFrame()
        bar.setObjectName('WarnBar')
        row = QHBoxLayout(bar)
        row.setContentsMargins(10, 6, 10, 6)
        ic = QLabel()
        ic.setPixmap(theme.icon('warning', 'warn', 18).pixmap(18, 18))
        row.addWidget(ic)
        shown = ', '.join(issues[:3]) + (' …' if len(issues) > 3 else '')
        row.addWidget(label(tr('To check before sending: ') + shown, wrap=True), 1)
        fix = QPushButton(tr('Go to the days'))
        fix.setProperty('flat', True)
        fix.clicked.connect(lambda: self.main.open_month(year, month))
        row.addWidget(fix)
        lay.addWidget(bar)

    def _card(self) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName('Card')
        card.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Minimum)  # never squeezed by the page
        lay = QVBoxLayout(card)
        lay.setContentsMargins(18, 14, 18, 14)
        lay.setSpacing(8)
        return card, lay

    def _sheet_cards(self, year: int, month: int):
        current = {}
        for d in self.conn.execute("SELECT * FROM document WHERE year = ? AND month = ? AND status != 'superato' "
                                   'ORDER BY id', (year, month)):
            current[(d['kind'], d['variant'] or 'employer')] = d  # the newest wins
        grid = QGridLayout()
        grid.setSpacing(12)
        fm = formats(self.conn)
        for i, (kind, variant, title, about) in enumerate(SHEETS):
            doc = current.get((kind, variant))
            card, lay = self._card()
            top = QHBoxLayout()
            ic = QLabel()
            ic.setPixmap(theme.icon('pdf' if doc is not None and doc['format'] == 'pdf' else 'document', 'accent', 30)
                         .pixmap(30, 30))
            top.addWidget(ic)
            col = QVBoxLayout()
            col.setSpacing(0)
            col.addWidget(label(tr(title), 'H2'))
            col.addWidget(label(tr(about), 'Muted', wrap=True))
            top.addLayout(col, 1)
            lay.addLayout(top)
            state = QHBoxLayout()
            if doc is None:
                state.addWidget(chip(tr('Not generated yet'), 'none'))
            else:
                stale = index.is_stale(self.conn, doc)
                state.addWidget(chip(tr('Data changed since') if stale else tr('Up to date'), 'warn' if stale else 'good'))
                when = local_time(doc['generated_at'])
                state.addWidget(label(f"v{doc['version']} · {doc['format'].upper()} · {fm.d(when.date())} "
                                      f"{fm.t(when.hour * 60 + when.minute)} · {da.tr(da.STATUS[doc['status']])}",
                                      'Faint'))
            state.addStretch()
            lay.addLayout(state)
            buttons = QHBoxLayout()
            buttons.setSpacing(6)
            prev = QPushButton(theme.icon('eye', 'text', 18), tr('Preview'))
            prev.setToolTip(tr('See the saved file') if doc is not None else tr('See it with the current data, '
                                                                                 'without saving'))
            prev.clicked.connect(lambda _=False, d=doc, k=kind, v=variant: self.main.preview_document(d) if d is not None
                                 else self.main.preview_draft(k, v, year, month))
            buttons.addWidget(prev)
            gen = QPushButton(theme.icon('refresh' if doc is not None else 'add', 'text', 18),
                              tr('Regenerate') if doc is not None else tr('Generate'))
            gen.setToolTip(tr('Word and PDF (PDF needs LibreOffice)') if not find_soffice(
                get_setting(self.conn, 'pdf.soffice_path')) else tr('Word and PDF'))
            gen.clicked.connect(lambda _=False, k=kind, v=variant: self.main.generate(k, v, year, month))
            self._gen_buttons[(kind, variant, year, month)] = gen
            buttons.addWidget(gen)
            if doc is not None:
                save = QToolButton()
                save.setIcon(theme.icon('download', 'text', 18))
                save.setToolTip(tr('Save a copy'))
                save.clicked.connect(lambda _=False, d=doc: da.save_copy(self, self.conn, d['path']))
                buttons.addWidget(save)
                more = QToolButton()
                more.setProperty('bare', True)
                more.setToolTip(tr('More'))
                more.setIcon(theme.icon('more', 'text', 18))
                more.setPopupMode(QToolButton.InstantPopup)
                more.setMenu(self._doc_menu(more, doc))
                buttons.addWidget(more)
            buttons.addStretch()
            lay.addLayout(buttons)
            grid.addWidget(card, i // 2, i % 2)
        self.body.addLayout(grid)

    def _doc_menu(self, parent, doc, selected=None) -> QMenu:
        """selected: every file selected in a list (Delete applies to all of them)."""
        menu = QMenu(parent)

        def run(fn, *args):
            if fn(self, self.conn, doc, *args):
                self.main.documents_changed()
        menu.addAction(theme.icon('eye'), tr('Preview'), lambda: self.main.preview_document(doc))
        menu.addAction(theme.icon('download'), tr('Save a copy…'), lambda: da.save_copy(self, self.conn, doc['path']))
        menu.addAction(theme.icon('open_ext'), tr('Open with the default program'), lambda: da.open_external(doc['path']))
        menu.addAction(theme.icon('folder'), tr('Show in folder'), lambda: da.show_in_folder(doc['path']))
        menu.addSeparator()
        if doc['status'] != 'superato':
            menu.addAction(theme.icon('check'), tr('Mark final'), lambda: run(da.mark, 'definitivo'))
            menu.addAction(theme.icon('share'), tr('Mark sent…'), lambda: run(da.mark, 'inviato'))
        elif doc['kind'] in store.FOLDERS:
            menu.addAction(theme.icon('history'), tr('Make this version current again'), lambda: run(da.restore_file))
        if doc['month']:
            menu.addSeparator()
            menu.addAction(theme.icon('edit'), tr('Edit data'), lambda: self.main.open_month(doc['year'], doc['month']))
            if doc['data_snapshot']:
                menu.addAction(theme.icon('undo'), tr('Restore the month data this file was made from…'),
                               lambda: run(da.restore_data))
        menu.addSeparator()
        targets = selected if selected and doc in selected else [doc]
        remove = menu.addAction(theme.icon('delete'), tr('Delete') + (f' ({len(targets)})' if len(targets) > 1 else '')
                                + '…', lambda: self.main.delete_documents(targets))
        remove.setShortcut(QKeySequence.Delete)
        remove.setShortcutContext(Qt.WidgetShortcut)  # only shows the key: the file lists handle Delete
        return menu

    def _files_table(self, rows, show_month: bool = False, height: int | None = 0) -> QTableWidget:
        fm = formats(self.conn)
        headers = ([tr('Month')] if show_month else []) + [tr('Document'), tr('Format'), tr('Version'), tr('Status'),
                                                            tr('Generated'), tr('File')]
        t = QTableWidget(len(rows), len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().hide()
        t.setSelectionBehavior(QAbstractItemView.SelectRows)
        t.setSelectionMode(QAbstractItemView.ExtendedSelection)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setShowGrid(False)
        t.setAlternatingRowColors(True)
        t.horizontalHeader().setStretchLastSection(True)
        t.setContextMenuPolicy(Qt.CustomContextMenu)
        for i, d in enumerate(rows):
            when = local_time(d['generated_at'])
            cells = ([f"{month_name(d['month'])} {d['year']}" if d['month'] else str(d['year'])] if show_month else []) + [
                da.kind_label(d), d['format'].upper(), f"v{d['version']}", da.tr(da.STATUS[d['status']]),
                f'{fm.d(when.date())} {fm.t(when.hour * 60 + when.minute)}', d['path'].replace('\\', '/').rsplit('/', 1)[-1]]
            for j, text in enumerate(cells):
                item = QTableWidgetItem(text)
                if j == 0 + show_month:
                    item.setIcon(theme.icon('pdf' if d['format'] == 'pdf' else 'document', 'accent', 18))
                if d['status'] == 'superato':
                    item.setForeground(theme.color('faint'))
                item.setToolTip(html.escape(d['path']))
                t.setItem(i, j, item)
        t.resizeColumnsToContents()
        for c in range(t.columnCount() - 1):
            t.setColumnWidth(c, t.columnWidth(c) + 18)
        t.doubleClicked.connect(lambda ix: self.main.preview_document(rows[ix.row()]))
        chosen = lambda: [rows[r] for r in sorted({i.row() for i in t.selectedIndexes()})]  # noqa: E731
        t.customContextMenuRequested.connect(
            lambda pos: t.indexAt(pos).isValid() and self._doc_menu(t, rows[t.indexAt(pos).row()], chosen()).exec(
                t.viewport().mapToGlobal(pos)))
        self._lists[t] = chosen  # Delete deletes the selected files (eventFilter)
        t.installEventFilter(self)
        # as tall as its rows (the page scrolls, not the list), up to `height` rows (None: 20)
        shown = min(t.rowCount(), height or 20)
        t.setFixedHeight(t.horizontalHeader().height() + sum(t.rowHeight(r) for r in range(shown)) + 4)
        return t

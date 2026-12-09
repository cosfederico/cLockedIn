"""Evidence import (calls, Timeline) and the review screen for proposals (plan §9)."""
import datetime as dt
import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
                               QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout)

from clockedin.i18n import N_
from clockedin.db import today
from clockedin.fmt import formats
from clockedin.importers import calls, common, timeline
from clockedin.ui.dialogs import ACTIVITIES, SegmentDialog, date_field, qdate
from clockedin.ui.widgets import fit_columns
from clockedin.ui.translator import tr_error


class EvidenceImportDialog(QDialog):
    """Read a call log or a Timeline export, choose the period, save what it finds as proposals."""
    KINDS = {'calls': N_('Phone calls'), 'timeline': N_('Google Timeline')}

    def __init__(self, conn, kind: str, path: str, schedule, calendar, parent=None):
        super().__init__(parent)
        self.conn, self.kind, self.path, self.schedule, self.calendar = conn, kind, Path(path), schedule, calendar
        self.saved = 0
        self.setWindowTitle(self.tr('Import') + ' — ' + self.tr(self.KINDS[kind]))
        if kind == 'calls':
            self.found, stats = calls.analyse(conn, self.path, schedule, calendar)
            self.places, what = {}, self.tr('{n} answered calls').format(n=stats['calls'])
        else:
            self.found, self.places, stats = timeline.analyse(conn, self.path, schedule, calendar)
            what = self.tr('{n} place visits').format(n=stats['visits'])
        self.stats = stats
        fm = formats(conn)
        form = QFormLayout(self)
        span = f" ({fm.d(stats['from'])} – {fm.d(stats['to'])})" if stats['from'] else ''
        form.addRow(QLabel(f'{self.path.name}: {what}{span}'))
        now = today(conn)
        self.first = date_field(conn, max(dt.date(now.year, 1, 1), stats['from'] or now))
        self.last = date_field(conn, min(now, stats['to'] or now))
        for w in (self.first, self.last):
            w.setMaximumDate(qdate(now))
            w.dateChanged.connect(self._count)
        form.addRow(self.tr('From'), self.first)
        form.addRow(self.tr('To'), self.last)
        self.fill_places = QCheckBox(self.tr('Also fill Place (office / remote) on days where it is empty'))
        self.fill_places.setChecked(True)
        self.fill_places.setVisible(kind == 'timeline')
        form.addRow('', self.fill_places)
        self.summary = QLabel()
        form.addRow('', self.summary)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText(self.tr('Import for review'))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        form.addRow(self.buttons)
        self._count()

    def _in_range(self, d: dt.date) -> bool:
        return self.first.value() <= d <= self.last.value()

    def _count(self):
        n = sum(self._in_range(p.date) for p in self.found)
        self.summary.setText(self.tr('{n} possible extra intervals in the period (time already recorded is skipped)')
                             .format(n=n))

    def accept(self):
        props = [p for p in self.found if self._in_range(p.date)]
        try:
            src = common.register_source(self.conn, self.path, self.kind, self.stats['from'], self.stats['to'])
            _, self.saved = common.save_proposals(
                self.conn, props, f'import:{self.kind}', self.kind, src,
                {'from': self.first.value().isoformat(), 'to': self.last.value().isoformat()}, today(self.conn))
            if self.kind == 'timeline' and self.fill_places.isChecked():
                timeline.apply_places(self.conn, {d: p for d, p in self.places.items() if self._in_range(d)},
                                      self.schedule, self.calendar, today(self.conn))
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, self.windowTitle(), self.tr('Nothing was imported:') + f'\n{tr_error(e)}')
            return
        super().accept()


class ReviewDialog(QDialog):
    """Proposals from importers and the agent: accept, reject or edit each (plan §9 Import review)."""

    def __init__(self, conn, schedule, calendar, parent=None):
        super().__init__(parent)
        self.conn, self.schedule, self.calendar = conn, schedule, calendar
        self.setWindowTitle(self.tr('Review proposals'))
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(self.tr('Possible extra time found in your data. Nothing counts until you accept it.')))
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(['', self.tr('Date'), self.tr('From'), self.tr('To'), self.tr('Activity'),
                                              self.tr('Source'), self.tr('Note'), self.tr('Evidence')])
        self.table.horizontalHeader().setSectionResizeMode(7, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.doubleClicked.connect(self.edit)
        lay.addWidget(self.table)
        row = QHBoxLayout()
        for text, slot in ((self.tr('Check all'), lambda: self._check_all(True)),
                           (self.tr('Uncheck all'), lambda: self._check_all(False)),
                           (self.tr('Edit…'), self.edit), (None, None),
                           (self.tr('Accept checked'), lambda: self._apply(accept=True)),
                           (self.tr('Reject checked'), lambda: self._apply(accept=False)),
                           (self.tr('Close'), self.accept)):
            if text is None:
                row.addStretch()
                continue
            b = QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        lay.addLayout(row)
        self.resize(1000, 520)
        self.reload()

    def reload(self):
        self.rows = common.proposed(self.conn)
        fm = formats(self.conn)
        self.table.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            check.setCheckState(Qt.Unchecked)
            self.table.setItem(i, 0, check)
            ev = json.loads(r['evidence'] or '{}')
            people = dict.fromkeys(c.get('name') or c.get('number', '') for c in ev.get('calls', []))
            brief = ev.get('quote') or (f"{len(ev['calls'])} × " + ', '.join(people) if people else '') \
                or (f"{len(ev['visits'])} visits" if 'visits' in ev else '')
            for j, text in enumerate((fm.d(dt.date.fromisoformat(r['date'])), fm.t(r['start']), fm.t(r['end']),
                                      self.tr(ACTIVITIES.get(r['activity'], r['activity'])), r['source'],
                                      r['note'] or '', brief), 1):
                self.table.setItem(i, j, QTableWidgetItem(text))
        fit_columns(self.table)

    def _check_all(self, on: bool):
        for i in range(self.table.rowCount()):
            self.table.item(i, 0).setCheckState(Qt.Checked if on else Qt.Unchecked)

    def checked_ids(self) -> list[int]:
        return [self.rows[i]['id'] for i in range(self.table.rowCount())
                if self.table.item(i, 0).checkState() == Qt.Checked]

    def _apply(self, accept: bool):
        ids = self.checked_ids()
        if ids:
            common.review(self.conn, accept=ids if accept else [], reject=[] if accept else ids)
            self.reload()

    def edit(self, *_):
        rows = sorted({ix.row() for ix in self.table.selectedIndexes()})
        if len(rows) == 1:
            r = self.rows[rows[0]]
            if SegmentDialog(self.conn, self.schedule, self.calendar, dt.date.fromisoformat(r['date']), r,
                             parent=self).exec():
                common.review(self.conn, accept=[r['id']])  # corrected by the user: accepted
            self.reload()

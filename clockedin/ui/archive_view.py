"""Archive window (plan §9bis.3): overview by month, documents with history and restore, extra hours and days
across any period, imported sources, change history with undo; plus the global search (Ctrl+K)."""
import csv
import datetime as dt
import json
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QInputDialog, QLabel,
                               QLineEdit, QMessageBox, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem,
                               QTabWidget, QVBoxLayout, QWidget)

from clockedin.i18n import N_
from clockedin.archive import history, index, store
from clockedin.db import today
from clockedin.docs.labels import labels
from clockedin.docs.pdf import PdfUnavailable
from clockedin.fmt import formats
from clockedin.model import fmt_hours
from clockedin.ui.dialogs import date_field
from clockedin.ui.widgets import fit_columns
from clockedin.ui.translator import tr_error

HIT_KINDS = {'segment': N_('Time'), 'day': N_('Day'), 'message': N_('Chat'), 'document': N_('Document')}
STATUS = {'bozza': N_('draft'), 'definitivo': N_('final'), 'inviato': N_('sent'), 'superato': N_('superseded')}


def make_table(headers: list[str]) -> QTableWidget:
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setSelectionBehavior(QTableWidget.SelectRows)
    t.setEditTriggers(QTableWidget.NoEditTriggers)
    t.setSortingEnabled(False)
    t.horizontalHeader().setStretchLastSection(True)
    return t


def fill(table: QTableWidget, rows: list[list]) -> None:
    table.setRowCount(len(rows))
    for i, row in enumerate(rows):
        for j, value in enumerate(row):
            table.setItem(i, j, QTableWidgetItem('' if value is None else str(value)))
    fit_columns(table)


def selected_row(table: QTableWidget) -> int | None:
    rows = {i.row() for i in table.selectedIndexes()}
    return rows.pop() if len(rows) == 1 else None


def buttons(*items) -> QHBoxLayout:
    row = QHBoxLayout()
    for text, slot in items:
        if text is None:
            row.addStretch()
            continue
        b = QPushButton(text)
        b.clicked.connect(slot)
        row.addWidget(b)
    return row


class ArchiveDialog(QDialog):
    def __init__(self, conn, main, year: int, parent=None):
        super().__init__(parent)
        self.conn, self.main = conn, main
        self.fm = formats(conn)
        self.setWindowTitle(self.tr('Archive'))
        self.year = QSpinBox()
        self.year.setRange(2000, 2100)
        self.year.setValue(year)
        self.year.valueChanged.connect(self.reload)
        top = QHBoxLayout()
        top.addWidget(QLabel(self.tr('Year')))
        top.addWidget(self.year)
        top.addStretch()
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs)
        self._overview()
        self._documents()
        self._extra()
        self._days()
        self._sources()
        self._history()
        self.resize(1200, 700)
        self.reload()

    def page(self, title: str) -> QVBoxLayout:
        w = QWidget()
        self.tabs.addTab(w, title)
        return QVBoxLayout(w)

    def reload(self):
        self.load_overview()
        self.load_documents()
        self.load_extra()
        self.load_days()
        self.load_sources()
        self.load_history()

    # --- overview ----------------------------------------------------------------------------------------
    def _overview(self):
        lay = self.page(self.tr('Overview'))
        self.ov = make_table([self.tr(h) for h in ('Month', 'Contract', 'Worked', 'Leave', 'Holiday days', 'Extra', 'Net', 'Documents',
                                                    'Sent', 'Out of date', 'Incomplete days', 'Proposals')])
        self.ov.doubleClicked.connect(lambda ix: self._open_month(self.ov_rows[ix.row()].month))
        lay.addWidget(QLabel(self.tr('Double-click a month to open it.')))
        lay.addWidget(self.ov)

    def load_overview(self):
        self.ov_rows = index.overview(self.conn, self.year.value())
        h = lambda m, s=False: fmt_hours(m, signed=s)  # noqa: E731
        fill(self.ov, [[m.label, *((h(m.row.contratto), h(m.row.lavorate), h(m.row.permessi), m.row.ferie,
                                    h(m.row.extra, True), h(m.row.netto, True)) if m.row else ('',) * 6),
                        m.documents, m.sent, m.stale or '', m.incomplete or '', m.proposals or '']
                       for m in self.ov_rows])

    def _open_month(self, month: int):
        self.main.load(self.year.value(), month)
        self.main.raise_()

    # --- documents -----------------------------------------------------------------------------------------
    def _documents(self):
        lay = self.page(self.tr('Documents'))
        filters = QHBoxLayout()
        self.doc_kind = QComboBox()
        for key, label in (('', 'All types'), ('contratto', 'Contract'), ('reale', 'Real'), ('dettaglio', 'Detail'),
                           ('report', 'Report'), ('esterno', 'Added from outside')):
            self.doc_kind.addItem(self.tr(label), key)
        self.doc_old = QCheckBox(self.tr('Show superseded versions'))
        for w in (self.doc_kind, self.doc_old):
            filters.addWidget(w)
        filters.addStretch()
        self.doc_kind.currentIndexChanged.connect(self.load_documents)
        self.doc_old.toggled.connect(self.load_documents)
        lay.addLayout(filters)
        self.docs = make_table([self.tr(h) for h in ('Month', 'Type', 'Variant', 'Format', 'Version', 'Status',
                                                      'Generated', 'Sent to', 'Up to date', 'File')])
        self.docs.doubleClicked.connect(self.doc_open)
        lay.addWidget(self.docs)
        lay.addLayout(buttons((self.tr('Open'), self.doc_open), (self.tr('Open folder'), self.doc_folder),
                              (self.tr('Mark final'), lambda: self.doc_status('definitivo')),
                              (self.tr('Mark sent…'), lambda: self.doc_status('inviato')),
                              (self.tr('Regenerate'), self.doc_regenerate),
                              (self.tr('Restore as current'), self.doc_restore_file),
                              (self.tr('Restore month data…'), self.doc_restore_data), (None, None),
                              (self.tr('Add existing documents…'), self.doc_add), (self.tr('Check archive'), self.check)))

    def load_documents(self):
        sql = 'SELECT * FROM document WHERE year = ?' + ('' if self.doc_old.isChecked() else " AND status != 'superato'")
        args = [self.year.value()]
        if self.doc_kind.currentData():
            sql += ' AND kind = ?'
            args.append(self.doc_kind.currentData())
        self.doc_rows = list(self.conn.execute(sql + ' ORDER BY month, kind, variant, format, version DESC', args))
        fill(self.docs, [[d['month'] or '', d['kind'], d['variant'] or '', d['format'], d['version'],
                          self.tr(STATUS[d['status']]), d['generated_at'][:16], d['sent_to'] or '',
                          '' if d['status'] == 'superato' else (self.tr('no: data changed') if index.is_stale(self.conn, d)
                                                                else self.tr('yes')), d['path']]
                         for d in self.doc_rows])

    def _doc(self):
        r = selected_row(self.docs)
        if r is None:
            QMessageBox.information(self, self.windowTitle(), self.tr('Select one document.'))
        return None if r is None else self.doc_rows[r]

    def doc_open(self, *_):
        if d := self._doc():
            QDesktopServices.openUrl(QUrl.fromLocalFile(d['path']))

    def doc_folder(self):
        if d := self._doc():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(d['path']).parent)))

    def doc_status(self, status: str):
        d = self._doc()
        if not d:
            return
        to = None
        if status == 'inviato':
            to, ok = QInputDialog.getText(self, self.tr('Mark sent'), self.tr('Sent to (optional)'))
            if not ok:
                return
        store.set_status(self.conn, d['id'], status, to or None)
        self.reload()

    def doc_regenerate(self):
        d = self._doc()
        if not d or d['kind'] not in store.FOLDERS:
            return
        try:
            store.export(self.conn, d['kind'], d['year'], d['month'], d['format'], d['variant'] or 'employer')
        except (ValueError, PdfUnavailable, OSError, LookupError) as e:
            QMessageBox.warning(self, self.windowTitle(), tr_error(e))
        self.reload()

    def doc_restore_file(self):
        d = self._doc()
        if not d or d['kind'] not in store.FOLDERS:
            return
        try:
            store.restore_file(self.conn, d['id'])
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, self.windowTitle(), tr_error(e))
        self.reload()

    def doc_restore_data(self):
        d = self._doc()
        if not d or not d['data_snapshot'] or d['month'] is None:
            return
        snap = json.loads(d['data_snapshot'])
        if QMessageBox.question(self, self.windowTitle(), self.tr(
                'Replace the data of {m}/{y} with the data this document was made from '
                '({days} days, {segs} intervals)? You can undo it in History.').format(
                    m=d['month'], y=d['year'], days=len(snap.get('days', [])),
                    segs=len(snap.get('segments', [])))) != QMessageBox.Yes:
            return
        history.restore_month(self.conn, snap, d['year'], d['month'])
        self.main._after(True)
        self.reload()

    def doc_add(self):
        paths, _ = QFileDialog.getOpenFileNames(self, self.tr('Add existing documents'), '',
                                                'Documents (*.docx *.pdf *.md)')
        if not paths:
            return
        month, ok = QInputDialog.getInt(self, self.tr('Month'), self.tr('Month of these documents (0 = none)'),
                                        today(self.conn).month, 0, 12)
        if not ok:
            return
        sent = QMessageBox.question(self, self.windowTitle(), self.tr('Were they already sent?')) == QMessageBox.Yes
        for p in paths:
            try:
                store.add_external(self.conn, Path(p), self.year.value(), month or None, sent)
            except (ValueError, OSError) as e:
                QMessageBox.warning(self, self.windowTitle(), tr_error(e))
        self.reload()

    def check(self):
        r = index.integrity(self.conn)
        lines = [f"{self.tr(k)}: {len(v)}" + ''.join(f'\n  {p}' for p in v[:20]) for k, v in
                 (('missing', r['missing']), ('changed', r['changed']), ('not registered', r['unregistered']))]
        QMessageBox.information(self, self.tr('Check archive'), '\n\n'.join(lines))

    # --- extra hours ---------------------------------------------------------------------------------------
    def _range(self, lay, on_change):
        row = QHBoxLayout()
        now = today(self.conn)
        first, last = date_field(self.conn, dt.date(now.year, 1, 1)), date_field(self.conn, now)
        for label, w in ((self.tr('From'), first), (self.tr('To'), last)):
            row.addWidget(QLabel(label))
            row.addWidget(w)
            w.dateChanged.connect(on_change)
        lay.addLayout(row)
        return first, last, row

    def _extra(self):
        lay = self.page(self.tr('Extra hours'))
        self.x_first, self.x_last, row = self._range(lay, self.load_extra)
        self.x_activity = QComboBox()
        self.x_activity.addItem(self.tr('All activities'), '')
        for label in labels(self.conn)['activities'].values():  # the pieces carry the document's labels
            self.x_activity.addItem(label, label)
        self.x_text = QLineEdit()
        self.x_text.setPlaceholderText(self.tr('source or note contains…'))
        self.x_min = QSpinBox()
        self.x_min.setRange(0, 600)
        self.x_min.setSuffix(self.tr(' min at least'))
        for w in (self.x_activity, self.x_text, self.x_min):
            row.addWidget(w)
        self.x_activity.currentIndexChanged.connect(self.load_extra)
        self.x_text.textChanged.connect(self.load_extra)
        self.x_min.valueChanged.connect(self.load_extra)
        row.addStretch()
        self.x_table = make_table([self.tr(h) for h in ('Date', 'From', 'To', 'Minutes', 'Activity', 'Source', 'Note',
                                                         'Day')])
        lay.addWidget(self.x_table)
        self.x_total = QLabel()
        lay.addLayout(buttons((None, None), (self.tr('Export CSV…'), self.export_extra)))
        lay.addWidget(self.x_total)

    def load_extra(self):
        act, text = self.x_activity.currentData(), self.x_text.text().lower()
        self.x_rows = [p for p in index.extra_pieces(self.conn, self.x_first.value(), self.x_last.value())
                       if (not act or p.activity == act) and p.minutes >= self.x_min.value()
                       and (not text or text in f'{p.source} {p.note}'.lower())]
        fill(self.x_table, [[self.fm.d(p.date), self.fm.t(p.start), self.fm.t(p.end), p.minutes, p.activity, p.source,
                             p.note, p.kind] for p in self.x_rows])
        self.x_total.setText(self.tr('{n} pieces, total {h}').format(
            n=len(self.x_rows), h=fmt_hours(sum(p.minutes for p in self.x_rows))))

    def export_extra(self):
        path, _ = QFileDialog.getSaveFileName(self, self.tr('Export CSV'), 'extra.csv', 'CSV (*.csv)')
        if not path:
            return
        with open(path, 'w', newline='', encoding='utf-8-sig') as f:
            w = csv.writer(f, delimiter=';')
            w.writerow(['date', 'from', 'to', 'minutes', 'activity', 'source', 'note', 'day'])
            w.writerows([[p.date.isoformat(), p.start, p.end, p.minutes, p.activity, p.source, p.note, p.kind]
                         for p in self.x_rows])

    # --- days -----------------------------------------------------------------------------------------------
    def _days(self):
        lay = self.page(self.tr('Days'))
        self.d_first, self.d_last, row = self._range(lay, self.load_days)
        self.d_filter = QComboBox()
        for key, label in (('', 'All days'), ('incomplete', 'Incomplete only'),
                           ('shortfall', 'Shortfall without leave'), ('notes', 'With notes')):
            self.d_filter.addItem(self.tr(label), key)
        self.d_filter.currentIndexChanged.connect(self.load_days)
        row.addWidget(self.d_filter)
        row.addStretch()
        self.d_table = make_table([self.tr(h) for h in ('Date', 'Kind', 'Worked', 'Contract', 'Leave', 'Extra',
                                                         'Place', 'Note')])
        self.d_table.doubleClicked.connect(lambda ix: self.main.select_day(self.d_rows[ix.row()].date))
        lay.addWidget(self.d_table)

    def load_days(self):
        f, now = self.d_filter.currentData(), today(self.conn)
        notes = {r['date']: r['note'] for r in self.conn.execute('SELECT date, note FROM day WHERE note IS NOT NULL')}

        def keep(v):
            if f == 'incomplete':
                return v.kind == 'workday' and v.date < now and not v.segments and not v.permessi
            if f == 'shortfall':
                return v.date < now and v.figures.shortfall > 0 and not v.permessi
            if f == 'notes':
                return v.date.isoformat() in notes
            return True
        self.d_rows = [v for v in index.days(self.conn, self.d_first.value(), self.d_last.value()) if keep(v)]
        h = fmt_hours
        fill(self.d_table, [[self.fm.d(v.date), v.kind, h(v.figures.worked) if v.figures.worked else '',
                             h(v.figures.contract) if v.figures.contract else '', h(v.permessi) if v.permessi else '',
                             h(v.figures.extra, signed=True) if v.figures.extra and not v.future else '',
                             v.luogo or '', notes.get(v.date.isoformat(), '')] for v in self.d_rows])

    # --- sources --------------------------------------------------------------------------------------------
    def _sources(self):
        lay = self.page(self.tr('Sources'))
        self.s_table = make_table([self.tr(h) for h in ('File', 'Type', 'Period', 'Imported', 'Runs', 'Proposals',
                                                         'Accepted', 'Rejected', 'Archive copy')])
        lay.addWidget(self.s_table)

    def load_sources(self):
        rows = self.conn.execute(
            'SELECT s.*, count(r.id) runs, coalesce(sum(r.proposals), 0) p, coalesce(sum(r.accepted), 0) a, '
            'coalesce(sum(r.rejected), 0) rj FROM source_file s LEFT JOIN import_run r ON r.source_file_id = s.id '
            'GROUP BY s.id ORDER BY s.imported_at DESC').fetchall()
        fill(self.s_table, [[r['label'], r['kind'], f"{r['date_from'] or ''} – {r['date_to'] or ''}",
                             r['imported_at'][:16], r['runs'], r['p'], r['a'], r['rj'], r['path']] for r in rows])

    # --- history --------------------------------------------------------------------------------------------
    def _history(self):
        lay = self.page(self.tr('History'))
        lay.addWidget(QLabel(self.tr('Every change to days and times. Undo reverts the whole operation the change '
                                     'belongs to (e.g. an import).')))
        self.h_table = make_table([self.tr(h) for h in ('Time', 'Origin', 'What', 'Key', 'Change')])
        lay.addWidget(self.h_table)
        lay.addLayout(buttons((None, None), (self.tr('Undo'), self.undo)))

    def load_history(self):
        self.h_rows = history.history(self.conn)

        def change(r):
            before, after = (json.loads(r[k]) if r[k] else {} for k in ('before', 'after'))
            keys = [k for k in {**before, **after} if before.get(k) != after.get(k) and k not in ('updated_at',
                                                                                                 'created_at')]
            return ', '.join(f'{k}: {before.get(k, "")} → {after.get(k, "")}' for k in keys[:4])
        fill(self.h_table, [[r['ts'].replace('T', ' '), r['origin'], r['table_name'], r['row_key'],
                             f"{r['action']}: {change(r)}"] for r in self.h_rows])

    def undo(self):
        r = selected_row(self.h_table)
        if r is None:
            return
        try:
            n = history.undo(self.conn, self.h_rows[r]['id'])
        except history.UndoError as e:
            QMessageBox.warning(self, self.windowTitle(), tr_error(e))
            return
        self.main._after(True)
        self.reload()
        self.main.statusBar().showMessage(self.tr('{n} changes undone').format(n=n), 6000)


class SearchDialog(QDialog):
    """Ctrl+K: notes, evidence quotes, chat messages, document names. Double-click jumps to the day or file."""

    def __init__(self, conn, main, parent=None):
        super().__init__(parent)
        self.conn, self.main = conn, main
        self.fm = formats(conn)
        self.setWindowTitle(self.tr('Search'))
        lay = QVBoxLayout(self)
        self.query = QLineEdit()
        self.query.setPlaceholderText(self.tr('Search notes, quotes, chats, documents…'))
        self.query.returnPressed.connect(self.run)
        lay.addWidget(self.query)
        self.table = make_table([self.tr(h) for h in ('Where', 'Date', 'What', 'Text')])
        self.table.doubleClicked.connect(self.go)
        lay.addWidget(self.table)
        self.resize(900, 500)
        self.hits = []

    def run(self):
        self.hits = index.search(self.conn, self.query.text())
        fill(self.table, [[self.tr(HIT_KINDS[h.kind]), self.fm.d(h.date) if h.date else '', h.title,
                           (h.text or '').replace('\n', ' ')[:200]] for h in self.hits])

    def go(self, ix):
        h = self.hits[ix.row()]
        if h.kind == 'document':
            QDesktopServices.openUrl(QUrl.fromLocalFile(h.ref))
        elif h.date:
            self.main.select_day(h.date)
            self.main.raise_()

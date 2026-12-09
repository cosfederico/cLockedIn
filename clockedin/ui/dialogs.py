"""Dialogs: extra hours / segment, absence, lunch, export, legacy import, settings, report (plan §7)."""
import datetime as dt
from pathlib import Path

import holidays
from PySide6.QtCore import QDate, QRegularExpression, QUrl
from PySide6.QtGui import QDesktopServices, QRegularExpressionValidator
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox,
                               QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget)

from clockedin import day_edit as de
from clockedin.archive import store
from clockedin.db import get_setting, set_setting, today
from clockedin.docs.build_docx import PAGE_SIZES_CM
from clockedin.docs.pdf import PdfUnavailable, find_soffice
from clockedin.docs.report import to_markdown, year_report
from clockedin.importers import legacy_import as li
from clockedin.importers.legacy_docx import read_sheet
from clockedin.model import fmt_hours, parse_hours

ACTIVITIES = {'office': 'Office', 'remote': 'Remote', 'phone_call': 'Phone call',
              'in_person_meeting': 'In-person meeting', 'online_meeting': 'Online meeting'}
TIME_RE = QRegularExpression(r'^(\d{1,2}:\d{2})?$')


def time_edit(text: str = '') -> QLineEdit:
    e = QLineEdit(text)
    e.setValidator(QRegularExpressionValidator(TIME_RE))
    e.setPlaceholderText('HH:MM')
    e.setMaximumWidth(80)
    return e


def qdate(d: dt.date) -> QDate:
    return QDate(d.year, d.month, d.day)


def pydate(q: QDate) -> dt.date:
    return dt.date(q.year(), q.month(), q.day())


def _buttons(dialog: QDialog, ok_text: str | None = None) -> QDialogButtonBox:
    box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
    if ok_text:
        box.button(QDialogButtonBox.Ok).setText(ok_text)
    box.accepted.connect(dialog.accept)
    box.rejected.connect(dialog.reject)
    return box


class SegmentDialog(QDialog):
    """Add extra hours (plan §7.2) or edit an existing segment."""

    def __init__(self, conn, schedule, calendar, date: dt.date, segment=None, parent=None):
        super().__init__(parent)
        self.conn, self.schedule, self.calendar, self.segment = conn, schedule, calendar, segment
        self.setWindowTitle(self.tr('Edit interval') if segment else self.tr('Add extra hours'))
        form = QFormLayout(self)
        self.date = QDateEdit(qdate(date))
        self.date.setCalendarPopup(True)
        self.date.setMaximumDate(qdate(today(conn)))
        self.date.setEnabled(segment is None)
        self.start = time_edit(segment['start'] if segment else '')
        self.end = time_edit((segment['end'] or '') if segment else '')
        self.activity = QComboBox()
        for key, label in ACTIVITIES.items():
            self.activity.addItem(self.tr(label), key)
        if segment:
            self.activity.setCurrentIndex(max(0, self.activity.findData(segment['activity'])))
        self.note = QLineEdit((segment['note'] or '') if segment else '')
        self.private = QCheckBox(self.tr('Private note (left out of the employer document)'))
        self.private.setChecked(bool(segment['note_private']) if segment else False)
        self.preview = QLabel()
        form.addRow(self.tr('Date'), self.date)
        form.addRow(self.tr('From'), self.start)
        form.addRow(self.tr('To'), self.end)
        form.addRow(self.tr('Activity'), self.activity)
        form.addRow(self.tr('Note'), self.note)
        form.addRow('', self.private)
        if segment:
            form.addRow(self.tr('Source'), QLabel(f"{segment['source']} · {segment['status']}"))
        form.addRow(self.tr('Day extra'), self.preview)
        form.addRow(_buttons(self))
        for w in (self.start, self.end):
            w.textChanged.connect(self._update_preview)
        self.date.dateChanged.connect(self._update_preview)
        self._update_preview()

    def _update_preview(self):
        try:
            before, after = de.extra_preview(self.conn, pydate(self.date.date()), self.start.text(),
                                             self.end.text(), self.schedule, self.calendar,
                                             self.segment and self.segment['id'])
            self.preview.setText(f'{fmt_hours(before, signed=True)} → {fmt_hours(after, signed=True)}')
        except ValueError:
            self.preview.setText('–')

    def accept(self):
        try:
            if self.segment:
                de.edit_segment(self.conn, self.segment['id'], self.start.text(), self.end.text() or None,
                                self.activity.currentData(), self.note.text(), self.private.isChecked())
            else:
                de.add_extra(self.conn, pydate(self.date.date()), self.start.text(), self.end.text(),
                             self.activity.currentData(), self.note.text(), self.private.isChecked(),
                             today(self.conn))
        except de.EditError as e:
            QMessageBox.warning(self, self.windowTitle(), str(e))
            return
        super().accept()


class AbsenceDialog(QDialog):
    """Ferie / festività / malattia / permesso over a date range (plan §7.3)."""
    KINDS = {'ferie': 'Holiday', 'festivita': 'Public holiday', 'malattia': 'Sick', 'permesso': 'Leave (permesso)'}

    def __init__(self, conn, schedule, calendar, first: dt.date, last: dt.date, parent=None):
        super().__init__(parent)
        self.conn, self.schedule, self.calendar = conn, schedule, calendar
        self.setWindowTitle(self.tr('Mark absence'))
        form = QFormLayout(self)
        self.kind = QComboBox()
        for key, label in self.KINDS.items():
            self.kind.addItem(self.tr(label), key)
        self.first, self.last = QDateEdit(qdate(first)), QDateEdit(qdate(last))
        for w in (self.first, self.last):
            w.setCalendarPopup(True)
        self.partial = QCheckBox(self.tr('Only some hours'))
        self.hours = QLineEdit()
        self.hours.setPlaceholderText(self.tr('hours, e.g. 2 or 1:30'))
        self.worked = QCheckBox(self.tr('Worked anyway (e.g. remotely): keep as a working day'))
        form.addRow(self.tr('Type'), self.kind)
        form.addRow(self.tr('From'), self.first)
        form.addRow(self.tr('To'), self.last)
        form.addRow('', self.partial)
        form.addRow(self.tr('Hours'), self.hours)
        form.addRow('', self.worked)
        form.addRow(_buttons(self))
        self.kind.currentIndexChanged.connect(self._sync)
        self.partial.toggled.connect(self._sync)
        self._sync()

    def _sync(self):
        permesso, sick = self.kind.currentData() == 'permesso', self.kind.currentData() == 'malattia'
        self.partial.setEnabled(permesso)
        self.hours.setEnabled(permesso and self.partial.isChecked())
        self.worked.setEnabled(sick)

    def accept(self):
        minutes = None
        if self.hours.isEnabled():
            minutes = parse_hours(self.hours.text())
            if not minutes:
                QMessageBox.warning(self, self.windowTitle(), self.tr('Enter the hours of leave, e.g. 2 or 1:30'))
                return
        try:
            changed = de.set_absence(self.conn, pydate(self.first.date()), pydate(self.last.date()),
                                     self.kind.currentData(), self.schedule, self.calendar, minutes=minutes,
                                     sick_but_worked=self.worked.isEnabled() and self.worked.isChecked())
        except de.EditError as e:
            QMessageBox.warning(self, self.windowTitle(), str(e))
            return
        if not changed:
            QMessageBox.information(self, self.windowTitle(), self.tr('No working days in the selected range.'))
        super().accept()


class LunchDialog(QDialog):
    """Lunch helper (plan §7.4)."""

    def __init__(self, conn, schedule, date: dt.date, parent=None):
        super().__init__(parent)
        self.conn, self.schedule, self.date = conn, schedule, date
        self.setWindowTitle(self.tr('Lunch'))
        win = de.lunch_window(schedule, date) or (13 * 60, 14 * 60)
        main = de.day_segments(conn, date, schedule).main
        start, minutes = win[0], win[1] - win[0]
        if len(main) == 2 and main[0]['end']:  # current lunch
            start = int(main[0]['end'][:2]) * 60 + int(main[0]['end'][3:])
            minutes = int(main[1]['start'][:2]) * 60 + int(main[1]['start'][3:]) - start
        form = QFormLayout(self)
        self.start = time_edit(f'{start // 60:02d}:{start % 60:02d}')
        self.minutes = QSpinBox()
        self.minutes.setRange(1, 600)
        self.minutes.setSuffix(' min')
        self.minutes.setValue(max(1, minutes))
        self.skipped = QCheckBox(self.tr('Skipped'))
        self.skipped.toggled.connect(lambda on: (self.start.setDisabled(on), self.minutes.setDisabled(on)))
        form.addRow(self.tr('Start'), self.start)
        form.addRow(self.tr('Duration'), self.minutes)
        form.addRow('', self.skipped)
        form.addRow(_buttons(self))

    def accept(self):
        try:
            de.set_lunch(self.conn, self.date, self.start.text(), 0 if self.skipped.isChecked() else self.minutes.value(),
                         self.schedule, today(self.conn))
        except de.EditError as e:
            QMessageBox.warning(self, self.windowTitle(), str(e))
            return
        super().accept()


class ExportDialog(QDialog):
    """Export a month document into the archive, with the export gate (plan §6.1)."""
    KINDS = [('puro', 'employer', 'Pure sheet'), ('reale', 'employer', 'Real sheet'),
             ('dettaglio', 'employer', 'Extra-hours detail (for the employer)'),
             ('dettaglio', 'internal', 'Extra-hours detail (internal: sources and evidence)')]

    def __init__(self, conn, year: int, month: int, parent=None):
        super().__init__(parent)
        self.conn, self.year, self.month = conn, year, month
        self.result_path: Path | None = None
        self.setWindowTitle(self.tr('Export month') + f' {month:02d}/{year}')
        form = QFormLayout(self)
        self.kind = QComboBox()
        for i, (_, _, label) in enumerate(self.KINDS):
            self.kind.addItem(self.tr(label), i)
        self.fmt = QComboBox()
        self.fmt.addItem('DOCX', 'docx')
        self.fmt.addItem('PDF', 'pdf')
        if not find_soffice(get_setting(conn, 'pdf.soffice_path')):
            self.fmt.model().item(1).setEnabled(False)
            self.fmt.setToolTip(self.tr('PDF needs LibreOffice (free): install it or set its path in Settings.'))
        form.addRow(self.tr('Document'), self.kind)
        form.addRow(self.tr('Format'), self.fmt)
        form.addRow(_buttons(self, self.tr('Export')))

    def accept(self):
        issues = store.export_issues(self.conn, self.year, self.month)
        if issues:
            shown = '\n'.join(issues[:25]) + ('\n…' if len(issues) > 25 else '')
            answer = QMessageBox.question(self, self.windowTitle(),
                                          self.tr('This month has entries to check:') + f'\n\n{shown}\n\n' +
                                          self.tr('Export anyway?'))
            if answer != QMessageBox.Yes:
                return
        kind, variant, _ = self.KINDS[self.kind.currentData()]
        try:
            self.result_path = store.export(self.conn, kind, self.year, self.month, self.fmt.currentData(), variant)
        except (ValueError, PdfUnavailable, OSError, LookupError) as e:
            QMessageBox.warning(self, self.windowTitle(), str(e))
            return
        box = QMessageBox(QMessageBox.Information, self.windowTitle(),
                          self.tr('Saved:') + f'\n{self.result_path}', QMessageBox.Ok, self)
        open_btn = box.addButton(self.tr('Open folder'), QMessageBox.ActionRole)
        box.exec()
        if box.clickedButton() is open_btn:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.result_path.parent)))
        super().accept()


class ImportDialog(QDialog):
    """Preview of a legacy timesheet import: flagged rows are shown before anything is saved (plan §9.4bis)."""

    def __init__(self, conn, schedule, calendar, paths: list[str], parent=None):
        super().__init__(parent)
        self.conn = conn
        self.cutoff = today(conn)
        self.setWindowTitle(self.tr('Import timesheets'))
        sheets, errors = [], []
        for p in paths:
            try:
                sheets.append(read_sheet(p))
            except Exception as e:  # any unreadable/corrupt file is reported, never fatal
                errors.append(f'{Path(p).name}: {e}')
        self.prepared = li.prepare(sheets, schedule, calendar, self.cutoff)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(self.tr('{days} days from {files} files. Rows to check:').format(
            days=len(self.prepared.days), files=len(self.prepared.files))))
        table = QTableWidget(len(errors) + len(self.prepared.flags), 3)
        table.setHorizontalHeaderLabels([self.tr('Date'), self.tr('Check'), self.tr('Details')])
        rows = [('', 'error', e) for e in errors] + [
            (f.date.strftime('%d/%m/%Y') if f.date else '', f.code, f.message) for f in self.prepared.flags]
        for i, cells in enumerate(rows):
            for j, text in enumerate(cells):
                table.setItem(i, j, QTableWidgetItem(text))
        table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        lay.addWidget(table)
        lay.addWidget(QLabel(self.tr('Imported days replace earlier imports of the same days; manual entries stay.')))
        buttons = _buttons(self, self.tr('Import'))
        buttons.button(QDialogButtonBox.Ok).setEnabled(bool(self.prepared.days))
        lay.addWidget(buttons)
        self.resize(820, 460)

    def accept(self):
        try:
            li.save(self.conn, self.prepared, self.cutoff)
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, self.windowTitle(), self.tr('Nothing was imported:') + f'\n{e}')
            return
        super().accept()


class SettingsDialog(QDialog):
    def __init__(self, conn, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.setWindowTitle(self.tr('Settings'))
        form = QFormLayout(self)
        self.first = QLineEdit(get_setting(conn, 'user.first_name'))
        self.surname = QLineEdit(get_setting(conn, 'user.surname'))
        self.archive = QLineEdit(str(store.archive_root(conn)))
        self.soffice = QLineEdit(get_setting(conn, 'pdf.soffice_path') or '')
        detected = find_soffice()
        self.soffice.setPlaceholderText(detected or self.tr('not found: install LibreOffice for PDF export'))
        self.page = QComboBox()
        self.page.addItems(list(PAGE_SIZES_CM))
        self.page.setCurrentText(get_setting(conn, 'doc.format.page_size'))
        self.country = QLineEdit(get_setting(conn, 'holidays.country') or '')
        self.country.setPlaceholderText(self.tr('two-letter code, e.g. IT; empty = none'))
        form.addRow(self.tr('First name'), self.first)
        form.addRow(self.tr('Surname (used in document names)'), self.surname)
        form.addRow(self.tr('Archive folder'), self._with_browse(self.archive, folder=True))
        form.addRow(self.tr('LibreOffice (soffice.exe)'), self._with_browse(self.soffice, folder=False))
        form.addRow(self.tr('Page size'), self.page)
        form.addRow(self.tr('Public holidays (country)'), self.country)
        form.addRow(_buttons(self))
        self.resize(560, 0)

    def _with_browse(self, edit: QLineEdit, folder: bool) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        btn = QPushButton(self.tr('Browse…'))

        def pick():
            path = (QFileDialog.getExistingDirectory(self, self.tr('Choose folder'), edit.text()) if folder else
                    QFileDialog.getOpenFileName(self, self.tr('Choose soffice.exe'), edit.text(), 'soffice*')[0])
            if path:
                edit.setText(path)
        btn.clicked.connect(pick)
        lay.addWidget(edit)
        lay.addWidget(btn)
        return w

    def accept(self):
        country = self.country.text().strip().upper() or None
        if country and country not in holidays.list_supported_countries():
            QMessageBox.warning(self, self.windowTitle(), self.tr('Unknown country code: ') + country)
            return
        soffice = self.soffice.text().strip() or None
        if soffice and not find_soffice(soffice):
            QMessageBox.warning(self, self.windowTitle(), self.tr('LibreOffice not found at that path.'))
            return
        for key, value in (('user.first_name', self.first.text().strip()), ('user.surname', self.surname.text().strip()),
                           ('archive.root', self.archive.text().strip() or None), ('pdf.soffice_path', soffice),
                           ('doc.format.page_size', self.page.currentText()), ('holidays.country', country)):
            set_setting(self.conn, key, value)
        super().accept()


class ReportDialog(QDialog):
    """Yearly hours report (plan §6.5), with export to the archive."""

    def __init__(self, conn, year: int, parent=None):
        super().__init__(parent)
        self.conn, self.year = conn, year
        self.setWindowTitle(self.tr('Hours report') + f' {year}')
        lay = QVBoxLayout(self)
        view = QTextBrowser()
        view.setMarkdown(to_markdown(year_report(conn, year)))
        lay.addWidget(view)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        save = buttons.addButton(self.tr('Save to archive'), QDialogButtonBox.ActionRole)
        save.clicked.connect(self._save)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.resize(640, 480)

    def _save(self):
        try:
            path = store.export_report(self.conn, self.year)
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, self.windowTitle(), str(e))
            return
        QMessageBox.information(self, self.windowTitle(), self.tr('Saved:') + f'\n{path}')

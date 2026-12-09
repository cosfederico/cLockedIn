"""Dialogs: extra hours / segment, absence, lunch, export, legacy import, settings, report (plan §7)."""
import datetime as dt
from pathlib import Path

import holidays
from PySide6.QtCore import QDate, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QSpinBox,
                               QTableWidget, QTableWidgetItem, QTabWidget, QTextBrowser, QVBoxLayout, QWidget)

from clockedin.i18n import N_
from clockedin import day_edit as de
from clockedin.archive import store
from clockedin.db import get_setting, set_setting, today
from clockedin.docs.build_docx import PAGE_SIZES_CM
from clockedin.docs.labels import LANGUAGES, labels
from clockedin.docs.pdf import PdfUnavailable, find_soffice
from clockedin.docs.report import to_markdown, year_report
from clockedin.importers import legacy_import as li
from clockedin.fmt import DATE_FORMATS, Formats, formats
from clockedin.i18n import APP_LANGUAGES
from clockedin.model import fmt_hours
from clockedin.ui.widgets import DateField, TimeEdit
from clockedin.ui.translator import tr_error

ACTIVITIES = {'office': N_('Office'), 'remote': N_('Remote'), 'phone_call': N_('Phone call'),
              'in_person_meeting': N_('In-person meeting'), 'online_meeting': N_('Online meeting')}


def time_field(conn, text: str = '') -> TimeEdit:
    return TimeEdit(text, twelve=formats(conn).time == '12h')


def date_field(conn, date: dt.date) -> DateField:
    return DateField(date, display_format=formats(conn).date)


def qdate(d: dt.date) -> QDate:
    return QDate(d.year, d.month, d.day)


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
        self.date = date_field(conn, date)
        self.date.setMaximumDate(qdate(today(conn)))
        self.date.setEnabled(segment is None)
        self.start = time_field(conn, segment['start'] if segment else '')
        self.end = time_field(conn, (segment['end'] or '') if segment else '')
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
            before, after = de.extra_preview(self.conn, self.date.value(), self.start.value(),
                                             self.end.value(), self.schedule, self.calendar,
                                             self.segment and self.segment['id'])
            self.preview.setText(f'{fmt_hours(before, signed=True)} → {fmt_hours(after, signed=True)}')
        except ValueError:
            self.preview.setText('–')

    def accept(self):
        try:
            start, end = self.start.value(), self.end.value()
            if self.segment:
                de.edit_segment(self.conn, self.segment['id'], start, end or None,
                                self.activity.currentData(), self.note.text(), self.private.isChecked())
            else:
                de.add_extra(self.conn, self.date.value(), start, end, self.activity.currentData(),
                             self.note.text(), self.private.isChecked(), today(self.conn))
        except ValueError as e:  # EditError, or an impossible time in a field
            QMessageBox.warning(self, self.windowTitle(), tr_error(e))
            return
        super().accept()


class AbsenceDialog(QDialog):
    """Ferie / festività / malattia / permesso over a date range (plan §7.3)."""
    KINDS = {'ferie': N_('Holiday'), 'festivita': N_('Public holiday'), 'malattia': N_('Sick'), 'permesso': N_('Leave (permesso)')}

    def __init__(self, conn, schedule, calendar, first: dt.date, last: dt.date, parent=None):
        super().__init__(parent)
        self.conn, self.schedule, self.calendar = conn, schedule, calendar
        self.setWindowTitle(self.tr('Mark absence'))
        form = QFormLayout(self)
        self.kind = QComboBox()
        for key, label in self.KINDS.items():
            self.kind.addItem(self.tr(label), key)
        self.first, self.last = date_field(conn, first), date_field(conn, last)
        self.partial = QCheckBox(self.tr('Only some hours'))
        self.leave_from, self.leave_to = time_field(conn), time_field(conn)
        hours = QWidget()
        row = QHBoxLayout(hours)
        row.setContentsMargins(0, 0, 0, 0)
        self.leave_hours = QLabel()
        for w in (QLabel(self.tr('from')), self.leave_from, QLabel(self.tr('until')), self.leave_to, self.leave_hours):
            row.addWidget(w)
        row.addStretch()
        self.worked = QCheckBox(self.tr('Worked anyway (e.g. remotely): keep as a working day'))
        form.addRow(self.tr('Type'), self.kind)
        form.addRow(self.tr('From'), self.first)
        form.addRow(self.tr('To'), self.last)
        form.addRow('', self.partial)
        form.addRow(self.tr('Hours'), hours)
        form.addRow('', self.worked)
        form.addRow(_buttons(self))
        self.kind.currentIndexChanged.connect(self._sync)
        self.partial.toggled.connect(self._sync)
        for w in (self.leave_from, self.leave_to):
            w.textChanged.connect(self._update_hours)
        self.first.dateChanged.connect(self._update_hours)
        self._sync()

    def _sync(self):
        permesso, sick = self.kind.currentData() == 'permesso', self.kind.currentData() == 'malattia'
        self.partial.setEnabled(permesso)
        on = permesso and self.partial.isChecked()
        for w in (self.leave_from, self.leave_to, self.leave_hours):
            w.setEnabled(on)
        if on and not self.leave_from.value() and not self.leave_to.value():
            win = de.schedule_intervals(self.schedule.contract(self.first.value()))
            if win:  # start from the first working interval of the day
                self.leave_from.set_value(de.hhmm(win[0][0]))
                self.leave_to.set_value(de.hhmm(win[0][1]))
        self.worked.setEnabled(sick)
        self._update_hours()

    def _update_hours(self):
        """Hours of leave within the first day's working schedule (lunch is not counted)."""
        try:
            a, b = self.leave_from.value(), self.leave_to.value()
            hours = de.schedule_intervals(self.schedule.contract(self.first.value()))
            ivs = de.schedule_intervals([(a, b)]) if a and b else []
            minutes = de.total(hours) - de.total(de.subtract(hours, ivs)) if ivs else 0
            self.leave_hours.setText(f'= {fmt_hours(minutes)} h' if minutes else '')
        except ValueError:
            self.leave_hours.setText('')

    def accept(self):
        try:
            interval = (self.leave_from.value(), self.leave_to.value()) if self.leave_from.isEnabled() else None
            changed = de.set_absence(self.conn, self.first.value(), self.last.value(), self.kind.currentData(),
                                     self.schedule, self.calendar, interval=interval,
                                     sick_but_worked=self.worked.isEnabled() and self.worked.isChecked())
        except ValueError as e:
            QMessageBox.warning(self, self.windowTitle(), tr_error(e))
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
            start = de.to_min(main[0]['end'])
            minutes = de.to_min(main[1]['start']) - start
        form = QFormLayout(self)
        self.start = time_field(conn, de.hhmm(start))
        self.minutes = QSpinBox()
        self.minutes.setRange(5, 600)
        self.minutes.setSingleStep(5)
        self.minutes.setSuffix(' min')
        self.minutes.setValue(max(5, minutes))
        self.skipped = QCheckBox(self.tr('Skipped'))
        self.skipped.toggled.connect(lambda on: (self.start.setDisabled(on), self.minutes.setDisabled(on)))
        form.addRow(self.tr('Start'), self.start)
        form.addRow(self.tr('Duration'), self.minutes)
        form.addRow('', self.skipped)
        form.addRow(_buttons(self))

    def accept(self):
        try:
            de.set_lunch(self.conn, self.date, self.start.value(),
                         0 if self.skipped.isChecked() else self.minutes.value(), self.schedule, today(self.conn))
        except ValueError as e:
            QMessageBox.warning(self, self.windowTitle(), tr_error(e))
            return
        super().accept()


class AutofillDialog(QDialog):
    """Fill past working days that have no times with the contract schedule."""

    def __init__(self, conn, schedule, calendar, year: int, parent=None):
        super().__init__(parent)
        self.conn, self.schedule, self.calendar = conn, schedule, calendar
        self.now = today(conn)
        self.setWindowTitle(self.tr('Autofill missing days'))
        form = QFormLayout(self)
        form.addRow(QLabel(self.tr('Working days without times or leave get the contract schedule.\n'
                                   'Days with any entry, absences and today are left alone.')))
        yesterday = self.now - dt.timedelta(days=1)
        self.first = date_field(conn, min(dt.date(year, 1, 1), yesterday))
        self.last = date_field(conn, yesterday)
        for w in (self.first, self.last):
            w.setMaximumDate(qdate(yesterday))
            w.dateChanged.connect(self._count)
        self.summary = QLabel()
        form.addRow(self.tr('From'), self.first)
        form.addRow(self.tr('To'), self.last)
        form.addRow('', self.summary)
        self.buttons = _buttons(self, self.tr('Fill'))
        form.addRow(self.buttons)
        self.days: list[dt.date] = []
        self._count()

    def _count(self):
        self.days = de.missing_days(self.conn, self.first.value(), self.last.value(), self.schedule, self.calendar,
                                    self.now)
        fm = formats(self.conn)
        span = f' ({fm.d(self.days[0])} – {fm.d(self.days[-1])})' if self.days else ''
        self.summary.setText(self.tr('{n} days to fill').format(n=len(self.days)) + span)
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(bool(self.days))

    def accept(self):
        try:
            de.autofill(self.conn, self.days, self.schedule, self.now)
        except ValueError as e:
            QMessageBox.warning(self, self.windowTitle(), tr_error(e))
            return
        super().accept()


class ExportDialog(QDialog):
    """Export a month document into the archive, with the export gate (plan §6.1)."""
    KINDS = [('contratto', 'employer', N_('Contract sheet')), ('reale', 'employer', N_('Real sheet')),
             ('dettaglio', 'employer', N_('Extra-hours detail (for the employer)')),
             ('dettaglio', 'internal', N_('Extra-hours detail (internal: sources and evidence)'))]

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
        fmt = self.fmt.currentData()
        try:
            stem = store.export_stem(self.conn, kind, self.year, self.month, variant)
        except ValueError as e:
            QMessageBox.warning(self, self.windowTitle(), tr_error(e))
            return
        folder = get_setting(self.conn, 'export.last_dir') or str(Path.home() / 'Documents')
        path, _ = QFileDialog.getSaveFileName(self, self.tr('Save as'), str(Path(folder) / f'{stem}.{fmt}'),
                                              f'{fmt.upper()} (*.{fmt})')
        if not path:
            return  # cancelled: back to the dialog
        path = Path(path) if Path(path).suffix.lower() == f'.{fmt}' else Path(f'{path}.{fmt}')
        try:
            store.export(self.conn, kind, self.year, self.month, fmt, variant, copy_to=path)
        except (ValueError, PdfUnavailable, OSError, LookupError) as e:
            QMessageBox.warning(self, self.windowTitle(), tr_error(e))
            return
        set_setting(self.conn, 'export.last_dir', str(path.parent))
        self.result_path = path
        box = QMessageBox(QMessageBox.Information, self.windowTitle(),
                          self.tr('Saved:') + f'\n{self.result_path}\n\n' +
                          self.tr('A copy is kept in the archive history.'), QMessageBox.Ok, self)
        open_btn = box.addButton(self.tr('Open folder'), QMessageBox.ActionRole)
        box.exec()
        if box.clickedButton() is open_btn:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.result_path.parent)))
        super().accept()


class ImportDialog(QDialog):
    """Preview of a legacy timesheet import: flagged rows are shown before anything is saved (plan §9.4bis)."""

    def __init__(self, conn, schedule, calendar, sheets: list, errors: list[str], parent=None):
        super().__init__(parent)
        self.conn = conn
        self.cutoff = today(conn)
        self.setWindowTitle(self.tr('Import timesheets'))
        self.prepared = li.prepare(sheets, schedule, calendar, self.cutoff)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(self.tr('{days} days from {files} files. Rows to check:').format(
            days=len(self.prepared.days), files=len(self.prepared.files))))
        table = QTableWidget(len(errors) + len(self.prepared.flags), 3)
        table.setHorizontalHeaderLabels([self.tr('Date'), self.tr('Check'), self.tr('Details')])
        rows = [('', 'error', e) for e in errors] + [
            (formats(conn).d(f.date) if f.date else '', f.code, f.message) for f in self.prepared.flags]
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
            QMessageBox.warning(self, self.windowTitle(), self.tr('Nothing was imported:') + f'\n{tr_error(e)}')
            return
        super().accept()


class SettingsDialog(QDialog):
    def __init__(self, conn, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.setWindowTitle(self.tr('Settings'))
        outer = QVBoxLayout(self)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs)
        form = self.tab(self.tr('General'))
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
        self.date_format = QComboBox()
        sample = dt.date(2026, 12, 31)
        for key in DATE_FORMATS:
            self.date_format.addItem(Formats(key).d(sample), key)
        self.date_format.setCurrentIndex(self.date_format.findData(get_setting(conn, 'display.date_format')))
        self.time_format = QComboBox()
        self.time_format.addItem(self.tr('24-hour (18:30)'), '24h')
        self.time_format.addItem(self.tr('12-hour (6:30 PM)'), '12h')
        self.time_format.setCurrentIndex(self.time_format.findData(get_setting(conn, 'display.time_format')))
        self.app_language, self.doc_language = QComboBox(), QComboBox()
        for box, options, key in ((self.app_language, APP_LANGUAGES, 'app.language'),
                                  (self.doc_language, LANGUAGES, 'doc.language')):
            for code, name in options.items():
                box.addItem(name, code)
            box.setCurrentIndex(max(0, box.findData(get_setting(conn, key))))
        form.addRow(self.tr('App language (after a restart)'), self.app_language)
        form.addRow(self.tr('Document language'), self.doc_language)
        form.addRow(self.tr('Date format (app and documents)'), self.date_format)
        form.addRow(self.tr('Time format (app and documents)'), self.time_format)
        form.addRow(self.tr('Page size'), self.page)
        form.addRow(self.tr('Public holidays (country)'), self.country)
        self.office = QLineEdit(', '.join(str(get_setting(conn, k)) for k in ('office.lat', 'office.lon'))
                                if get_setting(conn, 'office.lat') is not None else '')
        self.office.setPlaceholderText(self.tr('latitude, longitude — e.g. 45.4642, 9.1900'))
        here = QPushButton(self.tr('Use current position'))
        here.setToolTip(self.tr('Ask Windows for your position now (you must be at the office)'))
        here.clicked.connect(self._office_here)
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.office)
        lay.addWidget(here)
        form.addRow(self.tr('Office position'), row)
        form = self.tab(self.tr('Background'))
        self.checks = {}
        for key, label in (('autostart', 'Start with Windows (in the tray)'),
                           ('reminders.enabled', 'Remind me to record arrival and departure'),
                           ('autofill.enabled', 'Autofill: arrival = first start of the day, departure = exit / shutdown'),
                           ('autofill.review', 'Ask me to check autofilled times at the next start'),
                           ('geolocation.enabled', 'Use my location to fill Place (office / remote); '
                                                   'only the decision is kept, never the position'),
                           ('autofill.departure_from_location', 'Autofill departure: last time I was near the office')):
            box = QCheckBox(self.tr(label))
            box.setChecked(bool(get_setting(conn, key)))
            self.checks[key] = box
            form.addRow('', box)
        self._agent_tab()
        outer.addWidget(_buttons(self))
        self.resize(620, 0)

    def _office_here(self):
        from PySide6.QtGui import QGuiApplication
        from clockedin import location
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            lat, lon = location.current_position(timeout_s=15)
        except location.LocationUnavailable as e:
            QMessageBox.warning(self, self.windowTitle(), tr_error(e))
            return
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.office.setText(f'{lat:.6f}, {lon:.6f}')

    def tab(self, title: str) -> QFormLayout:
        page = QWidget()
        self.tabs.addTab(page, title)
        return QFormLayout(page)

    def _agent_tab(self):
        from clockedin.agent import providers
        form = self.tab(self.tr('Chat analysis'))
        self.provider = QComboBox()
        self.provider.addItem(self.tr('Automatic (first available)'), '')
        for name in providers.detect():
            self.provider.addItem(self.tr(providers.LABELS[name]), name)
        self.provider.setCurrentIndex(max(0, self.provider.findData(get_setting(self.conn, 'agent.provider'))))
        self.base_url = QLineEdit(get_setting(self.conn, 'agent.base_url'))
        self.model = QLineEdit(get_setting(self.conn, 'agent.model'))
        self.model.setPlaceholderText(self.tr('e.g. llama3.1 (Ollama) or gpt-4o-mini'))
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.Password)
        self.api_key.setPlaceholderText(self.tr('stored in Windows Credential Manager; empty = unchanged'))
        self.aliases = QLineEdit(', '.join(get_setting(self.conn, 'user.chat_aliases')))
        self.aliases.setPlaceholderText(self.tr('your name as it appears in chat exports, comma separated'))
        self.parallel = QSpinBox()
        self.parallel.setRange(1, 8)
        self.parallel.setValue(get_setting(self.conn, 'agent.parallel'))
        form.addRow(QLabel(self.tr('Chats are only sent after you confirm, each time a new file or provider is used.')))
        form.addRow(self.tr('Provider'), self.provider)
        form.addRow(self.tr('Endpoint (OpenAI-compatible)'), self.base_url)
        form.addRow(self.tr('Model'), self.model)
        form.addRow(self.tr('API key'), self.api_key)
        form.addRow(self.tr('Your names in chats'), self.aliases)
        form.addRow(self.tr('Parts analysed in parallel'), self.parallel)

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
        office = (None, None)
        if self.office.text().strip():
            try:
                office = tuple(float(x) for x in self.office.text().replace(';', ',').split(','))
                if len(office) != 2 or not (-90 <= office[0] <= 90 and -180 <= office[1] <= 180):
                    raise ValueError
            except ValueError:
                QMessageBox.warning(self, self.windowTitle(), self.tr('Office position: write latitude, longitude'))
                return
        soffice = self.soffice.text().strip() or None
        if soffice and not find_soffice(soffice):
            QMessageBox.warning(self, self.windowTitle(), self.tr('LibreOffice not found at that path.'))
            return
        for key, value in (('user.first_name', self.first.text().strip()), ('user.surname', self.surname.text().strip()),
                           ('archive.root', self.archive.text().strip() or None), ('pdf.soffice_path', soffice),
                           ('doc.format.page_size', self.page.currentText()), ('holidays.country', country),
                           ('display.date_format', self.date_format.currentData()),
                           ('display.time_format', self.time_format.currentData()),
                           ('app.language', self.app_language.currentData()),
                           ('doc.language', self.doc_language.currentData()),
                           ('office.lat', office[0]), ('office.lon', office[1]),
                           *((k, box.isChecked()) for k, box in self.checks.items()),
                           ('agent.provider', self.provider.currentData()),
                           ('agent.base_url', self.base_url.text().strip()), ('agent.model', self.model.text().strip()),
                           ('agent.parallel', self.parallel.value()),
                           ('user.chat_aliases', [a.strip() for a in self.aliases.text().split(',') if a.strip()])):
            set_setting(self.conn, key, value)
        if self.api_key.text():
            from clockedin.agent import providers
            try:
                providers.set_api_key(self.api_key.text())
            except Exception as e:  # no credential store: say so, never fall back to plain text
                QMessageBox.warning(self, self.windowTitle(), self.tr('The API key could not be stored: ') + tr_error(e))
        super().accept()


class ReportDialog(QDialog):
    """Yearly hours report (plan §6.5), with export to the archive."""

    def __init__(self, conn, year: int, parent=None):
        super().__init__(parent)
        self.conn, self.year = conn, year
        self.setWindowTitle(self.tr('Hours report') + f' {year}')
        lay = QVBoxLayout(self)
        view = QTextBrowser()
        view.setMarkdown(to_markdown(year_report(conn, year), formats(conn), labels(conn)))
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
            QMessageBox.warning(self, self.windowTitle(), tr_error(e))
            return
        QMessageBox.information(self, self.windowTitle(), self.tr('Saved:') + f'\n{path}')

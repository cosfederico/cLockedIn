"""Dialogs: extra hours / segment, absence, lunch, export, legacy import, settings, report (plan §7)."""
import datetime as dt
from pathlib import Path

from PySide6.QtCore import QDate, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame,
                               QGridLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
                               QPlainTextEdit, QPushButton, QScrollArea, QSpinBox, QStackedWidget, QTableWidget, QTableWidgetItem,
                               QStyle, QVBoxLayout, QWidget)

from clockedin.i18n import N_
from clockedin import day_edit as de
from clockedin.archive import store
from clockedin.db import get_setting, set_setting, today
from clockedin.docs.build_docx import PAGE_SIZES_CM
from clockedin.docs.labels import LANGUAGES, labels
from clockedin.docs.pdf import PdfUnavailable, find_soffice
from clockedin.importers import legacy_import as li
from clockedin.fmt import DATE_FORMATS, Formats, formats
from clockedin.i18n import APP_LANGUAGES
from clockedin.model import fmt_hours
from clockedin.ui.widgets import CountryBox, DateField, LocationCheck, PlaceList, Switch, TimeEdit
from clockedin.ui.month_model import KIND_TEXT
from clockedin.ui.translator import tr_error

ACTIVITIES = {'office': N_('Office'), 'remote': N_('Remote'), 'trip': N_('Business trip'),
              'phone_call': N_('Phone call'), 'in_person_meeting': N_('In-person meeting'),
              'online_meeting': N_('Online meeting')}
ACTIVITY_ICONS = {'office': 'work', 'remote': 'home', 'trip': 'plane', 'phone_call': 'phone',
                  'in_person_meeting': 'people', 'online_meeting': 'video'}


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
    """Add extra hours (plan §7.2) or edit an existing segment.
    Layout: date and activity on top, then from → to on one line, then a roomy note."""

    def __init__(self, conn, schedule, calendar, date: dt.date, segment=None, parent=None):
        super().__init__(parent)
        from clockedin.ui import theme
        self.conn, self.schedule, self.calendar, self.segment = conn, schedule, calendar, segment
        self.setWindowTitle(self.tr('Edit interval') if segment else self.tr('Add extra hours'))
        self.date = date_field(conn, date)
        self.date.setEnabled(segment is None)
        self.start = time_field(conn, segment['start'] if segment else '')
        self.end = time_field(conn, (segment['end'] or '') if segment else '')
        self.activity = QComboBox()
        for key, label in ACTIVITIES.items():
            self.activity.addItem(theme.icon(ACTIVITY_ICONS[key], 'muted'), self.tr(label), key)
        if segment:
            self.activity.setCurrentIndex(max(0, self.activity.findData(segment['activity'])))
        self.note = QPlainTextEdit((segment['note'] or '') if segment else '')
        self.note.setPlaceholderText(self.tr('What was it? (optional)'))
        self.note.setMinimumHeight(90)
        self.note.setTabChangesFocus(True)
        self.private = QCheckBox(self.tr('Private note (left out of the employer document)'))
        self.private.setChecked(bool(segment['note_private']) if segment else False)
        self.preview = QLabel()
        self.duration = QLabel()
        self.duration.setObjectName('Muted')

        def caption(text):
            lab = QLabel(text)
            lab.setObjectName('StatLabel')
            return lab
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(4)
        grid.addWidget(caption(self.tr('Date')), 0, 0)
        grid.addWidget(caption(self.tr('Activity')), 0, 1)
        grid.addWidget(self.date, 1, 0)
        grid.addWidget(self.activity, 1, 1)
        grid.addWidget(caption(self.tr('Time')), 2, 0, 1, 2)
        times = QHBoxLayout()
        arrow = QLabel()
        arrow.setPixmap(theme.icon('arrow', 'muted', 18).pixmap(18, 18))
        for w in (self.start, arrow, self.end, self.duration):
            times.addWidget(w)
        times.addStretch()
        grid.addLayout(times, 3, 0, 1, 2)
        grid.addWidget(caption(self.tr('Note')), 4, 0, 1, 2)
        grid.addWidget(self.note, 5, 0, 1, 2)
        grid.addWidget(self.private, 6, 0, 1, 2)
        grid.setColumnStretch(1, 1)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.addLayout(grid)
        info = QHBoxLayout()
        info.addWidget(caption(self.tr('Day extra')))
        info.addWidget(self.preview)
        info.addStretch()
        if segment:
            if segment['place_source'] == 'location':
                pin = QLabel()
                pin.setPixmap(theme.icon('pin', 'accent', 16).pixmap(16, 16))
                pin.setToolTip(self.tr('Confirmed by your location'))
                info.addWidget(pin)
            info.addWidget(caption(f"{segment['source']} · {segment['status']}"))
        lay.addLayout(info)
        lay.addWidget(_buttons(self))
        for w in (self.start, self.end):
            w.textChanged.connect(self._update_preview)
        self.date.dateChanged.connect(self._update_preview)
        self._update_preview()
        self.resize(460, 0)

    def _update_preview(self):
        try:
            before, after = de.extra_preview(self.conn, self.date.value(), self.start.value(),
                                             self.end.value(), self.schedule, self.calendar,
                                             self.segment and self.segment['id'])
            self.preview.setText(f'{fmt_hours(before, signed=True)} → {fmt_hours(after, signed=True)}')
        except ValueError:
            self.preview.setText('–')
        try:
            a, b = self.start.value(), self.end.value()
            minutes = (de.to_min(b) - de.to_min(a)) % (24 * 60) if a and b else 0
            self.duration.setText(f'= {fmt_hours(minutes)} h' if minutes else '')
        except ValueError:
            self.duration.setText('')

    def accept(self):
        seg, activity = self.segment, self.activity.currentData()
        if seg and seg['place_source'] == 'location' and activity != seg['activity'] and QMessageBox.question(
                self, self.windowTitle(), self.tr('Your location confirmed this interval as {place}. Change it '
                                                  'anyway?').format(place=self.tr(ACTIVITIES[seg['activity']]))
        ) != QMessageBox.Yes:
            return
        try:
            start, end = self.start.value(), self.end.value()
            if self.segment:
                de.edit_segment(self.conn, self.segment['id'], start, end or None,
                                self.activity.currentData(), self.note.toPlainText().strip(), self.private.isChecked())
            else:
                de.add_extra(self.conn, self.date.value(), start, end, self.activity.currentData(),
                             self.note.toPlainText().strip(), self.private.isChecked(), today(self.conn))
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
        self.label = QLineEdit()
        self.label.setToolTip(self.tr('Only for these days; the usual texts are in Settings, Documents'))
        row = conn.execute('SELECT kind, label FROM day WHERE date = ?', (first.isoformat(),)).fetchone()
        if row and first == last:  # an absence already set: change it from what it is
            i = self.kind.findData({'permesso_full': 'permesso'}.get(row['kind'], row['kind']))
            if i >= 0:
                self.kind.setCurrentIndex(i)
                self.label.setText(row['label'] or '')
        form.addRow(self.tr('Type'), self.kind)
        form.addRow(self.tr('From'), self.first)
        form.addRow(self.tr('To'), self.last)
        form.addRow('', self.partial)
        form.addRow(self.tr('Hours'), hours)
        form.addRow('', self.worked)
        form.addRow(self.tr('Text in the documents'), self.label)
        form.addRow(_buttons(self))
        self.worked.toggled.connect(self._sync)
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
        self.label.setEnabled(not on and not (sick and self.worked.isChecked()))  # whole days off only
        kind = 'permesso_full' if permesso else self.kind.currentData()
        self.label.setPlaceholderText(labels(self.conn)['kind_labels'][kind])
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
                                     sick_but_worked=self.worked.isEnabled() and self.worked.isChecked(),
                                     label=self.label.text().strip() or None)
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
        issues = store.export_issues(self.conn, self.year, self.month, tr=tr_error)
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
        lay.addWidget(QLabel(self.tr('Imported days replace earlier imports and autofilled hours of the same days; '
                                     'manual entries stay.')))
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
    def __init__(self, conn, parent=None, page: str | None = None):
        """page: key of the page to open on (e.g. 'location')."""
        super().__init__(parent)
        self.conn = conn
        self.checks, self.spins, self.page_keys = {}, {}, {}
        self.setWindowTitle(self.tr('Settings'))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 12)
        body = QHBoxLayout()
        body.setSpacing(0)
        self.nav = QListWidget()
        self.nav.setObjectName('Nav')
        self.nav.setFixedWidth(200)
        self.pages = QStackedWidget()
        self.nav.currentRowChanged.connect(self.pages.setCurrentIndex)
        body.addWidget(self.nav)
        body.addWidget(self.pages, 1)
        outer.addLayout(body, 1)
        form = self.tab(self.tr('You'), 'person')
        self.first = QLineEdit(get_setting(conn, 'user.first_name'))
        self.surname = QLineEdit(get_setting(conn, 'user.surname'))
        self.archive = QLineEdit(str(store.archive_root(conn)))
        self.soffice = QLineEdit(get_setting(conn, 'pdf.soffice_path') or '')
        detected = find_soffice()
        self.soffice.setPlaceholderText(detected or self.tr('not found: install LibreOffice for PDF export'))
        self.page = QComboBox()
        self.page.addItems(list(PAGE_SIZES_CM))
        self.page.setCurrentText(get_setting(conn, 'doc.format.page_size'))
        form.addRow(self.tr('First name'), self.first)
        self.surname.setToolTip(self.tr('Used in document names'))
        form.addRow(self.tr('Surname'), self.surname)
        self.country = CountryBox(get_setting(conn, 'holidays.country'))
        form.addRow(self.tr('Public holidays'), self.country)
        head = QLabel(self.tr('Meal vouchers'))
        head.setObjectName('H2')
        form.addRow(head)
        vouchers = self._check('vouchers.enabled', self.tr('Count my meal vouchers'),
                               self.tr('Days that earn one, per month, in the timesheet and the hours report'))
        office_only = self._check('vouchers.office_only', self.tr('Only days at the office'),
                                  self.tr('Days with office hours (hybrid days too); not remote or business-trip days'))
        text, hours = self._spin('vouchers.min_hours', self.tr('Worked at least'), low=0, high=12, suffix=' h')
        hours.setToolTip(self.tr('Hours worked that day; 0: any'))
        form.addRow(vouchers)
        for widgets in ((office_only,), (QLabel(text), hours)):  # the rules, indented under the switch
            rule = QWidget()
            lay = QHBoxLayout(rule)
            lay.setContentsMargins(24, 0, 0, 0)
            for w in widgets:
                lay.addWidget(w)
            lay.addStretch()
            rule.setEnabled(vouchers.isChecked())
            vouchers.toggled.connect(rule.setEnabled)
            form.addRow(rule)
        docs = self.tab(self.tr('Documents'), 'document')
        docs.addRow(self.tr('Archive folder'), self._with_browse(self.archive, folder=True))
        docs.addRow(self.tr('LibreOffice (soffice.exe)'), self._with_browse(self.soffice, folder=False))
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
        docs.addRow(self.tr('Document language'), self.doc_language)
        docs.addRow(self.tr('Page size'), self.page)
        head = QLabel(self.tr('Text for days off'))
        head.setObjectName('H2')
        docs.addRow(head)
        own = get_setting(conn, 'doc.absence_labels')
        self.absence_labels = {kind: QLineEdit(own.get(kind, '')) for kind in KIND_TEXT}
        for kind, edit in self.absence_labels.items():
            edit.setToolTip(self.tr('Empty: the usual text. To change a single day, use Mark absence on it'))
            docs.addRow(self.tr(KIND_TEXT[kind]), edit)

        def usual_texts():
            for kind, edit in self.absence_labels.items():
                edit.setPlaceholderText(labels(lang=self.doc_language.currentData())['kind_labels'][kind])
        self.doc_language.currentIndexChanged.connect(usual_texts)
        usual_texts()
        look = self.tab(self.tr('Appearance'), 'eye')
        self.theme = QComboBox()
        for key, text in (('system', self.tr('Same as Windows')), ('light', self.tr('Light')), ('dark', self.tr('Dark'))):
            self.theme.addItem(text, key)
        self.theme.setCurrentIndex(max(0, self.theme.findData(get_setting(conn, 'display.theme'))))
        look.addRow(self.tr('Theme'), self.theme)
        self.app_language.setToolTip(self.tr('Applies after a restart'))
        for box in (self.date_format, self.time_format):
            box.setToolTip(self.tr('In the app and in the documents'))
        look.addRow(self.tr('App language'), self.app_language)
        look.addRow(self.tr('Date format'), self.date_format)
        look.addRow(self.tr('Time format'), self.time_format)
        self._location_tab()
        form = self.tab(self.tr('Background'), 'clock')
        for key, label, tip in (
                ('autostart', 'Start with Windows', 'Starts in the tray when you sign in'),
                ('autofill.enabled', 'Autofill times',
                 'Clock-in = first start of the day, clock-out = when you quit; marked for you to check'),
                ('autofill.departure_on_shutdown', 'Clock out at shutdown',
                 'Windows shuts down before you clock out: that time becomes the clock-out')):
            form.addRow(self._check(key, self.tr(label), self.tr(tip)))
        self._notifications_tab()
        self._agent_tab()
        box = _buttons(self)
        box.setContentsMargins(12, 0, 12, 0)
        outer.addWidget(box)
        # wide enough for an office on one line (nav, page margins, scroll bar), within the screen
        need = (self.nav.width() + self.offices.line_width() + 48 + 16
                + self.style().pixelMetric(QStyle.PM_ScrollBarExtent))
        room = self.screen().availableGeometry()
        self.resize(min(max(860, need), room.width() - 40), min(680, room.height() - 40))
        if page in self.page_keys:
            self.nav.setCurrentRow(self.page_keys[page])

    def tab(self, title: str, icon: str, key: str | None = None) -> QFormLayout:
        """A category: an entry in the list on the left, a form on the right."""
        from clockedin.ui import theme
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(24, 16, 24, 8)
        head = QLabel(title)
        head.setObjectName('H1')
        outer.addWidget(head)
        form = QFormLayout()
        form.setVerticalSpacing(10)
        form.setLabelAlignment(Qt.AlignLeft)
        outer.addLayout(form)
        outer.addStretch()
        scroll = QScrollArea()  # a long page scrolls instead of growing the dialog
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(page)
        self.pages.addWidget(scroll)
        QListWidgetItem(theme.icon(icon, 'muted', 20), title, self.nav)
        self.nav.setCurrentRow(0)
        if key:
            self.page_keys[key] = self.nav.count() - 1
        return form

    def _check(self, key: str, text: str, tip: str = '') -> Switch:
        box = Switch(text)
        box.setToolTip(tip)
        box.setChecked(bool(get_setting(self.conn, key)))
        self.checks[key] = box
        return box

    def _spin(self, key, text, low=1, high=240, suffix=' min') -> tuple[str, QSpinBox]:
        box = QSpinBox()
        box.setRange(low, high)
        box.setSuffix(suffix)
        box.setValue(get_setting(self.conn, key))
        self.spins[key] = box
        return text, box

    def _location_tab(self):
        """Office or Remote from the position: at clock-in, then while clocked in (plan §8.8)."""
        form = self.tab(self.tr('Location'), 'pin', 'location')
        intro = QLabel(self.tr('cLockedIn can tell from your position whether you work at the office or remotely, '
                               'and mark your hours Office or Remote. Your position is never saved: the app only '
                               'measures how far you are from your offices and keeps the result.'))
        intro.setWordWrap(True)
        form.addRow(intro)
        on = self._check('location.enabled', self.tr('Use my location to set Office or Remote'),
                         self.tr('Checked when you clock in: at start, from the tray, when you enter the clock-in '
                                 'time or autofill today'))
        form.addRow(on)
        head = QLabel(self.tr('Offices'))
        head.setObjectName('H2')
        form.addRow(head)
        self.offices = PlaceList(get_setting(self.conn, 'location.offices') or [], self.tr('Office'),
                                 self.tr('Add office'), self.tr('Remove this office'))
        form.addRow(self.offices)
        text, radius = self._spin('location.radius_m', self.tr('At the office within'), low=50, high=5000, suffix=' m')
        form.addRow(text, self._left(radius))
        form.addRow(self._check('location.show_site', self.tr("Show the office's name in Place"),
                                self.tr('e.g. "Office · HQ" in the timesheet and the documents, when the location '
                                        'found you there')))
        head = QLabel(self.tr('Business trips'))
        head.setObjectName('H2')
        form.addRow(head)
        form.addRow(QLabel(self.tr('Homes (optional)')))
        self.homes = PlaceList(get_setting(self.conn, 'location.homes') or [], self.tr('Home'), self.tr('Add home'),
                               self.tr('Remove this home'))
        self.homes.setToolTip(self.tr('Saved on this computer only, like the offices'))
        form.addRow(self.homes)
        text, km = self._spin('location.trip_km', self.tr('Business trip beyond'), low=5, high=1000, suffix=' km')
        km.setToolTip(self.tr('Farther than this from home and every office, on a working day, the app asks: '
                              'business trip today?'))
        form.addRow(text, self._left(km))
        head = QLabel(self.tr('While clocked in'))
        head.setObjectName('H2')
        form.addRow(head)
        periodic = self._check('location.periodic', self.tr('Refresh periodically'),
                               self.tr('Notices when you leave the office without clocking out, and asks'))
        form.addRow(periodic)
        rules = QWidget()  # indented under the switch, as a table
        grid = QGridLayout(rules)
        grid.setContentsMargins(24, 0, 0, 0)
        for i, (label, box) in enumerate((self._spin('location.every_min', self.tr('Every'), low=5),
                                          self._spin('location.overtime_every_min',
                                                     self.tr('After the schedule end, every')))):
            grid.addWidget(QLabel(label), i, 0)
            grid.addWidget(box, i, 1)
        remote = self._check('location.remote_days', self.tr('Also on remote days'),
                             self.tr('Notices when you reach the office later: Office from then on'))
        grid.addWidget(remote, 2, 0, 1, 2)
        grid.setColumnStretch(2, 1)
        rules.setEnabled(periodic.isChecked())
        periodic.toggled.connect(rules.setEnabled)
        form.addRow(rules)
        form.addRow(self._check('autofill.departure_from_location', self.tr('Clock-out from location'),
                                self.tr('Autofilled clock-out = the last time you were near the office')))
        head = QLabel(self.tr('Test'))
        head.setObjectName('H2')
        form.addRow(head)
        form.addRow(LocationCheck(self._office_values, lambda: self.spins['location.radius_m'].value()))

    @staticmethod
    def _left(w: QWidget) -> QWidget:
        """`w` at its natural width, not stretched across the form."""
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(w)
        lay.addStretch()
        return row

    def _office_values(self) -> list[dict]:
        """The offices as typed; ValueError for one without a position."""
        return self._place_values(self.offices, self.tr('Office'))

    def _place_values(self, places: PlaceList, default: str) -> list[dict]:
        """The places as typed, unnamed ones called `default`; ValueError for a named one without a position."""
        out = []
        for name, lat, lon in places.values():
            if lat is None:
                if name:
                    raise ValueError(self.tr('Set the position of {office}, or remove it.').format(office=name))
                continue
            out.append({'name': name or default, 'lat': lat, 'lon': lon})
        return out

    def _notifications_tab(self):
        """Every reminder and every window the app opens on its own."""
        form = self.tab(self.tr('Notifications'), 'bell')
        spin = self._spin

        master = self._check('reminders.enabled', self.tr('Enable notifications'))
        form.addRow(master)
        for key, text, tip, spins in (
                ('reminders.arrival', self.tr('Clock-in'), self.tr('From the schedule start until you clock in'),
                 [spin('reminders.arrival_every_min', self.tr('every'))]),
                ('reminders.departure', self.tr('Clock-out'), self.tr('Until you clock out, even without a clock-in'),
                 [spin('reminders.evening_lead_min', self.tr('before the end'), low=0),
                  spin('reminders.evening_repeat_min', self.tr('then every'))]),
                ('reminders.missing', self.tr('Missing times'), self.tr('Past working days with no times'),
                 [spin('reminders.missing_every_min', self.tr('every'))]),
                ('reminders.lunch', self.tr('Lunch break'),
                 self.tr('Started from the tray: when it runs long, and when you are back at the computer'), []),
                ('reminders.extra', self.tr('Working after clocking out'),
                 self.tr('The computer is in use again: add extra hours'), []),
                ('reminders.month_end', self.tr('Month end'),
                 self.tr('On the last working day, after clocking out: generate the timesheets'), []),
                ('reminders.unsent', self.tr('Timesheets not sent'),
                 self.tr("Last month's, from the 1st, once a day"),
                 [spin('reminders.unsent_until_day', self.tr('until day'), high=28, suffix='')]),
                ('reminders.changed_sent', self.tr('Sent timesheets changed'),
                 self.tr('Their month changed after you sent them'), []),
                ('reminders.proposals', self.tr('Proposals to review'),
                 self.tr('Found in imports or chats, once a day'), []),
                ('reminders.long_day', self.tr('Long day'), self.tr('Worked this many hours today'),
                 [spin('reminders.long_day_hours', self.tr('after'), high=24, suffix=' h')]),
                ('reminders.short_rest', self.tr('Short rest'),
                 self.tr('Between the last clock-out and the next clock-in'),
                 [spin('reminders.rest_hours', self.tr('under'), high=24, suffix=' h')])):
            row = QWidget()
            lay = QHBoxLayout(row)
            lay.setContentsMargins(24, 0, 0, 0)
            switch = self._check(key, text, tip)
            lay.addWidget(switch)
            lay.addStretch()
            for label, box in spins:
                for w in (QLabel(label), box):
                    lay.addWidget(w)
                    w.setEnabled(switch.isChecked())
                    switch.toggled.connect(w.setEnabled)
            row.setEnabled(master.isChecked())
            master.toggled.connect(row.setEnabled)
            form.addRow(row)
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(24, 0, 0, 0)
        label, box = spin('reminders.overtime_min', self.tr('Overtime threshold'))
        row.setToolTip(self.tr('How long past the lunch break or after clocking out before a reminder'))
        lay.addWidget(QLabel(label))
        lay.addStretch()
        lay.addWidget(box)
        row.setEnabled(master.isChecked())
        master.toggled.connect(row.setEnabled)
        form.addRow(row)
        head = QLabel(self.tr('Popups'))
        head.setObjectName('H2')
        form.addRow(head)
        for key, label, tip in (
                ('reminders.missing_at_start', 'Missing times at start', 'Lists the past days with missing times'),
                ('reminders.missing_include_empty', 'Include days left empty',
                 'Also the days you chose to leave empty'),
                ('autofill.review', 'Review autofilled times', 'At the next start'),
                ('reminders.departure_on_quit', 'Ask to clock out on quit', "If you haven't clocked out today"),
                ('updates.check', 'Check for updates', 'Asks GitHub at start, once a day')):
            form.addRow(self._check(key, self.tr(label), self.tr(tip)))

    def _agent_tab(self):
        from clockedin.agent import providers
        form = self.tab(self.tr('Chat analysis'), 'chat')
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
        country = self.country.code()
        try:
            offices = self._office_values()
            homes = self._place_values(self.homes, self.tr('Home'))
        except ValueError as e:
            QMessageBox.warning(self, self.windowTitle(), str(e))
            return
        if self.checks['location.enabled'].isChecked() and not offices:
            QMessageBox.warning(self, self.windowTitle(), self.tr('Add the position of your office to use your '
                                                                  'location.'))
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
                           ('display.theme', self.theme.currentData()),
                           ('app.language', self.app_language.currentData()),
                           ('doc.language', self.doc_language.currentData()),
                           ('doc.absence_labels', {kind: edit.text().strip() for kind, edit
                                                   in self.absence_labels.items() if edit.text().strip()}),
                           ('location.offices', offices),
                           ('location.homes', homes),
                           *((k, box.isChecked()) for k, box in self.checks.items()),
                           *((k, box.value()) for k, box in self.spins.items()),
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

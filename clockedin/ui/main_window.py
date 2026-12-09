"""Main window: month navigation, day table with inline editing, day panel, totals, menus (plan §7.1)."""
import datetime as dt
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
                               QMainWindow, QMenu, QMessageBox, QPushButton, QSplitter, QStackedWidget,
                               QStyledItemDelegate, QTableView, QVBoxLayout, QWidget)

from clockedin import day_edit as de
from clockedin import db
from clockedin.db import today
from clockedin.db import get_setting, set_setting
from clockedin.importers import common
from clockedin.fmt import formats
from clockedin.i18n import N_
from clockedin.ui.calendar_view import WeekView
from clockedin.ui.day_panel import DayPanel
from clockedin.ui.review import EvidenceImportDialog, ReviewDialog
from clockedin.ui.dialogs import (AbsenceDialog, AutofillDialog, ExportDialog, ImportDialog, LunchDialog,
                                  ReportDialog, SegmentDialog, SettingsDialog)
from clockedin.ui.month_model import PLACE_COL, PLACES, SLOT_COLS, MonthModel, tr
from clockedin.ui.widgets import TimeEdit, fit_columns
from clockedin.ui.translator import tr_error

MONTHS = [N_('January'), N_('February'), N_('March'), N_('April'), N_('May'), N_('June'), N_('July'), N_('August'), N_('September'), N_('October'),
          N_('November'), N_('December')]


class TimeDelegate(QStyledItemDelegate):
    """Cells are edited like the dialogs: __:__ with the separator already there; typing replaces the time."""

    def createEditor(self, parent, option, index):
        return TimeEdit(parent=parent, twelve=index.model().fm.time == '12h', select_on_focus=False)

    def setEditorData(self, editor, index):
        editor.set_value(index.data(Qt.EditRole))
        editor.selectAll()  # before the key that opened the editor arrives

    def setModelData(self, editor, model, index):
        try:
            model.setData(index, editor.value(), Qt.EditRole)
        except ValueError as e:
            model.error.emit(tr_error(e))


class PlaceDelegate(QStyledItemDelegate):
    def createEditor(self, parent, option, index):
        c = QComboBox(parent)
        c.addItem('', '')
        for value, label in PLACES.items():
            c.addItem(tr(label), value)
        return c

    def setEditorData(self, editor, index):
        editor.setCurrentIndex(max(0, editor.findData(index.data(Qt.EditRole))))

    def setModelData(self, editor, model, index):
        model.setData(index, editor.currentData(), Qt.EditRole)


class MainWindow(QMainWindow):
    settings_changed = Signal()

    def __init__(self, conn, backup_dir=None):
        super().__init__()
        self.conn, self.backup_dir = conn, backup_dir
        self.hide_on_close = False  # set by the tray controller: closing the window keeps the app in the tray
        self.quit_handler = None  # set by the tray controller: exit prompt before quitting
        self.setWindowTitle('cLockedIn')
        self.model = MonthModel(conn, self)
        self.model.error.connect(self.show_error)
        self.model.changed.connect(self.refresh_side)

        self.view = QTableView()
        self.view.setModel(self.model)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed |
                                  QAbstractItemView.AnyKeyPressed)
        self.view.verticalHeader().hide()
        self.view.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.time_delegate, self.place_delegate = TimeDelegate(self.view), PlaceDelegate(self.view)
        for col in SLOT_COLS:
            self.view.setItemDelegateForColumn(col, self.time_delegate)
        self.view.setItemDelegateForColumn(PLACE_COL, self.place_delegate)
        self.view.setContextMenuPolicy(Qt.CustomContextMenu)
        self.view.customContextMenuRequested.connect(self.context_menu)
        self.view.selectionModel().currentRowChanged.connect(lambda cur, _: self.refresh_side())

        self.panel = DayPanel(conn)
        self.panel.changed.connect(self.model.reload)

        self.month_label = QLabel()
        self.month_label.setAlignment(Qt.AlignCenter)
        self.month_label.setMinimumWidth(160)
        nav = QHBoxLayout()
        for text, slot in (('◀', lambda: self.shift(-1)), (None, None), ('▶', lambda: self.shift(1))):
            if text is None:
                nav.addWidget(self.month_label)
                continue
            b = QPushButton(text)
            b.setFixedWidth(36)
            b.clicked.connect(slot)
            nav.addWidget(b)
        today_btn = QPushButton(self.tr('Today'))
        today_btn.clicked.connect(self.go_today)
        nav.addWidget(today_btn)
        nav.addStretch()
        self.review_btn = QPushButton()
        self.review_btn.setToolTip(self.tr('Extra time found by imports: accept or reject it'))
        self.review_btn.clicked.connect(self.review)
        nav.addWidget(self.review_btn)
        import_btn = QPushButton(self.tr('Import'))
        import_menu = QMenu(import_btn)
        for text, slot in ((self.tr('Timesheets (Word, Excel)…'), self.import_legacy),
                           (self.tr('Phone calls (CSV)…'), lambda: self.import_evidence('calls')),
                           (self.tr('Google Timeline (JSON)…'), lambda: self.import_evidence('timeline')),
                           (self.tr('Chat to analyse (WhatsApp, Teams)…'), self.import_chat)):
            import_menu.addAction(text, slot)
        import_btn.setMenu(import_menu)
        nav.addWidget(import_btn)
        arch = QPushButton(self.tr('Archive'))
        arch.setToolTip(self.tr('Documents, history, extra hours across months, sources (Ctrl+Shift+A)'))
        arch.clicked.connect(self.open_archive)
        nav.addWidget(arch)
        b = QPushButton(self.tr('Autofill…'))
        b.setToolTip(self.tr('Fill working days without times with the contract schedule'))
        b.clicked.connect(self.autofill)
        nav.addWidget(b)
        self.totals = QLabel()

        self.splitter = splitter = QSplitter()
        self.week = WeekView(conn)
        self.week.day_selected.connect(self.select_day)
        self.week.segment_clicked.connect(self.edit_segment)
        self.week.add_requested.connect(self.add_extra_at)
        self.stack = QStackedWidget()
        self.stack.addWidget(self.view)
        self.stack.addWidget(self.week)
        splitter.addWidget(self.stack)
        splitter.addWidget(self.panel)
        splitter.setStretchFactor(0, 1)
        central = QWidget()
        lay = QVBoxLayout(central)
        lay.addLayout(nav)
        lay.addWidget(splitter, 1)
        lay.addWidget(self.totals)
        self.setCentralWidget(central)
        self._menus()
        self.resize(1400, 820)
        self.go_today()

    def request_quit(self):
        if self.quit_handler:
            self.quit_handler()
        else:
            self.close()

    def closeEvent(self, event):
        if self.hide_on_close:  # the window is closed, the app keeps running in the tray
            event.ignore()
            self.hide()
            return
        super().closeEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        # give the table the width it needs; the day panel takes the rest
        need = (self.view.horizontalHeader().length() + self.view.verticalScrollBar().sizeHint().width()
                + 2 * self.view.frameWidth() + 32)
        total = self.splitter.width()
        self.splitter.setSizes([min(need, total - 320), max(320, total - need)])

    # --- menus -----------------------------------------------------------------------------------------
    def _menus(self):
        def action(menu, text, slot, shortcut=None):
            a = QAction(text, self)
            a.triggered.connect(slot)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            menu.addAction(a)
            return a
        file = self.menuBar().addMenu(self.tr('&File'))
        action(file, self.tr('Export month…'), self.export_month, 'Ctrl+E')
        action(file, self.tr('Archive…'), self.open_archive, 'Ctrl+Shift+A')
        action(file, self.tr('Search…'), self.open_search, 'Ctrl+K')
        action(file, self.tr('Hours report…'), self.show_report)
        action(file, self.tr('Backup now'), self.backup)
        file.addSeparator()
        action(file, self.tr('Work schedule…'), self.edit_schedule)
        action(file, self.tr('Settings…'), self.settings)
        file.addSeparator()
        action(file, self.tr('Quit'), self.request_quit, 'Ctrl+Q')
        view = self.menuBar().addMenu(self.tr('&View'))
        action(view, self.tr('Table'), lambda: self.set_mode('table'), 'Ctrl+1')
        action(view, self.tr('Week'), lambda: self.set_mode('week'), 'Ctrl+2')
        day = self.menuBar().addMenu(self.tr('&Day'))
        action(day, self.tr('Add extra hours…'), self.add_extra, 'Ctrl+N')
        action(day, self.tr('Mark absence…'), self.mark_absence)
        action(day, self.tr('Set lunch…'), self.set_lunch)
        action(day, self.tr('Special schedule for this day…'), self.special_schedule)
        action(day, self.tr('Clear day'), self.clear_day)

    def context_menu(self, pos):
        if not self.view.indexAt(pos).isValid():
            return
        menu = QMenu(self)
        menu.addAction(self.tr('Mark absence…'), self.mark_absence)
        menu.addAction(self.tr('Set lunch…'), self.set_lunch)
        menu.addAction(self.tr('Add extra hours…'), self.add_extra)
        menu.addAction(self.tr('Special schedule for this day…'), self.special_schedule)
        menu.addSeparator()
        menu.addAction(self.tr('Clear day'), self.clear_day)
        menu.exec(self.view.viewport().mapToGlobal(pos))

    # --- navigation ------------------------------------------------------------------------------------
    def apply_spans(self):
        self.view.clearSpans()
        for r, row in enumerate(self.model.rows):
            if row.span:
                self.view.setSpan(r, 1, 1, row.span)

    def load(self, year: int, month: int, select: dt.date | None = None):
        self.model.load(year, month)
        self.month_label.setText(f'<b>{self.tr(MONTHS[month - 1])} {year}</b>')
        self.apply_spans()
        fit_columns(self.view)
        if select and select.month == month and select.year == year:
            self.view.selectRow(select.day - 1)
        self.refresh_side()

    def shift(self, steps: int):
        """◀ ▶: a month in the table, a week in the calendar."""
        if self.week_mode():
            self.select_day((self.current_date() or today(self.conn)) + dt.timedelta(days=7 * steps))
            return
        y, m = divmod(self.model.year * 12 + self.model.month - 1 + steps, 12)
        self.load(y, m + 1)

    def week_mode(self) -> bool:
        return self.stack.currentWidget() is self.week

    def set_mode(self, mode: str):
        self.stack.setCurrentWidget(self.week if mode == 'week' else self.view)
        if not self.current_date():
            self.select_day(today(self.conn))
        self.refresh_side()

    def select_day(self, d: dt.date):
        if (d.year, d.month) != (self.model.year, self.model.month):
            self.load(d.year, d.month, select=d)
        else:
            self.view.selectRow(d.day - 1)
            self.refresh_side()

    def edit_segment(self, seg: dict):
        d = dt.date.fromisoformat(seg['date'])
        self._after(SegmentDialog(self.conn, self.model.schedule, self.model.calendar, d, seg, parent=self).exec())

    def add_extra_at(self, d: dt.date, minute: int):
        if d > today(self.conn):
            return
        dlg = SegmentDialog(self.conn, self.model.schedule, self.model.calendar, d, parent=self)
        dlg.start.set_value(f'{minute // 60:02d}:{minute % 60:02d}')
        self._after(dlg.exec())

    def go_today(self):
        now = today(self.conn)
        self.load(now.year, now.month, select=now)

    def current_date(self) -> dt.date | None:
        idx = self.view.currentIndex()
        return self.model.rows[idx.row()].date if idx.isValid() else None

    def selected_range(self) -> tuple[dt.date, dt.date] | None:
        rows = sorted({i.row() for i in self.view.selectionModel().selectedRows()}) or (
            [self.view.currentIndex().row()] if self.view.currentIndex().isValid() else [])
        if not rows:
            return None
        return self.model.rows[rows[0]].date, self.model.rows[rows[-1]].date

    def refresh_side(self):
        self.apply_spans()  # after a model reset the span layout may change
        if self.week_mode():
            d = self.current_date() or today(self.conn)
            self.week.set_week(d, self.model.schedule, self.model.calendar)
            end = self.week.monday + dt.timedelta(days=6)
            fm = formats(self.conn)
            self.month_label.setText(f'<b>{fm.d_short(self.week.monday)} – {fm.d_short(end)} {end.year}</b>')
        else:
            self.month_label.setText(f'<b>{self.tr(MONTHS[self.model.month - 1])} {self.model.year}</b>')
        self.totals.setText(self.model.summary())
        n = len(common.proposed(self.conn))
        self.review_btn.setText(self.tr('Review proposals ({n})').format(n=n))
        self.review_btn.setVisible(bool(n))
        d = self.current_date()
        if d:
            row = self.model.rows[d.day - 1]
            extra = row.texts[10]
            info = ' · '.join(x for x in (row.texts[9], (tr('Extra') + ' ' + extra) if extra else '', row.tooltip) if x)
            self.panel.show_day(d, self.model.schedule, self.model.calendar, info)

    def show_error(self, message: str):
        self.statusBar().showMessage(message, 8000)

    # --- actions ---------------------------------------------------------------------------------------
    def _after(self, ok):
        if ok:
            keep = self.current_date()
            self.load(self.model.year, self.model.month, select=keep)

    def add_extra(self):
        d = self.current_date() or today(self.conn)
        self._after(SegmentDialog(self.conn, self.model.schedule, self.model.calendar, min(d, today(self.conn)),
                                  parent=self).exec())

    def mark_absence(self):
        rng = self.selected_range() or (today(self.conn),) * 2
        self._after(AbsenceDialog(self.conn, self.model.schedule, self.model.calendar, *rng, parent=self).exec())

    def set_lunch(self):
        d = self.current_date()
        if d:
            self._after(LunchDialog(self.conn, self.model.schedule, d, parent=self).exec())

    def clear_day(self):
        rng = self.selected_range()
        if not rng:
            return
        first, last = rng
        text = f'{first:%d/%m}' + (f' – {last:%d/%m}' if last != first else '')
        if QMessageBox.question(self, self.tr('Clear day'), self.tr(
                'Remove all times, absences and notes of {days}?').format(days=text)) != QMessageBox.Yes:
            return
        d = first
        while d <= last:
            de.clear_day(self.conn, d)
            d += dt.timedelta(days=1)
        self._after(True)

    def export_month(self):
        ExportDialog(self.conn, self.model.year, self.model.month, parent=self).exec()

    def show_report(self):
        ReportDialog(self.conn, self.model.year, parent=self).exec()

    def import_legacy(self):
        from clockedin.ui.mapping_dialog import load_timesheets
        folder = get_setting(self.conn, 'import.last_dir') or ''
        paths, _ = QFileDialog.getOpenFileNames(self, self.tr('Import timesheets'), folder,
                                                self.tr('Timesheets') + ' (*.docx *.xlsx *.xlsm)')
        if not paths:
            return
        set_setting(self.conn, 'import.last_dir', str(Path(paths[0]).parent))
        sheets, errors = load_timesheets(self.conn, paths, self)
        self._after(ImportDialog(self.conn, self.model.schedule, self.model.calendar, sheets, errors,
                                 parent=self).exec())

    def import_evidence(self, kind: str):
        filters = {'calls': 'CSV (*.csv)', 'timeline': 'JSON (*.json)'}
        folder = get_setting(self.conn, 'import.last_dir') or ''
        path, _ = QFileDialog.getOpenFileName(self, self.tr('Import'), folder, filters[kind])
        if not path:
            return
        set_setting(self.conn, 'import.last_dir', str(Path(path).parent))
        try:
            d = EvidenceImportDialog(self.conn, kind, path, self.model.schedule, self.model.calendar, parent=self)
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, self.tr('Import'), tr_error(e))
            return
        if d.exec():
            self._after(True)
            if d.saved:
                self.review()
            else:
                QMessageBox.information(self, self.tr('Import'), self.tr('Nothing new to review.'))

    def import_chat(self):
        from clockedin.ui.agent_dialog import ChatImportDialog
        folder = get_setting(self.conn, 'import.last_dir') or ''
        path, _ = QFileDialog.getOpenFileName(self, self.tr('Chat export'), folder, 'Chat (*.txt *.json)')
        if not path:
            return
        set_setting(self.conn, 'import.last_dir', str(Path(path).parent))
        try:
            d = ChatImportDialog(self.conn, path, self.model.schedule, self.model.calendar, parent=self)
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, self.tr('Chat'), tr_error(e))
            return
        if d.exec():
            self._after(True)
            if d.saved:
                self.review()
            else:
                QMessageBox.information(self, self.tr('Chat'), self.tr('No out-of-hours work found.'))

    def open_archive(self):
        from clockedin.ui.archive_view import ArchiveDialog
        self.archive_dialog = ArchiveDialog(self.conn, self, self.model.year, parent=self)
        self.archive_dialog.show()  # non-modal: browse while using the main window

    def open_search(self):
        from clockedin.ui.archive_view import SearchDialog
        self.search_dialog = SearchDialog(self.conn, self, parent=self)
        self.search_dialog.show()

    def review(self):
        ReviewDialog(self.conn, self.model.schedule, self.model.calendar, parent=self).exec()
        self._after(True)

    def autofill(self):
        self._after(AutofillDialog(self.conn, self.model.schedule, self.model.calendar, self.model.year,
                                   parent=self).exec())

    def edit_schedule(self):
        from clockedin.ui.schedule_dialog import ScheduleDialog
        self._after(ScheduleDialog(self.conn, parent=self).exec())

    def special_schedule(self):
        from clockedin.ui.schedule_dialog import OverrideDialog
        d = self.current_date()
        if d:
            self._after(OverrideDialog(self.conn, d, parent=self).exec())

    def settings(self):
        ok = SettingsDialog(self.conn, parent=self).exec()
        self._after(ok)
        if ok:
            self.settings_changed.emit()

    def backup(self):
        if not self.backup_dir:
            return
        try:
            path = db.backup(self.conn, self.backup_dir)
        except OSError as e:
            QMessageBox.warning(self, self.tr('Backup'), tr_error(e))
            return
        self.statusBar().showMessage(self.tr('Backup saved: ') + str(path), 8000)

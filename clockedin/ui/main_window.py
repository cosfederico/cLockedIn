"""Main window: month navigation, day table with inline editing, day panel, totals, menus (plan §7.1)."""
import datetime as dt

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
                               QMainWindow, QMenu, QMessageBox, QPushButton, QSplitter,
                               QStyledItemDelegate, QTableView, QVBoxLayout, QWidget)

from clockedin import day_edit as de
from clockedin import db
from clockedin.db import today
from clockedin.ui.day_panel import DayPanel
from clockedin.ui.dialogs import (AbsenceDialog, AutofillDialog, ExportDialog, ImportDialog, LunchDialog,
                                  ReportDialog, SegmentDialog, SettingsDialog)
from clockedin.ui.month_model import PLACE_COL, PLACES, SLOT_COLS, MonthModel, tr
from clockedin.ui.widgets import TimeEdit

MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
          'November', 'December']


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
            model.error.emit(str(e))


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
        for text, tip, slot in (
                (self.tr('Import timesheets…'), self.tr('Import existing monthly timesheets (.docx)'),
                 self.import_legacy),
                (self.tr('Autofill…'), self.tr('Fill working days without times with the contract schedule'),
                 self.autofill)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(slot)
            nav.addWidget(b)
        self.totals = QLabel()

        self.splitter = splitter = QSplitter()
        splitter.addWidget(self.view)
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
        action(file, self.tr('Hours report…'), self.show_report)
        action(file, self.tr('Backup now'), self.backup)
        file.addSeparator()
        action(file, self.tr('Settings…'), self.settings)
        file.addSeparator()
        action(file, self.tr('Quit'), self.request_quit, 'Ctrl+Q')
        day = self.menuBar().addMenu(self.tr('&Day'))
        action(day, self.tr('Add extra hours…'), self.add_extra, 'Ctrl+N')
        action(day, self.tr('Mark absence…'), self.mark_absence)
        action(day, self.tr('Set lunch…'), self.set_lunch)
        action(day, self.tr('Clear day'), self.clear_day)

    def context_menu(self, pos):
        if not self.view.indexAt(pos).isValid():
            return
        menu = QMenu(self)
        menu.addAction(self.tr('Mark absence…'), self.mark_absence)
        menu.addAction(self.tr('Set lunch…'), self.set_lunch)
        menu.addAction(self.tr('Add extra hours…'), self.add_extra)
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
        self.view.resizeColumnsToContents()
        for c in range(self.model.columnCount()):  # some styles under-measure: leave room so nothing is elided
            self.view.setColumnWidth(c, self.view.columnWidth(c) + 14)
        if select and select.month == month and select.year == year:
            self.view.selectRow(select.day - 1)
        self.refresh_side()

    def shift(self, months: int):
        y, m = divmod(self.model.year * 12 + self.model.month - 1 + months, 12)
        self.load(y, m + 1)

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
        self.totals.setText(self.model.summary())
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
        paths, _ = QFileDialog.getOpenFileNames(self, self.tr('Import timesheets'), '', 'Word (*.docx)')
        if paths:
            self._after(ImportDialog(self.conn, self.model.schedule, self.model.calendar, paths, parent=self).exec())

    def autofill(self):
        self._after(AutofillDialog(self.conn, self.model.schedule, self.model.calendar, self.model.year,
                                   parent=self).exec())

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
            QMessageBox.warning(self, self.tr('Backup'), str(e))
            return
        self.statusBar().showMessage(self.tr('Backup saved: ') + str(path), 8000)

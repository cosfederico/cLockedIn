"""Main window (plan §7.1): a ribbon on top, then document tabs: Home (the library), Timesheet (the month table or
week, with the day panel) and closable previews; month totals in the status bar."""
import datetime as dt
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QActionGroup, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPushButton, QSplitter,
                               QStackedWidget, QStyledItemDelegate, QTabBar, QTableView, QTabWidget, QToolButton,
                               QVBoxLayout, QWidget)

from clockedin import day_edit as de
from clockedin import db
from clockedin.archive import store
from clockedin.docs.pdf import find_soffice
from clockedin.db import today
from clockedin.db import get_setting, set_setting
from clockedin.importers import common
from clockedin.fmt import formats
from clockedin.i18n import N_
from clockedin.ui import theme
from clockedin.ui.calendar_view import WeekView
from clockedin.ui import doc_actions as da
from clockedin.ui.doc_actions import kind_label
from clockedin.ui.generator import Generator
from clockedin.ui.home import HomePage, month_name
from clockedin.ui.home import tr as tr_home
from clockedin.ui.preview import DocumentPreview
from clockedin.ui.ribbon import Ribbon
from clockedin.ui.day_panel import DayPanel
from clockedin.ui.review import EvidenceImportDialog, ReviewDialog
from clockedin.ui.dialogs import (AbsenceDialog, AutofillDialog, ExportDialog, ImportDialog, LunchDialog,
                                  SegmentDialog, SettingsDialog)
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
        from clockedin.ui.tray import app_icon
        self.setWindowIcon(app_icon())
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
        self.panel.changed.connect(lambda: self._after(True))  # keeps the day selected, so the panel refreshes
        self.week = WeekView(conn)
        self.week.day_selected.connect(self.select_day)
        self.week.segment_clicked.connect(self.edit_segment)
        self.week.add_requested.connect(self.add_extra_at)
        self.week.menu_requested.connect(self.week_menu)

        self.generator = Generator(conn, self)
        self.generator.started.connect(self._generation_started)
        self.generator.finished.connect(self._generation_finished)
        QApplication.instance().aboutToQuit.connect(self.generator.wait)
        self._open_when_done: dict = {}
        self._actions()
        # Delete (Canc) on the selected day(s) asks to clear them; in the day panel it removes single intervals
        self.act['clear'].setShortcut(QKeySequence.Delete)
        self.act['clear'].setShortcutContext(Qt.WidgetShortcut)  # shown in menus; eventFilter does the work
        for w in (self.view, self.week):
            w.installEventFilter(self)
        self.week.setFocusPolicy(Qt.StrongFocus)
        self.ribbon = self._ribbon()
        self.timesheet = self._timesheet_page()
        self.home = HomePage(conn, self)
        self.tabs = QTabWidget()
        self.tabs.setObjectName('DocTabs')
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.tabCloseRequested.connect(self.close_tab)
        self._recent: list = []  # tabs from least to most recently shown
        self.tabs.currentChanged.connect(self._tab_changed)
        for widget, icon, text in ((self.home, 'home', self.tr('Home')), (self.timesheet, 'table', self.tr('Timesheet'))):
            i = self.tabs.addTab(widget, theme.icon(icon, 'accent', 20), text)
            self.tabs.tabBar().setTabButton(i, QTabBar.RightSide, None)  # always there
        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.ribbon)
        from clockedin.ui.about import UpdateBar, UpdateChecker
        self.update_bar = UpdateBar(self)
        lay.addWidget(self.update_bar)
        self.update_checker = UpdateChecker(self)
        self.update_checker.result.connect(self._update_checked)
        sheet = QVBoxLayout()  # the tabs and their sheet share one left edge, with room around them
        sheet.setContentsMargins(10, 8, 10, 8)
        sheet.addWidget(self.tabs)
        lay.addLayout(sheet, 1)
        self.setCentralWidget(central)
        self.totals = QLabel()
        self.totals.setContentsMargins(0, 0, 10, 0)
        self.statusBar().addPermanentWidget(self.totals)
        self.resize(1440, 880)
        self.go_today()
        self.tabs.setCurrentWidget(self.home)
        self._recent = [self.home]

    # --- building blocks ---------------------------------------------------------------------------------------
    def _act(self, name: str, text: str, icon: str, slot, shortcut: str | None = None, tip: str | None = None,
             checkable: bool = False) -> QAction:
        a = QAction(theme.icon(icon), text, self)
        a.triggered.connect(lambda *_: slot())
        a.setCheckable(checkable)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        tip = tip or text
        a.setToolTip(f'{tip} ({shortcut})' if shortcut else tip)
        self.addAction(a)  # shortcuts work without a menu bar
        self.act[name] = a
        return a

    def _actions(self):
        self.act: dict[str, QAction] = {}
        A = self._act
        A('today', self.tr('Today'), 'calendar', self.go_today, 'Ctrl+T', self.tr('Go to today'))
        A('prev', self.tr('Previous'), 'prev', lambda: self.shift(-1), 'Alt+Left', self.tr('Previous month or week'))
        A('next', self.tr('Next'), 'next', lambda: self.shift(1), 'Alt+Right', self.tr('Next month or week'))
        A('extra', self.tr('Extra hours'), 'add', self.add_extra, 'Ctrl+N', self.tr('Add extra hours to the selected day'))
        A('absence', self.tr('Absence'), 'plane', self.mark_absence, None,
          self.tr('Holiday, sick leave or leave for the selected days'))
        A('lunch', self.tr('Lunch'), 'cup', self.set_lunch, None, self.tr('Change or skip the lunch break'))
        A('special', self.tr('Special schedule'), 'schedule', self.special_schedule, None,
          self.tr('Different hours for this day only'))
        A('clear', self.tr('Clear day'), 'delete', self.clear_day, None, self.tr('Remove all times, absences and notes'))
        A('autofill', self.tr('Autofill'), 'bolt', self.autofill, None,
          self.tr('Fill working days without times with the contract schedule'))
        A('autofill_day', self.tr('Autofill day'), 'bolt', self.autofill_day, 'Ctrl+Shift+F',
          self.tr('Fill the selected day with the contract schedule'))
        A('autofill_month', self.tr('Autofill month'), 'bolt', self.autofill_month, None,
          self.tr('Fill every working day of the month without times with the contract schedule'))
        A('pick_date', self.tr('Go to date'), 'calendar', self.pick_date, 'Ctrl+G', self.tr('Jump to a day on the calendar'))
        A('review', self.tr('Review'), 'review', self.review, None, self.tr('Extra time found by imports: accept or reject it'))
        A('table', self.tr('Table'), 'table', lambda: self.set_mode('table'), 'Ctrl+1', self.tr('Month as a table'), True)
        A('week', self.tr('Week'), 'week', lambda: self.set_mode('week'), 'Ctrl+2', self.tr('Week as a calendar'), True)
        group = QActionGroup(self)
        for k in ('table', 'week'):
            group.addAction(self.act[k])
        self.act['table'].setChecked(True)
        A('home', self.tr('Home'), 'home', self.show_home, 'Ctrl+H', self.tr('Your documents by year and month'))
        A('export', self.tr('Export'), 'export', self.export_month, 'Ctrl+E', self.tr('Save a month document where you want'))
        A('preview', self.tr('Preview'), 'eye', lambda: self.preview_draft('contratto', 'employer', self.model.year,
                                                                           self.model.month),
          'Ctrl+P', self.tr('See the month documents with the current data'))
        A('generate', self.tr('Generate'), 'add', lambda: self.generate_all(self.model.year, self.model.month),
          None, self.tr('Make the month documents (Word and PDF) and keep them in the archive'))
        A('report', self.tr('Hours report'), 'report', self.show_report, None, self.tr('Hours and balance month by month'))
        A('archive', self.tr('Archive'), 'archive', self.open_archive, 'Ctrl+Shift+A',
          self.tr('Overview, documents, extra hours, days, sources and history'))
        A('extra_list', self.tr('Extra hours'), 'chart', lambda: self.open_archive(2), None,
          self.tr('Every piece of extra time over any period'))
        A('history', self.tr('History'), 'history', lambda: self.open_archive(5), None,
          self.tr('Every change, with undo'))
        A('search', self.tr('Search'), 'search', lambda: (self.search_box.setFocus(), self.search_box.selectAll()),
          'Ctrl+K', self.tr('Search notes, chats and documents'))
        A('imp_sheets', self.tr('Timesheets'), 'import_', self.import_legacy, None,
          self.tr('Import old timesheets (Word, Excel)'))
        A('imp_calls', self.tr('Phone calls'), 'phone', lambda: self.import_evidence('calls'), None,
          self.tr('Find extra time in a call log (CSV)'))
        A('imp_timeline', self.tr('Timeline'), 'pin', lambda: self.import_evidence('timeline'), None,
          self.tr('Find extra time in a Google Timeline export (JSON)'))
        A('imp_chat', self.tr('Chats'), 'chat', self.import_chat, None,
          self.tr('Find out-of-hours work in a WhatsApp or Teams export'))
        A('schedule', self.tr('Work schedule'), 'calendar', self.edit_schedule, None,
          self.tr('Your contract hours, variations and days off'))
        A('settings', self.tr('Settings'), 'settings', self.settings, 'Ctrl+,')
        A('backup', self.tr('Backup now'), 'cloud', self.backup)
        A('folder', self.tr('Open archive folder'), 'folder',
          lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(store.archive_root(self.conn)))))
        A('quit', self.tr('Quit'), 'power', self.request_quit, 'Ctrl+Q')
        A('about', self.tr('About cLockedIn'), 'info', self.show_about, 'F1', self.tr('Version, links and what is new'))
        A('updates', self.tr('Check for updates'), 'sync', lambda: self.show_about(check=True), None,
          self.tr('Look for a newer version on GitHub'))
        A('close_tab', self.tr('Close tab'), 'close', lambda: self.close_tab(self.tabs.currentIndex()), 'Ctrl+W')
        A('next_tab', self.tr('Next tab'), 'next', lambda: self.cycle_tab(1), 'Ctrl+Tab')
        A('prev_tab', self.tr('Previous tab'), 'prev', lambda: self.cycle_tab(-1), 'Ctrl+Shift+Tab')

    def _ribbon(self) -> Ribbon:
        r, a = Ribbon(), self.act
        r.file.setText(self.tr('File'))
        file = QMenu(r.file)
        for k in ('home', 'export', None, 'schedule', 'settings', None, 'backup', 'folder', None, 'updates', 'about',
                  None, 'quit'):
            file.addSeparator() if k is None else file.addAction(a[k])
        r.file.setMenu(file)
        home = r.page(self.tr('Home'))
        g = home.group(self.tr('Go to'))
        g.large(a['today'])
        g.small(a['prev'])
        g.small(a['next'])
        g = home.group(self.tr('Record'))
        g.large(a['extra'])
        g.large(a['absence'])
        g.small(a['lunch'])
        g.small(a['special'])
        g.small(a['clear'])
        g = home.group(self.tr('Fill in'))
        g.large(a['autofill'])
        g.small(a['autofill_day'])
        g.small(a['autofill_month'])
        g.large(a['review'])
        g = home.group(self.tr('View'))
        g.large(a['table'])
        g.large(a['week'])

        imp = r.page(self.tr('Import'))
        g = imp.group(self.tr('Timesheets'))
        g.large(a['imp_sheets'])
        g = imp.group(self.tr('Find extra time in'))
        g.large(a['imp_calls'])
        g.large(a['imp_timeline'])
        g.large(a['imp_chat'])
        g = imp.group(self.tr('Proposals'))
        g.large(a['review'])

        docs = r.page(self.tr('Documents'))
        g = docs.group(self.tr('This month'))
        g.large(a['preview'], self._sheets_menu(lambda k, v: self.preview_draft(k, v, self.model.year,
                                                                                 self.model.month)))
        g.large(a['generate'])
        g.large(a['export'])
        g = docs.group(self.tr('Library'))
        g.large(a['home'])
        g.large(a['archive'])
        g.large(a['report'])
        g = docs.group(self.tr('Look back'))
        g.large(a['extra_list'])
        g.large(a['history'])
        g.large(a['search'])

        setup = r.page(self.tr('Setup'))
        g = setup.group(self.tr('Your work'))
        g.large(a['schedule'])
        g = setup.group(self.tr('App'))
        menu = QMenu(self)
        for mode, label, icon in (('system', self.tr('Same as Windows'), 'settings'), ('light', self.tr('Light'), 'sun'),
                                  ('dark', self.tr('Dark'), 'moon')):
            menu.addAction(theme.icon(icon), label, lambda mode=mode: self.set_theme(mode))
        g.large(self._act('theme', self.tr('Theme'), 'sun', lambda: None, None,
                          self.tr('Light or dark, or the same as Windows')), menu)
        g.large(a['settings'])
        g.large(a['backup'])
        g.large(a['folder'])
        g = setup.group('cLockedIn')
        g.large(a['updates'])
        g.large(a['about'])

        self.search_box = QLineEdit()
        self.search_box.setObjectName('SearchBox')
        self.search_box.setPlaceholderText(self.tr('Search notes, chats, documents (Ctrl+K)'))
        self.search_box.addAction(theme.icon('search', 'muted'), QLineEdit.LeadingPosition)
        self.search_box.returnPressed.connect(lambda: self.open_search(self.search_box.text()))
        holder = QWidget()  # margins outside the box: Qt places the search icon from the widget's own edge
        hl = QHBoxLayout(holder)
        hl.setContentsMargins(12, 4, 8, 4)
        hl.addWidget(self.search_box)
        r.add_corner(holder)
        self.theme_btn = QToolButton()
        self.theme_btn.setObjectName('ThemeToggle')
        self.theme_btn.setIconSize(QSize(18, 18))
        self.theme_btn.clicked.connect(lambda: self.set_theme('light' if theme.is_dark() else 'dark'))
        r.add_corner(self.theme_btn)
        self._theme_button()
        return r

    def _theme_button(self):
        dark = theme.is_dark()
        self.theme_btn.setIcon(theme.icon('sun' if dark else 'moon', 'muted'))
        self.theme_btn.setToolTip(self.tr('Switch to the light theme') if dark else self.tr('Switch to the dark theme'))

    def set_theme(self, mode: str):
        """'system', 'light' or 'dark': applied at once and remembered."""
        set_setting(self.conn, 'display.theme', mode)
        theme.apply(QApplication.instance(), mode)
        self._theme_button()
        self.home.refresh()  # its figures carry colours of their own
        self.model.reload()

    def _sheets_menu(self, slot) -> QMenu:
        from clockedin.ui.home import SHEETS
        menu = QMenu(self)
        for kind, variant, title, _ in SHEETS:
            menu.addAction(theme.icon('document'), tr_home(title), lambda k=kind, v=variant: slot(k, v))
        return menu

    def _timesheet_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName('Canvas')
        head = QHBoxLayout()
        head.setSpacing(6)
        for key in ('prev', 'next'):
            b = QToolButton()
            b.setDefaultAction(self.act[key])
            b.setIconSize(QSize(18, 18))
            head.addWidget(b)
        self.month_label = QLabel()
        self.month_label.setObjectName('H1')
        self.month_label.setCursor(Qt.PointingHandCursor)
        self.month_label.setToolTip(self.tr('Jump to a day on the calendar (Ctrl+G)'))
        self.month_label.installEventFilter(self)  # click: calendar
        head.addWidget(self.month_label)
        head.addSpacing(10)
        self.pick_btn = QToolButton()
        self.pick_btn.setDefaultAction(self.act['pick_date'])
        self.pick_btn.setIconSize(QSize(18, 18))
        head.addWidget(self.pick_btn)
        today_btn = QPushButton(self.tr('Today'))
        today_btn.clicked.connect(self.go_today)
        head.addWidget(today_btn)
        fill = QPushButton(theme.icon('bolt', 'accent_text', 16), self.tr('Autofill day'))
        fill.setProperty('accent', True)
        fill.setToolTip(self.act['autofill_day'].toolTip())
        fill.clicked.connect(self.autofill_day)
        head.addWidget(fill)
        fill_month = QPushButton(theme.icon('bolt', 'text', 16), self.tr('Autofill month'))
        fill_month.setToolTip(self.act['autofill_month'].toolTip())
        fill_month.clicked.connect(self.autofill_month)
        head.addWidget(fill_month)
        head.addStretch()
        seg = QWidget()
        seg.setObjectName('Segment')
        sl = QHBoxLayout(seg)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(0)
        for key in ('table', 'week'):
            b = QToolButton()
            b.setDefaultAction(self.act[key])
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setIconSize(QSize(16, 16))
            sl.addWidget(b)
        head.addWidget(seg)
        # a message bar, as in Office: shown only when imports left something to decide
        self.info_bar = QFrame()
        self.info_bar.setObjectName('InfoBar')
        bar = QHBoxLayout(self.info_bar)
        bar.setContentsMargins(10, 4, 6, 4)
        icon = QLabel()
        icon.setPixmap(theme.icon('review', 'accent', 18).pixmap(18, 18))
        bar.addWidget(icon)
        self.info_text = QLabel()
        bar.addWidget(self.info_text, 1)
        self.review_btn = QPushButton(self.tr('Review'))
        self.review_btn.setProperty('accent', True)
        self.review_btn.setToolTip(self.tr('Extra time found by imports: accept or reject it'))
        self.review_btn.clicked.connect(self.review)
        bar.addWidget(self.review_btn)
        self.splitter = splitter = QSplitter()
        self.stack = QStackedWidget()
        self.stack.addWidget(self.view)
        self.stack.addWidget(self.week)
        splitter.addWidget(self.stack)
        splitter.addWidget(self.panel)
        splitter.setStretchFactor(0, 1)
        lay = QVBoxLayout(page)
        lay.setContentsMargins(16, 10, 16, 10)
        lay.setSpacing(8)
        lay.addLayout(head)
        lay.addWidget(self.info_bar)
        lay.addWidget(splitter, 1)
        return page

    # --- tabs -------------------------------------------------------------------------------------------------
    def _tab_changed(self, i: int):
        w = self.tabs.widget(i)
        if w in self._recent:
            self._recent.remove(w)
        if w is not None:
            self._recent.append(w)  # tab history: closing a tab returns to the one used before
        if self.tabs.widget(i) is self.home:
            self.home.refresh()
        elif self.tabs.widget(i) is self.timesheet:
            self._size_split()

    def cycle_tab(self, step: int):
        """Ctrl+Tab / Ctrl+Shift+Tab: the next or previous tab in the order shown, round and round."""
        self.tabs.setCurrentIndex((self.tabs.currentIndex() + step) % self.tabs.count())

    def show_home(self):
        self.tabs.setCurrentWidget(self.home)

    def show_timesheet(self):
        self.tabs.setCurrentWidget(self.timesheet)

    def close_tab(self, i: int):
        w = self.tabs.widget(i)
        if w in (self.home, self.timesheet):
            return
        if isinstance(w, DocumentPreview):
            w.close_file()
        if w in self._recent:
            self._recent.remove(w)
        back = next((x for x in reversed(self._recent) if self.tabs.indexOf(x) >= 0), self.home)
        was_current = self.tabs.currentWidget() is w
        self.tabs.blockSignals(True)  # don't let Qt's neighbour tab enter the history on the way
        self.tabs.removeTab(i)
        if was_current:
            self.tabs.setCurrentWidget(back)
        self.tabs.blockSignals(False)
        if was_current:
            self._tab_changed(self.tabs.currentIndex())
        w.deleteLater()

    def _open_tab(self, widget, icon: str, title: str):
        i = self.tabs.addTab(widget, theme.icon(icon, 'accent', 20), title)
        self.tabs.setTabToolTip(i, title)
        close = QToolButton()
        close.setIcon(theme.icon('close', 'muted', 16))
        close.setIconSize(QSize(10, 10))
        close.setToolTip(self.tr('Close (Ctrl+W)'))
        close.clicked.connect(lambda: self.close_tab(self.tabs.indexOf(widget)))
        self.tabs.tabBar().setTabButton(i, QTabBar.RightSide, close)
        self.tabs.setCurrentIndex(i)

    def open_month(self, year: int, month: int):
        self.load(year, month, select=today(self.conn) if (year, month) == (today(self.conn).year,
                                                                             today(self.conn).month) else None)
        self.show_timesheet()

    def follow_month(self, year: int, month: int):
        """A month chosen in Home: the timesheet shows it too (without leaving Home)."""
        if (year, month) != (self.model.year, self.model.month):
            now = today(self.conn)
            self.load(year, month, select=now if (year, month) == (now.year, now.month) else dt.date(year, month, 1))

    def documents_changed(self):
        self.home.refresh()
        if getattr(self, 'archive_dialog', None) is not None and self.tabs.indexOf(self.archive_dialog) >= 0:
            self.archive_dialog.reload()

    def preview_document(self, doc):
        for i in range(self.tabs.count()):  # already open: just show it
            w = self.tabs.widget(i)
            if isinstance(w, DocumentPreview) and not w.draft and str(w.path) == doc['path']:
                self.tabs.setCurrentIndex(i)
                return
        when = f"{month_name(doc['month'])} {doc['year']}" if doc['month'] else str(doc['year'])
        title = f'{kind_label(doc)} · {when}' + (f" · v{doc['version']}" if doc['status'] == 'superato' else '')
        w = DocumentPreview(self.conn, doc['path'], title, doc=doc)
        w.edit_requested.connect(self.open_month)
        w.delete_requested.connect(lambda d: self.delete_documents([d]))
        w.changed.connect(self.documents_changed)
        self._open_tab(w, 'pdf' if doc['format'] == 'pdf' else 'document', title)

    def preview_draft(self, kind: str, variant: str, year: int, month: int):
        """The sheet as it would be generated now, without saving it."""
        import tempfile
        from clockedin.ui.home import SHEETS
        from clockedin.ui.preview import CACHE
        for i in range(self.tabs.count()):
            w = self.tabs.widget(i)
            if isinstance(w, DocumentPreview) and w.draft and (w.draft['kind'], w.draft['variant'], w.draft['year'],
                                                                 w.draft['month']) == (kind, variant, year, month):
                self.close_tab(i)  # rebuilt below with the current data
                break
        try:
            doc = store.build_document(self.conn, kind, year, month, variant)
            CACHE.mkdir(parents=True, exist_ok=True)
            folder = Path(tempfile.mkdtemp(dir=CACHE, prefix='draft-'))
            path = folder / f'{store.export_stem(self.conn, kind, year, month, variant)}.docx'
            doc.save(path)
        except (ValueError, OSError, LookupError) as e:
            QMessageBox.warning(self, self.tr('Preview'), tr_error(e))
            return
        name = next(tr_home(t) for k, v, t, _ in SHEETS if (k, v) == (kind, variant))
        title = f'{name} · {month_name(month)} {year}'
        w = DocumentPreview(self.conn, path, title, draft={'kind': kind, 'variant': variant, 'year': year,
                                                            'month': month})
        w.edit_requested.connect(self.open_month)
        w.save_draft.connect(lambda d, w=w: self.generate(d['kind'], d['variant'], d['year'], d['month'], draft_tab=w))
        self._open_tab(w, 'eye', title)

    def _export_gate(self, year: int, month: int) -> bool:
        issues = store.export_issues(self.conn, year, month, tr=tr_error)
        if not issues:
            return True
        shown = '\n'.join(issues[:25]) + ('\n…' if len(issues) > 25 else '')
        return QMessageBox.question(self, self.tr('Generate'), self.tr('This month has entries to check:') +
                                    f'\n\n{shown}\n\n' + self.tr('Export anyway?')) == QMessageBox.Yes

    def _formats(self) -> list[str]:
        """Word always; PDF too when LibreOffice is there."""
        return ['docx'] + (['pdf'] if find_soffice(get_setting(self.conn, 'pdf.soffice_path')) else [])

    def generate(self, kind: str, variant: str, year: int, month: int, fmt: str | None = None, draft_tab=None,
                 gate: bool = True):
        """Make one sheet into the archive (Word and PDF unless `fmt` says otherwise), in the background."""
        if gate and not self._export_gate(year, month):
            return
        if draft_tab is not None:
            self._open_when_done[(kind, variant, year, month)] = draft_tab
        if not self.generator.submit(kind, variant, year, month, [fmt] if fmt else self._formats()):
            self.statusBar().showMessage(self.tr('Already being generated…'), 4000)

    def generate_year(self, year: int, only_changed: bool):
        """The three sheets of every month of the year with data, in the background. only_changed: just the sheets
        never made or whose data changed since."""
        from clockedin.archive import index
        jobs = []
        start = self.home._tracked_from()  # months before any data were never tracked here
        for info in index.overview(self.conn, year):
            if info.row is None or (year, info.month) < start:
                continue
            current = {d['kind']: d for d in index.current_documents(self.conn, year, info.month)
                       if (d['variant'] or 'employer') == 'employer'}
            for kind in ('contratto', 'reale', 'dettaglio'):
                if not only_changed or kind not in current or index.is_stale(self.conn, current[kind]):
                    jobs.append((kind, info.month))
        if not jobs:
            self.statusBar().showMessage(self.tr('{year}: every document is up to date').format(year=year), 8000)
            return
        months = sorted({m for _, m in jobs})
        issues = [f'{month_name(m)}: {len(found)}' for m in months
                  if (found := store.export_issues(self.conn, year, m, tr=tr_error))]
        text = self.tr('Generate {n} documents for {year}?').format(n=len(jobs), year=year)
        if issues:
            text += '\n\n' + self.tr('Months with entries to check:') + '\n' + '\n'.join(issues)
        if QMessageBox.question(self, self.tr('Generate all'), text) != QMessageBox.Yes:
            return
        for kind, m in jobs:
            self.generate(kind, 'employer', year, m, gate=False)
        self.home.update_spinners()

    def generate_all(self, year: int, month: int, fmt: str | None = None):
        """The three sheets for the employer, in one go (Word and PDF unless `fmt` says otherwise)."""
        if not self._export_gate(year, month):
            return
        for kind in ('contratto', 'reale', 'dettaglio'):
            self.generate(kind, 'employer', year, month, fmt, gate=False)

    def _generation_started(self, key: tuple):
        self.statusBar().showMessage(self.tr('Generating {name}…').format(name=self._sheet_name(key)))
        self.home.update_spinners()

    def _generation_finished(self, key: tuple, result):
        self.generator.forget(key)
        self.home.update_spinners()
        draft_tab = self._open_when_done.pop(key, None)
        if isinstance(result, Exception):
            self.statusBar().clearMessage()
            QMessageBox.warning(self, self.tr('Generate'), self._sheet_name(key) + '\n\n' + tr_error(result))
            return
        self.statusBar().showMessage(self.tr('{name} saved in the archive').format(name=self._sheet_name(key)), 8000)
        self.documents_changed()
        if draft_tab is not None:  # saved from its preview: show the real file in its place
            if self.tabs.indexOf(draft_tab) >= 0:
                self.close_tab(self.tabs.indexOf(draft_tab))
            doc = self.conn.execute("SELECT * FROM document WHERE path = ? AND status != 'superato'",
                                    (str(result[-1]),)).fetchone()
            if doc:
                self.preview_document(doc)

    def _sheet_name(self, key: tuple) -> str:
        from clockedin.ui.home import SHEETS
        kind, variant, year, month = key
        name = next((tr_home(t) for k, v, t, _ in SHEETS if (k, v) == (kind, variant)), kind)
        return f'{name} · {month_name(month)} {year}'

    def show_about(self, check: bool = False, release=None):
        """release: a newer version already found (the update bar): its notes and the install button."""
        from clockedin.ui.about import AboutDialog
        d = AboutDialog(self, parent=self, release=release)
        if check:
            d.check()
        d.exec()

    def check_updates_quietly(self):
        """At start, at most once a day and only if allowed in Settings: a bar appears if a newer version is out."""
        day = today(self.conn).isoformat()
        if get_setting(self.conn, 'updates.check') and get_setting(self.conn, 'updates.last_check') != day:
            set_setting(self.conn, 'updates.last_check', day)
            self.update_checker.check()

    def _update_checked(self, release, error):
        from clockedin import updates
        if error is None and release is not None and updates.is_newer(release.version):
            self.update_bar.offer(release)

    def delete_documents(self, docs):
        """Delete files from the archive (to the Recycle Bin); their open previews close."""
        ids = {d['id'] for d in docs}
        if not da.delete(self, self.conn, docs):
            return
        for i in reversed(range(self.tabs.count())):
            w = self.tabs.widget(i)
            if isinstance(w, DocumentPreview) and w.doc is not None and w.doc['id'] in ids:
                self.close_tab(i)
        self.documents_changed()

    def eventFilter(self, obj, event):
        if obj is self.month_label and event.type() == event.Type.MouseButtonRelease and \
                event.button() == Qt.LeftButton:
            self.pick_date()
            return True
        if (obj in (self.view, self.week) and event.type() == event.Type.KeyPress and event.key() == Qt.Key_Delete
                and not (obj is self.view and self.view.state() == QAbstractItemView.EditingState)):
            self.clear_day()
            return True
        return super().eventFilter(obj, event)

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
        self._size_split()

    def _size_split(self):
        """Give the table the width it needs; the day panel takes the rest."""
        if self.splitter.width() < 400:
            return
        need = (self.view.horizontalHeader().length() + self.view.verticalScrollBar().sizeHint().width()
                + 2 * self.view.frameWidth() + 32)
        total = self.splitter.width()
        self.splitter.setSizes([min(need, total - 320), max(320, total - need)])

    def context_menu(self, pos):
        if not self.view.indexAt(pos).isValid():
            return
        self.day_menu().exec(self.view.viewport().mapToGlobal(pos))

    def day_menu(self) -> QMenu:
        menu = QMenu(self)
        for key in ('autofill_day', None, 'extra', 'absence', 'lunch', 'special', None, 'clear'):
            menu.addSeparator() if key is None else menu.addAction(self.act[key])
        return menu

    def week_menu(self, d: dt.date, global_pos):
        self.select_day(d)
        self.day_menu().exec(global_pos)

    def pick_date(self):
        """A calendar under the title: the day picked opens in the table, or its week in the week view."""
        from PySide6.QtCore import QDate
        from PySide6.QtWidgets import QCalendarWidget, QWidgetAction
        d = self.current_date() or dt.date(self.model.year, self.model.month, 1)
        menu = QMenu(self)
        cal = QCalendarWidget()
        cal.setGridVisible(True)
        cal.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        cal.setMinimumSize(340, 260)
        cal.setSelectedDate(QDate(d.year, d.month, d.day))
        cal.clicked.connect(lambda q: (menu.close(), self.select_day(dt.date(q.year(), q.month(), q.day()))))
        cal.activated.connect(lambda q: (menu.close(), self.select_day(dt.date(q.year(), q.month(), q.day()))))
        action = QWidgetAction(menu)
        action.setDefaultWidget(cal)
        menu.addAction(action)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        self._picker = menu  # tests reach the calendar here
        anchor = self.month_label
        menu.popup(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    def autofill_month(self):
        """Every working day of the shown month without times or leave (future ones too), with the contract schedule
        and its variations; days already filled stay as they are."""
        y, m = self.model.year, self.model.month
        first = dt.date(y, m, 1)
        last = dt.date(y + m // 12, m % 12 + 1, 1) - dt.timedelta(days=1)
        days = de.missing_days(self.conn, first, last, self.model.schedule, self.model.calendar,
                               last + dt.timedelta(days=1))
        name = f'{self.tr(MONTHS[m - 1])} {y}'
        if not days:
            self.statusBar().showMessage(self.tr('{month}: nothing to fill').format(month=name), 8000)
            return
        try:
            de.autofill(self.conn, days, self.model.schedule, today(self.conn))
        except ValueError as e:
            self.show_error(tr_error(e))
            return
        self._after(True)
        self.statusBar().showMessage(self.tr('{month}: {n} days filled with the contract schedule')
                                     .format(month=name, n=len(days)), 8000)

    def autofill_day(self):
        """The selected day only, with the contract schedule: past, today or future (a day you know will go by the
        schedule)."""
        d, now = self.current_date() or today(self.conn), today(self.conn)
        fm = formats(self.conn)
        days = de.missing_days(self.conn, d, d, self.model.schedule, self.model.calendar, d + dt.timedelta(days=1))
        if not days:
            self.statusBar().showMessage(self.tr('{date}: nothing to fill (it already has times or is not a working day)')
                                         .format(date=fm.d(d)), 8000)
            return
        try:
            de.autofill(self.conn, days, self.model.schedule, now)
        except ValueError as e:
            self.show_error(tr_error(e))
            return
        self._after(True)
        self.statusBar().showMessage(self.tr('{date} filled with the contract schedule').format(date=fm.d(d)), 6000)

    # --- navigation ------------------------------------------------------------------------------------
    def apply_spans(self):
        self.view.clearSpans()
        for r, row in enumerate(self.model.rows):
            if row.span:
                self.view.setSpan(r, 1, 1, row.span)

    def load(self, year: int, month: int, select: dt.date | None = None):
        self.model.load(year, month)
        self.apply_spans()
        fit_columns(self.view)
        if select and select.month == month and select.year == year:
            self.view.selectRow(select.day - 1)
        self.refresh_side()
        home = getattr(self, 'home', None)
        if home is not None and home.place[0] == 'month' and home.place[1:] != (year, month):
            home.place = ('month', year, month)  # Home follows the timesheet's month
            if self.tabs.currentWidget() is home:
                home.refresh()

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
        self.act[mode].setChecked(True)
        self.show_timesheet()
        if not self.current_date():
            self.select_day(today(self.conn))
        self.refresh_side()

    def select_day(self, d: dt.date):
        self.show_timesheet()
        if (d.year, d.month) != (self.model.year, self.model.month):
            self.load(d.year, d.month, select=d)
        else:
            self.view.selectRow(d.day - 1)
            self.refresh_side()

    def edit_segment(self, seg: dict):
        d = dt.date.fromisoformat(seg['date'])
        self._after(SegmentDialog(self.conn, self.model.schedule, self.model.calendar, d, seg, parent=self).exec())

    def add_extra_at(self, d: dt.date, minute: int):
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
            self.month_label.setText(f'{fm.d_short(self.week.monday)} – {fm.d_short(end)} {end.year}')
        else:
            self.month_label.setText(f'{self.tr(MONTHS[self.model.month - 1])} {self.model.year}')
        self.totals.setText(self.model.summary())
        n = len(common.proposed(self.conn))
        self.info_text.setText(self.tr('Imports found extra time ({n}): accept or reject it.').format(n=n))
        self.info_bar.setVisible(bool(n))
        self.act['review'].setText(self.tr('Review') + (f' ({n})' if n else ''))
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

    def add_extra(self, start: str | None = None):
        """Extra hours on the selected day, or today from `start` (working again after clocking out)."""
        d = today(self.conn) if start else self.current_date() or today(self.conn)
        dialog = SegmentDialog(self.conn, self.model.schedule, self.model.calendar, d, parent=self)
        dialog.start.set_value(start)
        self._after(dialog.exec())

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
        if ExportDialog(self.conn, self.model.year, self.model.month, parent=self).exec():
            self.documents_changed()

    def show_report(self, year: int | None = None):
        """The hours report lives on the year's page in Home, below the months."""
        self.home.select(('year', year or self.model.year))
        self.show_home()
        QTimer.singleShot(0, self.home.scroll_to_report)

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

    def open_archive(self, page: int | None = None):
        """The archive opens as a tab next to the documents; asking again shows the same tab."""
        from clockedin.ui.archive_view import ArchiveDialog
        a = getattr(self, 'archive_dialog', None)
        if a is None or self.tabs.indexOf(a) < 0:
            a = self.archive_dialog = ArchiveDialog(self.conn, self, self.model.year)
            a.setWindowFlags(Qt.Widget)
            self._open_tab(a, 'archive', self.tr('Archive'))
        else:
            a.reload()
        self.tabs.setCurrentWidget(a)
        if page is not None:
            a.tabs.setCurrentIndex(page)

    def open_search(self, text: str = ''):
        from clockedin.ui.archive_view import SearchDialog
        self.search_dialog = SearchDialog(self.conn, self, parent=self)
        self.search_dialog.query.setText(text or self.search_box.text())
        self.search_dialog.show()
        if self.search_dialog.query.text():
            self.search_dialog.run()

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
            self.set_theme(get_setting(self.conn, 'display.theme'))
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

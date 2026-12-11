"""Tray icon, reminders, quick entry, exit/shutdown handling, missing-entry check, autofill review (plan §8)."""
import datetime as dt

import threading

from PySide6.QtCore import QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHeaderView, QLabel, QListWidget, QMenu, QMessageBox,
                               QPushButton, QSystemTrayIcon, QTableWidget, QTableWidgetItem, QVBoxLayout)

from clockedin import autostart, location
from clockedin import background as bg
from clockedin import day_edit as de
from clockedin.db import get_setting
from clockedin.docs.build_docx import hhmm
from clockedin.fmt import formats
from clockedin.ui.month_model import weekday
from clockedin.ui.widgets import TimeEdit
from clockedin.ui.translator import tr_error


def draw_icon(size: int) -> QPixmap:
    """The app icon at one size: a white clock on a blue rounded square, drawn in code (no image files).
    Small sizes drop the minute ticks so the hands stay readable."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QLinearGradient
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = size / 64  # drawn on a 64-unit grid
    grad = QLinearGradient(0, 0, 0, size)
    grad.setColorAt(0, QColor('#2E86E8'))
    grad.setColorAt(1, QColor('#0A57B0'))
    p.setPen(Qt.NoPen)
    p.setBrush(grad)
    p.drawRoundedRect(QRectF(2 * s, 2 * s, 60 * s, 60 * s), 14 * s, 14 * s)
    white = QColor('#FFFFFF')
    p.setPen(QPen(white, max(1.5, 4.5 * s)))
    p.setBrush(Qt.NoBrush)
    p.drawEllipse(QRectF(12 * s, 12 * s, 40 * s, 40 * s))
    if size >= 32:  # quarter-hour ticks
        p.setPen(QPen(white, max(1.0, 3 * s), Qt.SolidLine, Qt.RoundCap))
        for x1, y1, x2, y2 in ((32, 17, 32, 20), (47, 32, 44, 32), (32, 47, 32, 44), (17, 32, 20, 32)):
            p.drawLine(QPointF(x1 * s, y1 * s), QPointF(x2 * s, y2 * s))
    p.setPen(QPen(white, max(1.5, 4.5 * s), Qt.SolidLine, Qt.RoundCap))
    p.drawLine(QPointF(32 * s, 32 * s), QPointF(32 * s, 21 * s))  # hour hand
    p.drawLine(QPointF(32 * s, 32 * s), QPointF(41 * s, 37 * s))  # minute hand
    p.setPen(Qt.NoPen)
    p.setBrush(white)
    p.drawEllipse(QPointF(32 * s, 32 * s), 2.8 * s, 2.8 * s)
    p.end()
    return pm


def app_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        icon.addPixmap(draw_icon(size))
    return icon


def lunch_icon() -> QIcon:
    """The app icon with an orange cup badge in the corner: at lunch."""
    from clockedin.ui import theme
    cup = theme.icon('cup', '#FFFFFF')
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        pm = draw_icon(size)
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        r = size * 0.6
        badge = QRectF(size - r, size - r, r, r)
        p.setPen(QPen(QColor('#FFFFFF'), max(1.0, size / 32)))
        p.setBrush(QColor('#F08A00'))
        p.drawEllipse(badge.adjusted(0.5, 0.5, -0.5, -0.5))
        cup.paint(p, badge.adjusted(r * 0.2, r * 0.2, -r * 0.2, -r * 0.2).toRect())
        p.end()
        icon.addPixmap(pm)
    return icon


def now_hhmm() -> str:
    n = dt.datetime.now()
    return hhmm(n.hour * 60 + n.minute)


class QuickEntryDialog(QDialog):
    """'Arrival time' / 'Departure time', prefilled and editable (plan §7.5). Esc = ignore.
    A departure on a day without an arrival also asks for the arrival (`arrival` = its suggestion)."""

    def __init__(self, conn, day: dt.date, kind: str, suggestion: str, parent=None, arrival: str | None = None):
        super().__init__(parent)
        self.conn, self.day, self.kind = conn, day, kind
        self.choice = 'ignored'
        self.setWindowTitle(self.tr('Arrival time') if kind == 'arrival' else self.tr('Departure time'))
        self.setWindowFlag(Qt.WindowStaysOnTopHint)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f'{formats(conn).d(day)}'))
        twelve = formats(conn).time == '12h'
        self.arrival = TimeEdit(arrival, twelve=twelve) if arrival else None
        if self.arrival:
            lay.addWidget(QLabel(self.tr('Arrival')))
            lay.addWidget(self.arrival)
            lay.addWidget(QLabel(self.tr('Departure')))
        self.time = TimeEdit(suggestion, twelve=twelve)
        lay.addWidget(self.time)
        buttons = QDialogButtonBox()
        buttons.addButton(self.tr('Save'), QDialogButtonBox.AcceptRole)
        buttons.addButton(self.tr('Ignore'), QDialogButtonBox.RejectRole)
        later = buttons.addButton(self.tr('Not today'), QDialogButtonBox.DestructiveRole)
        later.setToolTip(self.tr('No more reminders today'))
        later.clicked.connect(self._not_today)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def _not_today(self):
        self.choice = 'not_today'
        super().reject()

    def accept(self):
        from clockedin.rules import load_schedule
        try:
            schedule = load_schedule(self.conn)
            if self.arrival:
                de.set_arrival(self.conn, self.day, self.arrival.value(), schedule, self.day)
            setter = de.set_arrival if self.kind == 'arrival' else de.set_departure
            setter(self.conn, self.day, self.time.value(), schedule, self.day)
        except ValueError as e:
            QMessageBox.warning(self, self.windowTitle(), tr_error(e))
            return
        self.choice = 'saved'
        super().accept()


class MissingDialog(QDialog):
    """Past working days with missing times (plan §8.7)."""

    def __init__(self, conn, missing: list[tuple[dt.date, str]], parent=None):
        super().__init__(parent)
        self.conn, self.missing = conn, missing
        self.choice = 'later'
        self.setWindowTitle(self.tr('Missing times'))
        fm = formats(conn)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(self.tr('These working days are incomplete:')))
        listing = QListWidget()
        for d, what in missing:
            listing.addItem(f'{weekday(d)} {fm.d(d)} — ' + (self.tr('departure missing') if what == 'departure'
                                                       else self.tr('no times')))
        lay.addWidget(listing)
        buttons = QDialogButtonBox()
        for text, choice, role in ((self.tr('Open the first'), 'open', QDialogButtonBox.AcceptRole),
                                   (self.tr('Leave them empty'), 'leave', QDialogButtonBox.DestructiveRole),
                                   (self.tr('Later'), 'later', QDialogButtonBox.RejectRole)):
            b = buttons.addButton(text, role)
            b.clicked.connect(lambda _=False, c=choice: self._done(c))
        lay.addWidget(buttons)

    def _done(self, choice):
        self.choice = choice
        if choice == 'leave':
            bg.leave_empty(self.conn, [d for d, _ in self.missing])
        self.accept()


class ReviewDialog(QDialog):
    """Autofilled entries to check at launch (plan §8.10): accept, edit or delete each, or accept all."""

    def __init__(self, conn, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.setWindowTitle(self.tr('Check autofilled times'))
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(self.tr('These times were filled automatically. Keep, correct or delete them.')))
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels([self.tr('Date'), self.tr('From'), self.tr('To')])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        lay.addWidget(self.table)
        buttons = QDialogButtonBox()
        for text, slot in ((self.tr('Accept'), self.accept_selected), (self.tr('Edit…'), self.edit_selected),
                           (self.tr('Delete'), self.delete_selected)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            buttons.addButton(b, QDialogButtonBox.ActionRole)
        all_btn = buttons.addButton(self.tr('Accept all'), QDialogButtonBox.AcceptRole)
        all_btn.clicked.connect(self.accept_all)
        buttons.addButton(self.tr('Later'), QDialogButtonBox.RejectRole).clicked.connect(self.reject)
        lay.addWidget(buttons)
        self.resize(480, 360)
        self.reload()

    def reload(self):
        self.rows = bg.pending_autofill(self.conn)
        fm = formats(self.conn)
        self.table.setRowCount(len(self.rows))
        for i, r in enumerate(self.rows):
            for j, text in enumerate((fm.d(dt.date.fromisoformat(r['date'])), fm.t(r['start']),
                                      fm.t(r['end']) if r['end'] else '…')):
                self.table.setItem(i, j, QTableWidgetItem(text))
        if not self.rows:
            self.accept()

    def _selected(self):
        return [self.rows[i] for i in sorted({ix.row() for ix in self.table.selectedIndexes()})]

    def accept_selected(self):
        bg.accept_autofill(self.conn, [r['id'] for r in self._selected()])
        self.reload()

    def accept_all(self):
        bg.accept_autofill(self.conn)
        self.accept()

    def delete_selected(self):
        from clockedin import db
        for r in self._selected():
            db.delete_segment(self.conn, r['id'])
        self.reload()

    def edit_selected(self):
        from clockedin.rules import Calendar, load_schedule
        from clockedin.ui.dialogs import SegmentDialog
        sel = self._selected()
        if len(sel) == 1:
            r = sel[0]
            if SegmentDialog(self.conn, load_schedule(self.conn), Calendar.from_settings(self.conn),
                             dt.date.fromisoformat(r['date']), r, parent=self).exec():
                bg.accept_autofill(self.conn, [r['id']])  # corrected by the user: confirmed
            self.reload()


class Controller(QObject):
    """Owns the tray, the timers and the quit/shutdown flow around the main window."""
    position_found = Signal(object)  # (lat, lon) or LocationUnavailable, emitted from a worker thread

    def __init__(self, app, conn, window, autostart_launch: bool = False, manage_autostart: bool = True,
                 clock=dt.datetime.now, position=location.current_position):
        super().__init__()
        self.app, self.conn, self.win, self.clock, self.position = app, conn, window, clock, position
        self.geo_busy = False
        self.position_found.connect(self._position_done)
        self.manage_autostart = manage_autostart
        self.reminders = bg.Reminders.from_settings(conn)
        self.pending: str | None = None  # last notification, opened when its balloon is clicked
        app.setQuitOnLastWindowClosed(False)
        window.setWindowIcon(app_icon())
        window.quit_handler = self.quit
        window.settings_changed.connect(self.apply_settings)
        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip('cLockedIn')
        menu = QMenu()
        self.actions = {}
        for key, text, slot in (('open', self.tr('Open'), self.show_window),
                                ('extra', self.tr('Add extra hours…'), self._add_extra), (None, None, None),
                                ('arrival', self.tr('Set arrival time'), lambda: self.punch('arrival')),
                                ('departure', self.tr('Set departure time'), lambda: self.punch('departure')),
                                ('lunch', self.tr('Start lunch break'), self.toggle_lunch), (None, None, None),
                                ('quit', self.tr('Quit'), self.quit)):
            if key is None:
                menu.addSeparator()
                continue
            a = QAction(text, menu)
            a.triggered.connect(slot)
            menu.addAction(a)
            self.actions[key] = a
        menu.aboutToShow.connect(self._update_menu)
        self.menu = menu
        self.lunch_shown = False  # the tray icon carries the lunch badge
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason: self.show_window()
                                    if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick) else None)
        self.tray.messageClicked.connect(self._message_clicked)
        window.hide_on_close = QSystemTrayIcon.isSystemTrayAvailable()
        if window.hide_on_close:
            self.tray.show()
        window.winId()  # a native window, even if never shown, so Windows tells us when it shuts down
        app.commitDataRequest.connect(self._shutdown)
        self.timer = QTimer(self, interval=30_000, timeout=self.tick)
        self.missing_timer = QTimer(self, timeout=lambda: self.check_missing(popup=False))
        self.geo_timer = QTimer(self, timeout=self.sample_position)
        self.startup(autostart_launch)

    # --- startup -----------------------------------------------------------------------------------------
    def startup(self, autostart_launch: bool):
        now = self.clock()
        bg.log(self.conn, 'launch', {'autostart': autostart_launch}, at=now)
        self.apply_settings()
        self.ctx = self._ctx()
        if get_setting(self.conn, 'autofill.enabled'):
            bg.autofill_arrival(self.conn, now.date(), bg.first_event_time(self.conn, 'launch', now.date()),
                                *self.ctx)
        if bg.pending_autofill(self.conn):
            if get_setting(self.conn, 'autofill.review'):
                ReviewDialog(self.conn, self.win).exec()
            else:
                bg.accept_autofill(self.conn)
        self.win.go_today()
        self.timer.start()
        self.missing_timer.start()
        self.sample_position()
        if get_setting(self.conn, 'reminders.missing_at_start'):
            self.check_missing(popup=True)
        self.tick()

    def _ctx(self):
        from clockedin.rules import Calendar, load_schedule
        return load_schedule(self.conn), Calendar.from_settings(self.conn)

    def apply_settings(self):
        fired, not_today = self.reminders.fired, self.reminders.not_today
        self.reminders = bg.Reminders.from_settings(self.conn)
        self.reminders.fired, self.reminders.not_today = fired, not_today
        self.ctx = self._ctx()
        self.missing_timer.setInterval(max(1, get_setting(self.conn, 'reminders.missing_every_min')) * 60_000)
        self.geo_timer.setInterval(get_setting(self.conn, 'geolocation.interval_min') * 60_000)
        if get_setting(self.conn, 'geolocation.enabled'):
            self.geo_timer.start()
        else:
            self.geo_timer.stop()
        if self.manage_autostart:
            try:
                autostart.set_enabled(bool(get_setting(self.conn, 'autostart')))
            except OSError as e:
                self.win.show_error(self.tr('Could not change the Windows startup setting: ') + tr_error(e))

    # --- reminders -----------------------------------------------------------------------------------------
    def tick(self):
        self.refresh_icon()  # the day may have changed from the window too
        if not get_setting(self.conn, 'reminders.enabled'):
            return
        now = self.clock()
        kind = self.reminders.due(now, bg.day_status(self.conn, now.date(), *self.ctx))
        if kind:
            self.notify(kind)

    def notify(self, kind: str):
        self.pending = kind
        text = (self.tr('Record your arrival time') if kind == 'arrival' else self.tr('Record your departure time'))
        if self.tray.isVisible():
            self.tray.showMessage('cLockedIn', text + ' — ' + self.tr('click here'), app_icon(), 30_000)
        else:
            self._message_clicked()
        bg.log(self.conn, 'notification', {'kind': kind}, at=self.clock())

    def _message_clicked(self):
        if self.pending in ('arrival', 'departure'):
            self.quick_entry(self.pending)
        elif self.pending == 'missing':
            self.check_missing(popup=True)
        self.pending = None

    def suggestion(self, kind: str) -> str:
        today = self.clock().date()
        if kind == 'arrival':
            return bg.first_event_time(self.conn, 'launch', today) or now_hhmm()
        return bg.departure_time(self.conn, self.clock())

    def quick_entry(self, kind: str) -> str:
        today = self.clock().date()
        arrival = None
        if kind == 'departure':
            st = bg.day_status(self.conn, today, *self.ctx)
            if not st.has_arrival:
                arrival = bg.first_event_time(self.conn, 'launch', today) or (st.start is not None and hhmm(st.start)) \
                    or now_hhmm()
        d = QuickEntryDialog(self.conn, today, kind, self.suggestion(kind), self.win, arrival=arrival)
        d.exec()
        if d.choice == 'not_today':
            self.reminders.not_today = today
        if d.choice == 'saved':
            self.win.go_today()
        return d.choice

    # --- recording from the tray menu ---------------------------------------------------------------------------
    def _now(self) -> tuple[dt.date, str]:
        now = self.clock()
        return now.date(), hhmm(now.hour * 60 + now.minute)

    def _update_menu(self):
        day, _ = self._now()
        lunch = bg.at_lunch(self.conn, day, self.ctx[0])
        self.actions['lunch'].setText(self.tr('Finish lunch break') if lunch else self.tr('Start lunch break'))
        self.actions['departure'].setEnabled(not lunch)
        self.refresh_icon()

    def refresh_icon(self):
        lunch = bg.at_lunch(self.conn, self.clock().date(), self.ctx[0])
        if lunch != self.lunch_shown:
            self.lunch_shown = lunch
            self.tray.setIcon(lunch_icon() if lunch else app_icon())
            self.tray.setToolTip('cLockedIn — ' + self.tr('at lunch') if lunch else 'cLockedIn')

    def tell(self, text: str, error: bool = False):
        """A notification that only reports what happened: clicking it opens nothing."""
        if self.tray.isVisible():
            self.pending = None
            self.tray.showMessage('cLockedIn', text, QSystemTrayIcon.Warning if error else app_icon(), 8000)

    def _recorded(self, text: str):
        self.tell(text)
        self.win.model.reload()
        self.refresh_icon()

    def punch(self, kind: str):
        """Today's arrival / departure at the current time; one already there is replaced only if confirmed."""
        day, at = self._now()
        fm = formats(self.conn)
        main = de.day_segments(self.conn, day, self.ctx[0]).main
        old = (main[0]['start'] if kind == 'arrival' else main[-1]['end']) if main else None
        if old:
            text = (self.tr('The arrival is already set at {old}. Replace it with {new}?') if kind == 'arrival' else
                    self.tr('The departure is already set at {old}. Replace it with {new}?'))
            if QMessageBox.question(None, 'cLockedIn', text.format(old=fm.t(old), new=fm.t(at))) != QMessageBox.Yes:
                return
        try:
            (de.set_arrival if kind == 'arrival' else de.set_departure)(self.conn, day, at, self.ctx[0], day)
        except ValueError as e:
            return self.tell(tr_error(e), error=True)
        self._recorded((self.tr('Arrival recorded at {time}. Time to cLockIn.') if kind == 'arrival' else
                        self.tr('Departure recorded at {time}.')).format(time=fm.t(at)))

    def toggle_lunch(self):
        day, at = self._now()
        start = not bg.at_lunch(self.conn, day, self.ctx[0])
        try:
            (bg.start_lunch if start else bg.finish_lunch)(self.conn, day, at, self.ctx[0])
        except ValueError as e:
            return self.tell(tr_error(e), error=True)
        self._recorded((self.tr('Lunch break from {time}. Enjoy your meal!') if start else
                        self.tr('Lunch break over at {time}. Time to cLockIn again.')).format(time=formats(self.conn).t(at)))

    # --- missing entries -----------------------------------------------------------------------------------
    def check_missing(self, popup: bool):
        today = self.clock().date()
        missing = bg.missing_entries(self.conn, *self.ctx, today)
        if not missing:
            return
        if not popup:
            if not (get_setting(self.conn, 'reminders.enabled') and get_setting(self.conn, 'reminders.missing')):
                return
            self.pending = 'missing'
            if self.tray.isVisible():
                self.tray.showMessage('cLockedIn', self.tr('{n} working days have missing times').format(
                    n=len(missing)), app_icon(), 30_000)
            return
        d = MissingDialog(self.conn, missing, self.win)
        d.exec()
        if d.choice == 'open':
            first = missing[0][0]
            self.show_window()
            self.win.load(first.year, first.month, select=first)

    # --- location --------------------------------------------------------------------------------------------
    def sample_position(self):
        """Ask Windows for the position in a worker thread (it can take seconds); the result comes back as a signal."""
        if (self.geo_busy or not get_setting(self.conn, 'geolocation.enabled')
                or get_setting(self.conn, 'office.lat') is None):
            return
        self.geo_busy = True

        def work():
            try:
                result = self.position()
            except location.LocationUnavailable as e:
                result = e
            self.position_found.emit(result)
        threading.Thread(target=work, daemon=True).start()

    def _position_done(self, result):
        self.geo_busy = False
        if isinstance(result, location.LocationUnavailable):
            self.win.show_error(tr_error(result))
            return
        office = (get_setting(self.conn, 'office.lat'), get_setting(self.conn, 'office.lon'))
        if bg.record_position(self.conn, self.clock(), location.distance_m(*result, *office), *self.ctx):
            self.win.model.reload()

    # --- quit / shutdown -------------------------------------------------------------------------------------
    def show_window(self):
        self.win.show()
        self.win.setWindowState(self.win.windowState() & ~Qt.WindowMinimized)
        self.win.raise_()
        self.win.activateWindow()

    def _add_extra(self):
        self.show_window()
        self.win.add_extra()

    def quit(self):
        """Exit: if today is still open, ask for the departure first (plan §8.5)."""
        today = self.clock().date()
        st = bg.day_status(self.conn, today, *self.ctx)
        if st.workday and st.open:
            choice = self.quick_entry('departure') if get_setting(self.conn, 'reminders.departure_on_quit') else None
            if choice != 'saved' and get_setting(self.conn, 'autofill.enabled'):
                bg.close_open(self.conn, today, self.suggestion('departure'), self.ctx[0], mark_autofill=True)
        bg.log(self.conn, 'exit', at=self.clock())
        self.tray.hide()
        self.app.quit()

    def _shutdown(self, session=None):
        bg.on_shutdown(self.conn, self.clock(), self.ctx[0])

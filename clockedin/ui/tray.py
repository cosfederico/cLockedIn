"""Tray icon, reminders, quick entry, exit/shutdown handling, missing-entry check, autofill review (plan §8)."""
import datetime as dt

import ctypes
import ctypes.wintypes
import sys
import threading

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHeaderView, QLabel, QListWidget, QMenu, QMessageBox,
                               QPushButton, QSystemTrayIcon, QTableWidget, QTableWidgetItem, QVBoxLayout)

from clockedin import autostart, location
from clockedin import background as bg
from clockedin import day_edit as de
from clockedin.db import get_setting, set_setting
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


class SessionWatcher(QAbstractNativeEventFilter):
    """Windows tells the app when the session is signed in to or unlocked and when the computer wakes up:
    `callback('unlock' | 'logon' | 'wake')`, later, from the event loop."""
    EVENTS = {(0x02B1, 0x5): 'logon', (0x02B1, 0x8): 'unlock',  # WM_WTSSESSION_CHANGE
              (0x0218, 0x7): 'wake', (0x0218, 0x12): 'wake'}  # WM_POWERBROADCAST: resume (by the user / automatic)

    def __init__(self, window, callback):
        super().__init__()
        self.callback = callback
        self.last = None  # Qt passes the same message through the filter twice
        try:  # session messages come only to a registered window; power messages come to every top-level window
            ctypes.windll.wtsapi32.WTSRegisterSessionNotification(int(window.winId()), 0)  # NOTIFY_FOR_THIS_SESSION
        except (AttributeError, OSError):
            pass

    def nativeEventFilter(self, event_type, message):
        if bytes(event_type) == b'windows_generic_MSG':
            msg = ctypes.wintypes.MSG.from_address(int(message))
            how = self.EVENTS.get((msg.message, msg.wParam))
            seen = (msg.hWnd, msg.message, msg.wParam, msg.time)
            if how and seen != self.last:
                self.last = seen
                QTimer.singleShot(0, lambda: self.callback(how))
        return False, 0


class QuickEntryDialog(QDialog):
    """'Clock in' / 'Clock out', prefilled and editable (plan §7.5). Esc = ignore.
    A departure on a day without an arrival also asks for the arrival (`arrival` = its suggestion)."""

    def __init__(self, conn, day: dt.date, kind: str, suggestion: str, parent=None, arrival: str | None = None):
        super().__init__(parent)
        self.conn, self.day, self.kind = conn, day, kind
        self.choice = 'ignored'
        self.setWindowTitle(self.tr('Clock in') if kind == 'arrival' else self.tr('Clock out'))
        self.setWindowFlag(Qt.WindowStaysOnTopHint)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f'{formats(conn).d(day)}'))
        twelve = formats(conn).time == '12h'
        self.arrival = TimeEdit(arrival, twelve=twelve) if arrival else None
        if self.arrival:
            lay.addWidget(QLabel(self.tr('Clock-in')))
            lay.addWidget(self.arrival)
            lay.addWidget(QLabel(self.tr('Clock-out')))
        self.time = TimeEdit(suggestion, twelve=twelve)
        lay.addWidget(self.time)
        buttons = QDialogButtonBox()
        buttons.addButton(self.tr('Save'), QDialogButtonBox.AcceptRole)
        buttons.addButton(self.tr('Ignore'), QDialogButtonBox.RejectRole)
        later = buttons.addButton(self.tr('Not today'), QDialogButtonBox.DestructiveRole)
        later.setToolTip(self.tr('No more reminders today'))
        later.clicked.connect(self._not_today)
        if kind == 'arrival' or arrival:  # not clocked in: maybe not working today at all
            absent = buttons.addButton(self.tr('Absent'), QDialogButtonBox.ActionRole)
            menu = QMenu(absent)
            for key, label in (('ferie', 'Holiday'), ('malattia', 'Sick'), ('permesso', 'Leave (permesso)')):
                menu.addAction(self.tr(label), lambda k=key: self.absent(k))
            absent.setMenu(menu)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def _not_today(self):
        self.choice = 'not_today'
        super().reject()

    def absent(self, kind: str):
        """Today becomes a whole-day absence: no more reminders, and it never counts as missing."""
        from clockedin.rules import Calendar, load_schedule
        try:
            de.set_absence(self.conn, self.day, self.day, kind, load_schedule(self.conn), Calendar.from_settings(self.conn))
        except ValueError as e:
            QMessageBox.warning(self, self.windowTitle(), tr_error(e))
            return
        self.choice = 'absent'
        super().accept()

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
            listing.addItem(f'{weekday(d)} {fm.d(d)} — ' + (self.tr('clock-out missing') if what == 'departure'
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
        """The selected rows; none selected: all of them (one row needs no selecting)."""
        picked = sorted({ix.row() for ix in self.table.selectedIndexes()})
        return [self.rows[i] for i in picked] if picked else list(self.rows)

    def accept_selected(self):
        bg.accept_autofill(self.conn, [r['id'] for r in self._selected()])
        self.reload()

    def accept_all(self):
        bg.accept_autofill(self.conn)
        self.accept()

    def delete_selected(self):
        from clockedin import db
        sel = self._selected()
        if len(sel) > 1 and not self.table.selectedIndexes() and QMessageBox.question(
                self, self.windowTitle(), self.tr('Delete all {n} times?').format(n=len(sel))) != QMessageBox.Yes:
            return
        for r in sel:
            db.delete_segment(self.conn, r['id'])
        self.reload()

    def edit_selected(self):
        from clockedin.rules import Calendar, load_schedule
        from clockedin.ui.dialogs import SegmentDialog
        schedule, cal = load_schedule(self.conn), Calendar.from_settings(self.conn)
        for r in self._selected():  # one after the other; Cancel stops
            if not SegmentDialog(self.conn, schedule, cal, dt.date.fromisoformat(r['date']), r, parent=self).exec():
                break
            bg.accept_autofill(self.conn, [r['id']])  # corrected by the user: confirmed
        self.reload()


class Controller(QObject):
    """Owns the tray, the timers and the quit/shutdown flow around the main window."""
    position_found = Signal(object)  # ((lat, lon) or LocationUnavailable, ids checked), from a worker thread
    toast_activated = Signal(str)  # argument of a clicked toast or toast button, emitted from a WinRT thread

    def __init__(self, app, conn, window, autostart_launch: bool = False, manage_autostart: bool = True,
                 clock=dt.datetime.now, position=location.current_position):
        super().__init__()
        self.app, self.conn, self.win, self.clock, self.position = app, conn, window, clock, position
        self.geo_busy = False
        self.geo_last: dt.datetime | None = None  # last location check
        self.geo_failed: set = set()  # hours whose clock-in check failed: the periodic check retries them
        self.geo_errors: set = set()  # (day, error) already notified
        self.left_asked = None  # the running interval already asked about ('left the office?', 'out for lunch?')
        self.back_asked: dt.date | None = None  # 'back from lunch?' asked (once a day: one lunch break a day)
        self.trip_asked: dt.date | None = None  # 'business trip today?' asked
        self.geo_recheck: dt.datetime | None = None  # check again then (a first reading away, or an imprecise one)
        self.position_found.connect(self._position_done)
        self.manage_autostart = manage_autostart
        self.reminders = bg.Reminders.from_settings(conn)
        self.pending: str | None = None  # kind of the last notification ...
        self.on_click = None  # ... and what clicking its balloon does
        self.buttons: list = []  # ... and its buttons' actions (toasts)
        self.serial = 0  # number of the last notification: clicks on an older one are ignored
        self.toaster = None
        if app.platformName() == 'windows':
            try:
                from clockedin.app import data_dir
                from clockedin.ui import toasts
                icon = data_dir() / 'notification-icon.png'
                icon.parent.mkdir(parents=True, exist_ok=True)
                draw_icon(256).save(str(icon))
                self.toaster = toasts.Toaster(str(icon), self.toast_activated.emit)
            except Exception:  # Windows without toasts or the WinRT packages: tray balloons, without buttons
                self.toaster = None
        self.toast_activated.connect(self._toast_activated)
        self.audit_seen = None  # last data change checked for sent timesheets
        app.setQuitOnLastWindowClosed(False)
        window.setWindowIcon(app_icon())
        window.quit_handler = self.quit
        window.settings_changed.connect(self.apply_settings)
        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip('cLockedIn')
        menu = QMenu()
        self.actions = {}
        for key, text, slot in (('open', self.tr('Open'), self.show_window),
                                ('extra', self.tr('Add extra hours…'), lambda: self._add_extra()), (None, None, None),
                                ('arrival', self.tr('Clock in'), lambda: self.punch('arrival')),
                                ('departure', self.tr('Clock out'), lambda: self.punch('departure')),
                                ('lunch', self.tr('Start lunch break'), lambda: self.toggle_lunch()), (None, None, None),
                                ('quit', self.tr('Quit'), self.quit)):
            if key is None:
                menu.addSeparator()
                continue
            a = QAction(text, menu)
            a.triggered.connect(slot)
            menu.addAction(a)
            self.actions[key] = a
        menu.aboutToShow.connect(self._update_menu)
        self.snooze_menu = QMenu(self.tr('Snooze notifications'), menu)
        for text, length in ((self.tr('For 1 hour'), 1), (self.tr('For 2 hours'), 2), (self.tr('For 4 hours'), 4),
                             (self.tr('For today'), 'day'), (self.tr('For this week'), 'week')):
            self.snooze_menu.addAction(text, lambda n=length: self.snooze(self._snooze_end(n)))
        self.snooze_menu.addSeparator()
        self.actions['resume'] = self.snooze_menu.addAction(self.tr('Resume notifications'), lambda: self.snooze(None))
        menu.insertMenu(self.actions['quit'], self.snooze_menu)
        menu.insertSeparator(self.actions['quit'])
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
        if sys.platform == 'win32':
            self.watcher = SessionWatcher(window, self.on_active)
            app.installNativeEventFilter(self.watcher)
        self.timer = QTimer(self, interval=30_000, timeout=self.tick)
        self.missing_timer = QTimer(self, timeout=lambda: self.check_missing(popup=False))
        self.startup(autostart_launch)
        window.model.changed.connect(self.locate)  # a clock-in from the window (typed, autofill, day panel)

    # --- startup -----------------------------------------------------------------------------------------
    def startup(self, autostart_launch: bool):
        now = self.clock()
        bg.log(self.conn, 'launch', {'autostart': autostart_launch}, at=now)
        bg.forget_positions(self.conn, now.date())
        self.apply_settings()
        self.ctx = self._ctx()
        if get_setting(self.conn, 'autofill.enabled'):
            bg.autofill_arrival(self.conn, now.date(), bg.first_active_time(self.conn, now.date()), *self.ctx)
        if bg.pending_autofill(self.conn):
            if get_setting(self.conn, 'autofill.review'):
                ReviewDialog(self.conn, self.win).exec()
            else:
                bg.accept_autofill(self.conn)
        self.win.go_today()
        self.timer.start()
        self.missing_timer.start()
        self.locate()
        if get_setting(self.conn, 'reminders.missing_at_start'):
            self.check_missing(popup=True)
        self.tick()
        self._active(now)  # started after clocking out: working again?

    def _ctx(self):
        from clockedin.rules import Calendar, load_schedule
        return load_schedule(self.conn), Calendar.from_settings(self.conn)

    def apply_settings(self):
        fired, not_today = self.reminders.fired, self.reminders.not_today
        self.reminders = bg.Reminders.from_settings(self.conn)
        self.reminders.fired, self.reminders.not_today = fired, not_today
        self.ctx = self._ctx()
        self.missing_timer.setInterval(max(1, get_setting(self.conn, 'reminders.missing_every_min')) * 60_000)
        if self.manage_autostart:
            try:
                autostart.set_enabled(bool(get_setting(self.conn, 'autostart')))
            except OSError as e:
                self.win.show_error(self.tr('Could not change the Windows startup setting: ') + tr_error(e))

    # --- notifications -------------------------------------------------------------------------------------
    def show(self, kind: str, text: str, on_click=None, error: bool = False, direct: bool = False, buttons=()):
        """A notification: a Windows toast with `buttons` [(label, action)], else a tray balloon. Clicking it runs
        `on_click`. With neither (no tray), `direct` ones run at once."""
        self.pending, self.on_click, self.buttons = kind, on_click, [action for _, action in buttons]
        self.serial += 1
        shown = False
        if self.toaster:
            try:
                self.toaster.show(text, f'{self.serial}:body', [(label, f'{self.serial}:{i}')
                                                                for i, (label, _) in enumerate(buttons)])
                shown = True
            except Exception:
                self.toaster = None
        if not shown and self.tray.isVisible():
            icon = QSystemTrayIcon.Warning if error else app_icon()
            self.tray.showMessage('cLockedIn', text, icon, 30_000 if on_click else 8000)
        elif not shown and direct and on_click:
            self._message_clicked()
        if on_click:
            bg.log(self.conn, 'notification', {'kind': kind}, at=self.clock())

    def _toast_activated(self, argument: str):
        serial, _, what = argument.partition(':')
        if serial != str(self.serial):
            return  # an older notification
        if what == 'body':
            return self._message_clicked()
        if not what.isdigit() or int(what) >= len(self.buttons):
            return
        action = self.buttons[int(what)]
        self.pending, self.on_click, self.buttons = None, None, []
        action()

    def _later(self):
        return self.tr('Snooze 1 h'), lambda: self.snooze(self._snooze_end(1))

    def _not_today(self):
        self.reminders.not_today = self.clock().date()
        self.tell(self.tr('No more reminders today.'))

    def tell(self, text: str, error: bool = False):
        """A notification that only reports what happened: clicking it opens nothing."""
        self.show('info', text, error=error)

    def _message_clicked(self):
        on_click, self.pending, self.on_click = self.on_click, None, None
        if on_click:
            on_click()

    def _notifying(self, key: str | None = None) -> bool:
        return bool(get_setting(self.conn, 'reminders.enabled') and (key is None or get_setting(self.conn, key))
                    and self.snoozed_until() is None)

    # --- snooze ------------------------------------------------------------------------------------------------
    def snoozed_until(self) -> dt.datetime | None:
        """Notifications are quiet until then (kept across restarts); what falls due meanwhile comes after."""
        value = get_setting(self.conn, 'reminders.snoozed_until')
        until = dt.datetime.fromisoformat(value) if value else None
        return until if until and until > self.clock() else None

    def _snooze_end(self, length) -> dt.datetime:
        now = self.clock().replace(second=0, microsecond=0)
        if length == 'day':
            return dt.datetime.combine(now.date() + dt.timedelta(days=1), dt.time())
        if length == 'week':
            return dt.datetime.combine(now.date() + dt.timedelta(days=7 - now.weekday()), dt.time())
        return now + dt.timedelta(hours=length)

    def _when(self, at: dt.datetime) -> str:
        fm = formats(self.conn)
        time = fm.t(at.hour * 60 + at.minute)
        return time if at.date() == self.clock().date() else f'{weekday(at.date())} {fm.d(at.date())} {time}'

    def snooze(self, until: dt.datetime | None):
        """Quiet notifications until `until`; None = back on now."""
        set_setting(self.conn, 'reminders.snoozed_until', until and until.isoformat(timespec='minutes'))
        self.refresh_icon()
        self.tell(self.tr('Notifications snoozed until {when}.').format(when=self._when(until)) if until else
                  self.tr('Notifications are back on.'))

    # --- reminders -----------------------------------------------------------------------------------------
    def tick(self):
        self.refresh_icon()  # the day may have changed from the window too
        self.locate()
        if not self._notifying():
            return
        now = self.clock()
        st = bg.day_status(self.conn, now.date(), *self.ctx)
        kind = self.reminders.due(now, st)
        if kind:
            self.remind(kind)
        self.check_months(now, st)
        self.check_day(now, st)

    def check_day(self, now: dt.datetime, st):
        """Once a day: proposals waiting for review, a long day, too little rest since the last clock-out."""
        from clockedin.model import fmt_hours
        day, fired = now.date(), self.reminders.fired
        if self._notifying('reminders.proposals') and ('proposals', day) not in fired:
            fired.add(('proposals', day))
            n = bg.proposals_count(self.conn)
            if n:
                text = self.tr('1 proposal to review') if n == 1 else self.tr('{n} proposals to review').format(n=n)
                return self.show('proposals', text, self._review, buttons=[(self.tr('Review'), self._review)])
        limit = get_setting(self.conn, 'reminders.long_day_hours') * 60
        if self._notifying('reminders.long_day') and ('long_day', day) not in fired \
                and bg.worked_minutes(self.conn, now) >= limit:
            fired.add(('long_day', day))
            return self.show('long_day', self.tr("You've worked {hours} h today. Time for a break?").format(
                hours=fmt_hours(limit)))
        if self._notifying('reminders.short_rest') and ('short_rest', day) not in fired and st.has_arrival:
            fired.add(('short_rest', day))
            rest, least = bg.rest_before(self.conn, day), get_setting(self.conn, 'reminders.rest_hours') * 60
            if rest is not None and rest < least:
                self.show('short_rest', self.tr('Only {rest} h of rest since your last clock-out (at least {least} h '
                                                'is the rule).').format(rest=fmt_hours(rest), least=fmt_hours(least)))

    def _review(self):
        self.show_window()
        self.win.review()

    def remind(self, kind: str):
        now = self.clock()
        day, fm = now.date(), formats(self.conn)
        if kind == 'arrival':
            at = bg.first_active_time(self.conn, day) or self._now()[1]
            text = (self.tr('Good morning! Clock in at {time}?') if now.hour < 12 else
                    self.tr("You haven't clocked in yet. Clock in at {time}?"))
            self.show(kind, text.format(time=fm.t(at)), lambda: self.quick_entry('arrival'), direct=True,
                      buttons=[(self.tr('Clock in at {time}').format(time=fm.t(at)), lambda: self.punch('arrival', at)),
                               (self.tr('Not today'), self._not_today), self._later()])
        elif kind == 'departure':
            at = bg.departure_time(self.conn, now)
            clock_out = [(self.tr('Clock out at {time}').format(time=fm.t(at)), lambda: self.punch('departure', at))] \
                if bg.day_status(self.conn, day, *self.ctx).has_arrival else []  # else its window asks for both
            self.show(kind, self.tr('Clock out at {time}?').format(time=fm.t(at)), lambda: self.quick_entry('departure'),
                      direct=True, buttons=clock_out + [(self.tr('Not today'), self._not_today), self._later()])
        elif kind in ('lunch', 'back'):
            since = hhmm(bg.day_status(self.conn, day, *self.ctx).lunch_from or 0)
            at = bg.first_active_time(self.conn, day, after=since) or self._now()[1]
            text = (self.tr('Still at lunch? Click to end the break at {time}.') if kind == 'lunch' else
                    self.tr('Welcome back! End the lunch break at {time}?'))
            self.show(kind, text.format(time=fm.t(at)), lambda: self.toggle_lunch(at),
                      buttons=[(self.tr('End the break at {time}').format(time=fm.t(at)), lambda: self.toggle_lunch(at))]
                      + ([self._later()] if kind == 'lunch' else []))
        elif kind == 'extra':
            at = self._now()[1]
            self.show(kind, self.tr('Working again? Add extra hours from {time}.').format(time=fm.t(at)),
                      lambda: self._add_extra(at), buttons=[(self.tr('Add extra hours'), lambda: self._add_extra(at))])

    def on_active(self, how: str):
        """Windows was signed in to, unlocked or woken up: the computer is in use again."""
        now = self.clock()
        bg.log(self.conn, 'active', {'how': how}, at=now)
        if get_setting(self.conn, 'autofill.enabled') and bg.autofill_arrival(
                self.conn, now.date(), bg.first_active_time(self.conn, now.date()), *self.ctx):
            self.win.model.reload()
        self.locate()
        self._active(now)

    def _active(self, now: dt.datetime):
        if self._notifying():
            kind = self.reminders.on_active(now, bg.day_status(self.conn, now.date(), *self.ctx))
            if kind:
                self.remind(kind)

    def check_months(self, now: dt.datetime, st):
        """Month end: generate the timesheets; then send them; and say so if a sent one no longer matches."""
        from clockedin.ui.home import month_name
        day, m = now.date(), now.hour * 60 + now.minute
        fired = self.reminders.fired
        if (self._notifying('reminders.month_end') and ('month_end', day) not in fired and st.workday
                and (st.departure is not None or m >= st.end) and bg.last_workday_of_month(self.conn, day, *self.ctx)):
            fired.add(('month_end', day))
            return self.show('month_end', self.tr('{month} ends today. Generate the timesheets?').format(
                month=month_name(day.month)), lambda: self._generate(day.year, day.month),
                buttons=[(self.tr('Generate'), lambda: self._generate(day.year, day.month))])
        if (self._notifying('reminders.unsent') and ('unsent', day) not in fired
                and day.day <= get_setting(self.conn, 'reminders.unsent_until_day') and st.start is not None
                and m >= st.start):
            fired.add(('unsent', day))
            month = bg.unsent_month(self.conn, day)
            if month:
                return self.show('unsent', self.tr('{month} timesheets not sent yet.').format(
                    month=month_name(month[1])), self._open_archive,
                    buttons=[(self.tr('Open the archive'), self._open_archive)])
        changed = self.conn.execute('SELECT max(id) FROM audit').fetchone()[0]
        if self._notifying('reminders.changed_sent') and changed != self.audit_seen:
            self.audit_seen = changed
            seen = set(get_setting(self.conn, 'reminders.changed_sent_seen'))
            docs = [d for d in bg.changed_after_sending(self.conn) if d['id'] not in seen]
            if docs:
                set_setting(self.conn, 'reminders.changed_sent_seen', sorted(seen | {d['id'] for d in docs}))
                y, mo = docs[0]['year'], docs[0]['month']
                self.show('changed_sent', self.tr('{month} {year} was already sent, but its times changed since. '
                                                  'Generate it again?').format(month=month_name(mo), year=y),
                          lambda: self._generate(y, mo),
                          buttons=[(self.tr('Generate again'), lambda: self._generate(y, mo))])

    def _generate(self, year: int, month: int):
        self.show_window()
        self.win.load(year, month)
        self.win.generate_all(year, month)

    def _open_archive(self):
        self.show_window()
        self.win.open_archive()

    def suggestion(self, kind: str) -> str:
        today = self.clock().date()
        if kind == 'arrival':
            return bg.first_active_time(self.conn, today) or self._now()[1]
        return bg.departure_time(self.conn, self.clock())

    def quick_entry(self, kind: str) -> str:
        today = self.clock().date()
        arrival = None
        if kind == 'departure':
            st = bg.day_status(self.conn, today, *self.ctx)
            if not st.has_arrival:
                arrival = bg.first_active_time(self.conn, today) or (st.start is not None and hhmm(st.start)) \
                    or self._now()[1]
        d = QuickEntryDialog(self.conn, today, kind, self.suggestion(kind), self.win, arrival=arrival)
        d.exec()
        if d.choice == 'not_today':
            self.reminders.not_today = today
        if d.choice in ('saved', 'absent'):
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
        until = self.snoozed_until()
        self.actions['resume'].setEnabled(until is not None)
        self.snooze_menu.setTitle(self.tr('Snoozed until {when}').format(when=self._when(until)) if until else
                                  self.tr('Snooze notifications'))
        self.refresh_icon()

    def refresh_icon(self):
        lunch = bg.at_lunch(self.conn, self.clock().date(), self.ctx[0])
        if lunch != self.lunch_shown:
            self.lunch_shown = lunch
            self.tray.setIcon(lunch_icon() if lunch else app_icon())
        until = self.snoozed_until()
        self.tray.setToolTip(' — '.join(['cLockedIn'] + ([self.tr('at lunch')] if lunch else []) + (
            [self.tr('notifications snoozed until {when}').format(when=self._when(until))] if until else [])))

    def _recorded(self, text: str):
        self.tell(text)
        self.win.model.reload()
        self.refresh_icon()

    def punch(self, kind: str, at: str | None = None):
        """Clock in / out now (or at `at`); a time already there is replaced only if confirmed."""
        day, now = self._now()
        at = at or now
        fm = formats(self.conn)
        main = de.day_segments(self.conn, day, self.ctx[0]).main
        old = (main[0]['start'] if kind == 'arrival' else main[-1]['end']) if main else None
        if old:
            text = (self.tr('You already clocked in at {old}. Replace it with {new}?') if kind == 'arrival' else
                    self.tr('You already clocked out at {old}. Replace it with {new}?'))
            if QMessageBox.question(None, 'cLockedIn', text.format(old=fm.t(old), new=fm.t(at))) != QMessageBox.Yes:
                return
        try:
            (de.set_arrival if kind == 'arrival' else de.set_departure)(self.conn, day, at, self.ctx[0], day)
        except ValueError as e:
            return self.tell(tr_error(e), error=True)
        self._recorded((self.tr('Clocked in at {time}. Time to cLockIn.') if kind == 'arrival' else
                        self.tr('Clocked out at {time}.')).format(time=fm.t(at)))

    def toggle_lunch(self, at: str | None = None):
        """Start or end the lunch break now (or at `at`)."""
        day, now = self._now()
        at = at or now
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
            if self._notifying('reminders.missing'):
                show_days = lambda: self.check_missing(popup=True)  # noqa: E731
                self.show('missing', self.tr('{n} working days have missing times').format(n=len(missing)), show_days,
                          buttons=[(self.tr('Show the days'), show_days)])
            return
        d = MissingDialog(self.conn, missing, self.win)
        d.exec()
        if d.choice == 'open':
            first = missing[0][0]
            self.show_window()
            self.win.load(first.year, first.month, select=first)

    # --- location --------------------------------------------------------------------------------------------
    def locate(self):
        """Check the position if it is due (see background.location_due): at clock-in, then periodically while
        clocked in. Windows answers in a worker thread (it can take seconds); the result comes back as a signal."""
        if self.geo_busy:
            return
        now = self.clock()
        if bg.location_due(self.conn, now, self.ctx[0], self.geo_last, self.geo_failed, self.geo_recheck) is None:
            return
        self.geo_busy, self.geo_last, self.geo_recheck = True, now, None
        ids = {r['id'] for r in bg.to_locate(self.conn, now.date())}

        def work():
            try:
                result = self.position()
            except location.LocationUnavailable as e:
                result = e
            self.position_found.emit((result, ids))
        threading.Thread(target=work, daemon=True).start()

    def _position_done(self, found):
        result, ids = found
        self.geo_busy = False
        if isinstance(result, location.LocationUnavailable):
            self.geo_failed |= ids
            return self._location_error(tr_error(result))
        near = location.nearest(result.lat, result.lon, location.offices(self.conn))
        if near is None:
            return
        now = self.clock()
        homes, far = location.offices(self.conn, 'location.homes'), get_setting(self.conn, 'location.trip_km') * 1000
        trip = (bool(homes) and near[1] > far and bg.day_status(self.conn, now.date(), *self.ctx).workday
                and location.nearest(result.lat, result.lon, homes)[1] > far)
        what = bg.record_position(self.conn, now, near[1], result.accuracy, self.ctx[0], office=near[0], trip=trip)
        if what in ('away', 'unsure'):
            self.geo_recheck = now + bg.RECHECK
        if what == 'unsure':
            self.geo_failed |= ids  # retried by the recheck, not at every tick
            self._location_error(self.tr('too imprecise here to tell Office from Remote: trying again in a few '
                                         'minutes'))
        if what in ('located', 'arrived', 'trip'):
            self.win.model.reload()
        if what == 'trip':
            self._business_trip(now.date())
        if what == 'left':
            self._left_office()
        if what == 'lunch':
            self._out_for_lunch()
        if what == 'back':
            self._back_from_lunch(now)

    def _location_error(self, message: str):
        """A warning notification, once a day for each kind of error (the status bar shows every one)."""
        text = self.tr('Location check failed: ') + message
        self.win.show_error(text)
        key = (self.clock().date(), message)
        if key not in self.geo_errors:
            self.geo_errors.add(key)
            self.show('location_error', text, self._location_settings, error=True,
                      buttons=[(self.tr('Location settings'), self._location_settings)])

    def _location_settings(self):
        self.show_window()
        self.win.settings('location')

    def _left_office(self):
        """Clocked in at the office and away from it now: ask. Nothing changes until you answer."""
        day = self.clock().date()
        seg = bg.open_segment(self.conn, day)
        if seg is None or seg['id'] == self.left_asked or not self._notifying():
            return
        self.left_asked = seg['id']
        fm = formats(self.conn)
        seen = bg.last_near_time(self.conn, day) or self._now()[1]
        self.show('left_office', self.tr('You seem to have left the office (last seen there at {time}). '
                                         'Did you clock out?').format(time=fm.t(seen)),
                  lambda: self.quick_entry('departure'),
                  buttons=[(self.tr('Yes, I clocked out'), lambda: self.punch('departure', seen)),
                           (self.tr('No, still working'), self._still_working)])

    def _business_trip(self, day: dt.date):
        """Far from home and every office on a working day: a business trip? (asked once a day)"""
        if self.trip_asked == day or not self._notifying():
            return
        self.trip_asked = day

        def yes():
            bg.mark_trip(self.conn, day)
            self._recorded(self.tr('Today is a business trip.'))
        self.show('trip', self.tr('You are far from home and the office. A business trip today?'), yes,
                  buttons=[(self.tr('Yes, business trip'), yes), (self.tr('No, remote'), lambda: None)])

    def _out_for_lunch(self):
        """Away from the office around lunch, no break recorded: offer one from the last time seen there."""
        day = self.clock().date()
        seg = bg.open_segment(self.conn, day)
        if seg is None or seg['id'] == self.left_asked or not self._notifying():
            return
        self.left_asked = seg['id']
        seen = bg.last_near_time(self.conn, day) or self._now()[1]
        t = formats(self.conn).t(seen)
        self.show('lunch_out', self.tr('Out for lunch? Start the break at {time}.').format(time=t),
                  lambda: self.toggle_lunch(seen),
                  buttons=[(self.tr('Lunch break from {time}').format(time=t), lambda: self.toggle_lunch(seen)),
                           (self.tr('Yes, I clocked out'), lambda: self.punch('departure', seen)),
                           (self.tr('No, still working'), self._still_working)])

    def _back_from_lunch(self, now: dt.datetime):
        """At the office again during the break: offer to end it now (asked once a day)."""
        if self.back_asked == now.date() or not self._notifying():
            return
        self.back_asked = now.date()
        at = hhmm(now.hour * 60 + now.minute)
        t = formats(self.conn).t(at)
        self.show('back', self.tr('Welcome back! End the lunch break at {time}?').format(time=t),
                  lambda: self.toggle_lunch(at),
                  buttons=[(self.tr('End the break at {time}').format(time=t), lambda: self.toggle_lunch(at))])

    def _still_working(self):
        at = bg.still_working(self.conn, self.clock(), self.ctx[0])
        if at:
            self._recorded(self.tr('Still working: remote from {time}.').format(time=formats(self.conn).t(at)))

    # --- quit / shutdown -------------------------------------------------------------------------------------
    def show_window(self):
        self.win.show()
        self.win.setWindowState(self.win.windowState() & ~Qt.WindowMinimized)
        self.win.raise_()
        self.win.activateWindow()

    def _add_extra(self, start: str | None = None):
        self.show_window()
        self.win.add_extra(start)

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

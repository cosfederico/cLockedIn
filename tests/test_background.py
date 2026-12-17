import datetime as dt
import json
import os
import sys

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest  # noqa: E402

from clockedin import autostart  # noqa: E402
from clockedin import background as bg  # noqa: E402
from clockedin import db  # noqa: E402
from clockedin import day_edit as de  # noqa: E402
from clockedin.rules import Calendar, load_schedule  # noqa: E402
from test_build_docx import new_db  # noqa: E402

DAY = dt.date(2026, 6, 17)  # Wednesday


def at(h, m=0, day=DAY):
    return dt.datetime.combine(day, dt.time(h, m))


def status(**k):
    return bg.DayStatus(**{'workday': True, 'has_arrival': False, 'open': False, 'start': 540, 'end': 1080, **k})


def fired(r, st, start, end):
    return [(t, k) for t in range(start, end) if (k := r.due(at(t // 60, t % 60), st))]


def test_morning_reminders():
    st = status()
    got = fired(bg.Reminders(), st, 8 * 60 + 50, 19 * 60)
    assert [t for t, k in got if k == 'arrival'] == list(range(540, 1070, 10))  # every 10 min until 17:50 ...
    assert [t for t, k in got if k == 'departure'] == [1070, 1080, 1095, 1110, 1125]  # ... then the departure
    assert bg.Reminders().due(at(9, 40), st) == 'arrival'  # started late: one reminder, not a burst
    assert bg.Reminders().due(at(9, 40), status(has_arrival=True)) is None
    assert bg.Reminders().due(at(9, 0), status(workday=False)) is None
    no_departure = fired(bg.Reminders(departure=False), st, 9 * 60, 24 * 60)
    assert no_departure[-1] == (1430, 'arrival')  # the whole day
    assert fired(bg.Reminders(arrival=False, departure=False), st, 0, 24 * 60) == []


def test_evening_reminders():
    r = bg.Reminders()
    st = status(has_arrival=True, open=True)
    assert fired(r, st, 17 * 60 + 40, 19 * 60) == [(t, 'departure') for t in (1070, 1080, 1095, 1110, 1125)]
    r = bg.Reminders()
    r.not_today = DAY
    assert r.due(at(18), st) is None and r.due(at(10), status()) is None  # nothing more today
    assert bg.Reminders().due(at(18), status(has_arrival=True, open=False)) is None
    r = bg.Reminders(evening_lead=0, evening_repeat=30)
    assert [t for t, _ in fired(r, st, 17 * 60, 19 * 60 + 1)] == [1080, 1110, 1140]


@pytest.fixture
def ctx():
    conn = new_db()
    db.set_setting(conn, 'app.first_run', '2026-06-01')
    return conn, load_schedule(conn), Calendar('IT')


def test_missing_entries(ctx):
    conn, s, cal = ctx
    for d in range(1, 17):
        if dt.date(2026, 6, d).weekday() < 5 and d != 2:
            de.add_extra(conn, dt.date(2026, 6, d), '09:00', '18:00', 'office', '', False, DAY)
    conn.execute("DELETE FROM segment WHERE date IN ('2026-06-03', '2026-06-04', '2026-06-05')")
    de.set_arrival(conn, dt.date(2026, 6, 4), '09:00', s, DAY)
    de.set_absence(conn, dt.date(2026, 6, 5), dt.date(2026, 6, 5), 'permesso', s, cal)
    assert bg.missing_entries(conn, s, cal, DAY) == [(dt.date(2026, 6, 3), 'times'), (dt.date(2026, 6, 4), 'departure')]
    bg.leave_empty(conn, [dt.date(2026, 6, 3)])
    assert bg.missing_entries(conn, s, cal, DAY) == [(dt.date(2026, 6, 4), 'departure')]
    db.set_setting(conn, 'reminders.missing_include_empty', True)  # warn about them again
    assert len(bg.missing_entries(conn, s, cal, DAY)) == 2
    db.set_setting(conn, 'reminders.missing_include_empty', False)
    db.set_setting(conn, 'app.first_run', '2026-06-10')  # never before the first launch
    assert bg.missing_entries(conn, s, cal, DAY) == []


def test_live_autofill_and_review(ctx):
    conn, s, cal = ctx
    assert bg.autofill_arrival(conn, DAY, '08:57', s, cal)
    assert not bg.autofill_arrival(conn, DAY, '09:30', s, cal)  # only once
    assert bg.close_open(conn, DAY, '18:20', s, mark_autofill=True)
    rows = bg.pending_autofill(conn)
    assert [(r['start'], r['end'], r['source']) for r in rows] == [('08:57', '13:00', 'autofill'),
                                                                   ('14:00', '18:20', 'autofill')]
    bg.accept_autofill(conn, [rows[0]['id']])
    assert len(bg.pending_autofill(conn)) == 1
    bg.accept_autofill(conn)
    assert bg.pending_autofill(conn) == []
    assert conn.execute("SELECT count(*) FROM segment WHERE source = 'autofill'").fetchone()[0] == 2  # badge stays


def test_review_dialog_without_selection(ctx, monkeypatch):
    """Nothing selected: Edit goes through every autofilled time (Cancel stops), Delete asks first, then all."""
    from PySide6.QtWidgets import QApplication, QMessageBox
    import clockedin.ui.dialogs as dialogs
    import clockedin.ui.tray as tray
    QApplication.instance() or QApplication([])
    conn, s, cal = ctx
    bg.autofill_arrival(conn, DAY, '08:57', s, cal)
    bg.close_open(conn, DAY, '18:20', s, mark_autofill=True)
    r = tray.ReviewDialog(conn)
    opened, answers = [], [1, 0]
    monkeypatch.setattr(dialogs.SegmentDialog, 'exec', lambda self: opened.append(self.segment['start']) or answers.pop(0))
    r.edit_selected()
    assert opened == ['08:57', '14:00'] and [x['start'] for x in bg.pending_autofill(conn)] == ['14:00']
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: QMessageBox.Yes)
    bg.autofill_arrival(conn, DAY + dt.timedelta(days=1), '09:00', s, cal)
    r.reload()
    r.delete_selected()
    assert bg.pending_autofill(conn) == []


def test_shutdown(ctx):
    conn, s, _ = ctx
    de.set_arrival(conn, DAY, '09:00', s, DAY)
    db.set_setting(conn, 'autofill.departure_on_shutdown', False)
    bg.on_shutdown(conn, at(18, 40), s)  # switched off: only logged, the next launch reports the day
    assert bg.last_event_time(conn, 'shutdown', DAY) == '18:40'
    assert de.day_segments(conn, DAY, s).main[-1]['end'] is None
    db.set_setting(conn, 'autofill.departure_on_shutdown', True)  # the default, even with autofill off
    bg.on_shutdown(conn, at(18, 45), s)
    assert [r['end'] for r in de.day_segments(conn, DAY, s).main] == ['13:00', '18:45']
    assert len(bg.pending_autofill(conn)) == 2  # to check at the next start


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows registry')
def test_autostart_registry():
    import winreg
    key = r'Software\cLockedInTest\Run'
    try:
        autostart.set_enabled(True, key)
        assert autostart.is_enabled(key)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            assert winreg.QueryValueEx(k, autostart.NAME)[0].endswith('--autostart')
        autostart.set_enabled(False, key)
        autostart.set_enabled(False, key)  # already off: no error
        assert not autostart.is_enabled(key)
    finally:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r'Software\cLockedInTest')


# --- Qt controller -------------------------------------------------------------------------------------------

@pytest.fixture
def controller(monkeypatch, tmp_path):
    from PySide6.QtWidgets import QApplication
    import clockedin.ui.tray as tray
    import test_ui
    app = QApplication.instance() or QApplication([])
    for mod in test_ui.PATCHED_MODULES():
        monkeypatch.setattr(mod, 'today', lambda conn=None: DAY)
    conn = new_db(**{'app.first_run': DAY.isoformat(), 'archive.root': str(tmp_path)})
    clock = {'now': at(9, 5)}
    entries = []

    def fake_exec(self):  # the user types this time and presses Save
        entries.append(self.kind)
        self.time.set_value('18:30' if self.kind == 'departure' else '09:02')
        self.accept()
        return 1
    monkeypatch.setattr(tray.QuickEntryDialog, 'exec', fake_exec)
    monkeypatch.setattr(tray.MissingDialog, 'exec', lambda self: 0)
    from clockedin.ui.main_window import MainWindow
    win = MainWindow(conn)
    quits = []
    monkeypatch.setattr(app, 'quit', lambda: quits.append(1))
    c = tray.Controller(app, conn, win, manage_autostart=False, clock=lambda: clock['now'])
    yield c, conn, clock, entries, quits
    win.hide_on_close = False
    win.close()


def test_controller_reminder_and_quit(controller):
    c, conn, clock, entries, quits = controller
    assert entries == ['arrival']  # 09:05 at launch: the 09:00 reminder (no tray offscreen: entry opens directly)
    s = load_schedule(conn)
    assert [r['start'] for r in de.day_segments(conn, DAY, s).main] == ['09:02']
    clock['now'] = at(17, 50)
    c.tick()
    assert entries == ['arrival', 'departure']
    assert [r['end'] for r in de.day_segments(conn, DAY, s).main] == ['13:00', '18:30']
    c.quit()  # departure already set: no prompt
    assert entries == ['arrival', 'departure'] and quits == [1]
    assert bg.first_event_time(conn, 'exit', DAY) == '17:50'


def test_controller_departure_without_arrival(controller, monkeypatch):
    c, conn, clock, entries, quits = controller
    s = load_schedule(conn)
    conn.execute('DELETE FROM segment')  # the arrival was never recorded
    shown = []
    monkeypatch.setattr(c.tray, 'showMessage', lambda *a: shown.append(a[1]))
    monkeypatch.setattr(c.tray, 'isVisible', lambda: True)
    clock['now'] = at(17, 50)
    c.tick()
    assert c.pending == 'departure'
    c._message_clicked()  # the window asks for both; the arrival is prefilled with the first launch
    assert [(r['start'], r['end']) for r in de.day_segments(conn, DAY, s).main] == [('09:05', '13:00'),
                                                                                  ('14:00', '18:30')]
    db.set_setting(conn, 'app.first_run', '2026-06-01')  # past days with no times
    db.set_setting(conn, 'reminders.missing', False)  # the missing-days balloon obeys its switch ...
    shown.clear()
    c.check_missing(popup=False)
    assert shown == []
    db.set_setting(conn, 'reminders.missing', True)
    db.set_setting(conn, 'reminders.enabled', False)  # ... and the main reminders switch
    c.check_missing(popup=False)
    assert shown == []
    db.set_setting(conn, 'reminders.enabled', True)
    c.check_missing(popup=False)
    assert len(shown) == 1


def test_lunch_from_the_tray(ctx):
    conn, s, _ = ctx
    with pytest.raises(de.EditError):
        bg.start_lunch(conn, DAY, '12:30', s)  # no arrival yet
    de.set_arrival(conn, DAY, '09:00', s, DAY)
    assert not bg.at_lunch(conn, DAY, s)
    bg.start_lunch(conn, DAY, '12:30', s)
    assert bg.at_lunch(conn, DAY, s)
    assert not bg.at_lunch(conn, DAY + dt.timedelta(days=1), s)
    with pytest.raises(de.EditError):
        bg.start_lunch(conn, DAY, '12:40', s)  # already at lunch
    bg.finish_lunch(conn, DAY, '12:50', s)
    assert not bg.at_lunch(conn, DAY, s)
    with pytest.raises(de.EditError):
        bg.finish_lunch(conn, DAY, '13:00', s)
    de.set_departure(conn, DAY, '18:00', s, DAY)  # an early lunch is not doubled by the schedule's one
    assert [(r['start'], r['end']) for r in de.day_segments(conn, DAY, s).main] == [('09:00', '12:30'),
                                                                                  ('12:50', '18:00')]


def test_controller_tray_menu(controller, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    c, conn, clock, entries, quits = controller
    s = load_schedule(conn)
    shown = []
    monkeypatch.setattr(c.tray, 'showMessage', lambda *a: shown.append(a[1]))
    monkeypatch.setattr(c.tray, 'isVisible', lambda: True)
    answers = []
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: answers.pop(0))
    main = lambda: [(r['start'], r['end']) for r in de.day_segments(conn, DAY, s).main]  # noqa: E731
    clock['now'] = at(9, 20)
    answers.append(QMessageBox.No)  # 09:02 already there: keep it
    c.punch('arrival')
    assert main() == [('09:02', None)] and shown == []
    answers.append(QMessageBox.Yes)
    c.punch('arrival')
    assert main() == [('09:20', None)] and 'Time to cLockIn.' in shown[-1]
    clock['now'] = at(12, 45)
    c._update_menu()
    assert c.actions['lunch'].text() == 'Start lunch break' and not c.lunch_shown
    c.toggle_lunch()
    assert main() == [('09:20', '12:45')] and 'Enjoy your meal!' in shown[-1]
    c._update_menu()
    assert c.actions['lunch'].text() == 'Finish lunch break' and not c.actions['departure'].isEnabled()
    assert c.lunch_shown
    clock['now'] = at(13, 30)
    c.toggle_lunch()
    assert main() == [('09:20', '12:45'), ('13:30', None)] and 'Time to cLockIn again.' in shown[-1]
    assert not c.lunch_shown
    clock['now'] = at(18, 5)
    c.punch('departure')
    assert main() == [('09:20', '12:45'), ('13:30', '18:05')] and '18:05' in shown[-1]
    c.toggle_lunch()  # the day is closed: an error notification, nothing changes
    assert main() == [('09:20', '12:45'), ('13:30', '18:05')] and len(shown) == 5


def test_lunch_and_active_reminders():
    r = bg.Reminders()
    lunch = status(has_arrival=True, lunch_from=12 * 60 + 30, lunch_len=60)
    assert [t for t, _ in fired(r, lunch, 13 * 60, 14 * 60)] == [13 * 60 + 40, 13 * 60 + 55]  # 60 + 10 min, then 15
    assert bg.Reminders(overtime=0).due(at(13, 30), lunch) == 'lunch'
    assert bg.Reminders(lunch=False).due(at(14), lunch) is None
    r = bg.Reminders()
    assert r.on_active(at(7, 30), status()) is None  # too early for work
    assert r.on_active(at(8, 15), status()) == 'arrival'
    assert r.on_active(at(8, 20), status()) is None  # once a day
    assert bg.Reminders().on_active(at(13, 10), lunch) == 'back'
    closed = status(has_arrival=True, departure=18 * 60)
    assert bg.Reminders().on_active(at(18, 5), closed) is None  # just left
    assert bg.Reminders().on_active(at(18, 10), closed) == 'extra'
    assert bg.Reminders(extra=False).on_active(at(21), closed) is None
    assert bg.Reminders().on_active(at(21), status(workday=False, has_arrival=True, departure=1080)) is None


def test_day_status_and_first_activity(ctx):
    conn, s, cal = ctx
    bg.log(conn, 'active', {'how': 'unlock'}, at=at(8, 52))
    bg.log(conn, 'launch', at=at(8, 55))
    bg.log(conn, 'active', {'how': 'unlock'}, at=at(13, 32))
    assert bg.first_active_time(conn, DAY) == '08:52'
    assert bg.first_active_time(conn, DAY, after='12:45') == '13:32'
    de.set_arrival(conn, DAY, '09:00', s, DAY)
    bg.start_lunch(conn, DAY, '12:45', s)
    st = bg.day_status(conn, DAY, s, cal)
    assert (st.lunch_from, st.lunch_len, st.departure) == (765, 60, None)
    bg.finish_lunch(conn, DAY, '13:32', s)
    de.set_departure(conn, DAY, '18:10', s, DAY)
    st = bg.day_status(conn, DAY, s, cal)
    assert (st.lunch_from, st.departure, st.open) == (None, 1090, False)


def test_month_end_and_sending(ctx, tmp_path):
    from clockedin.archive import store
    conn, s, cal = ctx
    db.set_setting(conn, 'archive.root', str(tmp_path))
    assert bg.last_workday_of_month(conn, dt.date(2026, 6, 30), s, cal)  # Tuesday
    assert not bg.last_workday_of_month(conn, dt.date(2026, 6, 29), s, cal)
    assert bg.last_workday_of_month(conn, dt.date(2026, 7, 31), s, cal)  # Friday
    assert not bg.last_workday_of_month(conn, dt.date(2026, 5, 31), s, cal)  # Sunday
    de.set_absence(conn, dt.date(2026, 6, 30), dt.date(2026, 6, 30), 'ferie', s, cal)
    assert bg.last_workday_of_month(conn, dt.date(2026, 6, 29), s, cal)  # the 30th is a day off
    july = dt.date(2026, 7, 2)
    assert bg.unsent_month(conn, july) == (2026, 6)
    assert bg.unsent_month(conn, dt.date(2026, 6, 2)) is None  # May was before the first launch
    de.add_extra(conn, dt.date(2026, 6, 10), '09:00', '18:00', 'office', '', False, july)
    store.export(conn, 'reale', 2026, 6, now=july)
    doc = conn.execute("SELECT id FROM document WHERE month = 6").fetchone()['id']
    assert bg.unsent_month(conn, july) == (2026, 6)  # made, not sent
    store.set_status(conn, doc, 'inviato')
    assert bg.unsent_month(conn, july) is None
    assert bg.changed_after_sending(conn) == []
    de.add_extra(conn, dt.date(2026, 6, 11), '09:00', '18:00', 'office', '', False, july)
    assert [d['id'] for d in bg.changed_after_sending(conn)] == [doc]


def test_controller_working_again(controller, monkeypatch):
    c, conn, clock, entries, quits = controller
    shown = []
    monkeypatch.setattr(c.tray, 'showMessage', lambda *a: shown.append(a[1]))
    monkeypatch.setattr(c.tray, 'isVisible', lambda: True)
    extra = []
    monkeypatch.setattr(c.win, 'add_extra', lambda start=None: extra.append(start))
    clock['now'] = at(18, 0)
    c.punch('departure')
    clock['now'] = at(20, 30)
    c.on_active('unlock')
    assert c.pending == 'extra' and 'Working again?' in shown[-1]
    c._message_clicked()
    assert extra == ['20:30']
    assert bg.first_active_time(conn, DAY, after='18:00') == '20:30'


def test_quick_entry_absent(ctx):
    from PySide6.QtWidgets import QApplication
    import clockedin.ui.tray as tray
    QApplication.instance() or QApplication([])
    conn, s, cal = ctx
    d = tray.QuickEntryDialog(conn, DAY, 'arrival', '09:00')
    d.absent('malattia')
    assert d.choice == 'absent' and not bg.day_status(conn, DAY, s, cal).workday


def test_long_day_and_rest(ctx):
    conn, s, _ = ctx
    yesterday = DAY - dt.timedelta(days=1)
    de.add_extra(conn, yesterday, '09:00', '18:00', 'office', '', False, DAY)
    de.add_extra(conn, yesterday, '21:00', '23:30', 'online_meeting', '', False, DAY)
    de.set_arrival(conn, DAY, '08:00', s, DAY)
    assert bg.rest_before(conn, DAY) == 8 * 60 + 30  # 23:30 -> 08:00
    assert bg.rest_before(conn, yesterday) is None
    assert bg.worked_minutes(conn, at(18, 30)) == 10 * 60 + 30  # still open: counted until now
    de.set_departure(conn, DAY, '17:00', s, DAY)
    assert bg.worked_minutes(conn, at(20)) == 8 * 60  # the schedule's lunch break was taken


def test_controller_daily_checks(controller, monkeypatch):
    c, conn, clock, entries, quits = controller
    shown = []
    monkeypatch.setattr(c.tray, 'showMessage', lambda *a: shown.append(a[1]))
    monkeypatch.setattr(c.tray, 'isVisible', lambda: True)
    conn.execute("INSERT INTO segment (date, start, \"end\", activity, source, status) "
                 "VALUES ('2026-06-10', '20:00', '21:00', 'phone_call', 'calls', 'proposed')")
    c.reminders.fired.discard(('proposals', DAY))  # checked at launch, when there were none
    clock['now'] = at(10)
    c.check_day(clock['now'], bg.day_status(conn, DAY, *c.ctx))
    assert shown[-1] == '1 proposal to review' and c.pending == 'proposals'
    db.set_setting(conn, 'reminders.long_day_hours', 1)
    clock['now'] = at(10, 30)  # clocked in at 09:02
    c.check_day(clock['now'], bg.day_status(conn, DAY, *c.ctx))
    assert 'worked 1 h today' in shown[-1]
    c.check_day(clock['now'], bg.day_status(conn, DAY, *c.ctx))  # once a day
    assert len(shown) == 2


def test_controller_snooze(controller, monkeypatch):
    c, conn, clock, entries, quits = controller
    shown = []
    monkeypatch.setattr(c.tray, 'showMessage', lambda *a: shown.append(a[1]))
    monkeypatch.setattr(c.tray, 'isVisible', lambda: True)
    clock['now'] = at(16)
    assert c._snooze_end(2) == at(18)
    assert c._snooze_end('day') == at(0, 0, DAY + dt.timedelta(days=1))
    assert c._snooze_end('week') == at(0, 0, dt.date(2026, 6, 22))  # next Monday
    c.snooze(at(18, 30))
    assert 'snoozed until 18:30' in shown[-1] and c.snoozed_until() == at(18, 30)
    c._update_menu()
    assert c.actions['resume'].isEnabled() and '18:30' in c.snooze_menu.title()
    assert 'snoozed until 18:30' in c.tray.toolTip()
    clock['now'] = at(18)
    c.tick()  # the clock-out reminders are due: quiet
    assert len(shown) == 1
    clock['now'] = at(18, 30)  # snooze over: the latest one comes
    c.tick()
    assert c.pending == 'departure' and len(shown) == 2
    c.snooze(at(20))
    c.snooze(None)  # resumed early
    assert c.snoozed_until() is None and shown[-1] == 'Notifications are back on.'
    c._update_menu()
    assert not c.actions['resume'].isEnabled() and c.snooze_menu.title() == 'Snooze notifications'


def test_toast_xml():
    from clockedin.ui.toasts import Toaster
    xml = Toaster.xml('Lunch & "rest" <ok>', '3:body', [('Clock in at 08:57', '3:0'), ("Not today's", '3:1')])
    assert '<text>Lunch &amp; "rest" &lt;ok&gt;</text>' in xml and 'launch="3:body"' in xml and 'duration="long"' in xml
    assert '<action content="Clock in at 08:57" arguments="3:0"/>' in xml and 'content="Not today\'s"' in xml
    assert '<actions>' not in Toaster.xml('Done.', '4:body', []) and 'duration="short"' in Toaster.xml('x', 'b', [])


def test_controller_toast_buttons(controller, monkeypatch):
    c, conn, clock, entries, quits = controller
    s = load_schedule(conn)
    toasts = []

    class FakeToaster:
        def show(self, text, body, buttons):
            toasts.append((text, body, buttons))
    c.toaster = FakeToaster()
    conn.execute('DELETE FROM segment')
    c.reminders = bg.Reminders.from_settings(conn)
    bg.log(conn, 'active', {'how': 'unlock'}, at=at(8, 57))
    clock['now'] = at(9, 0)
    c.tick()
    text, body, buttons = toasts[-1]
    assert text == 'Good morning! Clock in at 08:57?'
    assert [label for label, _ in buttons] == ['Clock in at 08:57', 'Not today', 'Snooze 1 h']
    c._toast_activated(body.replace('body', '0') + 'x')  # not a valid argument of this one: ignored
    c._toast_activated(buttons[0][1])  # "Clock in at 08:57": recorded straight away, no window
    assert [r['start'] for r in de.day_segments(conn, DAY, s).main] == ['08:57']
    assert toasts[-1][0] == 'Clocked in at 08:57. Time to cLockIn.' and toasts[-1][2] == []
    c._toast_activated(buttons[2][1])  # a button of an older notification: ignored
    assert c.snoozed_until() is None
    clock['now'] = at(17, 50)
    c.tick()
    text, body, buttons = toasts[-1]
    assert [label for label, _ in buttons] == ['Clock out at 17:50', 'Not today', 'Snooze 1 h']
    c._toast_activated(buttons[2][1])
    assert c.snoozed_until() == at(18, 50)
    c.snooze(None)
    clock['now'] = at(18, 0)
    c.tick()
    c._toast_activated(toasts[-1][2][1][1])  # Not today
    assert c.reminders.not_today == DAY and toasts[-1][0] == 'No more reminders today.'
    c._toast_activated(toasts[-1][1])  # clicking the confirmation itself does nothing
    assert entries == ['arrival']


def test_lunch_icon():
    from PySide6.QtWidgets import QApplication
    from clockedin.ui.tray import lunch_icon
    QApplication.instance() or QApplication([])
    assert not lunch_icon().pixmap(32).isNull()


def test_distance():
    from clockedin.location import distance_m, nearest
    assert abs(distance_m(46.0, 9.0, 45.0, 9.0) - 111_195) < 50
    assert 990 < distance_m(45.009, 9.0, 45.0, 9.0) < 1010
    assert nearest(45.0, 9.0, []) is None
    from clockedin.location import verdict
    assert (verdict(400, 50, 500), verdict(900, 300, 500), verdict(600, 300, 500), verdict(100, 800, 500)) == \
        (True, False, None, None)
    name, metres = nearest(45.001, 9.0, [{'name': 'A', 'lat': 46.0, 'lon': 9.0}, {'name': 'B', 'lat': 45.0, 'lon': 9.0}])
    assert name == 'B' and 100 < metres < 120


def locate_on(conn):
    db.set_setting(conn, 'location.enabled', True)
    db.set_setting(conn, 'location.offices', [{'name': 'HQ', 'lat': 45.0, 'lon': 9.0}])


def seg_rows(conn, day=DAY):
    return [(r['start'], r['end'], r['activity'], r['place_source'])
            for r in conn.execute('SELECT * FROM segment WHERE date = ? ORDER BY start', (day.isoformat(),))]


def test_location_at_clock_in(ctx):
    conn, s, cal = ctx
    de.set_arrival(conn, DAY, '09:00', s, DAY)
    assert bg.location_due(conn, at(9), s, None, set()) is None  # location off
    locate_on(conn)
    assert bg.location_due(conn, at(9, 1), s, None, set()) == 'clock_in'
    seg = bg.open_segment(conn, DAY)
    assert bg.location_due(conn, at(9, 1), s, None, {seg['id']}) == 'periodic'  # failed: the periodic check retries
    assert bg.record_position(conn, at(9, 1), 4000) == 'located'
    assert seg_rows(conn) == [('09:00', None, 'remote', 'location')]
    payloads = [json.loads(r[0]) for r in conn.execute("SELECT payload FROM event_log WHERE kind = 'geo'")]
    assert payloads == [{'distance_m': 4000, 'accuracy_m': 0, 'near': False}]  # never coordinates
    assert bg.location_due(conn, at(12), s, at(9, 1), set()) is None  # remote day: no periodic checks ...
    db.set_setting(conn, 'location.remote_days', True)  # ... unless asked
    assert bg.location_due(conn, at(9, 20), s, at(9, 1), set()) is None  # every 30 min
    assert bg.location_due(conn, at(9, 31), s, at(9, 1), set()) == 'periodic'
    assert bg.record_position(conn, at(11), 100) == 'arrived'  # reached the office: Office from now on
    assert seg_rows(conn) == [('09:00', '11:00', 'remote', 'location'), ('11:00', None, 'office', 'location')]
    assert db.day_places(conn, DAY, DAY) == {DAY.isoformat(): ('Ibrido', True, None)}  # remote and office hours
    de.set_departure(conn, DAY, '18:00', s, DAY)
    assert bg.location_due(conn, at(18, 30), s, None, set()) is None  # clocked out


def test_location_follows_the_hours(ctx):
    conn, s, cal = ctx
    locate_on(conn)
    thu, fri, mon = DAY + dt.timedelta(days=1), DAY + dt.timedelta(days=2), DAY + dt.timedelta(days=5)
    de.set_arrival(conn, thu, '09:00', s, thu)
    bg.record_position(conn, at(9, 5, thu), 50)
    de.set_departure(conn, thu, '18:00', s, thu)  # the lunch split keeps the check
    assert seg_rows(conn, thu) == [('09:00', '13:00', 'office', 'location'), ('14:00', '18:00', 'office', 'location')]
    de.set_arrival(conn, fri, '09:00', s, fri)
    bg.start_lunch(conn, fri, '13:00', s)
    bg.record_position(conn, at(13, 0, fri), 50)
    bg.finish_lunch(conn, fri, '14:00', s)  # back from lunch: a clock-in, checked again
    assert bg.location_due(conn, at(14, 0, fri), s, at(13, 0, fri), set()) == 'clock_in'
    seg = bg.open_segment(conn, fri)
    de.edit_segment(conn, seg['id'], '14:00', None, 'remote', '', False)  # changed by hand: no check overrides it
    assert bg.to_locate(conn, fri) == []
    de.autofill(conn, [mon], s, mon)  # autofilling today: checked too
    assert len(bg.to_locate(conn, mon)) == 2
    assert bg.record_position(conn, at(10, 0, mon), 50) == 'located'
    assert {r[2:] for r in seg_rows(conn, mon)} == {('office', 'location')}


def test_left_the_office(ctx):
    conn, s, cal = ctx
    locate_on(conn)
    de.set_arrival(conn, DAY, '09:00', s, DAY)
    bg.record_position(conn, at(9, 5), 50)
    assert bg.location_due(conn, at(9, 20), s, at(9, 5), set()) is None
    assert bg.location_due(conn, at(9, 35), s, at(9, 5), set()) == 'periodic'
    assert bg.location_due(conn, at(18, 5), s, at(17, 56), set()) is None  # after the schedule end: every 10 min
    assert bg.location_due(conn, at(18, 6), s, at(17, 56), set()) == 'periodic'
    assert bg.location_due(conn, at(17, 35), s, at(17, 31), set()) is None
    assert bg.location_due(conn, at(17, 36), s, at(17, 31), set()) == 'periodic'  # every 5 min before the end
    assert bg.record_position(conn, at(17, 30), 30) is None  # still there
    assert bg.record_position(conn, at(17, 39), 600, 300) == 'unsure'  # can't tell: nothing changes
    assert bg.location_due(conn, at(17, 40), s, at(17, 39), set(), recheck=at(17, 41)) is None
    assert bg.location_due(conn, at(17, 41), s, at(17, 39), set(), recheck=at(17, 41)) == 'periodic'
    assert bg.record_position(conn, at(17, 40), 3000) == 'away'  # one reading can be off: checked again
    assert bg.record_position(conn, at(17, 42), 3000, 50) == 'left'
    assert seg_rows(conn)[-1] == ('09:00', None, 'office', 'location')  # nothing changes until you answer
    assert bg.still_working(conn, at(17, 45), s) == '17:30'  # remote since last seen at the office
    assert seg_rows(conn) == [('09:00', '17:30', 'office', 'location'), ('17:30', None, 'remote', 'location')]
    assert bg.departure_time(conn, at(19, 0)) == '19:00'
    db.set_setting(conn, 'autofill.departure_from_location', True)
    assert bg.departure_time(conn, at(19, 0)) == '17:30'
    thu = DAY + dt.timedelta(days=1)  # left after the schedule end: the overtime is remote
    de.set_arrival(conn, thu, '09:00', s, thu)
    bg.record_position(conn, at(9, 5, thu), 50)
    bg.record_position(conn, at(18, 20, thu), 40)
    assert bg.record_position(conn, at(18, 30, thu), 5000) == 'away'
    assert bg.record_position(conn, at(18, 32, thu), 5000) == 'left'
    assert bg.still_working(conn, at(18, 31, thu), s) == '18:00'
    assert seg_rows(conn, thu)[-1] == ('18:00', None, 'remote', 'location')
    days = {r[0][:10] for r in conn.execute("SELECT ts FROM event_log WHERE kind = 'geo'")}
    assert days == {thu.isoformat()}  # earlier days' readings are gone


def test_controller_locates(controller):
    from PySide6.QtWidgets import QApplication
    from clockedin.location import Fix, LocationUnavailable
    c, conn, clock, entries, quits = controller  # clocked in at 09:02 by the reminder at launch
    app = QApplication.instance()

    def wait():
        while c.geo_busy:
            app.processEvents()

    def denied():
        raise LocationUnavailable('location access is off')
    locate_on(conn)
    c.position = denied
    c.locate()
    wait()
    assert 'location access is off' in c.win.statusBar().currentMessage() and c.pending == 'location_error'
    c.locate()
    assert not c.geo_busy  # a failed clock-in check waits for the periodic one
    clock['now'] = at(9, 40)
    c.position = lambda: Fix(45.0003, 9.0, 20)
    c.locate()
    wait()
    assert seg_rows(conn) == [('09:02', None, 'office', 'location')]
    clock['now'] = at(10, 15)
    c.position = lambda: Fix(45.1, 9.0, 20)
    c.locate()
    wait()
    assert c.pending != 'left_office' and c.geo_recheck == at(10, 17)  # away once: checked again in 2 min
    clock['now'] = at(10, 17)
    c.locate()
    wait()
    assert c.pending == 'left_office' and bg.open_segment(conn, DAY) is not None  # asks; changes nothing yet
    c.buttons[0]()  # "Yes, I clocked out": at the last time seen at the office
    assert seg_rows(conn) == [('09:02', '09:40', 'office', 'location')]


def test_lunch_from_location(ctx):
    conn, s, cal = ctx
    locate_on(conn)
    de.set_arrival(conn, DAY, '09:00', s, DAY)
    bg.record_position(conn, at(9, 5), 50, schedule=s)
    assert bg.location_due(conn, at(12, 40), s, at(12, 36), set()) is None
    assert bg.location_due(conn, at(12, 41), s, at(12, 36), set()) == 'periodic'  # every 5 min around lunch
    assert bg.record_position(conn, at(12, 55), 40, schedule=s) is None
    assert bg.record_position(conn, at(13, 0), 900, schedule=s) == 'away'
    assert bg.record_position(conn, at(13, 2), 900, schedule=s) == 'lunch'  # not "did you clock out?"
    bg.start_lunch(conn, DAY, bg.last_near_time(conn, DAY), s)  # "Lunch break from 12:55"
    assert seg_rows(conn) == [('09:00', '12:55', 'office', 'location')]
    assert bg.location_due(conn, at(13, 10), s, at(13, 5), set()) == 'periodic'  # at lunch: back yet?
    assert bg.record_position(conn, at(13, 10), 900, schedule=s) is None
    assert bg.record_position(conn, at(13, 52), 30, schedule=s) == 'back'
    bg.finish_lunch(conn, DAY, '13:52', s)
    assert bg.location_due(conn, at(13, 53), s, at(13, 52), set()) == 'clock_in'  # the afternoon is checked too
    assert bg.record_position(conn, at(13, 53), 30, schedule=s) == 'located'
    assert bg.record_position(conn, at(17, 40), 900, schedule=s) == 'away'
    assert bg.record_position(conn, at(17, 42), 900, schedule=s) == 'left'  # after lunch: leaving


def test_office_name_and_business_trip(ctx):
    from clockedin.docs import build_docx as b
    conn, s, cal = ctx
    locate_on(conn)
    de.set_arrival(conn, DAY, '09:00', s, DAY)
    bg.record_position(conn, at(9, 5), 50, office='HQ')
    assert db.day_places(conn, DAY, DAY)[DAY.isoformat()].site == 'HQ'
    view = lambda d: next(v for v in b.load_month(conn, 2026, 6, s, cal, DAY) if v.date == d)  # noqa: E731
    assert view(DAY).place() == 'In sede'  # the name only if chosen
    db.set_setting(conn, 'location.show_site', True)
    assert view(DAY).place() == 'In sede · HQ'
    thu = DAY + dt.timedelta(days=1)
    de.set_arrival(conn, thu, '09:00', s, thu)
    assert bg.record_position(conn, at(9, 5, thu), 200_000, trip=True) == 'trip'  # remote until you say so
    assert seg_rows(conn, thu) == [('09:00', None, 'remote', 'location')]
    assert bg.mark_trip(conn, thu) == 1
    assert view(thu).place() == 'Trasferta'
    bg.start_lunch(conn, thu, '13:00', s)
    bg.finish_lunch(conn, thu, '14:00', s)  # the afternoon stays a business trip: nothing to check or ask
    assert bg.record_position(conn, at(14, 5, thu), 200_000, trip=True) is None  # it is a trip already
    assert [r[2] for r in seg_rows(conn, thu)] == ['trip', 'trip']

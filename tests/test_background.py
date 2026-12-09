import datetime as dt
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


def test_morning_reminders():
    r = bg.Reminders()
    st = status()
    fired = [t for t in range(8 * 60 + 50, 10 * 60 + 30) if r.due(at(t // 60, t % 60), st)]
    assert fired == [540, 555, 570, 585, 600]  # 09:00, 09:15, 09:30, 09:45, 10:00
    assert bg.Reminders().due(at(9, 40), st) == 'arrival'  # started late: one reminder, not a burst
    assert bg.Reminders().due(at(9, 40), status(has_arrival=True)) is None
    assert bg.Reminders().due(at(9, 0), status(workday=False)) is None


def test_evening_reminders():
    r = bg.Reminders()
    st = status(has_arrival=True, open=True)
    fired = [t for t in range(17 * 60 + 40, 19 * 60) if r.due(at(t // 60, t % 60), st)]
    assert fired == [1070, 1080, 1095, 1110, 1125]  # 17:50, 18:00, then every 15 min
    r = bg.Reminders()
    r.not_today = DAY
    assert r.due(at(18), st) is None
    assert bg.Reminders().due(at(18), status(has_arrival=True, open=False)) is None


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


def test_shutdown(ctx):
    conn, s, _ = ctx
    de.set_arrival(conn, DAY, '09:00', s, DAY)
    bg.on_shutdown(conn, at(18, 40), s)  # autofill off: only logged, the next launch reports the day
    assert bg.last_event_time(conn, 'shutdown', DAY) == '18:40'
    assert de.day_segments(conn, DAY, s).main[-1]['end'] is None
    db.set_setting(conn, 'autofill.enabled', True)
    bg.on_shutdown(conn, at(18, 45), s)
    assert [r['end'] for r in de.day_segments(conn, DAY, s).main] == ['13:00', '18:45']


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

import datetime as dt

import pytest

from clockedin import db
from clockedin.importers import legacy_import as li
from clockedin.importers.legacy_docx import LegacyRow, LegacySheet
from clockedin.rules import Calendar, load_schedule

STD = [('09:00', '13:00'), ('14:00', '18:00')]
CUT = dt.date(2026, 12, 9)


@pytest.fixture
def conn():
    c = db.connect()
    t = db.add_template(c, 'Standard')
    db.add_rule(c, t, range(5), STD, is_base=True)
    db.set_setting(c, 'schedule.active_template_id', t)
    return c


def row(d, intervals=(), ore=None, permessi=None, label=None, merged=False, luogo=None):
    return LegacyRow(dt.date.fromisoformat(d), list(intervals), ore, permessi, label, merged, luogo)


def prepare(conn, *sheets, cutoff=CUT):
    return li.prepare(list(sheets), load_schedule(conn), Calendar.from_settings(conn), cutoff)


def codes(p):
    return {(f.code, f.date and f.date.isoformat()) for f in p.flags}


def test_rules(conn):
    sheet = LegacySheet('m.docx', {}, [
        row('2026-03-02', STD, 480, luogo='In sede'),  # plain day
        row('2026-03-03', [('09:00', '13:00'), ('14:00', '17:00')], 480),  # times give 7 h, ORE 8
        row('2026-03-04', label='', merged=True),  # merged without text
        row('2026-03-05', STD, 0, 480),  # full-day permesso with times shown
        row('2026-03-06', label='FESTIVITÀ', merged=True),
        row('2026-03-09', label='Malattia', ore=0),
        row('2026-03-10', label='PERMESSI', merged=True),
        row('2026-03-11'),  # blank weekday
        row('2026-03-12', label='GITA', merged=True),
    ])
    p = prepare(conn, sheet)
    kinds = {d.date.day: d.kind for d in p.days}
    assert kinds == {2: 'workday', 3: 'workday', 4: 'absence', 5: 'permesso_full', 6: 'festivita', 9: 'malattia',
                     10: 'permesso_full', 11: 'workday', 12: 'absence'}
    assert codes(p) == {('times_vs_hours', '2026-03-03'), ('unlabelled_absence', '2026-03-04'),
                        ('permesso_with_times', '2026-03-05'), ('empty_workday', '2026-03-11'),
                        ('unknown_label', '2026-03-12')}
    days = {d.date.day: d for d in p.days}
    assert days[3].segments == [('09:00', '13:00'), ('14:00', '17:00')]  # times win
    assert next(f for f in p.flags if f.code == 'times_vs_hours').delta == -60
    assert days[5].segments == [] and days[5].permessi_min == 480
    assert days[10].permessi_min == 480  # PERMESSI label without hours = whole contract day


def test_future_days_and_save(conn):
    sheet = LegacySheet('d.docx', {}, [
        row('2026-12-07', STD, 480, luogo='In sede'),
        row('2026-12-08', label='FESTIVITÀ', merged=True),
        row('2026-12-09', STD, 480),  # today: planned values, not imported as work
        row('2026-12-10', STD, 480, luogo='Remoto'),
        row('2026-12-24', label='FERIE', merged=True),
    ])
    p = prepare(conn, sheet)
    li.save(conn, p, CUT)
    li.save(conn, p, CUT)  # re-import does not duplicate
    segs = conn.execute('SELECT date, activity FROM segment').fetchall()
    assert [tuple(s) for s in segs] == [('2026-12-07', 'office'), ('2026-12-07', 'office')]
    stored = {r['date']: r['kind'] for r in conn.execute('SELECT date, kind FROM day')}
    assert stored == {'2026-12-07': 'workday', '2026-12-08': 'festivita', '2026-12-24': 'ferie'}


def test_duplicate_month_keeps_most_complete(conn):
    thin = LegacySheet('a_old.docx', {}, [row('2026-04-01', STD, 480), row('2026-04-06')])
    full = LegacySheet('a_new.docx', {}, [row('2026-04-01', STD, 480, luogo='Remoto'),
                                          row('2026-04-06', label='FESTIVITÀ', merged=True)])
    p = prepare(conn, thin, full)
    assert p.files == ['a_new.docx']
    assert ('duplicate_month', '2026-04-01') in codes(p)
    assert len(p.days) == 2


def test_save_is_all_or_nothing(conn, monkeypatch):
    db.set_day(conn, dt.date(2026, 3, 2), 'workday', luogo='Remoto')
    db.add_segment(conn, dt.date(2026, 3, 2), '09:00', '13:00', 'remote', 'manual', now=CUT)
    p = prepare(conn, LegacySheet('m.docx', {}, [row('2026-03-02', STD, 480, luogo='In sede'),
                                                  row('2026-03-03', STD, 480)]))
    calls = 0
    real_add = db.add_segment

    def failing_add(*a, **k):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise OSError('disk full')
        return real_add(*a, **k)

    monkeypatch.setattr(db, 'add_segment', failing_add)
    with pytest.raises(OSError):
        li.save(conn, p, CUT)
    assert [tuple(r) for r in conn.execute('SELECT date, kind, luogo FROM day')] == [('2026-03-02', 'workday', 'Remoto')]
    assert [tuple(r) for r in conn.execute('SELECT date, source FROM segment')] == [('2026-03-02', 'manual')]


def test_invalid_time_is_flagged_not_fatal(conn):
    p = prepare(conn, LegacySheet('m.docx', {}, [row('2026-03-02', [('09:00', '13:00'), ('14:00', '25:00')], 480),
                                                  row('2026-03-03', STD, 480)]))
    assert ('invalid_time', '2026-03-02') in codes(p)
    li.save(conn, p, CUT)
    assert conn.execute('SELECT count(*) FROM segment').fetchone()[0] == 3


def test_import_replaces_autofilled_hours(conn):
    """The file is the real record: its times and absences replace autofilled hours; manual entries stay; importing
    again gives the same result."""
    from clockedin import day_edit as de
    from clockedin.rules import load_schedule
    s = load_schedule(conn)
    late, holiday, kept = dt.date(2026, 10, 5), dt.date(2026, 10, 6), dt.date(2026, 10, 7)
    de.autofill(conn, [late, holiday, kept], s, CUT)
    de.add_extra(conn, kept, '19:00', '20:00', 'remote', 'call', False, CUT)
    sheet = LegacySheet('d.docx', {}, [
        row('2026-10-05', [('09:23', '13:00'), ('14:00', '18:10')], 467, luogo='In sede'),
        row('2026-10-06', label='FERIE', merged=True),
        row('2026-10-07', [], None),  # nothing in the file for this day: what was there stays
    ])
    for _ in range(2):
        li.save(conn, prepare(conn, sheet), CUT)

    def segs(d):
        return [(r['start'], r['end'], r['source']) for r in conn.execute(
            'SELECT * FROM segment WHERE date = ? ORDER BY start', (d.isoformat(),))]
    assert segs(late) == [('09:23', '13:00', 'migration'), ('14:00', '18:10', 'migration')]
    assert segs(holiday) == []
    assert segs(kept) == [('09:00', '13:00', 'autofill'), ('14:00', '18:00', 'autofill'), ('19:00', '20:00', 'manual')]


def test_absence_replaces_autofilled_hours(conn):
    from clockedin import day_edit as de
    from clockedin.rules import Calendar, load_schedule
    s, cal = load_schedule(conn), Calendar.from_settings(conn)
    d = dt.date(2026, 10, 6)
    de.autofill(conn, [d], s, CUT)
    de.set_absence(conn, d, d, 'ferie', s, cal)
    assert not conn.execute("SELECT 1 FROM segment WHERE date = '2026-10-06'").fetchone()

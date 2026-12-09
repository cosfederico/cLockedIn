import datetime as dt

import pytest

from clockedin import day_edit as de
from clockedin import db
from clockedin.rules import Calendar, load_schedule
from test_build_docx import new_db

NOW = dt.date(2026, 6, 30)
D = dt.date(2026, 6, 10)  # Wednesday


@pytest.fixture
def ctx():
    conn = new_db()
    return conn, load_schedule(conn), Calendar('IT')


def segs(conn, date=D):
    return [(r['start'], r['end']) for r in conn.execute('SELECT * FROM segment WHERE date = ? ORDER BY start',
                                                         (date.isoformat(),))]


def test_arrival_then_departure_assumes_lunch(ctx):
    conn, s, _ = ctx
    de.set_arrival(conn, D, '9:05', s, NOW)
    assert segs(conn) == [('09:05', None)]
    de.set_departure(conn, D, '18:20', s, NOW)
    assert segs(conn) == [('09:05', '13:00'), ('14:00', '18:20')]
    de.set_departure(conn, D, '18:30', s, NOW)  # later correction only moves the end
    assert segs(conn)[-1] == ('14:00', '18:30')
    de.set_cell(conn, D, 'a_out', '', s, NOW)  # clearing the departure reopens the day
    assert segs(conn)[-1] == ('14:00', None)


def test_departure_before_lunch_and_errors(ctx):
    conn, s, _ = ctx
    with pytest.raises(de.EditError, match='arrival first'):
        de.set_departure(conn, D, '18:00', s, NOW)
    de.set_arrival(conn, D, '09:00', s, NOW)
    with pytest.raises(de.EditError, match='after the start'):
        de.set_departure(conn, D, '08:00', s, NOW)
    with pytest.raises(de.EditError, match='HH:MM'):
        de.set_departure(conn, D, 'dopo', s, NOW)
    de.set_departure(conn, D, '12:30', s, NOW)  # morning only: no lunch split
    assert segs(conn) == [('09:00', '12:30')]
    with pytest.raises(de.EditError, match='future'):
        de.set_arrival(conn, dt.date(2026, 7, 1), '09:00', s, NOW)


def test_lunch_helper(ctx):
    conn, s, _ = ctx
    de.set_arrival(conn, D, '09:00', s, NOW)
    de.set_departure(conn, D, '18:00', s, NOW)
    de.set_lunch(conn, D, '13:30', 30, s, NOW)
    assert segs(conn) == [('09:00', '13:30'), ('14:00', '18:00')]
    de.set_lunch(conn, D, None, 0, s, NOW)  # skipped
    assert segs(conn) == [('09:00', '18:00')]
    de.set_lunch(conn, D, '12:45', 45, s, NOW)
    assert segs(conn) == [('09:00', '12:45'), ('13:30', '18:00')]
    with pytest.raises(de.EditError):
        de.set_lunch(conn, D, '19:00', 30, s, NOW)
    assert segs(conn) == [('09:00', '12:45'), ('13:30', '18:00')]  # failed edit changed nothing


def test_cells(ctx):
    conn, s, _ = ctx
    de.set_cell(conn, D, 'm_in', '09:00', s, NOW)
    de.set_cell(conn, D, 'm_out', '13:10', s, NOW)  # open morning closed at lunch
    de.set_cell(conn, D, 'a_in', '14:00', s, NOW)  # back from lunch: new open interval
    de.set_cell(conn, D, 'a_out', '18:05', s, NOW)
    assert segs(conn) == [('09:00', '13:10'), ('14:00', '18:05')]
    de.set_cell(conn, D, 'a_in', '13:40', s, NOW)
    de.set_cell(conn, D, 'm_out', '13:00', s, NOW)
    assert segs(conn) == [('09:00', '13:00'), ('13:40', '18:05')]
    with pytest.raises(de.EditError):
        de.set_cell(conn, D, 'a_in', '12:00', s, NOW)
    with pytest.raises(de.EditError, match='Clear day'):
        de.set_cell(conn, D, 'm_in', '', s, NOW)
    # one interval through lunch: setting the afternoon start splits it
    d2 = dt.date(2026, 6, 11)
    de.add_extra(conn, d2, '09:00', '18:00', 'office', '', False, NOW)
    de.set_cell(conn, d2, 'a_in', '14:00', s, NOW)
    assert segs(conn, d2) == [('09:00', '13:00'), ('14:00', '18:00')]


def test_evening_segments_are_separate(ctx):
    conn, s, _ = ctx
    de.set_arrival(conn, D, '09:00', s, NOW)
    de.set_departure(conn, D, '18:00', s, NOW)
    de.add_extra(conn, D, '21:00', '22:30', 'remote', 'deploy', True, NOW)
    ds = de.day_segments(conn, D, s)
    assert [r['start'] for r in ds.main] == ['09:00', '14:00'] and [r['start'] for r in ds.evening] == ['21:00']
    assert de.extra_preview(conn, D, '22:30', '23:00', s, Calendar('IT')) == (90, 120)
    assert de.extra_preview(conn, D, '10:00', '11:00', s, Calendar('IT')) == (90, 90)  # already worked


def test_absences(ctx):
    conn, s, cal = ctx
    changed = de.set_absence(conn, dt.date(2026, 12, 23), dt.date(2026, 12, 29), 'ferie', s, cal)
    kinds = {r['date']: r['kind'] for r in conn.execute('SELECT * FROM day')}
    assert kinds == {'2026-12-23': 'ferie', '2026-12-24': 'ferie', '2026-12-25': 'festivita',
                     '2026-12-28': 'ferie', '2026-12-29': 'ferie'}  # weekend and Santo Stefano (Sat) skipped
    assert len(changed) == 5
    de.set_absence(conn, D, D, 'permesso', s, cal, minutes=120)
    de.set_luogo(conn, D, 'Remoto', s, cal)
    row = conn.execute('SELECT * FROM day WHERE date = ?', (D.isoformat(),)).fetchone()
    assert (row['kind'], row['permessi_min'], row['luogo']) == ('workday', 120, 'Remoto')
    de.set_absence(conn, D, D, 'permesso', s, cal)
    row = conn.execute('SELECT * FROM day WHERE date = ?', (D.isoformat(),)).fetchone()
    assert (row['kind'], row['permessi_min'], row['luogo']) == ('permesso_full', 480, 'Remoto')
    de.set_absence(conn, D, D, 'malattia', s, cal, sick_but_worked=True)
    row = conn.execute('SELECT * FROM day WHERE date = ?', (D.isoformat(),)).fetchone()
    assert (row['kind'], row['sick_but_worked']) == ('workday', 1)
    with pytest.raises(de.EditError):
        de.set_absence(conn, D, D, 'permesso', s, cal, minutes=600)
    de.clear_day(conn, D)
    assert conn.execute('SELECT count(*) FROM day WHERE date = ?', (D.isoformat(),)).fetchone()[0] == 0


def test_open_segments_do_not_count(ctx):
    conn, s, _ = ctx
    de.set_arrival(conn, D, '09:00', s, NOW)
    from clockedin.docs.report import month_row
    assert month_row(conn, 2026, 6, now=NOW).lavorate == 0
    db.add_segment(conn, D, '20:00', '21:00', 'remote', 'manual', now=NOW)
    assert month_row(conn, 2026, 6, now=NOW).lavorate == 60


def test_autofill_missing_days(ctx):
    conn, s, cal = ctx
    de.set_arrival(conn, D, '09:00', s, NOW)  # open day: not filled
    de.set_absence(conn, dt.date(2026, 6, 11), dt.date(2026, 6, 11), 'ferie', s, cal)
    de.set_absence(conn, dt.date(2026, 6, 12), dt.date(2026, 6, 12), 'permesso', s, cal, minutes=120)
    days = de.missing_days(conn, dt.date(2026, 6, 1), dt.date(2026, 7, 31), s, cal, NOW)
    assert dt.date(2026, 6, 2) not in days  # Festa della Repubblica
    assert {D, dt.date(2026, 6, 11), dt.date(2026, 6, 12), dt.date(2026, 6, 13)}.isdisjoint(days)
    assert days[0] == dt.date(2026, 6, 1) and days[-1] == dt.date(2026, 6, 29)  # stops before today
    assert de.autofill(conn, days, s, NOW) == 2 * len(days)
    assert segs(conn, dt.date(2026, 6, 1)) == [('09:00', '13:00'), ('14:00', '18:00')]
    assert de.missing_days(conn, dt.date(2026, 6, 1), dt.date(2026, 6, 30), s, cal, NOW) == []


def test_partial_leave_as_time_range(ctx):
    conn, s, cal = ctx
    de.set_absence(conn, D, D, 'permesso', s, cal, interval=('12:00', '15:00'))  # lunch 13-14 excluded
    assert conn.execute('SELECT permessi_min FROM day').fetchone()[0] == 120
    with pytest.raises(de.EditError, match='outside'):
        de.set_absence(conn, D, D, 'permesso', s, cal, interval=('19:00', '20:00'))
    with pytest.raises(de.EditError):
        de.set_absence(conn, D, D, 'ferie', s, cal, interval=('09:00', '10:00'))

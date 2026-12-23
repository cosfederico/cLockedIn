import datetime as dt

from clockedin import db
from clockedin.docs.report import month_row, to_markdown, year_report

STD = [('09:00', '13:00'), ('14:00', '18:00')]


def setup():
    conn = db.connect()
    t = db.add_template(conn, 'Standard')
    db.add_rule(conn, t, range(5), STD, is_base=True)
    db.set_setting(conn, 'schedule.active_template_id', t)
    db.set_setting(conn, 'holidays.country', None)
    return conn


def work(conn, d, segs, now, activity='office'):
    for s, e in segs:
        db.add_segment(conn, d, s, e, activity, 'manual', now=now)


def test_month_to_date_and_markdown():
    conn = setup()
    now = dt.date(2026, 6, 4)  # Thursday: counts Mon 1 .. Wed 3
    work(conn, dt.date(2026, 6, 1), STD, now)
    work(conn, dt.date(2026, 6, 2), [('09:00', '13:00'), ('14:00', '19:30')], now)
    work(conn, dt.date(2026, 6, 3), [('14:00', '18:00')], now, 'remote')
    db.add_segment(conn, dt.date(2026, 6, 2), '20:00', '21:00', 'remote', 'manual', now=now)  # office + remote: hybrid
    db.set_day(conn, dt.date(2026, 6, 3), 'workday', permessi_min=240)
    db.add_segment(conn, dt.date(2026, 6, 1), '20:00', '21:00', 'remote', 'agent:x', status='proposed', now=now)
    r = month_row(conn, 2026, 6, now=now)
    assert (r.contratto, r.lavorate, r.permessi, r.extra, r.netto) == (3 * 480, 1350, 240, 150, 150)
    assert r.to_date == dt.date(2026, 6, 3)
    assert (r.office_days, r.remote_days, r.hybrid_days) == (1, 1, 1)  # the proposed hours of the 1st don't count
    assert month_row(conn, 2026, 7, now=now) is None  # not started

    rows = year_report(conn, 2026, now=now)
    md = to_markdown(rows)
    assert md.splitlines()[0] == ('| Mese | Contratto | Lavorate | Permessi | Ferie | Extra | Netto | Giorni in sede | '
                                  'Giorni da remoto | Giorni ibridi | Giorni in trasferta |')
    assert '| Giugno (al 03/06) | 24 | 22:30 | 4 | 0 | +2:30 | +2:30 | 1 | 1 | 1 | 0 |' in md
    assert 'Media mensile: 1,0 giorni in sede, 1,0 da remoto, 1,0 ibridi, 0,0 in trasferta' in md
    assert '**Totale**' in md


def test_netto_differs_from_extra_is_explained():
    conn = setup()
    db.set_day(conn, dt.date(2026, 6, 6), 'weekend', permessi_min=60)  # permesso on a Saturday: data anomaly
    rows = year_report(conn, 2026, now=dt.date(2026, 6, 8))
    june = rows[5]
    assert june.netto - june.extra == 60
    assert 'Giugno: Netto' in to_markdown(rows)


def test_meal_vouchers():
    conn = setup()
    now = dt.date(2026, 6, 6)
    work(conn, dt.date(2026, 6, 1), STD, now)  # office, 8 h: yes
    work(conn, dt.date(2026, 6, 2), [('09:00', '13:00')], now)  # office, 4 h: too short
    work(conn, dt.date(2026, 6, 3), STD, now, 'remote')  # remote: no
    work(conn, dt.date(2026, 6, 4), [('09:00', '13:00')], now)  # hybrid, 8 h: yes
    work(conn, dt.date(2026, 6, 4), [('14:00', '18:00')], now, 'remote')
    work(conn, dt.date(2026, 6, 5), STD, now, 'trip')  # business trip: no
    assert month_row(conn, 2026, 6, now=now).vouchers is None  # not counted unless asked
    assert '| Buoni pasto |' not in to_markdown(year_report(conn, 2026, now=now))
    db.set_setting(conn, 'vouchers.enabled', True)
    assert month_row(conn, 2026, 6, now=now).vouchers == 2
    db.set_setting(conn, 'vouchers.office_only', False)
    assert month_row(conn, 2026, 6, now=now).vouchers == 4
    db.set_setting(conn, 'vouchers.min_hours', 0)
    assert month_row(conn, 2026, 6, now=now).vouchers == 5
    md = to_markdown(year_report(conn, 2026, now=now))
    assert md.splitlines()[0].endswith('| Buoni pasto |') and '| **5** |' in md


def test_ferie_days():
    conn = setup()
    now = dt.date(2026, 6, 4)
    work(conn, dt.date(2026, 6, 1), STD, now)
    db.set_day(conn, dt.date(2026, 6, 2), 'permesso_full', permessi_min=480)
    db.set_day(conn, dt.date(2026, 6, 3), 'ferie')
    db.set_day(conn, dt.date(2026, 6, 5), 'festivita')
    db.set_day(conn, dt.date(2026, 6, 6), 'ferie')  # a Saturday: no contract hours
    db.set_day(conn, dt.date(2026, 6, 30), 'ferie')  # booked: counted already, like on the sheets
    r = month_row(conn, 2026, 6, now=now)
    assert (r.contratto, r.permessi, r.ferie, r.netto, r.extra) == (960, 0, 3, 0, 0)
    assert year_report(conn, 2026, now=now)[-1].ferie == 3

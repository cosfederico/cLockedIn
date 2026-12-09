import datetime as dt

import pytest

from clockedin import db


def test_migrations_run_once(tmp_path):
    path = str(tmp_path / 'x.db')
    db.connect(path).close()
    conn = db.connect(path)
    assert conn.execute('PRAGMA user_version').fetchone()[0] == len(db.MIGRATIONS)


def test_settings_default_and_roundtrip():
    conn = db.connect()
    assert db.get_setting(conn, 'holidays.country') == 'IT'
    db.set_setting(conn, 'holidays.custom', [{'date': '12-07', 'label': 'Patrono'}])
    assert db.get_setting(conn, 'holidays.custom') == [{'date': '12-07', 'label': 'Patrono'}]


def test_segment_rules():
    conn = db.connect()
    now = dt.date(2026, 12, 9)
    db.add_segment(conn, now, '09:00', '13:00', 'office', 'manual', now=now)  # today: recorded live
    with pytest.raises(ValueError, match='future'):
        db.add_segment(conn, now + dt.timedelta(days=1), '09:00', '13:00', 'office', 'manual', now=now)
    with pytest.raises(ValueError):
        db.add_segment(conn, now, '9', '13:00', 'office', 'manual', now=now)


def test_day_and_rule_validation():
    conn = db.connect()
    with pytest.raises(ValueError):
        db.set_day(conn, dt.date(2026, 1, 1), 'holiday')
    t = db.add_template(conn, 'T')
    with pytest.raises(ValueError):
        db.add_rule(conn, t, [0], [('09:00', '13:00')], is_base=True, scope='real')
    with pytest.raises(ValueError):
        db.add_rule(conn, t, [7], [('09:00', '13:00')])

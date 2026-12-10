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
    db.add_segment(conn, now + dt.timedelta(days=1), '09:00', '13:00', 'office', 'manual', now=now)  # planned ahead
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


def test_transaction_rolls_back_and_nests():
    conn = db.connect()
    with pytest.raises(RuntimeError):
        with db.transaction(conn):
            db.set_day(conn, dt.date(2026, 1, 2), 'ferie')  # helper's own block joins the outer one
            raise RuntimeError
    assert conn.execute('SELECT count(*) FROM day').fetchone()[0] == 0
    db.set_day(conn, dt.date(2026, 1, 2), 'ferie')
    assert not conn.in_transaction  # standalone helper call commits


def test_failed_migration_leaves_db_unchanged(tmp_path, monkeypatch):
    path = str(tmp_path / 'x.db')
    db.connect(path).close()
    monkeypatch.setattr(db, 'MIGRATIONS', db.MIGRATIONS + ['CREATE TABLE extra (x); CREATE TABLE broken ('])
    with pytest.raises(Exception):
        db.connect(path)
    monkeypatch.undo()
    conn = db.connect(path)
    assert conn.execute('PRAGMA user_version').fetchone()[0] == len(db.MIGRATIONS)
    assert conn.execute("SELECT count(*) FROM sqlite_master WHERE name = 'extra'").fetchone()[0] == 0


def test_migration_renames_pure_documents(tmp_path):
    import sqlite3
    path = str(tmp_path / 'old.db')
    old = sqlite3.connect(path)
    for ddl in db.MIGRATIONS[:3]:  # a database from before the rename
        old.executescript(ddl)
    old.execute('PRAGMA user_version = 3')
    old.execute("INSERT INTO document (year, month, kind, format, path, sha256, version, status) "
                "VALUES (2026, 6, 'puro', 'docx', 'x.docx', 'h', 1, 'bozza')")
    old.execute("INSERT INTO settings VALUES ('doc.format.col_weights.pure', '[1, 2]')")
    old.commit()
    old.close()
    conn = db.connect(path)
    assert conn.execute('SELECT kind FROM document').fetchone()[0] == 'contratto'
    assert db.get_setting(conn, 'doc.format.col_weights.contract') == [1, 2]


def test_cleanup_migration_drops_autofill_on_absences(tmp_path):
    """Databases from before the fix lose autofilled hours left on whole-day absences, and nothing else."""
    path = str(tmp_path / 'old.db')
    conn = db.connect(path)
    conn.execute("INSERT INTO day (date, kind, sick_but_worked) VALUES ('2026-08-10', 'ferie', 0), "
                 "('2026-08-11', 'workday', 0)")
    for d in ('2026-08-10', '2026-08-11'):
        conn.execute("INSERT INTO segment (date, start, \"end\", activity, source, status) VALUES "
                     "(?, '09:00', '13:00', 'office', 'autofill', 'confirmed')", (d,))
    conn.execute(f'PRAGMA user_version = {len(db.MIGRATIONS) - 1}')  # as before the cleanup
    conn.commit()
    conn.close()
    conn = db.connect(path)
    assert [r[0] for r in conn.execute('SELECT date FROM segment')] == ['2026-08-11']
    assert conn.execute('PRAGMA user_version').fetchone()[0] == len(db.MIGRATIONS)

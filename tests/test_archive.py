import datetime as dt
import json

import pytest

from clockedin import db
from clockedin import day_edit as de
from clockedin.archive import history, index, store
from clockedin.rules import Calendar, load_schedule
from test_build_docx import new_db

NOW = dt.date(2026, 7, 15)
D = dt.date(2026, 7, 1)


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    for mod in (db, store, index):
        monkeypatch.setattr(mod, 'today', lambda conn=None: NOW)
    conn = new_db(**{'archive.root': str(tmp_path / 'A')})
    return conn, load_schedule(conn), Calendar('IT')


def segs(conn, date=D):
    return [(r['start'], r['end']) for r in conn.execute('SELECT * FROM segment WHERE date = ? ORDER BY start',
                                                         (date.isoformat(),))]


def test_audit_and_undo(ctx):
    conn, s, cal = ctx
    de.set_arrival(conn, D, '09:00', s, NOW)
    de.set_departure(conn, D, '18:00', s, NOW)  # closes the interval and adds the afternoon
    de.set_note(conn, D, 'from home', s, cal)
    assert segs(conn) == [('09:00', '13:00'), ('14:00', '18:00')]
    rows = history.history(conn)
    assert rows[0]['table_name'] == 'day' and rows[0]['origin'] == 'user'
    history.undo(conn, rows[0]['id'])  # the note
    assert conn.execute('SELECT count(*) FROM day').fetchone()[0] == 0
    insert = next(r for r in history.history(conn) if r['action'] == 'insert' and r['table_name'] == 'segment'
                  and json.loads(r['after'])['start'] == '14:00')
    history.undo(conn, insert['id'])
    assert segs(conn) == [('09:00', '13:00')]
    first = next(r for r in history.history(conn) if r['action'] == 'insert' and r['table_name'] == 'segment'
                 and json.loads(r['after'])['start'] == '09:00')
    with pytest.raises(history.UndoError, match='changed again'):
        history.undo(conn, first['id'])  # its end was changed later


def test_undo_whole_import_and_restore(ctx, tmp_path):
    conn, s, cal = ctx
    de.add_extra(conn, D, '09:00', '18:00', 'office', 'kept', False, NOW)
    with db.origin(conn, 'import'):
        for day in (2, 3):
            de.add_extra(conn, dt.date(2026, 7, day), '09:00', '18:00', 'office', '', False, NOW)
            de.set_note(conn, dt.date(2026, 7, day), 'imported', s, cal)
    batch = [r for r in history.history(conn) if r['origin'] == 'import']
    assert len(batch) == 4 and len({r['batch'] for r in batch}) == 1
    assert history.undo(conn, batch[-1]['id']) == 4  # any entry undoes the whole import
    assert conn.execute('SELECT count(*) FROM segment').fetchone()[0] == 1
    assert conn.execute('SELECT count(*) FROM day').fetchone()[0] == 0

    path = store.export(conn, 'reale', 2026, 7, now=NOW)
    doc = conn.execute('SELECT * FROM document').fetchone()
    assert not index.is_stale(conn, doc)
    de.clear_day(conn, D)
    assert index.is_stale(conn, doc)
    history.restore_month(conn, json.loads(doc['data_snapshot']), 2026, 7)
    assert segs(conn) == [('09:00', '18:00')] and not index.is_stale(conn, doc)
    restore_entry = next(r for r in history.history(conn) if r['origin'] == 'restore')
    history.undo(conn, restore_entry['id'])  # the restore itself can be undone
    assert segs(conn) == []

    v1 = path.read_bytes()
    de.add_extra(conn, D, '10:00', '12:00', 'office', '', False, NOW)
    store.export(conn, 'reale', 2026, 7, now=NOW)
    old = conn.execute("SELECT * FROM document WHERE status = 'superato'").fetchone()
    store.restore_file(conn, old['id'])
    assert path.read_bytes() == v1
    assert [r['version'] for r in conn.execute("SELECT version FROM document WHERE status != 'superato'")] == [3]

    store.set_status(conn, doc['id'], 'inviato', 'HR')
    assert conn.execute('SELECT sent_to FROM document WHERE id = ?', (doc['id'],)).fetchone()[0] == 'HR'
    with pytest.raises(ValueError):
        store.set_status(conn, doc['id'], 'lost')


def test_external_integrity_search(ctx, tmp_path):
    conn, s, cal = ctx
    old = tmp_path / 'old timesheet.pdf'
    old.write_bytes(b'%PDF old')
    target = store.add_external(conn, old, 2025, 11, sent=True)
    assert target.parent.name == 'Esterni' and target.read_bytes() == b'%PDF old'
    with pytest.raises(ValueError):
        store.add_external(conn, tmp_path / 'x.exe', 2025, 1)
    assert index.integrity(conn) == {'missing': [], 'changed': [], 'unregistered': []}
    target.write_bytes(b'tampered')
    (target.parent / 'stray.txt').write_text('x')
    r = index.integrity(conn)
    assert r['changed'] == [str(target)] and r['unregistered'][0].endswith('stray.txt')

    de.add_extra(conn, D, '21:00', '22:00', 'remote', 'deploy 50% done', False, NOW)
    conn.execute("INSERT INTO source_file (kind, path, sha256) VALUES ('teams', 'x', 'h')")
    conn.execute("INSERT INTO message (source_file_id, ts, author, text) VALUES (1, '2026-07-02T21:00:00', 'Bea', "
                 "'il DEPLOY è andato')")
    kinds = [(h.kind, h.date) for h in index.search(conn, 'deploy')]
    assert kinds == [('segment', D), ('message', dt.date(2026, 7, 2))]
    assert [h.kind for h in index.search(conn, '50%')] == ['segment']  # % is literal, not a wildcard
    assert [h.kind for h in index.search(conn, 'old timesheet')] == ['document']
    assert index.search(conn, '  ') == []


def test_period_queries(ctx):
    conn, s, cal = ctx
    de.add_extra(conn, D, '09:00', '19:00', 'office', '', False, NOW)  # no lunch + 1 h evening
    de.add_extra(conn, dt.date(2026, 7, 4), '10:00', '11:00', 'phone_call', 'sat', False, NOW)
    pieces = index.extra_pieces(conn, dt.date(2026, 6, 25), dt.date(2026, 7, 10))
    assert [(p.date.day, p.start, p.end, p.minutes) for p in pieces] == [
        (1, '13:00', '14:00', 60), (1, '18:00', '19:00', 60), (4, '10:00', '11:00', 60)]
    days = index.days(conn, dt.date(2026, 7, 1), dt.date(2026, 7, 5))
    assert [v.date.day for v in days] == [1, 2, 3, 4, 5]
    ov = index.overview(conn, 2026)
    assert len(ov) == 7 and ov[6].incomplete == 9  # 2-14 July working days without times


def test_archive_window(ctx, tmp_path, monkeypatch):
    import os
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication, QMainWindow
    import clockedin.ui.archive_view as av
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(av, 'today', lambda conn=None: NOW)
    conn, s, cal = ctx
    de.add_extra(conn, D, '09:00', '19:00', 'office', 'note here', False, NOW)
    store.export(conn, 'contratto', 2026, 7, now=NOW)

    class Main(QMainWindow):
        loaded, selected = [], []

        def load(self, y, m, select=None):
            self.loaded.append((y, m))

        def select_day(self, d):
            self.selected.append(d)

        def _after(self, ok):
            pass
    main = Main()
    w = av.ArchiveDialog(conn, main, 2026)
    assert w.ov.rowCount() == 7 and w.docs.rowCount() == 1 and w.docs.item(0, 8).text() == 'yes'
    assert w.x_table.rowCount() == 2 and '2' in w.x_total.text()
    assert w.h_table.rowCount() >= 1
    w._open_month(7)
    assert main.loaded == [(2026, 7)]
    sd = av.SearchDialog(conn, main)
    sd.query.setText('note here')
    sd.run()
    assert sd.table.rowCount() == 1
    sd.go(sd.table.model().index(0, 0))
    assert main.selected == [D]


def test_year_insights(ctx, monkeypatch):
    """The year dashboard: usual arrival and departure, longest day, extra time by activity (keys, not labels)."""
    monkeypatch.setattr(index, 'today', lambda conn=None: NOW)
    conn, s, cal = ctx
    de.add_extra(conn, D, '09:00', '19:00', 'office', '', False, NOW)
    de.add_extra(conn, D + dt.timedelta(days=1), '08:00', '17:00', 'phone_call', '', False, NOW)
    ins = index.year_insights(conn, D.year)
    assert ins.worked_days == 2 and ins.arrival == 8 * 60 + 30 and ins.departure == 18 * 60
    assert ins.longest_day == (D, 600)
    assert set(ins.extra_by_activity) <= {'office', 'phone_call'} and ins.extra_by_activity


def test_undo_and_restore_across_schema_changes(ctx):
    """History entries and snapshots from older versions name columns since removed (day.luogo) or lack new ones
    (segment.place_source): undo and restore use the columns both know."""
    conn, s, cal = ctx
    de.set_note(conn, D, 'x', s, cal)
    de.add_extra(conn, D, '20:00', '21:00', 'office', '', False, NOW)
    conn.execute("UPDATE audit SET after = json_set(after, '$.luogo', 'Remoto') WHERE table_name = 'day'")
    conn.execute("UPDATE audit SET after = json_remove(after, '$.place_source') WHERE table_name = 'segment'")
    for r in history.history(conn):
        history.undo(conn, r['id'])
    assert conn.execute('SELECT count(*) FROM day').fetchone()[0] == 0 and segs(conn) == []
    old = {'days': [{'date': D.isoformat(), 'kind': 'ferie', 'luogo': 'Remoto', 'luogo_source': 'manual',
                     'permessi_min': 0, 'note': None, 'sick_but_worked': 0}],
           'segments': [{'date': D.isoformat(), 'start': '20:00', 'end': '21:00', 'activity': 'remote', 'note': None,
                         'note_private': 0, 'source': 'manual', 'status': 'confirmed', 'evidence': None}]}
    history.restore_month(conn, old, 2026, 7)
    assert conn.execute('SELECT kind FROM day').fetchone()[0] == 'ferie' and segs(conn) == [('20:00', '21:00')]

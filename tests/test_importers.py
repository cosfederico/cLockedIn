import datetime as dt
import json

import pytest

from clockedin import db
from clockedin import day_edit as de
from clockedin.importers import calls, common, timeline
from clockedin.rules import Calendar, load_schedule
from test_build_docx import new_db

NOW = dt.date(2026, 6, 30)
WED, SAT = dt.date(2026, 6, 17), dt.date(2026, 6, 20)


@pytest.fixture
def ctx(tmp_path):
    conn = new_db(**{'archive.root': str(tmp_path / 'Archivio'), 'timezone': 'Europe/Berlin'})
    return conn, load_schedule(conn), Calendar('IT')


def write_calls(path, rows):
    """rows: (local datetime, seconds, name)."""
    from zoneinfo import ZoneInfo
    lines = ['name,duration,number,phone_account_id,call_type,formatted_number,sim_display_name,timestamp,'
             'cached_number_label,cached_number_type,cached_matched_number']
    for when, seconds, name in rows:
        ms = int(when.replace(tzinfo=ZoneInfo('Europe/Berlin')).timestamp() * 1000)
        lines.append(f'{name},{seconds},+3900,,CallType.incoming,,SIM,{ms},,,')
    path.write_text('\n'.join(lines), encoding='utf-8')
    return path


def at(day, h, m=0, s=0):
    return dt.datetime.combine(day, dt.time(h, m, s))


def hm(p):
    return f'{p.start // 60 % 24:02d}:{p.start % 60:02d}', f'{p.end // 60 % 24:02d}:{p.end % 60:02d}'


def test_call_rules(ctx, tmp_path):
    conn, s, cal = ctx
    f = write_calls(tmp_path / 'c.csv', [
        (at(WED, 10), 300, 'Anna'),  # in schedule: nothing
        (at(WED, 13, 10), 600, 'Bruno'),  # lunch gap: counts
        (at(dt.date(2026, 6, 18), 17, 55), 350, 'Carla'),  # 17:55:00-18:00:50: 50 s after 18:00 -> nothing
        (at(WED, 18, 0, 20), 120, 'Dario'),  # starts in the 18:00 minute: 18:00-18:02, extends the afternoon
        (at(WED, 21, 0), 100, 'Elio'),  # two calls 30 s apart: one block 21:00-21:03:40
        (at(WED, 21, 2, 10), 90, 'Elio'),
        (at(WED, 7, 30), 0, 'Missed'),  # duration 0: ignored
        (at(WED, 23, 50), 1200, 'Late'),  # crosses midnight: stays on its day, 23:50-00:10
        (at(SAT, 11, 11), 240, 'Weekend'),  # non-working day: all of it
    ])
    props, stats = calls.analyse(conn, f, s, cal)
    assert stats['calls'] == 8 and stats['blocks'] == 7
    assert [(p.date.day, *hm(p), p.note) for p in props] == [
        (17, '13:10', '13:20', 'Bruno'), (17, '18:00', '18:02', 'Dario'), (17, '21:00', '21:03', 'Elio'),
        (17, '23:50', '00:10', 'Late'), (20, '11:11', '11:15', 'Weekend')]
    assert props[2].evidence['calls'][1]['seconds'] == 90


def test_bad_call_file(ctx, tmp_path):
    conn, s, cal = ctx
    (tmp_path / 'x.csv').write_text('a,b\n1,2\n', encoding='utf-8')
    with pytest.raises(ValueError, match='not a call log'):
        calls.analyse(conn, tmp_path / 'x.csv', s, cal)


def test_proposals_review_and_reimport(ctx, tmp_path):
    conn, s, cal = ctx
    de.add_extra(conn, WED, '21:00', '21:02', 'remote', '', False, NOW)  # already recorded
    f = write_calls(tmp_path / 'c.csv', [(at(WED, 21, 0), 300, 'Elio'), (at(WED, 22, 0), 120, 'Fede')])
    props, _ = calls.analyse(conn, f, s, cal)
    src = common.register_source(conn, f, 'calls')
    assert common.register_source(conn, f, 'calls') == src  # same file: registered once
    run, n = common.save_proposals(conn, props, 'import:calls', 'calls', src, {}, NOW)
    assert n == 2
    assert [(r['start'], r['end'], r['status'], r['note_private']) for r in common.proposed(conn)] == [
        ('21:02', '21:05', 'proposed', 1), ('22:00', '22:02', 'proposed', 1)]  # only the new time
    ids = [r['id'] for r in common.proposed(conn)]
    common.review(conn, accept=[ids[0]], reject=[ids[1]])
    assert common.proposed(conn) == []
    run_row = conn.execute('SELECT * FROM import_run WHERE id = ?', (run,)).fetchone()
    assert (run_row['proposals'], run_row['accepted'], run_row['rejected']) == (2, 1, 1)
    _, again = common.save_proposals(conn, props, 'import:calls', 'calls', src, {}, NOW)
    assert again == 0  # accepted and rejected time is not proposed again
    from clockedin.docs.report import month_row
    assert month_row(conn, 2026, 6, now=NOW).lavorate == 5  # 21:00-21:05; the rejected call never counts


def timeline_file(path, visits):
    """visits: (start, end, lat, lon) local Berlin times."""
    segs = [{'startTime': a.isoformat() + '+02:00', 'endTime': b.isoformat() + '+02:00',
             'visit': {'topCandidate': {'placeLocation': {'latLng': f'{lat}°, {lon}°'}}}} for a, b, lat, lon in visits]
    segs.append({'startTime': '2026-06-17T08:00:00+02:00', 'endTime': '2026-06-17T08:30:00+02:00',
                 'activity': {'topCandidate': {'type': 'IN_TRAIN'}}})
    path.write_text(json.dumps({'semanticSegments': segs}), encoding='utf-8')
    return path


def test_timeline_rules(ctx, tmp_path):
    conn, s, cal = ctx
    db.set_setting(conn, 'location.offices', [{'name': 'Far away', 'lat': 40.0, 'lon': 12.0},
                                              {'name': 'HQ', 'lat': 45.0, 'lon': 9.0}])  # near any = office
    near, far = (45.0012, 9.0), (45.01, 9.0)  # ~130 m and ~1.1 km
    thu, fri = dt.date(2026, 6, 18), dt.date(2026, 6, 19)
    f = timeline_file(tmp_path / 't.json', [
        (at(WED, 8, 50), at(WED, 18, 12), *near),  # departure 18:12 -> 18:00-18:12
        (at(thu, 9), at(thu, 18, 9), *near),  # 18:09 -> under 10 min after the end: nothing
        (at(fri, 9), at(fri, 19), *far),  # not the office: remote day
        (at(SAT, 10), at(SAT, 12, 30), *near),  # weekend at the office: all of it
    ])
    props, places, stats = timeline.analyse(conn, f, s, cal)
    assert stats['visits'] == 4
    assert [(p.date.day, *hm(p)) for p in props] == [(17, '18:00', '18:12'), (20, '10:00', '12:30')]
    assert places == {WED: 'In sede', thu: 'In sede', fri: 'Remoto', SAT: 'In sede'}
    de.autofill(conn, [WED, thu, fri], s, NOW)  # guessed: office
    db.add_segment(conn, fri, '20:00', '21:00', 'office', 'manual', now=NOW)  # typed: kept
    seg = conn.execute('SELECT id FROM segment WHERE date = ? ORDER BY start', (thu.isoformat(),)).fetchone()
    de.edit_segment(conn, seg['id'], '09:00', '13:00', 'remote', '', False)  # changed by hand: kept
    assert timeline.apply_places(conn, places, NOW) == 1  # Fri; Wed and Thu were already office
    acts = {(r['date'], r['start']): r['activity'] for r in conn.execute('SELECT * FROM segment')}
    assert acts == {('2026-06-17', '09:00'): 'office', ('2026-06-17', '14:00'): 'office',
                    ('2026-06-18', '09:00'): 'remote', ('2026-06-18', '14:00'): 'office',
                    ('2026-06-19', '09:00'): 'remote', ('2026-06-19', '14:00'): 'remote',
                    ('2026-06-19', '20:00'): 'office'}


def test_timeline_needs_office_and_valid_file(ctx, tmp_path):
    conn, s, cal = ctx
    f = timeline_file(tmp_path / 't.json', [])
    with pytest.raises(ValueError, match='office'):
        timeline.analyse(conn, f, s, cal)
    db.set_setting(conn, 'location.offices', [{'name': 'HQ', 'lat': 45.0, 'lon': 9.0}])
    (tmp_path / 'bad.json').write_text('{"x": 1}', encoding='utf-8')
    with pytest.raises(ValueError, match='Timeline'):
        timeline.analyse(conn, tmp_path / 'bad.json', s, cal)


def test_import_dialog_and_review(ctx, tmp_path, monkeypatch):
    import os
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    import clockedin.ui.review as review
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(review, 'today', lambda conn=None: NOW)
    conn, s, cal = ctx
    f = write_calls(tmp_path / 'c.csv', [(at(WED, 21, 0), 300, 'Elio'), (at(dt.date(2025, 6, 4), 21, 0), 300, 'Old')])
    d = review.EvidenceImportDialog(conn, 'calls', str(f), s, cal)
    assert d.first.value() == dt.date(2026, 1, 1)  # default: this year only
    d.accept()
    assert d.saved == 1
    assert conn.execute('SELECT count(*) FROM source_file').fetchone()[0] == 1
    r = review.ReviewDialog(conn, s, cal)
    assert r.table.rowCount() == 1 and r.table.item(0, 7).text() == '1 × Elio'
    r.table.item(0, 0).setCheckState(Qt.Checked)
    r._apply(accept=True)
    assert r.table.rowCount() == 0
    assert conn.execute("SELECT status FROM segment").fetchone()[0] == 'confirmed'

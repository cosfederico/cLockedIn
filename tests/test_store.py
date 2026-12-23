import datetime as dt
import hashlib
import json

import pytest

from clockedin import db
from clockedin.archive import store
from clockedin.docs.pdf import PdfUnavailable, find_soffice
from test_build_docx import NOW, new_db


@pytest.fixture
def conn(tmp_path):
    c = new_db(**{'archive.root': str(tmp_path / 'Archivio')})
    db.add_segment(c, dt.date(2026, 7, 1), '09:00', '13:00', 'office', 'manual', now=NOW)
    return c


def docs(conn):
    return [dict(r) for r in conn.execute('SELECT * FROM document ORDER BY id')]


def test_export_registers_and_versions(conn, tmp_path):
    first = store.export(conn, 'reale', 2026, 7, now=NOW)
    assert first == tmp_path / 'Archivio' / '2026' / 'Documenti' / 'Reale' / 'ORARIO_ROSSI_Luglio_26_Reale.docx'
    v1 = first.read_bytes()
    db.add_segment(conn, dt.date(2026, 7, 1), '14:00', '18:00', 'office', 'manual', now=NOW)
    second = store.export(conn, 'reale', 2026, 7, now=NOW)
    assert second == first
    rows = docs(conn)
    assert [(r['version'], r['status']) for r in rows] == [(1, 'superato'), (2, 'bozza')]
    old = tmp_path / 'Archivio' / '2026' / 'Documenti' / 'Storico' / 'ORARIO_ROSSI_Luglio_26_Reale_v1.docx'
    assert rows[0]['path'] == str(old) and old.read_bytes() == v1
    assert rows[1]['sha256'] == hashlib.sha256(second.read_bytes()).hexdigest()
    snap = json.loads(rows[1]['data_snapshot'])
    assert len(snap['segments']) == 2 and snap['totals']['lavorate'] == 480
    assert json.loads(rows[1]['settings_snapshot'])['user.surname'] == 'ROSSI'


def test_unregistered_file_is_never_overwritten(conn, tmp_path):
    target = tmp_path / 'Archivio' / '2026' / 'Documenti' / 'Contratto' / 'ORARIO_ROSSI_Luglio_26.docx'
    target.parent.mkdir(parents=True)
    target.write_bytes(b'user file')
    store.export(conn, 'contratto', 2026, 7, now=NOW)
    kept = tmp_path / 'Archivio' / '2026' / 'Documenti' / 'Storico' / 'ORARIO_ROSSI_Luglio_26_v0.docx'
    assert kept.read_bytes() == b'user file'


def test_failure_leaves_archive_and_db_unchanged(conn, monkeypatch):
    path = store.export(conn, 'contratto', 2026, 7, now=NOW)
    before, rows_before = path.read_bytes(), docs(conn)

    def boom(*a, **k):
        raise OSError('disk full')

    monkeypatch.setattr(store, '_register', boom)
    with pytest.raises(OSError):
        store.export(conn, 'contratto', 2026, 7, now=NOW)
    assert path.read_bytes() == before
    assert docs(conn) == rows_before
    storico = path.parent.parent / 'Storico'
    assert not storico.exists() or not any(storico.iterdir())
    assert [p.name for p in path.parent.iterdir()] == [path.name]  # no temp leftovers


def test_pdf_without_libreoffice_changes_nothing(conn, tmp_path):
    db.set_setting(conn, 'pdf.soffice_path', str(tmp_path / 'missing' / 'soffice.exe'))
    with pytest.raises(PdfUnavailable, match='LibreOffice'):
        store.export(conn, 'reale', 2026, 7, fmt='pdf', now=NOW)
    assert docs(conn) == []


@pytest.mark.skipif(not find_soffice(), reason='LibreOffice not installed')
def test_pdf_with_libreoffice(conn):
    path = store.export(conn, 'dettaglio', 2026, 7, fmt='pdf', now=NOW)
    assert path.suffix == '.pdf' and path.read_bytes().startswith(b'%PDF')


def test_detail_variants_and_export_gate(conn):
    a = store.export(conn, 'dettaglio', 2026, 7, now=NOW)
    b = store.export(conn, 'dettaglio', 2026, 7, variant='internal', now=NOW)
    assert a.name == 'ORARIO_ROSSI_Luglio_26_Dettaglio.docx' and b.name == 'ORARIO_ROSSI_Luglio_26_Dettaglio_interno.docx'
    db.add_segment(conn, dt.date(2026, 7, 2), '20:00', '21:00', 'remote', 'agent:x', status='proposed', now=NOW)
    issues = store.export_issues(conn, 2026, 7, now=NOW)
    assert '02/07: 1 to review (proposed by an import)' in issues
    assert '03/07: working day without times' in issues
    assert not any(i.startswith('01/07') for i in issues)


def test_report_export_and_backup(conn, tmp_path):
    first = store.export_report(conn, 2026, now=NOW)
    assert first.read_text(encoding='utf-8').startswith('# Report 2026')
    store.export_report(conn, 2026, now=NOW)
    assert [(r['kind'], r['version'], r['status']) for r in docs(conn)] == [('report', 1, 'superato'),
                                                                             ('report', 2, 'bozza')]
    for day in range(1, 5):
        db.backup(conn, tmp_path / 'bk', keep=3, day=dt.date(2026, 1, day))
    assert sorted(p.name for p in (tmp_path / 'bk').iterdir()) == [
        'clockedin-2026-01-02.db', 'clockedin-2026-01-03.db', 'clockedin-2026-01-04.db']
    assert db.connect(str(tmp_path / 'bk' / 'clockedin-2026-01-04.db')).execute(
        'SELECT count(*) FROM segment').fetchone()[0] == 1


def test_export_gate_open_segment(conn):
    db.add_segment(conn, dt.date(2026, 7, 6), '09:00', None, 'office', 'manual', now=NOW)
    issues = store.export_issues(conn, 2026, 7, now=NOW)
    assert '06/07: clock-out missing' in issues and not any(i.startswith('06/07: working') for i in issues)


def test_delete_document(conn):
    """The registration and the file go together; if the file can't be removed, nothing changes."""
    path = store.export(conn, 'reale', 2026, 6, now=NOW)
    doc_id = conn.execute('SELECT id FROM document').fetchone()[0]

    def refuse(p):
        raise OSError('in use')
    with pytest.raises(OSError):
        store.delete_document(conn, doc_id, remove=refuse)
    assert path.exists() and conn.execute('SELECT count(*) FROM document').fetchone()[0] == 1
    store.delete_document(conn, doc_id)
    assert not path.exists() and conn.execute('SELECT count(*) FROM document').fetchone()[0] == 0


def test_snapshot_hash_ignores_days_without_a_label():
    """Documents made before days could have their own text must not become out of date."""
    conn = new_db()
    d = dt.date(2026, 7, 1)
    db.set_day(conn, d, 'ferie')
    plain = store.month_snapshot(conn, 2026, 7, NOW)
    assert 'label' not in plain['days'][0]
    db.set_day(conn, d, 'ferie', label='X')
    assert store.month_snapshot(conn, 2026, 7, NOW)['hash'] != plain['hash']

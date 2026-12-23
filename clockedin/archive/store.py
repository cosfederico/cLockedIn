"""Managed archive: versioned export of generated documents, registered in `document` (plan §6.1, §9bis).

A new export never overwrites: the previous file moves to Storico/ (status 'superato'). File moves and the
DB registration succeed together; on any failure the archive and the DB are left as they were.
"""
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from clockedin.db import get_setting, today, transaction
from clockedin.docs import build_docx as b
from clockedin.docs.pdf import find_soffice, to_pdf
from clockedin.docs.report import month_row, to_markdown, year_report
from clockedin.docs.labels import labels
from clockedin.fmt import formats
from clockedin.i18n import N_

FOLDERS = {'contratto': 'Contratto', 'reale': 'Reale', 'dettaglio': 'Dettaglio'}
SUFFIX = {'contratto': '', 'reale': '_Reale', 'dettaglio': '_Dettaglio'}


def archive_root(conn) -> Path:
    # shortcut: assumes the Documents folder is ~/Documents; a redirected/localized one needs archive.root
    return Path(get_setting(conn, 'archive.root') or Path.home() / 'Documents' / 'cLockedIn' / 'Archivio')


def _rows(conn, sql: str, args) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, args)]


def month_snapshot(conn, year: int, month: int, now: dt.date) -> dict:
    """The month's data at generation time: enough to detect stale documents and to restore the data."""
    first = dt.date(year, month, 1)
    rng = (first.isoformat(), (first.replace(day=28) + dt.timedelta(days=4)).replace(day=1).isoformat())
    data = {
        'days': _rows(conn, 'SELECT * FROM day WHERE date >= ? AND date < ? ORDER BY date', rng),
        'segments': _rows(conn, 'SELECT date, start, "end", activity, note, note_private, source, status, evidence'
                                ' FROM segment WHERE date >= ? AND date < ? ORDER BY date, start, id', rng),
        'overrides': _rows(conn, 'SELECT * FROM day_schedule_override WHERE date >= ? AND date < ? ORDER BY date',
                           rng),
    }
    for r in data['days']:
        if r['label'] is None:  # as before the column existed: older documents don't become out of date
            del r['label']
    data['hash'] = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()
    r = month_row(conn, year, month, now=now)
    data['totals'] = r and {'contratto': r.contratto, 'lavorate': r.lavorate, 'permessi': r.permessi,
                            'ferie': r.ferie, 'extra': r.extra, 'netto': r.netto}
    return data


def _settings_snapshot(conn) -> dict:
    snap = {r['key']: json.loads(r['value']) for r in conn.execute(
        "SELECT * FROM settings WHERE key LIKE 'user.%' OR key LIKE 'doc.%' OR key LIKE 'schedule.%'")}
    tid = get_setting(conn, 'schedule.active_template_id')
    snap['schedule_rules'] = _rows(conn, 'SELECT * FROM schedule_rule WHERE template_id = ? ORDER BY id', (tid,))
    return snap


def export_issues(conn, year: int, month: int, now: dt.date | None = None, tr=lambda text: text) -> list[str]:
    """What to warn about before exporting (plan §6.1 export gate): unreviewed entries and days without times.
    tr: translates the message templates (the app language); English by default."""
    now = now or today(conn)
    fm = formats(conn)
    first = dt.date(year, month, 1)
    rng = (first.isoformat(), (first.replace(day=28) + dt.timedelta(days=4)).replace(day=1).isoformat())
    status = {'proposed': tr(N_('proposed by an import')), 'autofill_pending': tr(N_('filled in automatically'))}
    issues = [tr(N_('{date}: {n} to review ({what})')).format(
        date=fm.d_short(dt.date.fromisoformat(r['date'])), n=r['n'], what=status[r['status']]) for r in conn.execute(
        "SELECT date, status, count(*) n FROM segment WHERE date >= ? AND date < ? AND status IN "
        "('proposed', 'autofill_pending') GROUP BY date, status ORDER BY date", rng)]
    open_days = {r['date'] for r in conn.execute(
        'SELECT DISTINCT date FROM segment WHERE "end" IS NULL AND date >= ? AND date < ?', (rng[0], now.isoformat()))}
    issues += [tr(N_('{date}: clock-out missing')).format(date=fm.d_short(dt.date.fromisoformat(d)))
               for d in sorted(open_days) if d < rng[1]]
    ctx = b.month_context(conn, year, month, now)
    issues += [tr(N_('{date}: working day without times')).format(date=fm.d_short(v.date)) for v in ctx.views
               if v.kind == 'workday' and not v.future and not v.segments and not v.permessi
               and v.date.isoformat() not in open_days]
    return issues


def _free(path: Path) -> Path:
    n = 2
    candidate = path
    while candidate.exists():
        candidate = path.with_name(f'{path.stem}_{n}{path.suffix}')
        n += 1
    return candidate


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _register(conn, **row) -> int:
    cols = ', '.join(row)
    return conn.execute(f'INSERT INTO document ({cols}) VALUES ({", ".join("?" * len(row))})',
                        tuple(row.values())).lastrowid


def export_stem(conn, kind: str, year: int, month: int, variant: str = 'employer') -> str:
    """File name (without extension) of a month document, from doc.filename_pattern."""
    suffix = SUFFIX[kind] + ('_interno' if kind == 'dettaglio' and variant == 'internal' else '')
    stem = b.render_pattern(conn, get_setting(conn, 'doc.filename_pattern'), year, month, suffix)
    if not stem or re.search(r'[<>:"/\\|?*]', stem):
        raise ValueError(f'invalid file name {stem!r}: check doc.filename_pattern')
    return stem


def build_document(conn, kind: str, year: int, month: int, variant: str = 'employer', now: dt.date | None = None):
    """The python-docx Document of a month sheet, not saved anywhere (export and the draft preview use it)."""
    if kind == 'dettaglio':
        return b.build_detail(conn, year, month, variant, now or today(conn))
    return (b.build_contract if kind == 'contratto' else b.build_real)(conn, year, month, now or today(conn))


def export(conn, kind: str, year: int, month: int, fmt: str = 'docx', variant: str = 'employer',
           now: dt.date | None = None, copy_to: Path | None = None) -> Path:
    """Generate a month document from the DB into the archive and register it; returns the archive path.
    copy_to: also save it there (the place the user chose). The archive copy keeps the version history."""
    if kind not in FOLDERS or fmt not in ('docx', 'pdf'):
        raise ValueError(f'cannot export {kind!r} as {fmt!r}')
    now = now or today(conn)
    stem = export_stem(conn, kind, year, month, variant)
    doc = build_document(conn, kind, year, month, variant, now)
    if kind != 'dettaglio':
        variant = None
    docs = archive_root(conn) / str(year) / 'Documenti'
    folder, storico = docs / FOLDERS[kind], docs / 'Storico'
    folder.mkdir(parents=True, exist_ok=True)
    final = folder / f'{stem}.{fmt}'

    with tempfile.TemporaryDirectory(dir=folder, prefix='.tmp-') as tmp:  # same volume: moves are atomic
        produced = Path(tmp) / f'{stem}.docx'
        doc.save(produced)
        if fmt == 'pdf':
            produced = to_pdf(produced, Path(tmp), find_soffice(get_setting(conn, 'pdf.soffice_path')))
        _place(conn, produced, final, storico, year=year, month=month, kind=kind, variant=variant, format=fmt,
               data_snapshot=json.dumps(month_snapshot(conn, year, month, now)))
    if copy_to and Path(copy_to).resolve() != final.resolve():
        # the user chose this file in a save dialog (which already confirmed any overwrite)
        shutil.copy2(final, copy_to)
        with transaction(conn):
            conn.execute('UPDATE document SET note = ? WHERE path = ? AND status != \'superato\'',
                         (f'saved as {copy_to}', str(final)))
    return final


def _place(conn, produced: Path, final: Path, storico: Path, **row) -> None:
    """Move `produced` to `final` and register it. Never overwrite: a file already at `final` goes to Storico
    (registered one -> status 'superato'). Files and DB change together or not at all."""
    moved = placed = None
    try:
        with transaction(conn):
            old = conn.execute("SELECT id, version FROM document WHERE path = ? AND status != 'superato'",
                               (str(final),)).fetchone()
            version = 1 + (conn.execute(
                'SELECT max(version) FROM document WHERE year = ? AND month IS ? AND kind = ? AND format = ?'
                ' AND coalesce(variant, \'\') = ?', (row['year'], row['month'], row['kind'], row['format'],
                                                    row.get('variant') or '')).fetchone()[0] or 0)
            if final.exists():
                storico.mkdir(parents=True, exist_ok=True)
                moved = _free(storico / f'{final.stem}_v{old["version"] if old else 0}{final.suffix}')
                os.replace(final, moved)
                if old:
                    conn.execute("UPDATE document SET status = 'superato', path = ? WHERE id = ?",
                                 (str(moved), old['id']))
            os.replace(produced, final)
            placed = final
            _register(conn, **row, path=str(final), sha256=_sha256(final), version=version, status='bozza',
                      settings_snapshot=json.dumps(_settings_snapshot(conn)))
    except BaseException:
        if placed:
            placed.unlink(missing_ok=True)
        if moved:
            os.replace(moved, final)
        raise


def export_report(conn, year: int, now: dt.date | None = None) -> Path:
    """Yearly hours report as Markdown into Archivio/<year>/Documenti/Report/ (never overwriting)."""
    rows = year_report(conn, year, now=now or today(conn))
    docs = archive_root(conn) / str(year) / 'Documenti'
    folder = docs / 'Report'
    folder.mkdir(parents=True, exist_ok=True)
    final = folder / f'Report_{year}.md'
    with tempfile.TemporaryDirectory(dir=folder, prefix='.tmp-') as tmp:
        produced = Path(tmp) / final.name
        produced.write_text(f'# Report {year}\n\n' + to_markdown(rows, formats(conn), labels(conn)), encoding='utf-8')
        _place(conn, produced, final, docs / 'Storico', year=year, month=None, kind='report', variant=None,
               format='md')
    return final


STATUSES = ('bozza', 'definitivo', 'inviato')


def set_status(conn, doc_id: int, status: str, sent_to: str | None = None) -> None:
    """Mark a document final or sent (the app never sends anything itself)."""
    if status not in STATUSES:
        raise ValueError(f'unknown status {status!r}')
    with transaction(conn):
        conn.execute("UPDATE document SET status = ?, sent_at = CASE WHEN ? = 'inviato' THEN datetime('now') "
                     'ELSE sent_at END, sent_to = coalesce(?, sent_to) WHERE id = ?',
                     (status, status, sent_to, doc_id))


def restore_file(conn, doc_id: int) -> Path:
    """Make an old version current again: its file is copied back, byte for byte, as a new version."""
    doc = conn.execute('SELECT * FROM document WHERE id = ?', (doc_id,)).fetchone()
    src = Path(doc['path'])
    if not src.is_file():
        raise ValueError(f'file not found: {src}')
    current = conn.execute("SELECT path FROM document WHERE year = ? AND month IS ? AND kind = ? AND format = ? AND "
                           "coalesce(variant, '') = ? AND status != 'superato' ORDER BY version DESC",
                           (doc['year'], doc['month'], doc['kind'], doc['format'], doc['variant'] or '')).fetchone()
    if current is None:
        raise ValueError('no current version to replace')
    final = Path(current['path'])
    with tempfile.TemporaryDirectory(dir=final.parent, prefix='.tmp-') as tmp:
        produced = Path(tmp) / final.name
        shutil.copy2(src, produced)
        _place(conn, produced, final, final.parent.parent / 'Storico', year=doc['year'], month=doc['month'],
               kind=doc['kind'], variant=doc['variant'], format=doc['format'], data_snapshot=doc['data_snapshot'],
               note=f'restored from version {doc["version"]}')
    return final


def delete_document(conn, doc_id: int, remove=lambda path: path.unlink(missing_ok=True)) -> None:
    """Take a generated or added file out of the archive: its registration and the file itself. `remove` deletes the
    file (the app moves it to the Recycle Bin); if it fails, the registration stays as it was."""
    doc = conn.execute('SELECT path FROM document WHERE id = ?', (doc_id,)).fetchone()
    if doc is None:
        raise ValueError(f'no document {doc_id}')
    with transaction(conn):
        conn.execute('DELETE FROM document WHERE id = ?', (doc_id,))
        path = Path(doc['path'])
        if path.exists():
            remove(path)


def add_external(conn, path: Path, year: int, month: int | None, sent: bool = False) -> Path:
    """Copy an existing document (e.g. one made before using the app) into Archivio/<year>/Documenti/Esterni."""
    fmt = path.suffix.lower().lstrip('.')
    if fmt not in ('docx', 'pdf', 'md'):
        raise ValueError(f'{path.name}: only .docx, .pdf and .md documents')
    folder = archive_root(conn) / str(year) / 'Documenti' / 'Esterni'
    folder.mkdir(parents=True, exist_ok=True)
    target = _free(folder / path.name)
    shutil.copy2(path, target)
    try:
        with transaction(conn):
            _register(conn, year=year, month=month, kind='esterno', variant=None,
                      format=fmt, path=str(target), sha256=_sha256(target), version=1,
                      status='inviato' if sent else 'definitivo', note=f'added from {path}')
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return target

"""Shared by the evidence importers (calls, Timeline, chats): source registry, proposals, review actions.

Importers never change confirmed data: what they find is saved as `proposed` segments, minus any time already
recorded that day (in any status, so rejected proposals are not proposed again), for the user to review.
"""
import datetime as dt
import hashlib
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

from clockedin import db
from clockedin.archive.store import archive_root
from clockedin.db import get_setting, transaction
from clockedin.docs.build_docx import hhmm
from clockedin.model import subtract, to_interval, union

FOLDERS = {'calls': 'Chiamate', 'timeline': 'Posizione', 'whatsapp': 'Chat', 'teams': 'Chat', 'other': 'Altro'}


@dataclass
class Proposal:
    date: dt.date
    start: int  # minutes since midnight of `date`; end may pass 24:00
    end: int
    activity: str
    note: str = ''
    evidence: dict = field(default_factory=dict)


def local_tz(conn):
    """The settings timezone, or the system one (None)."""
    tz = get_setting(conn, 'timezone')
    return ZoneInfo(tz) if tz else None


def register_source(conn, path: Path, kind: str, date_from=None, date_to=None) -> int:
    """Copy an imported file into the archive (Fonti/<kind>/) once, identified by its SHA-256. Returns its id."""
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    row = conn.execute('SELECT id FROM source_file WHERE sha256 = ?', (digest,)).fetchone()
    if row:
        return row['id']
    # shortcut: one folder per source kind, not split per year as the plan suggests; enough until stage 9 browsing
    folder = archive_root(conn) / 'Fonti' / FOLDERS.get(kind, 'Altro')
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f'{digest[:8]}_{path.name}'
    shutil.copy2(path, target)
    with transaction(conn):
        return conn.execute('INSERT INTO source_file (kind, label, path, original_path, sha256, date_from, date_to)'
                            ' VALUES (?, ?, ?, ?, ?, ?, ?)',
                            (kind, path.name, str(target), str(path), digest,
                             date_from and date_from.isoformat(), date_to and date_to.isoformat())).lastrowid


def save_proposals(conn, proposals: list[Proposal], source: str, kind: str, source_file_id: int | None,
                   params: dict, now: dt.date) -> tuple[int, int]:
    """Store new proposals for review in one transaction. Returns (import run id, proposals saved)."""
    with db.origin(conn, 'import'), transaction(conn):
        run = conn.execute('INSERT INTO import_run (source_file_id, kind, provider, params) VALUES (?, ?, ?, ?)',
                           (source_file_id, kind, source, json.dumps(params))).lastrowid
        n = 0
        for p in sorted(proposals, key=lambda p: (p.date, p.start)):
            if p.date > now:
                continue
            existing = [to_interval(r['start'], r['end']) for r in conn.execute(
                'SELECT start, "end" FROM segment WHERE date = ? AND "end" IS NOT NULL', (p.date.isoformat(),))]
            for a, b in subtract([(p.start, p.end)], union(existing)):
                if b - a >= 1:
                    db.add_segment(conn, p.date, hhmm(a), hhmm(b), p.activity, source, status='proposed',
                                   note=p.note or None, note_private=True, evidence={'run': run, **p.evidence},
                                   now=now)
                    n += 1
        conn.execute('UPDATE import_run SET proposals = ? WHERE id = ?', (n, run))
    return run, n


def proposed(conn) -> list:
    return list(conn.execute("SELECT * FROM segment WHERE status = 'proposed' ORDER BY date, start"))


def review(conn, accept: list[int] = (), reject: list[int] = ()) -> None:
    """Accepted proposals become confirmed; rejected ones stay as 'rejected' (never counted, never re-proposed)."""
    with db.origin(conn, 'review'), transaction(conn):
        conn.executemany("UPDATE segment SET status = 'confirmed' WHERE id = ? AND status = 'proposed'",
                         [(i,) for i in accept])
        conn.executemany("UPDATE segment SET status = 'rejected' WHERE id = ? AND status = 'proposed'",
                         [(i,) for i in reject])
        ids = [*accept, *reject]
        marks = ','.join('?' * len(ids))
        runs = {json.loads(r['evidence'])['run'] for r in conn.execute(
            f'SELECT evidence FROM segment WHERE id IN ({marks}) AND evidence IS NOT NULL', ids)} if ids else set()
        for run in runs:  # keep each run's accepted/rejected counts current
            counts = dict(conn.execute(
                "SELECT status, count(*) FROM segment WHERE json_extract(evidence, '$.run') = ? GROUP BY status",
                (run,)).fetchall())
            conn.execute('UPDATE import_run SET accepted = ?, rejected = ? WHERE id = ?',
                         (counts.get('confirmed', 0), counts.get('rejected', 0), run))

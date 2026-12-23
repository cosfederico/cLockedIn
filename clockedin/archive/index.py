"""Archive queries (plan §9bis.3): month overview, stale documents, extra pieces and days across any period,
global search, integrity check."""
import calendar as _cal
import datetime as dt
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from clockedin.archive.store import archive_root, month_snapshot
from clockedin.db import today
from clockedin.docs import build_docx as b
from clockedin.docs.labels import labels
from clockedin.docs.report import month_row
from clockedin.model import to_interval, total, union
from clockedin.rules import Calendar, first_uncounted, load_schedule


def is_stale(conn, doc) -> bool:
    """The month's data changed since this document was generated."""
    if not doc['data_snapshot'] or doc['month'] is None:
        return False
    snap = json.loads(doc['data_snapshot'])
    return snap.get('hash') != month_snapshot(conn, doc['year'], doc['month'], today(conn))['hash']


def current_documents(conn, year: int, month: int | None = None) -> list:
    sql = "SELECT * FROM document WHERE year = ? AND status != 'superato'" + (' AND month = ?' if month else '')
    return list(conn.execute(sql + ' ORDER BY month, kind, format', (year, month) if month else (year,)))


def months(dates_from: dt.date, dates_to: dt.date):
    y, m = dates_from.year, dates_from.month
    while (y, m) <= (dates_to.year, dates_to.month):
        yield y, m
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


@dataclass
class MonthInfo:
    month: int
    label: str
    row: object  # report.ReportRow or None (month not started)
    documents: int
    sent: int
    stale: int
    incomplete: int
    proposals: int


def overview(conn, year: int) -> list[MonthInfo]:
    schedule, calendar, now = load_schedule(conn), Calendar.from_settings(conn), today(conn)
    out = []
    for m in range(1, 13):
        if dt.date(year, m, 1) > now:
            break
        docs = current_documents(conn, year, m)
        views = b.load_month(conn, year, m, schedule, calendar, now)
        incomplete = sum(1 for v in views if v.kind == 'workday' and not v.future and v.date < now
                         and not v.segments and not v.permessi)
        last = dt.date(year, m, _cal.monthrange(year, m)[1])
        proposals = conn.execute("SELECT count(*) FROM segment WHERE status = 'proposed' AND date BETWEEN ? AND ?",
                                 (dt.date(year, m, 1).isoformat(), last.isoformat())).fetchone()[0]
        out.append(MonthInfo(m, labels(conn)['months'][m - 1], month_row(conn, year, m, schedule=schedule, calendar=calendar, now=now),
                             len(docs), sum(d['status'] == 'inviato' for d in docs),
                             sum(is_stale(conn, d) for d in docs), incomplete, proposals))
    return out


@dataclass
class Piece:
    date: dt.date
    start: str
    end: str
    minutes: int
    activity: str
    source: str
    note: str
    kind: str  # day kind


def extra_pieces(conn, first: dt.date, last: dt.date) -> list[Piece]:
    """Every out-of-schedule piece of counted work in the period (what the Detail document lists as work)."""
    schedule, calendar, now = load_schedule(conn), Calendar.from_settings(conn), today(conn)
    lab = labels(conn)
    out = []
    for y, m in months(first, last):
        for v in b.load_month(conn, y, m, schedule, calendar, now):
            if first <= v.date <= last and not v.future:
                out += [Piece(v.date, r.start, r.end, r.minutes, r.activity, r.source, r.note, v.kind)
                        for r in b.detail_rows(v, schedule, lab) if r.kind == 'work']
    return out


def days(conn, first: dt.date, last: dt.date) -> list:
    """Day views of the period (worked, contract, extra, shortfall, place, kind)."""
    schedule, calendar, now = load_schedule(conn), Calendar.from_settings(conn), today(conn)
    out = []
    for y, m in months(first, last):
        out += [v for v in b.load_month(conn, y, m, schedule, calendar, now) if first <= v.date <= last]
    return out


@dataclass
class Hit:
    kind: str  # segment | day | message | document
    date: dt.date | None
    title: str
    text: str
    ref: object


def _like(text: str) -> str:
    return '%' + text.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'


def search(conn, text: str, limit: int = 300) -> list[Hit]:
    """Notes, evidence quotes, chat messages and document names containing `text` (case-insensitive)."""
    # shortcut: LIKE scans; fine for one person's data (tens of thousands of rows), FTS5 if it ever gets slow
    if not text.strip():
        return []
    q = _like(text.strip())
    hits = [Hit('segment', dt.date.fromisoformat(r['date']), f"{r['start']}–{r['end'] or '…'} {r['source']}",
                r['note'] or json.loads(r['evidence'] or '{}').get('quote', ''), r['id'])
            for r in conn.execute("SELECT * FROM segment WHERE note LIKE ? ESCAPE '\\' OR evidence LIKE ? ESCAPE '\\' "
                                  'ORDER BY date DESC LIMIT ?', (q, q, limit))]
    hits += [Hit('day', dt.date.fromisoformat(r['date']), r['kind'], r['note'], r['date'])
             for r in conn.execute("SELECT * FROM day WHERE note LIKE ? ESCAPE '\\' ORDER BY date DESC LIMIT ?",
                                   (q, limit))]
    hits += [Hit('message', dt.datetime.fromisoformat(r['ts']).date(), f"{r['ts'][11:16]} {r['author']}", r['text'],
                 r['id'])
             for r in conn.execute("SELECT * FROM message WHERE text LIKE ? ESCAPE '\\' ORDER BY ts DESC LIMIT ?",
                                   (q, limit))]
    hits += [Hit('document', None, f"{r['kind']} {r['month'] or ''}/{r['year']} v{r['version']}", r['path'], r['path'])
             for r in conn.execute("SELECT * FROM document WHERE path LIKE ? ESCAPE '\\' ORDER BY id DESC LIMIT ?",
                                   (q, limit))]
    return hits


def integrity(conn) -> dict[str, list[str]]:
    """Registered files that are missing or changed, and files in the archive nobody registered."""
    missing, changed = [], []
    registered = set()
    for table in ('document', 'source_file'):
        for r in conn.execute(f'SELECT path, sha256 FROM {table}'):
            p = Path(r['path'])
            registered.add(str(p.resolve()).lower())
            if not p.is_file():
                missing.append(str(p))
            elif hashlib.sha256(p.read_bytes()).hexdigest() != r['sha256']:
                changed.append(str(p))
    root = archive_root(conn)
    unregistered = [str(p) for p in root.rglob('*') if p.is_file() and str(p.resolve()).lower() not in registered
                    and not p.name.startswith('.') and '_backup' not in p.parts] if root.is_dir() else []
    return {'missing': missing, 'changed': changed, 'unregistered': unregistered}


@dataclass
class YearInsights:
    arrival: int | None  # average first start on worked days, minutes since midnight
    departure: int | None  # average last end
    worked_days: int
    absence_days: dict  # day kind -> number of days (holiday, sick, ...)
    leave_minutes: int  # partial leave (permessi) in the year
    extra_by_activity: dict  # activity key (office, phone_call, ...) -> minutes of extra time
    longest_day: tuple | None  # (date, minutes worked)


def year_insights(conn, year: int) -> YearInsights:
    """Figures for the year dashboard, counting days before today, and today once complete."""
    open_from = first_uncounted(conn, today(conn), load_schedule(conn), Calendar.from_settings(conn))
    first, last = dt.date(year, 1, 1), min(dt.date(year, 12, 31), open_from - dt.timedelta(days=1))
    per_day: dict[str, list] = {}
    for r in conn.execute("SELECT date, start, \"end\" FROM segment WHERE date BETWEEN ? AND ? AND \"end\" IS NOT NULL "
                          "AND status IN ('confirmed', 'autofill_pending')", (first.isoformat(), last.isoformat())):
        per_day.setdefault(r['date'], []).append(to_interval(r['start'], r['end']))
    starts = [min(a for a, _ in ivs) for ivs in per_day.values()]
    ends = [max(b for _, b in ivs) for ivs in per_day.values()]  # past midnight counts as late, not early
    worked = {d: total(union(ivs)) for d, ivs in per_day.items()}
    best = max(worked, key=worked.get, default=None)
    longest = (dt.date.fromisoformat(best), worked[best]) if best else None
    kinds = {r['kind']: r['n'] for r in conn.execute(
        "SELECT kind, count(*) n FROM day WHERE date BETWEEN ? AND ? AND kind != 'workday' GROUP BY kind",
        (first.isoformat(), last.isoformat()))}
    leave = conn.execute("SELECT coalesce(sum(permessi_min), 0) FROM day WHERE date BETWEEN ? AND ? "
                         "AND kind != 'permesso_full'",
                         (first.isoformat(), last.isoformat())).fetchone()[0]
    extra: dict[str, int] = {}
    key_of = {label: key for key, label in labels(conn)['activities'].items()}  # pieces carry document labels
    if first <= last:
        for p in extra_pieces(conn, first, last):
            key = key_of.get(p.activity, p.activity)
            extra[key] = extra.get(key, 0) + p.minutes
    avg = lambda xs: round(sum(xs) / len(xs)) if xs else None  # noqa: E731
    return YearInsights(avg(starts), avg(ends), len(starts), kinds, int(leave),
                        dict(sorted(extra.items(), key=lambda kv: -kv[1])), longest)

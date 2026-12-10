"""Legacy timesheet import: reader rows -> day/segment rows, with the generic rules and flags of plan §9.4bis.

Two steps so a preview can show the result before anything is written: prepare() then save().
"""
import collections
import datetime as dt
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from clockedin import db
from clockedin.day_edit import drop_autofill
from clockedin.importers.legacy_docx import LegacySheet
from clockedin.importers.table_import import place
from clockedin.model import to_min, total
from clockedin.rules import Calendar, Schedule, Times, default_kind, intervals_of

LABEL_KINDS = {'FERIE': 'ferie', 'FESTIVITA': 'festivita', 'FESTIVO': 'festivita', 'MALATTIA': 'malattia',
               'PERMESSI': 'permesso_full', 'PERMESSO': 'permesso_full',
               'HOLIDAY': 'ferie', 'HOLIDAYS': 'ferie', 'VACATION': 'ferie', 'ANNUAL LEAVE': 'ferie',
               'PUBLIC HOLIDAY': 'festivita', 'BANK HOLIDAY': 'festivita', 'SICK': 'malattia',
               'SICK LEAVE': 'malattia', 'ILLNESS': 'malattia', 'LEAVE': 'permesso_full', 'PERMIT': 'permesso_full',
               'ASSENZA': 'absence', 'ABSENCE': 'absence'}


@dataclass
class Flag:
    code: str
    date: dt.date | None
    message: str
    delta: int = 0  # times_vs_hours: imported minutes - minutes the file's ORE said


@dataclass
class DayPlan:
    date: dt.date
    kind: str
    luogo: str | None
    permessi_min: int
    segments: Times = field(default_factory=list)
    note: str | None = None


@dataclass
class Prepared:
    days: list[DayPlan] = field(default_factory=list)
    flags: list[Flag] = field(default_factory=list)
    files: list[str] = field(default_factory=list)  # files actually used


def _norm(label: str) -> str:
    return ''.join(c for c in unicodedata.normalize('NFKD', label) if not unicodedata.combining(c)).upper().strip()


def _completeness(s: LegacySheet) -> int:
    return sum(bool(r.luogo) + bool(r.label) + len(r.intervals) for r in s.rows)


def prepare(sheets: list[LegacySheet], schedule: Schedule, calendar: Calendar, cutoff: dt.date) -> Prepared:
    """cutoff = first day not imported as work (today): later segments are planned values, not real work (§2.5)."""
    out = Prepared()
    by_month = collections.defaultdict(list)
    for s in sheets:
        if s.rows:
            by_month[collections.Counter((r.date.year, r.date.month) for r in s.rows).most_common(1)[0][0]].append(s)
    for _, group in sorted(by_month.items()):
        sheet = max(group, key=_completeness)
        name = Path(sheet.path).name
        out.files.append(sheet.path)
        if len(group) > 1:
            others = ', '.join(Path(s.path).name for s in group if s is not sheet)
            out.flags.append(Flag('duplicate_month', sheet.rows[0].date.replace(day=1),
                                  f'used {name}, ignored {others}'))
        out.flags += [Flag(w.code, w.date, f'{name}: {w.message}') for w in sheet.warnings]
        for r in sheet.rows:
            out.days.append(_plan_row(r, name, schedule, calendar, cutoff, out.flags))
    return out


def _plan_row(r, name, schedule, calendar, cutoff, flags) -> DayPlan:
    contract = total(intervals_of(schedule.contract(r.date)))
    permessi = r.permessi_min or 0
    segs = []
    for s, e in r.intervals:
        try:
            to_min(s), to_min(e)
            segs.append((s, e))
        except ValueError:
            flags.append(Flag('invalid_time', r.date, f'{name}: invalid time {s}-{e}, interval skipped'))
    if r.label is not None:
        kind = LABEL_KINDS.get(_norm(r.label))
        if kind is None:
            kind = 'absence'
            flags.append(Flag('unlabelled_absence' if r.label == '' else 'unknown_label', r.date,
                              f'{name}: absence without a known label {r.label!r}, imported as non-working'))
        if kind == 'permesso_full' and not permessi:
            permessi = contract
    elif r.ore_min == 0 and segs and contract and permessi >= contract:
        kind, segs = 'permesso_full', []
        flags.append(Flag('permesso_with_times', r.date, f'{name}: full-day permesso with times shown; times ignored'))
    else:
        kind = default_kind(r.date, schedule, calendar)
        if kind == 'workday' and not segs and r.date < cutoff:
            flags.append(Flag('empty_workday', r.date, f'{name}: workday without times'))

    if segs and r.ore_min is not None and (worked := total(intervals_of(segs))) != r.ore_min:
        flags.append(Flag('times_vs_hours', r.date, f'{name}: times give {worked} min, ORE says {r.ore_min} min; '
                          f'times kept', delta=worked - r.ore_min))
    if r.date >= cutoff:
        segs = []
    luogo = place(r.luogo) if r.luogo else None  # 'In sede' / 'Remoto' whatever the document language
    return DayPlan(r.date, kind, luogo, permessi, segs, r.note)


def save(conn, prepared: Prepared, cutoff: dt.date) -> None:
    """Write the prepared days in one transaction: on any error nothing is written and the DB is unchanged.
    Re-importing replaces earlier imported segments of those days, and automatic ones (Autofill) wherever the file
    says something about the day (times or an absence); manual entries and proposals to review stay."""
    with db.origin(conn, 'import'), db.transaction(conn):
        for d in prepared.days:
            if d.date >= cutoff and d.kind in ('workday', 'weekend') and not d.permessi_min:
                continue  # future day with no planned absence: store nothing
            db.set_day(conn, d.date, d.kind, luogo=d.luogo, luogo_source=d.luogo and 'import', note=d.note,
                       permessi_min=d.permessi_min)
            conn.execute("DELETE FROM segment WHERE date = ? AND source = 'migration'", (d.date.isoformat(),))
            if d.segments or d.kind not in ('workday', 'weekend') or d.permessi_min:
                drop_autofill(conn, d.date)  # the file is the real record of the day
            for s, e in d.segments:
                db.add_segment(conn, d.date, s, e, 'office' if d.luogo == 'In sede' else 'remote', 'migration',
                               now=cutoff)

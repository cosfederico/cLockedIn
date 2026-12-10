"""Phone call log (Android CSV export) -> out-of-schedule call time as proposals (plan §9.1, rules §2.3).

Format: name,duration,number,...,call_type,...,timestamp  (timestamp = epoch ms UTC, duration = seconds).
"""
import csv
import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path

from clockedin.db import get_setting
from clockedin.docs.build_docx import schedule_intervals
from clockedin.importers.common import Proposal, local_tz
from clockedin.model import subtract
from clockedin.rules import Calendar, Schedule, default_kind


@dataclass
class Call:
    name: str
    number: str
    start: dt.datetime
    seconds: int


@dataclass
class Block:
    start: dt.datetime
    end: dt.datetime
    calls: list[Call] = field(default_factory=list)


def read_calls(path: Path, tz) -> list[Call]:
    """Answered calls only (duration > 0). Raises ValueError on a file that isn't a call log."""
    with open(path, encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        missing = {'duration', 'timestamp'} - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f'not a call log: missing columns {sorted(missing)}')
        calls = []
        for i, r in enumerate(reader, 2):
            try:
                seconds = int(r['duration'] or 0)
                start = dt.datetime.fromtimestamp(int(r['timestamp']) / 1000, tz)
            except (ValueError, OverflowError, OSError):
                raise ValueError(f'line {i}: bad duration or timestamp') from None
            if seconds > 0:
                calls.append(Call((r.get('name') or '').strip(), (r.get('number') or '').strip(),
                                  start.replace(tzinfo=None), seconds))
    return sorted(calls, key=lambda c: c.start)


def merge(calls: list[Call], gap_s: int) -> list[Block]:
    """Calls on the same day less than gap_s apart are one block."""
    blocks: list[Block] = []
    for c in calls:
        end = c.start + dt.timedelta(seconds=c.seconds)
        last = blocks[-1] if blocks else None
        if last and c.start.date() == last.start.date() and (c.start - last.end).total_seconds() < gap_s:
            last.end = max(last.end, end)
            last.calls.append(c)
        else:
            blocks.append(Block(c.start, end, [c]))
    return blocks


def proposals(blocks: list[Block], conn, schedule: Schedule, calendar: Calendar, min_piece_s: int) -> list[Proposal]:
    """On working days only the part outside the expected schedule counts (lunch gap included); a piece cut at a
    schedule boundary must last min_piece_s. On non-working days the whole call counts. Minutes are truncated."""
    out = []
    for b in blocks:
        day = b.start.date()
        row = conn.execute('SELECT kind FROM day WHERE date = ?', (day.isoformat(),)).fetchone()
        kind = row['kind'] if row else default_kind(day, schedule, calendar)
        std = [(s * 60, e * 60) for s, e in schedule_intervals(schedule.standard(day))] if kind == 'workday' else []
        s = (b.start - dt.datetime.combine(day, dt.time())).total_seconds()
        e = s + (b.end - b.start).total_seconds()
        for a, z in subtract([(int(s), int(e))], std):
            clipped = (a, z) != (int(s), int(e))
            if clipped and z - a < min_piece_s:
                continue
            if z // 60 > a // 60:
                names = sorted({c.name or c.number for c in b.calls if c.name or c.number})
                out.append(Proposal(day, a // 60, z // 60, 'phone_call', ', '.join(names), {'calls': [
                    {'name': c.name, 'number': c.number, 'start': c.start.isoformat(), 'seconds': c.seconds}
                    for c in b.calls]}))
    return out


def analyse(conn, path: Path, schedule: Schedule, calendar: Calendar) -> tuple[list[Proposal], dict]:
    calls = read_calls(path, local_tz(conn))
    blocks = merge(calls, get_setting(conn, 'import.calls.merge_gap_s'))
    props = proposals(blocks, conn, schedule, calendar, get_setting(conn, 'import.calls.min_piece_s'))
    stats = {'calls': len(calls), 'blocks': len(blocks),
             'from': calls[0].start.date() if calls else None, 'to': calls[-1].start.date() if calls else None}
    return props, stats

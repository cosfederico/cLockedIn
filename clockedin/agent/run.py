"""Chat analysis pipeline (plan §9.3): messages -> pre-filter -> chunks -> provider (in parallel) -> checked
findings -> proposals. Nothing is applied: the findings go to the review screen like any import."""
import datetime as dt
import json
import re
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

from clockedin.agent.chats import Message
from clockedin.agent.prefilter import render, select
from clockedin.db import get_setting, transaction
from clockedin.docs.build_docx import KIND_NAMES, hhmm, schedule_intervals
from clockedin.importers.common import Proposal
from clockedin.model import to_min
from clockedin.rules import Calendar, Schedule, default_kind

PROMPT_FILE = Path(__file__).with_name('prompt.txt')
ACTIVITIES = ('office', 'phone_call', 'in_person_meeting', 'online_meeting', 'remote')


@dataclass
class Prepared:
    chunks: list[str]
    total: int  # messages in the period
    kept: int  # messages that would be sent

    @property
    def size(self) -> int:
        return sum(len(c.encode()) for c in self.chunks)


def is_me_fn(me: str | None) -> Callable[[Message], bool]:
    return (lambda m: bool(m.mine)) if me is None else (lambda m: m.author == me)


def prepare(conn, messages: list[Message], me: str | None, first: dt.date, last: dt.date, schedule: Schedule,
            calendar: Calendar) -> Prepared:
    inside = [m for m in messages if first <= m.ts.date() <= last]
    kinds: dict[dt.date, str] = {}

    def kind(d):
        if d not in kinds:
            row = conn.execute('SELECT kind FROM day WHERE date = ?', (d.isoformat(),)).fetchone()
            kinds[d] = row['kind'] if row else default_kind(d, schedule, calendar)
        return kinds[d]

    def schedule_of(d):
        return schedule_intervals(schedule.standard(d)) if kind(d) == 'workday' else []

    def describe(d):
        hours = schedule_of(d)
        if not hours:
            return f'— NON-WORKING DAY ({KIND_NAMES[kind(d)]}): any work counts'
        return '— working day, schedule ' + ', '.join(f'{hhmm(s)}-{hhmm(e)}' for s, e in hours)

    is_me = is_me_fn(me)
    kept = select(inside, is_me, schedule_of, get_setting(conn, 'agent.keywords'),
                  get_setting(conn, 'agent.session_gap_min'), get_setting(conn, 'agent.context_min'))
    return Prepared(render(kept, is_me, describe, get_setting(conn, 'agent.chunk_kb') * 1024), len(inside), len(kept))


def prompt_text(conn, schedule: Schedule) -> str:
    """The editable template with the user's settings filled in (plain replace: the template contains JSON)."""
    base = next((r for r in schedule.rules if r.is_base), None)
    days = 'Mon-Fri' if base and sorted(base.weekdays) == [0, 1, 2, 3, 4] else \
        ', '.join('Mon Tue Wed Thu Fri Sat Sun'.split()[d] for d in (base.weekdays if base else []))
    times = ', '.join(f'{s}-{e}' for s, e in (base.intervals if base else []))
    variations = [f'{r.name}: {", ".join(f"{s}-{e}" for s, e in r.intervals)}' for r in schedule.rules
                  if not r.is_base and r.name]
    values = {'{user_name}': get_setting(conn, 'user.first_name') or 'the user',
              '{schedule_description}': f'{days} {times}'.strip(),
              '{schedule_variations}': ('Variations: ' + '; '.join(variations) + '.') if variations else ''}
    text = PROMPT_FILE.read_text(encoding='utf-8')
    for key, value in values.items():
        text = text.replace(key, value)
    return text


def parse_findings(answer: str, first: dt.date, last: dt.date, provider: str) -> list[Proposal]:
    """Check the model's JSON: dates in the period, real times, known activity. Bad items are dropped."""
    match = re.search(r'\{.*\}', answer, re.S)
    if not match:
        raise ValueError('the answer contains no JSON object')
    data = json.loads(match.group(0))
    out = []
    for f in data.get('findings', []) if isinstance(data, dict) else []:
        try:
            day = dt.date.fromisoformat(f['date'])
            a, b = to_min(f['start']), to_min(f['end'])
        except (KeyError, ValueError, TypeError):
            continue
        if not first <= day <= last or a == b:
            continue
        strength = f.get('strength') if f.get('strength') in ('strong', 'medium', 'weak') else 'weak'
        activity = f.get('activity') if f.get('activity') in ACTIVITIES else 'remote'
        reasoning = str(f.get('reasoning', ''))[:300]
        out.append(Proposal(day, a, b if b > a else b + 24 * 60, activity, f'[{strength}] {reasoning}'.strip(),
                            {'quote': str(f.get('quote', ''))[:300], 'strength': strength, 'reasoning': reasoning,
                             'provider': provider}))
    return out


def analyse(prompt: str, chunks: list[str], provider: Callable[[str, str], str], provider_name: str,
            first: dt.date, last: dt.date, parallel: int = 2, cancel: threading.Event | None = None,
            done: list | None = None) -> tuple[list[Proposal], list[str]]:
    """Send the chunks in parallel. Returns (proposals, errors per failed chunk). `done` gets one item per
    finished chunk, so a UI can show progress from another thread."""
    proposals, errors = [], []
    with ThreadPoolExecutor(max_workers=max(1, parallel)) as ex:
        futures = {ex.submit(provider, prompt, c): i for i, c in enumerate(chunks)}
        for fut in as_completed(futures):
            i = futures[fut]
            try:
                proposals += parse_findings(fut.result(), first, last, provider_name)
            except Exception as e:  # one bad chunk must not lose the others
                errors.append(f'part {i + 1}: {e}')
            if done is not None:
                done.append(i)
            if cancel and cancel.is_set():
                for f in futures:
                    f.cancel()
    return proposals, errors


def store_messages(conn, source_file_id: int, messages: list[Message], me: str | None) -> None:
    """Keep the chat for search and later re-analysis (once per source file)."""
    if conn.execute('SELECT 1 FROM message WHERE source_file_id = ? LIMIT 1', (source_file_id,)).fetchone():
        return
    is_me = is_me_fn(me)
    with transaction(conn):
        conn.executemany('INSERT INTO message (source_file_id, ts, author, is_me, text) VALUES (?, ?, ?, ?, ?)',
                         [(source_file_id, m.ts.isoformat(timespec='seconds'), m.author, int(is_me(m)), m.text)
                          for m in messages])

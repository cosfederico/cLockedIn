"""Cut a chat down to what can show out-of-hours work, before anything is sent to a model (plan §9.3 step 2).

Kept: the user's messages outside the expected schedule, grouped into sessions (gap <= 30 min; a single message
only if it matches a work keyword), plus 30 min of context around them; and messages with work keywords inside
the schedule (e.g. a skipped lunch). Everything else never leaves the computer.
"""
import datetime as dt
from collections.abc import Callable

from clockedin.agent.chats import Message


def out_of_hours(ts: dt.datetime, schedule_of: Callable[[dt.date], list[tuple[int, int]]]) -> bool:
    minute = ts.hour * 60 + ts.minute
    return not any(s <= minute < e for s, e in schedule_of(ts.date()))


def select(messages: list[Message], is_me: Callable[[Message], bool],
           schedule_of: Callable[[dt.date], list[tuple[int, int]]], keywords: list[str],
           gap_min: int = 30, context_min: int = 30) -> list[Message]:
    kw = [k.lower() for k in keywords]
    has_kw = lambda m: any(k in m.text.lower() for k in kw)  # noqa: E731
    gap, ctx = dt.timedelta(minutes=gap_min), dt.timedelta(minutes=context_min)
    sessions: list[list[Message]] = []
    for m in messages:
        if is_me(m) and out_of_hours(m.ts, schedule_of):
            if sessions and m.ts - sessions[-1][-1].ts <= gap:
                sessions[-1].append(m)
            else:
                sessions.append([m])
    windows = [(s[0].ts - ctx, s[-1].ts + ctx) for s in sessions if len(s) > 1 or any(map(has_kw, s))]
    windows += [(m.ts - ctx, m.ts + ctx) for m in messages if has_kw(m) and not out_of_hours(m.ts, schedule_of)]
    windows.sort()
    merged: list[list[dt.datetime]] = []
    for a, b in windows:
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    out, i = [], 0
    for m in messages:  # both sorted by time
        while i < len(merged) and merged[i][1] < m.ts:
            i += 1
        if i < len(merged) and merged[i][0] <= m.ts <= merged[i][1]:
            out.append(m)
    return out


def render(messages: list[Message], is_me: Callable[[Message], bool], describe_day: Callable[[dt.date], str],
           chunk_bytes: int) -> list[str]:
    """Text chunks of about chunk_bytes, split only between days, each day with a header saying its schedule."""
    days: list[str] = []
    for m in messages:
        if not days or not days[-1].startswith(f'## {m.ts.date().isoformat()}'):
            days.append(f'## {m.ts.date().isoformat()} ({m.ts:%a}) {describe_day(m.ts.date())}\n')
        who = f'{m.author} [ME]' if is_me(m) else m.author
        days[-1] += f'{m.ts:%H:%M} {who}: {m.text}\n'
    chunks: list[str] = []
    for day in days:
        if chunks and len((chunks[-1] + day).encode()) <= chunk_bytes:
            chunks[-1] += day
        else:
            chunks.append(day)
    return chunks

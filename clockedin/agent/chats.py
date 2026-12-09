"""Chat exports -> messages: WhatsApp (iOS bracket style, Android dash style, any day/month order, 12/24 h,
voice-note transcripts inline) and Teams JSON (plan §9.3)."""
import datetime as dt
import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Message:
    ts: dt.datetime  # local time, naive
    author: str
    text: str
    mine: bool | None = None  # Teams knows it; WhatsApp: decided by the chosen "me" author


_INVISIBLE = '‎‏‪‬﻿'
_STAMP = r'(\d{1,2})[/.](\d{1,2})[/.](\d{2,4}),?\s+(\d{1,2})[:.](\d{2})(?:[:.](\d{2}))?[\s ]?([AaPp]\.?[Mm]\.?)?'
IOS = re.compile(r'^\[' + _STAMP + r'\]\s(.*)$')
ANDROID = re.compile(r'^' + _STAMP + r'\s[-–]\s(.*)$')


def _author_text(rest: str) -> tuple[str | None, str]:
    """'Author: text' -> (author, text); system lines (encryption notice, joins) have no author."""
    if ': ' not in rest:
        return None, rest
    author, text = rest.split(': ', 1)
    return author.strip(), text


def parse_whatsapp(text: str) -> list[Message]:
    lines = [ln.strip(_INVISIBLE) for ln in text.splitlines()]
    head = [ln for ln in lines[:200] if ln]
    pattern = IOS if sum(bool(IOS.match(ln)) for ln in head) >= sum(bool(ANDROID.match(ln)) for ln in head) else ANDROID
    raw = []  # (a, b, year, h, m, s, ampm, rest)
    for ln in lines:
        m = pattern.match(ln)
        if m:
            raw.append(list(m.groups()))
        elif raw and ln:
            raw[-1][7] += '\n' + ln  # continuation of a multi-line message
    if not raw:
        raise ValueError('not a WhatsApp chat export')
    # day/month order: whichever position ever exceeds 12 is the day; otherwise 12 h exports are US (M/D)
    day_first = any(int(r[0]) > 12 for r in raw) or not (any(int(r[1]) > 12 for r in raw) or any(r[6] for r in raw))
    out = []
    for a, b, y, h, mi, sec, ampm, rest in raw:
        day, month = (int(a), int(b)) if day_first else (int(b), int(a))
        year, hour = int(y) + (2000 if len(y) == 2 else 0), int(h)
        if ampm:
            hour = hour % 12 + (12 if ampm[0] in 'pP' else 0)
        author, body = _author_text(rest)
        if author is None:
            continue
        try:
            ts = dt.datetime(year, month, day, hour, int(mi), int(sec or 0))
        except ValueError:
            continue  # impossible date: skip the line, keep the rest
        out.append(Message(ts, author, body.strip(_INVISIBLE)))
    return out


def parse_teams(data, tz) -> list[Message]:
    """[{"dt": UTC ISO, "author", "mine", "text", ...}] from the Teams scraper."""
    if not isinstance(data, list) or (data and not isinstance(data[0], dict)):
        raise ValueError('not a Teams export (expected a list of messages)')
    out = []
    for m in data:
        try:
            ts = dt.datetime.fromisoformat(m['dt'].replace('Z', '+00:00')).astimezone(tz).replace(tzinfo=None)
        except (KeyError, ValueError, AttributeError):
            continue
        out.append(Message(ts, (m.get('author') or '').strip(), (m.get('text') or '').strip(), bool(m.get('mine'))))
    return out


def read_chat(path: Path, tz=None) -> tuple[str, list[Message]]:
    """('whatsapp' | 'teams', messages sorted by time)."""
    raw = path.read_bytes()
    text = raw.decode('utf-8-sig', errors='replace')
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        if path.suffix.lower() == '.json':
            raise ValueError(f'not a valid JSON file: {e}') from None
        data = None  # a text export (iOS WhatsApp lines also start with '[')
    kind, msgs = ('teams', parse_teams(data, tz)) if data is not None else ('whatsapp', parse_whatsapp(text))
    return kind, sorted(msgs, key=lambda m: m.ts)


def authors(messages: list[Message]) -> list[str]:
    """Most active first."""
    return [a for a, _ in Counter(m.author for m in messages).most_common()]


def guess_me(messages: list[Message], aliases: list[str]) -> str | None:
    """Teams 'mine' flag, a configured alias, or WhatsApp's own label for the exporting user."""
    mine = Counter(m.author for m in messages if m.mine)
    if mine:
        return mine.most_common(1)[0][0]
    names = set(authors(messages))
    for alias in [*aliases, 'Tu', 'You']:
        if alias in names:
            return alias
    return None

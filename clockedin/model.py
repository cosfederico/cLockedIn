"""Time and interval helpers. All times are 'HH:MM' strings or minutes since midnight."""
import re

_HHMM = re.compile(r'(\d{1,2}):(\d\d)')


def to_min(hhmm: str) -> int:
    """'HH:MM' -> minutes since midnight."""
    m = _HHMM.fullmatch(hhmm.strip())
    if not m:
        raise ValueError(f'not a time: {hhmm!r}')
    h, mi = int(m[1]), int(m[2])
    if h > 23 or mi > 59:
        raise ValueError(f'not a time: {hhmm!r}')
    return h * 60 + mi


def interval_minutes(start: str, end: str) -> int:
    """Length of [start, end); end <= start means the interval crosses midnight."""
    return (to_min(end) - to_min(start)) % (24 * 60)


def parse_hours(txt: str) -> int | None:
    """Hours cell -> minutes. Accepts '8', '7.5', '7,5', '8:06'. Returns None if not a number."""
    txt = txt.strip().replace(',', '.')
    if m := re.fullmatch(r'(\d+):(\d\d)', txt):
        return int(m[1]) * 60 + int(m[2])
    if re.fullmatch(r'\d+(\.\d+)?', txt):
        return round(float(txt) * 60)
    return None


def fmt_hours(minutes: int, signed: bool = False) -> str:
    """Minutes -> '8' when whole hours, else 'h:mm'. Negative values get '-'; signed=True adds '+' too."""
    sign, m = ('-', -minutes) if minutes < 0 else ('+' if signed else '', minutes)
    return f'{sign}{m // 60}' if m % 60 == 0 else f'{sign}{m // 60}:{m % 60:02d}'


# --- interval math: an interval is (start_min, end_min) on its calendar day; end may exceed 1440 ---
DAY = 24 * 60
Interval = tuple[int, int]


def to_interval(start: str, end: str) -> Interval:
    """'HH:MM' pair -> minutes; end < start means it crosses midnight (23:55-00:55 -> (1435, 1495))."""
    s, e = to_min(start), to_min(end)
    return (s, e + DAY if e < s else e)


def union(intervals) -> list[Interval]:
    """Sorted, merged, non-empty intervals."""
    out: list[Interval] = []
    for s, e in sorted(i for i in intervals if i[1] > i[0]):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def subtract(a, b) -> list[Interval]:
    """Parts of a not covered by b."""
    out: list[Interval] = []
    b = union(b)
    for s, e in union(a):
        cur = s
        for bs, be in b:
            if be <= cur or bs >= e:
                continue
            if bs > cur:
                out.append((cur, bs))
            cur = max(cur, be)
            if cur >= e:
                break
        if cur < e:
            out.append((cur, e))
    return out


def total(intervals) -> int:
    return sum(e - s for s, e in union(intervals))


def parse_intervals(text: str) -> list[tuple[str, str]]:
    """'09:00-13:00, 14:00-18:00' (also '9-13, 14-18') -> [('09:00', '13:00'), ('14:00', '18:00')].
    Empty text = no hours. Raises ValueError on bad, reversed or overlapping intervals."""
    out = []
    for part in filter(None, (p.strip() for p in text.replace(';', ',').split(','))):
        bits = [b.strip() for b in part.replace('–', '-').split('-')]
        if len(bits) != 2:
            raise ValueError(f'not an interval: {part!r} (write e.g. 09:00-13:00)')
        a, b = (to_min(x if ':' in x else f'{x}:00') for x in bits)
        if b <= a:
            raise ValueError(f'{part}: the end must be after the start')
        out.append((a, b))
    out.sort()
    if any(out[i][1] > out[i + 1][0] for i in range(len(out) - 1)):
        raise ValueError('the intervals overlap')
    return [(f'{a // 60:02d}:{a % 60:02d}', f'{b // 60:02d}:{b % 60:02d}') for a, b in out]


def format_intervals(intervals) -> str:
    return ', '.join(f'{s}-{e}' for s, e in intervals)

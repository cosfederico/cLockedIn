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


def fmt_hours(minutes: int) -> str:
    """Minutes -> '8' when whole hours, else 'h:mm'. Negative values get a leading '-'."""
    sign, m = ('-', -minutes) if minutes < 0 else ('', minutes)
    return f'{sign}{m // 60}' if m % 60 == 0 else f'{sign}{m // 60}:{m % 60:02d}'

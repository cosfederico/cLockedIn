"""Day editing used by the UI (plan §7): arrival/departure, lunch, absences, extra hours.

Every operation validates its input and writes in one transaction. Errors raise EditError with a message
meant for the user.
"""
import datetime as dt
from dataclasses import dataclass

from clockedin import db
from clockedin.db import transaction
from clockedin.docs.build_docx import hhmm, schedule_intervals
from clockedin.model import DAY, subtract, to_min, total
from clockedin.rules import Calendar, Schedule, day_figures, default_kind

SLOTS = ('m_in', 'm_out', 'a_in', 'a_out')  # MATTINO ENTRATA/USCITA, POMERIGGIO ENTRATA/USCITA


class EditError(ValueError):
    pass


def _t(text: str) -> str:
    """Normalise user input ('9:5' is rejected, '9:05' -> '09:05')."""
    try:
        return hhmm(to_min(text))
    except ValueError:
        raise EditError(f'not a time: {text!r} (use HH:MM)') from None


@dataclass
class DaySegments:
    main: list  # working-day segments (arrival .. departure), by start
    evening: list  # segments outside the schedule span (SERA)


def _ref(schedule: Schedule, date: dt.date):
    return schedule_intervals(schedule.standard(date) or schedule.reference())


def day_segments(conn, date: dt.date, schedule: Schedule) -> DaySegments:
    ref = _ref(schedule, date)
    start, end = (ref[0][0], ref[-1][1]) if ref else (9 * 60, 18 * 60)
    out = DaySegments([], [])
    for r in conn.execute("SELECT * FROM segment WHERE date = ? AND status != 'rejected' ORDER BY start",
                          (date.isoformat(),)):
        s = to_min(r['start'])
        e = None if r['end'] is None else to_min(r['end'])
        e = e + DAY if e is not None and e < s else e
        (out.evening if s >= end or (e is not None and e <= start) else out.main).append(r)
    return out


def lunch_window(schedule: Schedule, date: dt.date) -> tuple[int, int] | None:
    ref = _ref(schedule, date)
    return (ref[0][1], ref[1][0]) if len(ref) >= 2 and ref[0][1] < ref[1][0] else None


def _activity(conn, date: dt.date) -> str:
    """Activity of a new interval: where the day's latest one is (office or remote), else office."""
    row = conn.execute("SELECT activity FROM segment WHERE date = ? AND activity IN ('office', 'remote', 'trip') "
                       "AND status != 'rejected' ORDER BY start DESC LIMIT 1", (date.isoformat(),)).fetchone()
    return row['activity'] if row else 'office'


def _add(conn, date, start, end, activity, now, place_source=None):
    try:
        return db.add_segment(conn, date, start, end, activity, 'manual', now=now, place_source=place_source)
    except ValueError as e:
        raise EditError(str(e)) from None


def _update(conn, seg_id, **fields):
    try:
        db.update_segment(conn, seg_id, **fields)
    except ValueError as e:
        raise EditError(str(e)) from None


def _closed(r) -> tuple[int, int]:
    s, e = to_min(r['start']), to_min(r['end'])
    return s, e + DAY if e < s else e


def set_arrival(conn, date, text, schedule, now):
    t = _t(text)
    main = day_segments(conn, date, schedule).main
    if not main:
        _add(conn, date, t, None, _activity(conn, date), now)
    elif main[0]['end'] is not None and to_min(t) >= _closed(main[0])[1]:
        raise EditError('the clock-in must be before the end of the first interval')
    else:
        _update(conn, main[0]['id'], start=t)


def set_departure(conn, date, text, schedule, now):
    t = _t(text)
    main = day_segments(conn, date, schedule).main
    if not main:
        raise EditError('clock in first')
    last = main[-1]
    s, e = to_min(last['start']), to_min(t)
    if e <= s:
        raise EditError('the clock-out must be after the start of the last interval')
    win = lunch_window(schedule, date)
    with transaction(conn):
        if last['end'] is None and len(main) == 1 and win and s < win[0] and e > win[1]:
            # closing a live arrival with no break recorded: the schedule's lunch break is assumed taken (plan §2.2)
            _update(conn, last['id'], end=hhmm(win[0]))
            _add(conn, date, hhmm(win[1]), t, last['activity'], now, last['place_source'])
        else:
            _update(conn, last['id'], end=t)


def set_lunch(conn, date, start: str | None, minutes: int, schedule, now):
    """Lunch helper (plan §7.4): minutes=0 means skipped (one continuous interval)."""
    main = day_segments(conn, date, schedule).main
    if not main or any(r['end'] is None for r in main[:2]):
        raise EditError('clock in and out first')
    with transaction(conn):
        if not minutes:
            if len(main) >= 2:
                _update(conn, main[0]['id'], end=main[1]['end'])
                db.delete_segment(conn, main[1]['id'])
            return
        lo = to_min(_t(start))
        hi = lo + minutes
        if len(main) == 1:
            s, e = _closed(main[0])
            if not s < lo < hi < e:
                raise EditError('the lunch must fall inside the working interval')
            _update(conn, main[0]['id'], end=hhmm(lo))
            _add(conn, date, hhmm(hi), main[0]['end'], main[0]['activity'], now, main[0]['place_source'])
        else:
            (s, _), (_, e) = _closed(main[0]), _closed(main[1])
            if not s < lo < hi < e:
                raise EditError('the lunch must fall between clock-in and clock-out')
            _update(conn, main[0]['id'], end=hhmm(lo))
            _update(conn, main[1]['id'], start=hhmm(hi))


def set_cell(conn, date, slot: str, text: str, schedule, now):
    """Inline edit of a MATTINO/POMERIGGIO cell of the day table."""
    if slot not in SLOTS:
        raise ValueError(slot)
    main = day_segments(conn, date, schedule).main
    if not text.strip():
        if slot == 'a_out' and main and main[-1]['end'] is not None:
            _update(conn, main[-1]['id'], end=None)  # departure cleared: the day is open again
            return
        raise EditError('to remove times use "Clear day" or the day panel')
    if len(main) > 2:
        raise EditError('this day has more than two intervals: edit them in the day panel')
    if slot == 'm_in':
        return set_arrival(conn, date, text, schedule, now)
    if slot == 'a_out':
        return set_departure(conn, date, text, schedule, now)
    t = to_min(_t(text))
    win = lunch_window(schedule, date) or (13 * 60, 14 * 60)
    if slot == 'm_out':  # lunch start
        if len(main) == 2:
            if not to_min(main[0]['start']) < t <= to_min(main[1]['start']):
                raise EditError('the lunch start must be between clock-in and the afternoon start')
            return _update(conn, main[0]['id'], end=hhmm(t))
        if len(main) == 1 and main[0]['end'] is not None and _closed(main[0])[1] > t + (win[1] - win[0]):
            return set_lunch(conn, date, hhmm(t), win[1] - win[0], schedule, now)
        if len(main) == 1:
            return _update(conn, main[0]['id'], end=hhmm(t))
        raise EditError('clock in first')
    # a_in: lunch end / return
    if len(main) == 2:
        end = None if main[1]['end'] is None else _closed(main[1])[1]
        if not (_closed(main[0])[1] <= t and (end is None or t < end)):
            raise EditError('the afternoon start must be after the lunch start')
        return _update(conn, main[1]['id'], start=hhmm(t))
    if len(main) == 1 and main[0]['end'] is None:
        raise EditError('enter the lunch start (morning exit) first')
    if len(main) == 1 and _closed(main[0])[1] > t:  # one interval through lunch: split it
        lo = min(win[0], t - 1)
        return set_lunch(conn, date, hhmm(lo), t - lo, schedule, now)
    _add(conn, date, hhmm(t), None, _activity(conn, date), now)


def _upsert_day(conn, date, schedule, calendar, **changes):
    row = conn.execute('SELECT * FROM day WHERE date = ?', (date.isoformat(),)).fetchone()
    cur = dict(row) if row else {'kind': default_kind(date, schedule, calendar), 'permessi_min': 0, 'note': None,
                                  'sick_but_worked': 0, 'label': None}
    cur.update(changes)
    db.set_day(conn, date, cur['kind'], permessi_min=cur['permessi_min'], note=cur['note'],
               sick_but_worked=bool(cur['sick_but_worked']), label=cur['label'])


def set_note(conn, date, note: str | None, schedule, calendar):
    _upsert_day(conn, date, schedule, calendar, note=note or None)


ABSENCES = ('ferie', 'festivita', 'malattia', 'permesso')


def drop_autofill(conn, date) -> None:
    """Remove a day's automatic entries (Autofill: the contract schedule or arrival/departure guessed at runtime):
    real information about the day (an absence, imported times) replaces them. Manual entries stay."""
    conn.execute("DELETE FROM segment WHERE date = ? AND source = 'autofill'", (date.isoformat(),))


def set_absence(conn, first: dt.date, last: dt.date, kind: str, schedule: Schedule, calendar: Calendar, *,
                minutes: int | None = None, interval: tuple[str, str] | None = None,
                sick_but_worked: bool = False, label: str | None = None) -> list[dt.date]:
    """Mark scheduled days in [first, last]. Non-working days are skipped; public holidays inside a range of
    ferie/malattia stay festività. Partial permesso: `interval` (from, to) counts only its part inside each day's
    contract schedule (e.g. 12:00-15:00 with lunch 13-14 = 2 h); or `minutes`. `label`: what the documents
    say on whole days off, instead of the kind's text. Returns the days changed."""
    if kind not in ABSENCES:
        raise EditError(f'unknown absence {kind!r}')
    leave = None
    if interval is not None:
        if kind != 'permesso':
            raise EditError('a time range is only for a partial permesso')
        a, b = to_min(_t(interval[0])), to_min(_t(interval[1]))
        if b <= a:
            raise EditError('the leave must end after it starts')
        leave = [(a, b)]
    if last < first:
        raise EditError('the end date is before the start date')
    if minutes is not None and (kind != 'permesso' or minutes <= 0):
        raise EditError('hours are only for a partial permesso, and must be positive')
    changed = []
    with transaction(conn):
        d = first
        while d <= last:
            contract = sum(e - s for s, e in schedule_intervals(schedule.contract(d)))
            if contract:
                if leave is not None:
                    hours = schedule_intervals(schedule.contract(d))
                    minutes = total(hours) - total(subtract(hours, leave))
                    if not minutes:
                        raise EditError(f'{d:%d/%m}: the leave is outside the working hours')
                if kind != 'festivita' and calendar.holiday(d) and minutes is None:
                    _upsert_day(conn, d, schedule, calendar, kind='festivita')
                elif kind == 'permesso' and minutes is not None:
                    if minutes > contract:
                        raise EditError(f'{d:%d/%m}: the permesso is longer than the working day')
                    _upsert_day(conn, d, schedule, calendar, kind='workday', permessi_min=minutes, label=None)
                elif kind == 'permesso':
                    _upsert_day(conn, d, schedule, calendar, kind='permesso_full', permessi_min=contract,
                                label=label)
                elif kind == 'malattia' and sick_but_worked:
                    _upsert_day(conn, d, schedule, calendar, kind='workday', sick_but_worked=1, permessi_min=0,
                                label=None)
                else:
                    _upsert_day(conn, d, schedule, calendar, kind=kind, permessi_min=0, sick_but_worked=0,
                                label=label)
                if kind != 'permesso' or minutes is None:  # a whole day off: no autofilled hours on it
                    if not (kind == 'malattia' and sick_but_worked):
                        drop_autofill(conn, d)
                changed.append(d)
            d += dt.timedelta(days=1)
    return changed


def clear_day(conn, date: dt.date) -> None:
    """Remove the day's times and absence: back to the plain schedule."""
    with transaction(conn):
        conn.execute('DELETE FROM segment WHERE date = ?', (date.isoformat(),))
        conn.execute('DELETE FROM day WHERE date = ?', (date.isoformat(),))


def add_extra(conn, date, start, end, activity, note, private, now) -> int:
    try:
        return db.add_segment(conn, date, _t(start), _t(end), activity, 'manual', note=note or None,
                              note_private=private, now=now)
    except ValueError as e:
        raise EditError(str(e)) from None


def extra_preview(conn, date, start, end, schedule, calendar, exclude_id: int | None = None) -> tuple[int, int]:
    """The day's extra before and after adding [start, end) (live preview in the extra dialog)."""
    rows = [r for r in conn.execute("SELECT id, start, \"end\" FROM segment WHERE date = ? AND \"end\" IS NOT NULL"
                                    " AND status IN ('confirmed', 'autofill_pending')", (date.isoformat(),))
            if r['id'] != exclude_id]
    day = conn.execute('SELECT * FROM day WHERE date = ?', (date.isoformat(),)).fetchone()
    kind = day['kind'] if day else default_kind(date, schedule, calendar)
    permessi = day['permessi_min'] if day else 0
    segs = [(r['start'], r['end']) for r in rows]
    before = day_figures(date, kind, segs, permessi, schedule).extra
    return before, day_figures(date, kind, segs + [(_t(start), _t(end))], permessi, schedule).extra


def edit_segment(conn, seg_id: int, start: str, end: str | None, activity: str, note: str, private: bool) -> None:
    """A new activity is the user's choice: no location check changes it afterwards."""
    row = conn.execute('SELECT activity FROM segment WHERE id = ?', (seg_id,)).fetchone()
    moved = {'place_source': 'user', 'site': None} if row and row['activity'] != activity else {}
    _update(conn, seg_id, start=_t(start), end=_t(end) if end else None, activity=activity, note=note or None,
            note_private=int(private), **moved)


def confirm_segment(conn, seg_id: int) -> None:
    """Accept a proposed / autofilled entry."""
    _update(conn, seg_id, status='confirmed')


def missing_days(conn, first: dt.date, last: dt.date, schedule: Schedule, calendar: Calendar,
                 now: dt.date, partial: bool = False) -> list[dt.date]:
    """Past working days in [first, last] with no times and no leave: what Autofill would fill. partial: also days
    with some times, where part of the contract schedule is still to fill."""
    last = min(last, now - dt.timedelta(days=1))
    rng = (first.isoformat(), last.isoformat())
    days = {r['date']: r for r in conn.execute('SELECT * FROM day WHERE date BETWEEN ? AND ?', rng)}
    busy = {r['date'] for r in conn.execute(
        "SELECT DISTINCT date FROM segment WHERE date BETWEEN ? AND ? AND status != 'rejected'", rng)}
    out, d = [], first
    while d <= last:
        row = days.get(d.isoformat())
        kind = row['kind'] if row else default_kind(d, schedule, calendar)
        if kind == 'workday' and not (row and row['permessi_min']) \
                and (any(_to_fill(conn, d, schedule)) if partial else d.isoformat() not in busy and schedule.contract(d)):
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def _to_fill(conn, date: dt.date, schedule: Schedule) -> tuple[list, list]:
    """What the contract schedule adds to a day without changing any recorded time: ends for open intervals
    [(id, 'HH:MM')], and the contract intervals with no recorded time in them [('HH:MM', 'HH:MM')]."""
    ds = day_segments(conn, date, schedule)
    rows = sorted(ds.main + ds.evening, key=lambda r: r['start'])
    contract = schedule_intervals(schedule.contract(date))
    ends, recorded = [], []
    for i, r in enumerate(rows):
        if r['end'] is not None:
            recorded.append(_closed(r))
            continue
        start = to_min(r['start'])
        end = next((e for _, e in contract if e > start), None)  # clocked in at 9:30: until the lunch break
        if end is None:  # clocked in after the schedule end: still running
            continue
        if i + 1 < len(rows):
            end = min(end, to_min(rows[i + 1]['start']))
        if end > start:
            ends.append((r['id'], hhmm(end)))
            recorded.append((start, end))
    return ends, [(hhmm(s), hhmm(e)) for s, e in contract if not any(a < e and b > s for a, b in recorded)]


def autofill(conn, days: list[dt.date], schedule: Schedule, now: dt.date) -> int:
    """Complete the given days with their contract schedule (source 'autofill', so it stays recognisable). Recorded
    times stay as they are; the new hours are where the day's others are (office, remote...)."""
    n = 0
    with db.origin(conn, 'autofill'), transaction(conn):
        for d in days:
            activity = _activity(conn, d)
            chosen = conn.execute('SELECT place_source FROM segment WHERE date = ? AND activity = ? AND '
                                  "status != 'rejected' ORDER BY start DESC LIMIT 1", (d.isoformat(), activity)).fetchone()
            ends, times = _to_fill(conn, d, schedule)
            for seg_id, end in ends:
                _update(conn, seg_id, end=end)
            for s, e in times:
                db.add_segment(conn, d, s, e, activity, 'autofill', now=now,
                               place_source=chosen and chosen['place_source'])
            n += len(ends) + len(times)
    return n

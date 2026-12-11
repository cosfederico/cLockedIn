"""Background behaviour without Qt (plan §8): reminders, missing-entry check, live autofill, event log.

The Qt layer (clockedin.ui.tray) calls these from a 30 s timer; everything here takes the time as an argument
so it can be tested with a fake clock.
"""
import datetime as dt
import json
from dataclasses import dataclass

from clockedin import day_edit as de
from clockedin.db import add_segment, get_setting, origin, set_setting, transaction, update_segment
from clockedin.docs.build_docx import hhmm, schedule_intervals
from clockedin.model import DAY, to_min
from clockedin.rules import COUNTED_STATUSES, Calendar, Schedule, default_kind


def log(conn, kind: str, payload: dict | None = None, at: dt.datetime | None = None) -> None:
    with transaction(conn):
        conn.execute('INSERT INTO event_log VALUES (?, ?, ?)', ((at or dt.datetime.now()).isoformat(timespec='seconds'),
                                                                kind, payload and json.dumps(payload)))


def first_event_time(conn, kind: str, day: dt.date) -> str | None:
    """'HH:MM' of the first event of this kind on that day (e.g. today's first launch)."""
    row = conn.execute('SELECT min(ts) FROM event_log WHERE kind = ? AND ts LIKE ?',
                       (kind, f'{day.isoformat()}%')).fetchone()
    return row[0][11:16] if row and row[0] else None


def last_event_time(conn, kind: str, day: dt.date) -> str | None:
    row = conn.execute('SELECT max(ts) FROM event_log WHERE kind = ? AND ts LIKE ?',
                       (kind, f'{day.isoformat()}%')).fetchone()
    return row[0][11:16] if row and row[0] else None


ACTIVE = ('launch', 'active')  # event kinds that mean "the computer is in use": app start, unlock, wake


def first_active_time(conn, day: dt.date, after: str | None = None) -> str | None:
    """'HH:MM' the computer was first in use that day (app start, sign-in, unlock, wake), or first after `after`."""
    row = conn.execute(f"SELECT min(ts) FROM event_log WHERE kind IN {ACTIVE} AND ts LIKE ? AND substr(ts, 12, 5) > ?",
                       (f'{day.isoformat()}%', after or '')).fetchone()
    return row[0][11:16] if row and row[0] else None


@dataclass
class DayStatus:
    workday: bool
    has_arrival: bool
    open: bool  # clocked in, not out yet
    start: int | None  # expected schedule start / end, minutes
    end: int | None
    departure: int | None = None  # clocked out at (minutes), when the day is closed
    lunch_from: int | None = None  # lunch break started from the tray, still running
    lunch_len: int = 60  # the schedule's lunch break


def day_status(conn, day: dt.date, schedule: Schedule, calendar: Calendar) -> DayStatus:
    row = conn.execute('SELECT kind FROM day WHERE date = ?', (day.isoformat(),)).fetchone()
    kind = row['kind'] if row else default_kind(day, schedule, calendar)
    main = de.day_segments(conn, day, schedule).main
    ref = schedule_intervals(schedule.standard(day))
    open_ = any(r['end'] is None for r in main)
    lunch = de.lunch_window(schedule, day)
    lunch_from = to_min(main[0]['end']) if at_lunch(conn, day, schedule) else None
    closed = main and not open_ and lunch_from is None
    return DayStatus(kind == 'workday' and bool(ref), bool(main), open_, ref[0][0] if ref else None,
                     ref[-1][1] if ref else None, to_min(main[-1]['end']) if closed else None, lunch_from,
                     lunch[1] - lunch[0] if lunch else 60)


class Reminders:
    """Which reminder is due at `now` (plan §8.2-8.3). Each slot fires once; started late, only the last one."""

    def __init__(self, arrival=True, arrival_every=10, departure=True, evening_lead=10, evening_repeat=15,
                 lunch=True, extra=True, overtime=10):
        self.arrival, self.arrival_every = arrival, max(1, arrival_every)
        self.departure, self.evening_lead, self.evening_repeat = departure, evening_lead, max(1, evening_repeat)
        self.lunch, self.extra, self.overtime = lunch, extra, overtime
        self.fired: set = set()
        self.not_today: dt.date | None = None  # the user chose "not today": no more reminders that day

    @classmethod
    def from_settings(cls, conn) -> 'Reminders':
        return cls(*(get_setting(conn, f'reminders.{k}') for k in (
            'arrival', 'arrival_every_min', 'departure', 'evening_lead_min', 'evening_repeat_min', 'lunch', 'extra',
            'overtime_min')))

    def due(self, now: dt.datetime, st: DayStatus) -> str | None:
        """'arrival', 'departure', 'lunch' or None. Departure reminders don't wait for the clock-in (their window
        asks for both); from then on they replace the arrival ones. 'lunch': still at lunch past its length."""
        if not st.workday or st.start is None or self.not_today == now.date():
            return None
        m, day = now.hour * 60 + now.minute, now.date()
        over = None if st.lunch_from is None else st.lunch_from + st.lunch_len + self.overtime
        if self.lunch and over is not None and m >= over:
            return self._fire('lunch', day, (m - over) // self.evening_repeat)
        first = st.end - self.evening_lead
        if self.departure and (st.open or not st.has_arrival) and m >= first:
            slot = 0 if m < st.end else 1 + (m - st.end) // self.evening_repeat
            return self._fire('departure', day, slot)
        if self.arrival and not st.has_arrival and m >= st.start:
            return self._fire('arrival', day, (m - st.start) // self.arrival_every)
        return None

    def on_active(self, now: dt.datetime, st: DayStatus) -> str | None:
        """The computer was just started, unlocked or woken up: 'arrival' (not clocked in yet, from an hour before
        the schedule), 'back' (at lunch) or 'extra' (clocked out more than the overtime threshold ago). Once a day."""
        if not st.workday or st.start is None or self.not_today == now.date():
            return None
        m, day = now.hour * 60 + now.minute, now.date()
        if self.arrival and not st.has_arrival and st.start - 60 <= m < st.end:
            return self._fire('arrival', day, 'active')
        if self.lunch and st.lunch_from is not None and m > st.lunch_from:
            return self._fire('back', day, 'active')
        if self.extra and st.departure is not None and m >= st.departure + self.overtime:
            return self._fire('extra', day, 'active')
        return None

    def _fire(self, kind, day, slot):
        if slot is None or (kind, day, slot) in self.fired:
            return None
        self.fired.add((kind, day, slot))
        return kind


def at_lunch(conn, day: dt.date, schedule: Schedule) -> bool:
    """Lunch break started from the tray and not finished: the morning is closed, nothing after it yet."""
    main = de.day_segments(conn, day, schedule).main
    return get_setting(conn, 'tray.lunch_date') == day.isoformat() and len(main) == 1 and main[0]['end'] is not None


def start_lunch(conn, day: dt.date, at: str, schedule: Schedule) -> None:
    main = de.day_segments(conn, day, schedule).main
    if len(main) != 1 or main[0]['end'] is not None:
        raise de.EditError('a lunch break starts after clocking in, before any other break or clocking out')
    de.set_cell(conn, day, 'm_out', at, schedule, day)
    set_setting(conn, 'tray.lunch_date', day.isoformat())


def finish_lunch(conn, day: dt.date, at: str, schedule: Schedule) -> None:
    if not at_lunch(conn, day, schedule):
        raise de.EditError('no lunch break in progress')
    de.set_cell(conn, day, 'a_in', at, schedule, day)
    set_setting(conn, 'tray.lunch_date', None)


def _spans(conn, day: dt.date) -> list[tuple[int, int | None]]:
    """Counted intervals of a day in minutes (end past midnight > 1440; None = still open)."""
    out = []
    for r in conn.execute(f'SELECT start, "end" FROM segment WHERE date = ? AND status IN {COUNTED_STATUSES}',
                          (day.isoformat(),)):
        s, e = to_min(r['start']), None if r['end'] is None else to_min(r['end'])
        out.append((s, e + DAY if e is not None and e < s else e))
    return out


def worked_minutes(conn, now: dt.datetime) -> int:
    """Time worked today so far, an open interval counted until now."""
    m = now.hour * 60 + now.minute
    return sum((max(s, m) if e is None else e) - s for s, e in _spans(conn, now.date()))


def rest_before(conn, day: dt.date) -> int | None:
    """Minutes between the previous day's last clock-out and this day's first clock-in."""
    starts = [s for s, _ in _spans(conn, day)]
    ends = [e for _, e in _spans(conn, day - dt.timedelta(days=1)) if e is not None]
    return min(starts) + DAY - max(ends) if starts and ends else None


def proposals_count(conn) -> int:
    return conn.execute("SELECT count(*) FROM segment WHERE status = 'proposed'").fetchone()[0]


def last_workday_of_month(conn, day: dt.date, schedule: Schedule, calendar: Calendar) -> bool:
    if not day_status(conn, day, schedule, calendar).workday:
        return False
    d = day + dt.timedelta(days=1)
    while d.month == day.month:
        if day_status(conn, d, schedule, calendar).workday:
            return False
        d += dt.timedelta(days=1)
    return True


def unsent_month(conn, day: dt.date) -> tuple[int, int] | None:
    """Last month, if it was tracked here and none of its timesheets is marked as sent."""
    from clockedin.archive import index
    y, m = (day.year - 1, 12) if day.month == 1 else (day.year, day.month - 1)
    first = get_setting(conn, 'app.first_run')
    if not first or dt.date.fromisoformat(first) >= day.replace(day=1):
        return None
    return None if any(d['status'] == 'inviato' for d in index.current_documents(conn, y, m)) else (y, m)


def changed_after_sending(conn) -> list:
    """Timesheets marked as sent whose month changed since they were made."""
    from clockedin.archive import index
    return [d for d in conn.execute("SELECT * FROM document WHERE status = 'inviato' AND month IS NOT NULL "
                                    'ORDER BY year, month') if index.is_stale(conn, d)]


def missing_entries(conn, schedule: Schedule, calendar: Calendar, today: dt.date) -> list[tuple[dt.date, str]]:
    """Past working days, since the first launch, with no times ('times') or no departure ('departure'),
    except the ones the user chose to leave empty (plan §8.7)."""
    first = get_setting(conn, 'app.first_run')
    since = max(dt.date.fromisoformat(first) if first else today, today - dt.timedelta(days=62))
    ignored = set() if get_setting(conn, 'reminders.missing_include_empty') else \
        set(get_setting(conn, 'background.ignored_missing'))
    out, d = [], since
    while d < today:
        if d.isoformat() not in ignored:
            st = day_status(conn, d, schedule, calendar)
            row = conn.execute('SELECT permessi_min FROM day WHERE date = ?', (d.isoformat(),)).fetchone()
            covered = row and row['permessi_min'] >= sum(e - s for s, e in schedule_intervals(schedule.contract(d)))
            if st.workday and st.open:
                out.append((d, 'departure'))
            elif st.workday and not st.has_arrival and not covered:
                out.append((d, 'times'))
        d += dt.timedelta(days=1)
    return out


def leave_empty(conn, days: list[dt.date]) -> None:
    ignored = set(get_setting(conn, 'background.ignored_missing')) | {d.isoformat() for d in days}
    set_setting(conn, 'background.ignored_missing', sorted(ignored))


def autofill_arrival(conn, day: dt.date, at: str, schedule: Schedule, calendar: Calendar) -> bool:
    """Autofill on: today's arrival = first launch, marked to review (plan §8.9)."""
    st = day_status(conn, day, schedule, calendar)
    if not st.workday or st.has_arrival:
        return False
    with origin(conn, 'autofill'), transaction(conn):
        de._add(conn, day, at, None, de._activity(conn, day), day)
        conn.execute("UPDATE segment SET source = 'autofill', status = 'autofill_pending' WHERE date = ? AND "
                     '"end" IS NULL', (day.isoformat(),))
    return True


def close_open(conn, day: dt.date, at: str, schedule: Schedule, mark_autofill: bool) -> bool:
    """Record the departure of an open day at `at` (exit, shutdown). mark_autofill: the user didn't type it."""
    main = de.day_segments(conn, day, schedule).main
    if not main or main[-1]['end'] is not None:
        return False
    before = {r['id'] for r in conn.execute('SELECT id FROM segment WHERE date = ?', (day.isoformat(),))}
    with origin(conn, 'autofill' if mark_autofill else 'user'), transaction(conn):
        de.set_departure(conn, day, at, schedule, day)
        if mark_autofill:
            changed = [main[-1]['id']] + [r['id'] for r in conn.execute(
                'SELECT id FROM segment WHERE date = ?', (day.isoformat(),)) if r['id'] not in before]
            conn.executemany("UPDATE segment SET source = 'autofill', status = 'autofill_pending' WHERE id = ?",
                             [(i,) for i in changed])
    return True


def pending_autofill(conn) -> list:
    return list(conn.execute("SELECT * FROM segment WHERE status = 'autofill_pending' ORDER BY date, start"))


def accept_autofill(conn, ids: list[int] | None = None) -> None:
    """Confirm autofilled entries (all, or the given ids). They keep source 'autofill' as a badge."""
    with transaction(conn):
        if ids is None:
            conn.execute("UPDATE segment SET status = 'confirmed' WHERE status = 'autofill_pending'")
        else:
            conn.executemany("UPDATE segment SET status = 'confirmed' WHERE id = ?", [(i,) for i in ids])


def on_shutdown(conn, now: dt.datetime, schedule: Schedule) -> None:
    """Windows is shutting down: no time for a dialog (plan §8.6). Today still open: this is the departure,
    marked as autofilled so it can be checked at the next start."""
    if get_setting(conn, 'autofill.departure_on_shutdown'):
        close_open(conn, now.date(), departure_time(conn, now), schedule, mark_autofill=True)
    log(conn, 'shutdown', at=now)


# --- location (plan §8.8): Office or Remote for today's hours, from the distance to the nearest office -------------

def open_segment(conn, day: dt.date):
    """The interval running now (clocked in, not out yet), if any."""
    return conn.execute("SELECT * FROM segment WHERE date = ? AND \"end\" IS NULL AND status != 'rejected' "
                        'ORDER BY start DESC LIMIT 1', (day.isoformat(),)).fetchone()


def to_locate(conn, day: dt.date) -> list:
    """The day's office / remote hours waiting for a location check: the running interval (clock-in, autofill at
    start, back from lunch) and autofilled hours. Not the ones already checked or changed by hand."""
    return list(conn.execute("SELECT * FROM segment WHERE date = ? AND place_source IS NULL AND status != 'rejected' "
                             "AND activity IN ('office', 'remote') AND (\"end\" IS NULL OR source = 'autofill')",
                             (day.isoformat(),)))


DENSE_MIN = 5  # checks in the last half hour before the schedule end: the clock-out time comes from them
RECHECK = dt.timedelta(minutes=2)  # a first reading away from the office, or one too imprecise, is checked again


def location_due(conn, now: dt.datetime, schedule: Schedule, last: dt.datetime | None, failed: set,
                 recheck: dt.datetime | None = None) -> str | None:
    """Why to ask for the position now, or None.
    'clock_in': hours to locate (see to_locate) whose check has not failed yet (`failed`: their ids).
    'periodic': `recheck` time reached; or still clocked in and the last check was `location.every_min` ago
    (DENSE_MIN around the lunch break and in the half hour before the schedule end, `location.overtime_every_min`
    after it); at lunch out of the office, every DENSE_MIN (back yet?). On remote days only with
    `location.remote_days`, or to retry a check that failed."""
    from clockedin.location import offices
    if not get_setting(conn, 'location.enabled') or not offices(conn):
        return None
    day = now.date()
    pending = to_locate(conn, day)
    if any(r['id'] not in failed for r in pending):
        return 'clock_in'
    seg = open_segment(conn, day)
    lunch = seg is None and _out_to_lunch(conn, day, schedule)
    if recheck is not None and now >= recheck and (seg is not None or pending or lunch):
        return 'periodic'
    if not get_setting(conn, 'location.periodic') or not (lunch or seg and seg['activity'] in ('office', 'remote')):
        return None
    if seg and seg['activity'] == 'remote' and seg['place_source'] and not get_setting(conn, 'location.remote_days'):
        return None
    ref = schedule_intervals(schedule.standard(day))
    m = now.hour * 60 + now.minute
    every = (DENSE_MIN if lunch or (seg['activity'] == 'office' and _lunch_time(conn, now, schedule)) else
             get_setting(conn, 'location.every_min') if not ref or m < ref[-1][1] - 30 else
             DENSE_MIN if m < ref[-1][1] else get_setting(conn, 'location.overtime_every_min'))
    return 'periodic' if last is None or now - last >= dt.timedelta(minutes=max(1, every)) else None


def _lunch_time(conn, now: dt.datetime, schedule: Schedule) -> bool:
    """Around the schedule's lunch break (from 30 min before it to its end), no break recorded yet today."""
    win = de.lunch_window(schedule, now.date())
    return bool(win) and win[0] - 30 <= now.hour * 60 + now.minute <= win[1] \
        and len(de.day_segments(conn, now.date(), schedule).main) == 1


def _out_to_lunch(conn, day: dt.date, schedule: Schedule) -> bool:
    """At a lunch break (started from the tray or a notification) after a morning at the office."""
    return at_lunch(conn, day, schedule) and de.day_segments(conn, day, schedule).main[0]['activity'] == 'office'


def forget_positions(conn, day: dt.date) -> None:
    """Readings are needed only on their day (the last time seen at the office): older ones are deleted, so no
    trail of distances builds up in the database."""
    with transaction(conn):
        conn.execute("DELETE FROM event_log WHERE kind = 'geo' AND ts < ?", (day.isoformat(),))


def _last_near(conn, day: dt.date) -> bool | None:
    """The outcome of the day's latest decisive reading (None: none yet)."""
    row = conn.execute("SELECT json_extract(payload, '$.near') FROM event_log WHERE kind = 'geo' AND ts LIKE ? AND "
                       "json_extract(payload, '$.near') IS NOT NULL ORDER BY ts DESC LIMIT 1",
                       (f'{day.isoformat()}%',)).fetchone()
    return None if row is None else bool(row[0])


def record_position(conn, now: dt.datetime, distance_m: float, accuracy_m: float = 0,
                    schedule: Schedule | None = None, office: str | None = None, trip: bool = False) -> str | None:
    """A position, `accuracy_m` its uncertainty, `distance_m` to the nearest office, named `office`; `trip`: far from
    home and every office (see location.trip_km). With `schedule`, lunch breaks are told apart from leaving. Logged
    as distance and outcome only, never coordinates. Returns:
    'unsure': too imprecise to tell (see location.verdict): nothing changes, the caller checks again soon;
    'located': today's hours to locate become Office (with the office's name) or Remote, confirmed by location;
    'trip': located Remote, far from home and every office, no business trip today yet (the caller asks);
    'away': clocked in at the office, away for the first time: the caller checks again soon (one reading can be off);
    'left': away twice in a row (the caller asks whether you clocked out);
    'lunch': the same around the lunch break, no break recorded yet (the caller offers to start one);
    'back': at the office again during a lunch break (the caller offers to end it);
    'arrived': clocked in remotely and at an office now (with `location.remote_days`): Office from now on."""
    from clockedin.location import verdict
    near = verdict(distance_m, accuracy_m, get_setting(conn, 'location.radius_m'))
    forget_positions(conn, now.date())
    before = _last_near(conn, now.date())
    log(conn, 'geo', {'distance_m': round(distance_m), 'accuracy_m': round(accuracy_m), 'near': near}, at=now)
    if near is None:
        return 'unsure'
    pending = to_locate(conn, now.date())
    if pending:
        on_trip = trip and not near and conn.execute("SELECT 1 FROM segment WHERE date = ? AND activity = 'trip'",
                                                     (now.date().isoformat(),)).fetchone() is not None
        with origin(conn, 'location'), transaction(conn):
            for r in pending:
                update_segment(conn, r['id'], activity='office' if near else 'trip' if on_trip else 'remote',
                               place_source='location', site=office if near else None)
        return 'trip' if trip and not near and not on_trip else 'located'
    seg = open_segment(conn, now.date())
    if seg is None:
        return 'back' if near and schedule and _out_to_lunch(conn, now.date(), schedule) else None
    if seg['activity'] == 'office' and not near:
        if before is not False:
            return 'away'
        return 'lunch' if schedule and _lunch_time(conn, now, schedule) else 'left'
    if seg['activity'] == 'remote' and near and get_setting(conn, 'location.remote_days'):
        _split(conn, seg, hhmm(now.hour * 60 + now.minute), 'office', office)
        return 'arrived'
    return None


def _split(conn, seg, at: str, activity: str, site: str | None = None) -> None:
    """The running interval stops at `at` and a new one with `activity` (confirmed by location, at office `site`)
    runs from there; all of it changes if it started at or after `at`."""
    with origin(conn, 'location'), transaction(conn):
        if to_min(at) <= to_min(seg['start']):
            update_segment(conn, seg['id'], activity=activity, place_source='location', site=site)
            return
        update_segment(conn, seg['id'], end=at)
        add_segment(conn, dt.date.fromisoformat(seg['date']), at, None, activity, seg['source'], status=seg['status'],
                    place_source='location', site=site)


def mark_trip(conn, day: dt.date) -> int:
    """A business trip: the day's remote hours confirmed by location become trip hours. Returns how many."""
    with origin(conn, 'location'), transaction(conn):
        return conn.execute("UPDATE segment SET activity = 'trip', updated_at = datetime('now') WHERE date = ? AND "
                            "activity = 'remote' AND place_source = 'location'", (day.isoformat(),)).rowcount


def still_working(conn, now: dt.datetime, schedule: Schedule) -> str | None:
    """Away from the office, not clocked out, still working: the time since you were last seen at the office is
    Remote. If you left after the schedule end, the overtime is Remote from the schedule end. Returns that time."""
    day = now.date()
    seg = open_segment(conn, day)
    if seg is None:
        return None
    left = last_near_time(conn, day) or hhmm(now.hour * 60 + now.minute)
    ref = schedule_intervals(schedule.standard(day))
    at = hhmm(ref[-1][1]) if ref and to_min(left) >= ref[-1][1] else left
    _split(conn, seg, at, 'remote')
    return at


def last_near_time(conn, day: dt.date) -> str | None:
    """'HH:MM' of the last position near an office that day (departure by position)."""
    row = conn.execute("SELECT max(ts) FROM event_log WHERE kind = 'geo' AND ts LIKE ? AND "
                       "json_extract(payload, '$.near') = 1", (f'{day.isoformat()}%',)).fetchone()
    return row[0][11:16] if row and row[0] else None


def departure_time(conn, now: dt.datetime) -> str:
    """Autofilled departure: exit time, or the last time seen at the office if the user chose that."""
    if get_setting(conn, 'autofill.departure_from_location') and get_setting(conn, 'location.enabled'):
        seen = last_near_time(conn, now.date())
        if seen:
            return seen
    return hhmm(now.hour * 60 + now.minute)

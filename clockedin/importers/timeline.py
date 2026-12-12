"""Google Timeline export (on-device JSON) -> office departures after the schedule end as proposals (plan §9.2).

Format: {"semanticSegments": [{"startTime", "endTime", "visit": {"topCandidate": {"placeLocation":
{"latLng": "45.46°, 9.19°"}}}}, ...]}. Only visits are used.
"""
import datetime as dt
import json
import math
from dataclasses import dataclass
from pathlib import Path

from clockedin.db import get_setting
from clockedin.docs.build_docx import schedule_intervals
from clockedin.importers.common import Proposal, local_tz
from clockedin.model import union
from clockedin.rules import Calendar, Schedule, default_kind


@dataclass
class Visit:
    start: dt.datetime
    end: dt.datetime
    lat: float
    lon: float


def read_visits(path: Path, tz) -> list[Visit]:
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise ValueError(f'not a JSON file: {e}') from None
    segments = data.get('semanticSegments') if isinstance(data, dict) else None
    if segments is None:
        raise ValueError('not a Google Timeline export (no "semanticSegments")')
    visits = []
    for seg in segments:
        v = seg.get('visit')
        if not v:
            continue
        try:
            lat, lon = (float(x.strip().rstrip('°')) for x in v['topCandidate']['placeLocation']['latLng'].split(','))
            start, end = (dt.datetime.fromisoformat(seg[k]).astimezone(tz).replace(tzinfo=None)
                          for k in ('startTime', 'endTime'))
        except (KeyError, ValueError, AttributeError):
            continue  # a malformed visit is skipped, not fatal
        visits.append(Visit(start, end, lat, lon))
    return sorted(visits, key=lambda v: v.start)


def distance_m(lat, lon, lat0, lon0) -> float:
    """Equirectangular approximation: plenty for a few hundred metres."""
    return math.hypot((lat - lat0) * 111_000, (lon - lon0) * 111_000 * math.cos(math.radians(lat0)))


def proposals(visits: list[Visit], conn, schedule: Schedule, calendar: Calendar, offices: list[dict],
              radius_m: float, min_after_end: int) -> tuple[list[Proposal], dict[dt.date, str]]:
    """Working day: last office departure >= schedule end + min_after_end -> (end, departure).
    Non-working day: office visits count entirely. A visit near any of `offices` is at the office. Also returns
    the place per day: 'In sede' if any office visit, else 'Remoto' (days with Timeline data only)."""
    at_office: dict[dt.date, list[Visit]] = {}
    places: dict[dt.date, str] = {}
    for v in visits:
        near = any(distance_m(v.lat, v.lon, o['lat'], o['lon']) < radius_m for o in offices)
        places[v.start.date()] = 'In sede' if near or places.get(v.start.date()) == 'In sede' else 'Remoto'
        if near:
            at_office.setdefault(v.start.date(), []).append(v)
    out = []
    for day, vs in sorted(at_office.items()):
        row = conn.execute('SELECT kind FROM day WHERE date = ?', (day.isoformat(),)).fetchone()
        kind = row['kind'] if row else default_kind(day, schedule, calendar)
        mins = lambda t: int((t - dt.datetime.combine(day, dt.time())).total_seconds() // 60)  # noqa: E731
        evidence = {'visits': [{'start': v.start.isoformat(), 'end': v.end.isoformat()} for v in vs]}
        std = schedule_intervals(schedule.standard(day)) if kind == 'workday' else []
        if std:
            end, departure = std[-1][1], max(mins(v.end) for v in vs)
            if departure - end >= min_after_end:
                out.append(Proposal(day, end, departure, 'office', 'office departure', evidence))
        else:
            for a, b in union((mins(v.start), mins(v.end)) for v in vs):
                out.append(Proposal(day, a, b, 'office', 'office visit', evidence))
    return out, places


def analyse(conn, path: Path, schedule: Schedule, calendar: Calendar):
    from clockedin.location import offices
    places_of_work = offices(conn)
    if not places_of_work:
        raise ValueError('add your office in Settings → Location first')
    visits = read_visits(path, local_tz(conn))
    props, places = proposals(visits, conn, schedule, calendar, places_of_work, get_setting(conn, 'office.timeline_radius_m'),
                              get_setting(conn, 'import.timeline.min_after_end_min'))
    stats = {'visits': len(visits), 'from': visits[0].start.date() if visits else None,
             'to': visits[-1].start.date() if visits else None}
    return props, places, stats


def apply_places(conn, places: dict[dt.date, str], now: dt.date) -> int:
    """Office / Remote from the visits for the hours Autofill guessed on past days (hours typed, imported or confirmed
    by location keep theirs). Returns the days changed."""
    from clockedin.db import origin, transaction
    n = 0
    with origin(conn, 'import:timeline'), transaction(conn):
        for day, place in sorted(places.items()):
            activity = 'office' if place == 'In sede' else 'remote'
            if day <= now:
                n += conn.execute("UPDATE segment SET activity = ?, updated_at = datetime('now') WHERE date = ? AND "
                                  "source = 'autofill' AND place_source IS NULL AND activity IN ('office', 'remote') "
                                  'AND activity != ?', (activity, day.isoformat(), activity)).rowcount > 0
    return n

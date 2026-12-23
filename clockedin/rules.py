"""Schedule resolution (templates, variations, overrides), holiday calendar and per-day figures (plan §2, §5)."""
import datetime as dt
import json
from dataclasses import dataclass, field

import holidays

from clockedin.db import get_setting
from clockedin.model import Interval, subtract, to_interval, total, union

CONTRACT_KINDS = ('workday', 'permesso_full')  # days that carry contract hours
COUNTED_STATUSES = ('confirmed', 'autofill_pending')  # proposed/rejected segments don't count until accepted

Times = list[tuple[str, str]]


@dataclass
class Rule:
    weekdays: list[int]
    intervals: Times
    is_base: bool = False
    scope: str = 'contract'
    show: bool = True
    valid_from: dt.date | None = None
    valid_to: dt.date | None = None
    sort: int = 0
    name: str | None = None

    def applies(self, date: dt.date) -> bool:
        return (date.weekday() in self.weekdays and (self.valid_from is None or date >= self.valid_from)
                and (self.valid_to is None or date <= self.valid_to))


@dataclass
class Override:
    intervals: Times
    show: bool = True


@dataclass
class Schedule:
    rules: list[Rule] = field(default_factory=list)
    overrides: dict[tuple[dt.date, str], Override] = field(default_factory=dict)  # (date, scope) -> override

    def _resolve(self, date, stages, printed=False) -> Times:
        times: Times = []
        for stage in stages:  # stage = 'base' | 'contract' | 'real': later stages replace earlier ones
            for r in sorted(self.rules, key=lambda r: r.sort):
                if r.applies(date) and (r.is_base if stage == 'base' else (not r.is_base and r.scope == stage)):
                    if not printed or r.show or r.is_base:
                        times = r.intervals
            if stage != 'base' and (o := self.overrides.get((date, stage))) and (not printed or o.show):
                times = o.intervals
        return times

    def contract(self, date: dt.date) -> Times:
        """Contracted times: base + contract variations + contract override."""
        return self._resolve(date, ('base', 'contract'))

    def standard(self, date: dt.date) -> Times:
        """Real expected times: contract schedule + real-only variations + real override."""
        return self._resolve(date, ('base', 'contract', 'real'))

    def printed(self, date: dt.date) -> Times:
        """Times the Contract doc prints: only variations/overrides with show on (display only)."""
        return self._resolve(date, ('base', 'contract', 'real'), printed=True)

    def shown_variations(self, date: dt.date) -> list[str]:
        """Names of the variations with Show on that apply to this date (labels in the Detail doc)."""
        return [r.name for r in self.rules if not r.is_base and r.show and r.name and r.applies(date)]

    def reference(self) -> Times:
        """A typical working day (first base rule), used to place work on days without a schedule."""
        return next((r.intervals for r in self.rules if r.is_base and r.intervals), [])


def load_schedule(conn, template_id: int | None = None) -> Schedule:
    tid = template_id or get_setting(conn, 'schedule.active_template_id')
    if tid is None:
        raise LookupError('no active schedule template')
    d = lambda s: s and dt.date.fromisoformat(s)  # noqa: E731
    rules = [Rule(json.loads(r['weekdays']), [tuple(i) for i in json.loads(r['intervals'])], bool(r['is_base']),
                  r['scope'], bool(r['show']), d(r['valid_from']), d(r['valid_to']), r['sort'], r['name'])
             for r in conn.execute('SELECT * FROM schedule_rule WHERE template_id = ? ORDER BY id', (tid,))]
    overrides = {(dt.date.fromisoformat(o['date']), o['scope']):
                 Override([tuple(i) for i in json.loads(o['intervals'])], bool(o['show']))
                 for o in conn.execute('SELECT * FROM day_schedule_override')}
    return Schedule(rules, overrides)


class Calendar:
    """National holidays (country preset via the `holidays` package) + user-defined days off."""

    def __init__(self, country: str | None, custom: list[dict] = ()):
        self._national = holidays.country_holidays(country) if country else {}
        self._custom = {c['date']: c.get('label', '') for c in custom}

    @classmethod
    def from_settings(cls, conn) -> 'Calendar':
        return cls(get_setting(conn, 'holidays.country'), get_setting(conn, 'holidays.custom'))

    def holiday(self, date: dt.date) -> str | None:
        """Holiday name, or None. Custom dates are 'YYYY-MM-DD' (once) or 'MM-DD' (every year)."""
        for key in (date.isoformat(), date.strftime('%m-%d')):
            if key in self._custom:
                return self._custom[key] or 'festività'
        return self._national.get(date)


def default_kind(date: dt.date, schedule: Schedule, calendar: Calendar) -> str:
    """Kind of a day nobody has marked: holiday, non-scheduled weekday, or workday."""
    if not schedule.contract(date):
        return 'weekend'  # a holiday on a non-working day stays a plain non-working day
    return 'festivita' if calendar.holiday(date) else 'workday'


def first_uncounted(conn, now: dt.date, schedule: Schedule, calendar: Calendar) -> dt.date:
    """First day whose hours are not counted yet: today while it is in progress, tomorrow once it is complete (a day
    off, or clocked out after the lunch break, or enough hours for the contract)."""
    row = conn.execute('SELECT kind, permessi_min FROM day WHERE date = ?', (now.isoformat(),)).fetchone()
    kind = row['kind'] if row else default_kind(now, schedule, calendar)
    segs = conn.execute(f'SELECT start, "end" FROM segment WHERE date = ? AND status IN {COUNTED_STATUSES}',
                        (now.isoformat(),)).fetchall()
    if any(s['end'] is None for s in segs):
        return now
    worked = intervals_of([(s['start'], s['end']) for s in segs])
    if kind == 'workday':
        hours = sorted(to_interval(s, e) for s, e in schedule.standard(now))
        # one interval, no lunch break to tell from a clock-out: complete at the schedule end
        after = hours[-1][0] + 1 if len(hours) > 1 else hours[-1][1] if hours else 0
        leave = row['permessi_min'] if row else 0
        done = (worked and worked[-1][1] >= after
                or total(worked) + leave >= total(intervals_of(schedule.contract(now))))
    else:
        done = worked or kind != 'weekend'
    return now + dt.timedelta(days=1) if done else now


def intervals_of(times: Times) -> list[Interval]:
    return union(to_interval(s, e) for s, e in times)


@dataclass
class DayFigures:
    worked: int  # Real ORE
    contract: int
    permessi: int
    contract_ore: int  # ORE on the Contract sheet: contract minus permessi
    extra: int  # worked - contract_ore, signed
    out_of_schedule: list[Interval]
    shortfall: int  # so that total(out_of_schedule) - shortfall == extra
    ferie: int = 0  # 1 for a whole working day off: holiday or full-day leave (not public holidays, sick)

    @property
    def netto(self) -> int:
        return self.worked + self.permessi - self.contract


def day_figures(date: dt.date, kind: str, segments: Times, permessi: int, schedule: Schedule) -> DayFigures:
    worked = intervals_of(segments)
    has_contract = kind in CONTRACT_KINDS
    contract = total(intervals_of(schedule.contract(date))) if has_contract else 0
    contract_ore = max(0, contract - permessi) if has_contract else 0
    standard = intervals_of(schedule.standard(date)) if has_contract else []
    out = subtract(worked, standard)
    in_schedule = total(worked) - total(out)
    shortfall = contract - in_schedule - permessi if has_contract else 0
    if has_contract and permessi > contract:
        shortfall += permessi - contract  # keep the identity when permessi exceed the contract
    ferie = int(kind in ('ferie', 'permesso_full') and bool(schedule.contract(date)))
    return DayFigures(total(worked), contract, permessi, contract_ore, total(worked) - contract_ore, out,
                      shortfall, ferie)

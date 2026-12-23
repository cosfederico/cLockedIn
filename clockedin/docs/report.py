"""Hours report: Mese | Contratto | Lavorate | Permessi | Ferie | Extra | Netto (plan §6.5) | days: office, remote, hybrid,
business trip."""
import calendar as _cal
import datetime as dt
from dataclasses import dataclass

from clockedin.db import HYBRID, OFFICE, REMOTE, TRIP, day_places, get_setting, today
from clockedin.docs.labels import LABELS, labels
from clockedin.fmt import Formats
from clockedin.model import fmt_hours
from clockedin.rules import COUNTED_STATUSES, Calendar, Schedule, day_figures, default_kind, first_uncounted, load_schedule

MONTHS = LABELS['it']['months']  # Italian defaults for callers without a connection
HEADER = LABELS['it']['report_head']


@dataclass
class ReportRow:
    label: str
    contratto: int = 0
    lavorate: int = 0
    permessi: int = 0  # hours of leave on working days
    ferie: int = 0  # days: whole days off, holiday or full-day leave, booked ones to the month end too, like the sheets
    full_leave: int = 0  # minutes of full-day leave, inside contratto (days counted so far)
    extra: int = 0
    to_date: dt.date | None = None  # last day counted when the month is not complete
    office_days: int = 0  # days worked at the office only
    remote_days: int = 0  # days worked remotely only
    hybrid_days: int = 0  # days with both
    trip_days: int = 0  # days with business-trip hours
    vouchers: int | None = None  # meal vouchers earned; None: not counted (vouchers.enabled off)

    @property
    def netto(self) -> int:
        return self.lavorate + self.permessi + self.full_leave - self.contratto

    def add(self, other: 'ReportRow') -> None:
        self.contratto += other.contratto
        self.lavorate += other.lavorate
        self.permessi += other.permessi
        self.ferie += other.ferie
        self.full_leave += other.full_leave
        self.extra += other.extra
        self.office_days += other.office_days
        self.remote_days += other.remote_days
        self.hybrid_days += other.hybrid_days
        self.trip_days += other.trip_days
        if other.vouchers is not None:
            self.vouchers = (self.vouchers or 0) + other.vouchers


def month_row(conn, year: int, month: int, *, schedule: Schedule | None = None, calendar: Calendar | None = None,
              now: dt.date | None = None) -> ReportRow | None:
    """Figures for one month, counting days before today, and today once complete (§2.5). None if the month
    has not started."""
    schedule = schedule or load_schedule(conn)
    calendar = calendar or Calendar.from_settings(conn)
    now = now or today(conn)
    first = dt.date(year, month, 1)
    month_end = dt.date(year, month, _cal.monthrange(year, month)[1])
    last = min(month_end, first_uncounted(conn, now, schedule, calendar) - dt.timedelta(days=1))
    if last < first:
        return None
    rng = (first.isoformat(), last.isoformat())
    days = {r['date']: r for r in conn.execute('SELECT * FROM day WHERE date BETWEEN ? AND ?',
                                               (rng[0], month_end.isoformat()))}
    segs: dict[str, list] = {}
    for s in conn.execute(f'SELECT date, start, "end" FROM segment WHERE date BETWEEN ? AND ? AND status IN '
                          f'{COUNTED_STATUSES} AND "end" IS NOT NULL', rng):
        segs.setdefault(s['date'], []).append((s['start'], s['end']))

    row = ReportRow(labels(conn)['months'][month - 1], to_date=last if last < month_end else None)
    by_day = day_places(conn, first, last)
    vouchers = get_setting(conn, 'vouchers.enabled')
    office_only, min_worked = get_setting(conn, 'vouchers.office_only'), get_setting(conn, 'vouchers.min_hours') * 60
    date = first
    while date <= last:
        key = date.isoformat()
        d = days.get(key)
        kind = d['kind'] if d else default_kind(date, schedule, calendar)
        f = day_figures(date, kind, segs.get(key, []), d['permessi_min'] if d else 0, schedule)
        place = by_day[key].place if key in by_day else None
        earned = (f.worked > 0 and f.worked >= min_worked and (not office_only or place in (OFFICE, HYBRID))
                  ) if vouchers else None
        full = f.permessi if kind == 'permesso_full' else 0
        row.add(ReportRow('', f.contract, f.worked, f.permessi - full, full_leave=full, extra=f.extra,
                          vouchers=None if earned is None else int(earned)))
        date += dt.timedelta(days=1)
    row.ferie = sum(day_figures(dt.date.fromisoformat(key), d['kind'], [], d['permessi_min'], schedule).ferie
                    for key, d in days.items())
    if vouchers and row.vouchers is None:
        row.vouchers = 0
    places = [p.place for p in by_day.values()]
    row.office_days, row.remote_days, row.hybrid_days, row.trip_days = (places.count(p) for p in
                                                                         (OFFICE, REMOTE, HYBRID, TRIP))
    return row


PLACE_DAYS = ('office_days', 'remote_days', 'hybrid_days', 'trip_days')


def place_average(rows: list[ReportRow]) -> tuple[float, ...] | None:
    """Office, remote, hybrid and trip days per month on average. Months of `rows` (no total) with any such day:
    months never tracked, or all holiday, don't pull the average down."""
    worked = [r for r in rows if any(getattr(r, k) for k in PLACE_DAYS)]
    if not worked:
        return None
    return tuple(sum(getattr(r, k) for r in worked) / len(worked) for k in PLACE_DAYS)


def year_report(conn, year: int, now: dt.date | None = None) -> list[ReportRow]:
    schedule, calendar = load_schedule(conn), Calendar.from_settings(conn)
    rows = [r for m in range(1, 13) if (r := month_row(conn, year, m, schedule=schedule, calendar=calendar, now=now))]
    total = ReportRow(labels(conn)['total'])
    for r in rows:
        total.add(r)
    return rows + [total]


def to_markdown(rows: list[ReportRow], f: Formats = Formats(), lab: dict = LABELS['it']) -> str:
    """Table in the fixed column order; the last row is the total (bold). Netto != Extra months are explained."""
    def cells(r: ReportRow) -> list[str]:
        label = r.label + (f" ({lab['to_date']} {f.d_short(r.to_date)})" if r.to_date else '')
        return [label, fmt_hours(r.contratto), fmt_hours(r.lavorate), fmt_hours(r.permessi), str(r.ferie),
                fmt_hours(r.extra, signed=True), fmt_hours(r.netto, signed=True), str(r.office_days),
                str(r.remote_days), str(r.hybrid_days), str(r.trip_days)] + (
                    [str(r.vouchers)] if r.vouchers is not None else [])

    head = lab['report_head'] + ([lab['vouchers']] if rows[-1].vouchers is not None else [])
    lines = ['| ' + ' | '.join(head) + ' |', '|' + '---|' * len(head)]
    lines += ['| ' + ' | '.join(cells(r)) + ' |' for r in rows[:-1]]
    lines.append('| ' + ' | '.join(f'**{c}**' for c in cells(rows[-1])) + ' |')
    notes = ['- ' + r.label + ': ' + lab['report_note'].format(netto=fmt_hours(r.netto, signed=True),
                                                             extra=fmt_hours(r.extra, signed=True))
             for r in rows[:-1] if r.netto != r.extra]
    if avg := place_average(rows[:-1]):
        num = lambda x: f'{x:.1f}'.replace('.', lab['decimal'])  # noqa: E731
        notes.append('- ' + lab['report_average'].format(**{k.split('_')[0]: num(a) for k, a in zip(PLACE_DAYS, avg)}))
    return '\n'.join(lines + ([''] + notes if notes else [])) + '\n'

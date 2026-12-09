"""Hours report: Mese | Contratto | Lavorate | Permessi | Extra | Netto (plan §6.5)."""
import calendar as _cal
import datetime as dt
from dataclasses import dataclass

from clockedin.db import today
from clockedin.fmt import Formats
from clockedin.model import fmt_hours
from clockedin.rules import COUNTED_STATUSES, Calendar, Schedule, day_figures, default_kind, load_schedule

# shortcut: Italian labels only; the document-language table comes with i18n (milestone 11)
MONTHS = ['Gennaio', 'Febbraio', 'Marzo', 'Aprile', 'Maggio', 'Giugno', 'Luglio', 'Agosto', 'Settembre',
          'Ottobre', 'Novembre', 'Dicembre']
HEADER = ['Mese', 'Contratto', 'Lavorate', 'Permessi', 'Extra', 'Netto']


@dataclass
class ReportRow:
    label: str
    contratto: int = 0
    lavorate: int = 0
    permessi: int = 0
    extra: int = 0
    to_date: dt.date | None = None  # last day counted when the month is not complete

    @property
    def netto(self) -> int:
        return self.lavorate + self.permessi - self.contratto

    def add(self, other: 'ReportRow') -> None:
        self.contratto += other.contratto
        self.lavorate += other.lavorate
        self.permessi += other.permessi
        self.extra += other.extra


def month_row(conn, year: int, month: int, *, schedule: Schedule | None = None, calendar: Calendar | None = None,
              now: dt.date | None = None) -> ReportRow | None:
    """Figures for one month, counting days before today only (§2.5). None if the month has not started."""
    schedule = schedule or load_schedule(conn)
    calendar = calendar or Calendar.from_settings(conn)
    now = now or today(conn)
    first = dt.date(year, month, 1)
    month_end = dt.date(year, month, _cal.monthrange(year, month)[1])
    last = min(month_end, now - dt.timedelta(days=1))
    if last < first:
        return None
    rng = (first.isoformat(), last.isoformat())
    days = {r['date']: r for r in conn.execute('SELECT * FROM day WHERE date BETWEEN ? AND ?', rng)}
    segs: dict[str, list] = {}
    for s in conn.execute(f'SELECT date, start, "end" FROM segment WHERE date BETWEEN ? AND ? AND status IN '
                          f'{COUNTED_STATUSES} AND "end" IS NOT NULL', rng):
        segs.setdefault(s['date'], []).append((s['start'], s['end']))

    row = ReportRow(MONTHS[month - 1], to_date=last if last < month_end else None)
    date = first
    while date <= last:
        key = date.isoformat()
        d = days.get(key)
        kind = d['kind'] if d else default_kind(date, schedule, calendar)
        f = day_figures(date, kind, segs.get(key, []), d['permessi_min'] if d else 0, schedule)
        row.add(ReportRow('', f.contract, f.worked, f.permessi, f.extra))
        date += dt.timedelta(days=1)
    return row


def year_report(conn, year: int, now: dt.date | None = None) -> list[ReportRow]:
    schedule, calendar = load_schedule(conn), Calendar.from_settings(conn)
    rows = [r for m in range(1, 13) if (r := month_row(conn, year, m, schedule=schedule, calendar=calendar, now=now))]
    total = ReportRow('Totale')
    for r in rows:
        total.add(r)
    return rows + [total]


def to_markdown(rows: list[ReportRow], f: Formats = Formats()) -> str:
    """Table in the fixed column order; the last row is the total (bold). Netto != Extra months are explained."""
    def cells(r: ReportRow) -> list[str]:
        label = r.label + (f' (al {f.d_short(r.to_date)})' if r.to_date else '')
        return [label, fmt_hours(r.contratto), fmt_hours(r.lavorate), fmt_hours(r.permessi),
                fmt_hours(r.extra, signed=True), fmt_hours(r.netto, signed=True)]

    lines = ['| ' + ' | '.join(HEADER) + ' |', '|' + '---|' * len(HEADER)]
    lines += ['| ' + ' | '.join(cells(r)) + ' |' for r in rows[:-1]]
    lines.append('| ' + ' | '.join(f'**{c}**' for c in cells(rows[-1])) + ' |')
    notes = [f'- {r.label}: Netto {fmt_hours(r.netto, signed=True)} ≠ Extra {fmt_hours(r.extra, signed=True)} '
             f'(permessi su giorni senza contratto o oltre le ore di contratto)' for r in rows[:-1] if r.netto != r.extra]
    return '\n'.join(lines + ([''] + notes if notes else [])) + '\n'

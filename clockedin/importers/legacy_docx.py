"""Minimal reader for legacy monthly timesheet .docx files (milestone 0).

Reads the known layouts by grid column (gridSpan-aware) and returns plain per-day rows.
Columns are found from the header text, so the old (MATTINA + FERIE), current and Real (+SERA)
layouts all work. Unknown headers raise: mapping them is milestone 10.

Usage: python -m clockedin.importers.legacy_docx FILE.docx [...]
"""
import datetime as dt
import re
import sys
from dataclasses import dataclass, field

import docx
from docx.oxml.ns import qn

from clockedin.model import fmt_hours, parse_hours

HEADER_ALIASES = {'DATA': 'DATA', 'MATTINO': 'MATTINO', 'MATTINA': 'MATTINO', 'POMERIGGIO': 'POMERIGGIO',
                  'SERA': 'SERA', 'ORE': 'ORE', 'PERMESSI': 'PERMESSI', 'FERIE': 'FERIE', 'LUOGO': 'LUOGO',
                  # the app's own documents in English
                  'DATE': 'DATA', 'MORNING': 'MATTINO', 'AFTERNOON': 'POMERIGGIO', 'EVENING': 'SERA',
                  'HOURS': 'ORE', 'LEAVE': 'PERMESSI', 'HOLIDAY': 'FERIE', 'PLACE': 'LUOGO'}
PAIRS = ('MATTINO', 'POMERIGGIO', 'SERA')  # each spans two grid columns: ENTRATA, USCITA

_DATE = re.compile(r'(\d\d)/(\d\d)/(\d{4})')
_TIME = re.compile(r'\d{1,2}:\d\d')
_INTERVAL = re.compile(r'(\d{1,2}:\d\d)\s*[-–]\s*(\d{1,2}:\d\d)')


@dataclass
class LegacyRow:
    date: dt.date
    intervals: list[tuple[str, str]]  # in column order: MATTINO, POMERIGGIO, SERA
    ore_min: int | None
    permessi_min: int | None
    label: str | None  # absence text (FERIE, FESTIVITÀ, Malattia...); '' = merged cell without text; None = none
    merged: bool  # an absence cell spans across the time columns
    luogo: str | None
    note: str | None = None  # only from mapped tables (column 'note')


@dataclass
class Issue:
    code: str  # date_typo | date_gap | unreadable | not_a_number | tot_mismatch | skipped_row
    date: dt.date | None
    message: str

    def __str__(self) -> str:
        return f'{self.date:%d/%m/%Y}: {self.message}' if self.date else self.message


@dataclass
class LegacySheet:
    path: str
    columns: dict[str, int]  # logical column -> first grid column
    rows: list[LegacyRow] = field(default_factory=list)
    tot_ore_min: int | None = None
    tot_permessi_min: int | None = None
    tot_ore_raw: str = ''
    tot_permessi_raw: str = ''
    warnings: list[Issue] = field(default_factory=list)

    @property
    def ore_sum(self) -> int:
        return sum(r.ore_min or 0 for r in self.rows)


def _span(tc) -> int:
    gs = tc.find(qn('w:tcPr') + '/' + qn('w:gridSpan'))
    return int(gs.get(qn('w:val'))) if gs is not None else 1


def _vmerge(tc) -> str | None:
    """None = not merged, 'restart' = top of a vertical merge, 'continue' = merged into the cell above."""
    vm = tc.find(qn('w:tcPr') + '/' + qn('w:vMerge'))
    if vm is None:
        return None
    return 'restart' if vm.get(qn('w:val')) == 'restart' else 'continue'


def _text(tc) -> str:
    return ''.join(t.text or '' for t in tc.iter(qn('w:t'))).strip()


def _columns(header_tr) -> dict[str, int]:
    cols, col = {}, 0
    for tc in header_tr.findall(qn('w:tc')):
        name = _text(tc).upper()
        if name:
            if name not in HEADER_ALIASES:
                raise ValueError(f'unknown column header {name!r} at grid column {col}')
            cols[HEADER_ALIASES[name]] = col
        col += _span(tc)
    missing = {'DATA', 'MATTINO', 'POMERIGGIO', 'ORE'} - cols.keys()
    if missing:
        raise ValueError(f'missing columns: {sorted(missing)}')
    return cols


def _is_timeish(t: str) -> bool:
    return t in ('', '-') or bool(_TIME.fullmatch(t)) or all(_INTERVAL.fullmatch(p.strip()) for p in t.split(','))


def _pair_intervals(e: str, u: str, date: dt.date, warnings: list[Issue]) -> list[tuple[str, str]]:
    e, u = ('' if x == '-' else x for x in (e, u))
    if not e and not u:
        return []
    if _TIME.fullmatch(e) and _TIME.fullmatch(u):
        return [(e, u)]
    # interval-list encoding: "s1-e1" in ENTRATA, "s2-e2[, s3-e3]" in USCITA
    out = []
    for cell in (e, u):
        for part in filter(None, (p.strip() for p in cell.split(','))):
            m = _INTERVAL.fullmatch(part)
            if not m:
                warnings.append(Issue('unreadable', date, f'cannot read {e!r} | {u!r}'))
                return []
            out.append((m[1], m[2]))
    return out


def read_sheet(path) -> LegacySheet:
    d = docx.Document(str(path))
    if not d.tables:
        raise ValueError(f'{path}: no table')
    trs = d.tables[0]._tbl.findall(qn('w:tr'))
    sheet = LegacySheet(str(path), _columns(trs[0]))
    c = sheet.columns
    time_cols = [c[p] + i for p in PAIRS if p in c for i in (0, 1)]
    vmerge_text: dict[int, str] = {}  # grid col -> text of the vMerge restart cell above

    for tr in trs[2:]:  # rows 0-1 are the two-row header
        cover: dict[int, tuple[int, int, str]] = {}  # grid col -> (start col, span, text)
        col = 0
        for tc in tr.findall(qn('w:tc')):
            span, vm, t = _span(tc), _vmerge(tc), _text(tc)
            if vm == 'restart':
                vmerge_text[col] = t
            elif vm == 'continue':
                t = vmerge_text.get(col, '')  # continuation cells may hold stale hidden text: ignore it
            for g in range(col, col + span):
                cover[g] = (col, span, t)
            col += span

        def cell(name: str, offset: int = 0) -> str:
            return cover.get(c[name] + offset, (0, 1, ''))[2] if name in c else ''

        def merged_at(g: int) -> bool:
            return g in cover and cover[g][1] > 1

        texts = [cover[g][2] for g in cover]
        if 'TOT' in texts:
            sheet.tot_ore_raw, sheet.tot_permessi_raw = cell('ORE'), cell('PERMESSI')
            sheet.tot_ore_min = parse_hours(sheet.tot_ore_raw)
            sheet.tot_permessi_min = parse_hours(sheet.tot_permessi_raw)
            continue
        m = _DATE.match(cell('DATA'))
        if not m:
            if any(texts):
                sheet.warnings.append(Issue('skipped_row', None, f'skipped row: {texts}'))
            continue
        date = dt.date(int(m[3]), int(m[2]), int(m[1]))
        if m[0] != cell('DATA'):  # typo like '20/04/20263'
            sheet.warnings.append(Issue('date_typo', date, f'date cell {cell("DATA")!r} read as {date:%d/%m/%Y}'))
        if sheet.rows and date != sheet.rows[-1].date + dt.timedelta(days=1):
            sheet.warnings.append(Issue('date_gap', date, f'does not follow {sheet.rows[-1].date:%d/%m/%Y}'))

        merged = any(merged_at(g) for g in time_cols)
        labels = [cover[g][2] for g in time_cols if g in cover and not _is_timeish(cover[g][2])]
        label = labels[0] if labels else ('' if merged else None)

        intervals = []
        for p in PAIRS:
            if p not in c or merged_at(c[p]) or merged_at(c[p] + 1):
                continue
            e, u = cell(p), cell(p, 1)
            if not (_is_timeish(e) and _is_timeish(u)):
                continue  # label text, handled above
            intervals += _pair_intervals(e, u, date, sheet.warnings)

        def hours(name: str) -> int | None:
            if name not in c or merged_at(c[name]):
                return None
            raw = cell(name)
            val = parse_hours(raw) if raw else None
            if raw and val is None:
                sheet.warnings.append(Issue('not_a_number', date, f'{name} not a number: {raw!r}'))
            return val

        luogo = None if 'LUOGO' not in c or merged_at(c['LUOGO']) else (cell('LUOGO') or None)
        sheet.rows.append(LegacyRow(date, intervals, hours('ORE'), hours('PERMESSI'), label, merged, luogo))

    if sheet.tot_ore_min is not None and sheet.ore_sum != sheet.tot_ore_min:
        sheet.warnings.append(Issue('tot_mismatch', None,
                                    f'TOT ORE {sheet.tot_ore_raw} but rows sum to {fmt_hours(sheet.ore_sum)}'))
    return sheet


def main(paths: list[str]) -> int:
    bad = 0
    for p in paths:
        try:
            s = read_sheet(p)
        except ValueError as e:
            print(f'ERROR {p}: {e}')
            bad += 1
            continue
        ok = s.tot_ore_min == s.ore_sum
        bad += not ok
        print(f'{"OK " if ok else "BAD"} {p}: {len(s.rows)} days, ORE sum {fmt_hours(s.ore_sum)}, '
              f'TOT {s.tot_ore_raw!r}, PERMESSI TOT {s.tot_permessi_raw!r}')
        for w in s.warnings:
            print(f'    ! {w}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

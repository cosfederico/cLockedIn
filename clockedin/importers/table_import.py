"""Any timesheet table (Word or Excel) -> the legacy import, through a column mapping (plan §1 Distribution).

A Mapping says which column holds what (date, in/out pairs, hours, leave, place, note, absence label) and where
the header row is. It is guessed from the header text, confirmed by the user, and can be saved as a profile that
is applied automatically to files with the same header. The mapped rows go through the same rules and flags as
the known layouts (legacy_import)."""
import datetime as dt
import re
from dataclasses import dataclass, field
from pathlib import Path

import docx
from docx.oxml.ns import qn

from clockedin.i18n import N_
from clockedin.db import get_setting, set_setting
from clockedin.importers.legacy_docx import LegacyRow, LegacySheet, _pair_intervals, _span, _text, _vmerge
from clockedin.model import parse_hours

FIELDS = ('date', 'in1', 'out1', 'in2', 'out2', 'in3', 'out3', 'hours', 'leave', 'place', 'note', 'label')
FIELD_LABELS = {'date': N_('Date'), 'in1': N_('In 1'), 'out1': N_('Out 1'), 'in2': N_('In 2'), 'out2': N_('Out 2'), 'in3': N_('In 3'),
                'out3': N_('Out 3'), 'hours': N_('Hours'), 'leave': N_('Leave'), 'place': N_('Place'), 'note': N_('Note'),
                'label': N_('Absence')}
DATE_ORDERS = ('DMY', 'MDY', 'YMD')
OFFICE_WORDS = ('sede', 'ufficio', 'office', 'onsite', 'on site', 'presenza', 'ibrid', 'hybrid')
REMOTE_WORDS = ('remot', 'home', 'casa', 'smart', 'telelavoro', 'wfh')


@dataclass
class Mapping:
    header_row: int  # 0-based; data starts on the next row
    columns: dict[int, str] = field(default_factory=dict)  # column -> field
    date_order: str = 'DMY'

    def to_json(self) -> dict:
        return {'header_row': self.header_row, 'columns': {str(k): v for k, v in self.columns.items()},
                'date_order': self.date_order}

    @classmethod
    def from_json(cls, d: dict) -> 'Mapping':
        return cls(d['header_row'], {int(k): v for k, v in d['columns'].items()}, d.get('date_order', 'DMY'))


# --- reading tables ------------------------------------------------------------------------------------------

def docx_rows(path: Path) -> list[list[str]]:
    """First table of a Word document, one string per grid column (a merged cell repeats its text across the
    columns it covers; vertical merges repeat the text of the top cell)."""
    d = docx.Document(str(path))
    if not d.tables:
        raise ValueError(f'{path.name}: no table in the document')
    rows, vmerge = [], {}
    for tr in d.tables[0]._tbl.findall(qn('w:tr')):
        row, col = [], 0
        for tc in tr.findall(qn('w:tc')):
            span, vm, t = _span(tc), _vmerge(tc), _text(tc)
            if vm == 'restart':
                vmerge[col] = t
            elif vm == 'continue':
                t = vmerge.get(col, '')
            row += [t] * span
            col += span
        rows.append(row)
    return rows


def xlsx_rows(path: Path) -> list[list]:
    """First worksheet with data; cell values as Excel gives them (dates, times, numbers, text)."""
    import openpyxl
    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            rows = [list(r) for r in ws.iter_rows(values_only=True)]
            if any(any(v not in (None, '') for v in r) for r in rows):
                return rows
    finally:
        wb.close()
    raise ValueError(f'{path.name}: the workbook is empty')


def read_rows(path: Path) -> list[list]:
    suffix = path.suffix.lower()
    if suffix == '.docx':
        return docx_rows(path)
    if suffix in ('.xlsx', '.xlsm'):
        return xlsx_rows(path)
    raise ValueError(f'{path.name}: only .docx and .xlsx files')


# --- mapping ---------------------------------------------------------------------------------------------------

_HEADER_WORDS = [('date', ('data', 'date', 'giorno', 'day')), ('hours', ('ore', 'hours', 'totale', 'total')),
                 ('leave', ('permess', 'leave', 'permit')), ('place', ('luogo', 'place', 'sede', 'location')),
                 ('note', ('note', 'notes', 'comment')), ('in', ('entrata', 'ingresso', 'in', 'start', 'inizio')),
                 ('out', ('uscita', 'out', 'end', 'fine'))]


def _norm(v) -> str:
    return re.sub(r'\s+', ' ', str(v or '')).strip().lower()


def signature(rows: list[list], header_row: int) -> list[str]:
    return [_norm(v) for v in rows[header_row]] if header_row < len(rows) else []


def guess(rows: list[list]) -> Mapping:
    """Header row = the first of the top 10 rows with at least two known words; columns from those words.
    A two-row header (MATTINO over ENTRATA/USCITA) is read from the second row."""
    best, best_score = 0, 0
    for i, row in enumerate(rows[:10]):
        score = sum(any(_norm(v) == w or _norm(v).startswith(w) for _, ws in _HEADER_WORDS for w in ws) for v in row)
        if score > best_score:
            best, best_score = i, score
    cols, pairs = {}, 0
    combined = [' '.join(_norm(r[c]) for r in rows[max(0, best - 1):best + 1] if c < len(r))
                for c in range(max(len(r) for r in rows[:best + 1]))]
    for c, text in enumerate(combined):
        for name, words in _HEADER_WORDS:
            if any(w in text.split() or text.startswith(w) for w in words):
                if name == 'in':
                    pairs += 1
                    name = f'in{pairs}' if pairs <= 3 else None
                elif name == 'out':
                    name = f'out{pairs}' if 1 <= pairs <= 3 else None
                if name and name not in cols.values():
                    cols[c] = name
                break
    return Mapping(best, cols)


def find_profile(conn, rows: list[list]) -> Mapping | None:
    for p in get_setting(conn, 'import.profiles'):
        m = Mapping.from_json(p['mapping'])
        if signature(rows, m.header_row) == p['signature']:
            return m
    return None


def save_profile(conn, name: str, rows: list[list], mapping: Mapping) -> None:
    sig = signature(rows, mapping.header_row)
    profiles = [p for p in get_setting(conn, 'import.profiles') if p['signature'] != sig and p['name'] != name]
    set_setting(conn, 'import.profiles', [*profiles, {'name': name, 'signature': sig, 'mapping': mapping.to_json()}])


# --- converting rows ------------------------------------------------------------------------------------------

def parse_date(v, order: str) -> dt.date | None:
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    m = re.match(r'\s*(\d{1,4})[/.\-](\d{1,2})[/.\-](\d{1,4})', str(v or ''))
    if not m:
        return None
    a, b, c = (int(x) for x in m.groups())
    y, mo, d = (a, b, c) if order == 'YMD' or a > 31 else (c, b, a) if order == 'DMY' else (c, a, b)
    y += 2000 if y < 100 else 0
    try:
        return dt.date(y, mo, d)
    except ValueError:
        return None


def time_text(v) -> str:
    """Excel time / datetime / day fraction, or text ('9:00', '9.00', '09:00-10:00') -> text the legacy reader
    understands; anything else is returned as is (it may be an absence label)."""
    if v is None:
        return ''
    if isinstance(v, (dt.time, dt.datetime)):
        return f'{v.hour:02d}:{v.minute:02d}'
    if isinstance(v, (int, float)) and 0 <= v < 1:
        m = round(v * 24 * 60)
        return f'{m // 60:02d}:{m % 60:02d}'
    s = str(v).strip()
    m = re.fullmatch(r'(\d{1,2})[.:](\d{2})', s)
    return f'{int(m[1]):02d}:{m[2]}' if m else s


def minutes(v) -> int | None:
    """Hours cell: number of hours, Excel duration (time or timedelta) or text ('8', '7,5', '8:06')."""
    if v is None or v == '':
        return None
    if isinstance(v, dt.timedelta):
        return round(v.total_seconds() / 60)
    if isinstance(v, dt.time):
        return v.hour * 60 + v.minute
    if isinstance(v, (int, float)):
        return round(v * 60)
    return parse_hours(str(v))


def place(v) -> str | None:
    """'In sede' / 'Remoto' / 'Trasferta' from a place cell. A hybrid day reads as office: the file doesn't say
    which hours."""
    s = _norm(v)
    if any(w in s for w in ('trasfert', 'trip', 'travel')):
        return 'Trasferta'
    if any(w in s for w in OFFICE_WORDS):
        return 'In sede'
    if any(w in s for w in REMOTE_WORDS):
        return 'Remoto'
    return None


def _timeish(t: str) -> bool:
    return not t or t == '-' or bool(re.fullmatch(r'[\d:\-–, ]+', t))


def to_sheet(rows: list[list], mapping: Mapping, name: str) -> LegacySheet:
    """Mapped rows -> a LegacySheet for legacy_import (rows without a valid date are skipped)."""
    by_field = {f: c for c, f in mapping.columns.items()}
    if 'date' not in by_field:
        raise ValueError('choose the Date column')
    sheet = LegacySheet(name, {})
    cell = lambda r, f: r[by_field[f]] if f in by_field and by_field[f] < len(r) else None  # noqa: E731
    for r in rows[mapping.header_row + 1:]:
        date = parse_date(cell(r, 'date'), mapping.date_order)
        if not date:
            continue
        intervals, label = [], cell(r, 'label')
        label = str(label).strip() if label not in (None, '') else None
        for k in (1, 2, 3):
            e, u = time_text(cell(r, f'in{k}')), time_text(cell(r, f'out{k}'))
            if _timeish(e) and _timeish(u):
                intervals += _pair_intervals(e, u, date, sheet.warnings)
            else:  # text that is not a time: an absence written in a time cell
                label = label or (u if _timeish(e) else e)
        note = cell(r, 'note')
        sheet.rows.append(LegacyRow(date, intervals, minutes(cell(r, 'hours')), minutes(cell(r, 'leave')), label,
                                    False, place(cell(r, 'place')), str(note).strip() if note else None))
    if not sheet.rows:
        raise ValueError('no rows with a date: check the Date column and the header row')
    return sheet

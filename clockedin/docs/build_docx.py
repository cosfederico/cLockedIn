"""Contract / Real / Detail monthly documents as DOCX, built from the DB only (plan §6).

Layout (columns, merges, TOT row) follows plan §6.0-§6.4; every formatting value comes from the
doc.format.* settings.
"""
import calendar as _cal
import datetime as dt
import json
from dataclasses import dataclass, field

import docx
from docx.enum.section import WD_ORIENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from clockedin.db import DEFAULT_SETTINGS, day_places, get_setting, today
from clockedin.docs.labels import LABELS, labels
from clockedin.fmt import Formats, formats
from clockedin.model import DAY, Interval, fmt_hours, subtract, to_interval, total, union
from clockedin.rules import (CONTRACT_KINDS, COUNTED_STATUSES, Calendar, DayFigures, Schedule, day_figures, default_kind,
                             first_uncounted, intervals_of, load_schedule)

IT = LABELS['it']  # Italian defaults, also used as names by callers that don't pass a language
HEAD, KIND_LABELS, KIND_NAMES = IT['head'], IT['kind_labels'], IT['kind_names']
ACTIVITY_LABELS, WEEKDAYS = IT['activities'], IT['weekdays']
FULL_ABSENCE = ('ferie', 'festivita', 'malattia', 'absence', 'permesso_full')
PAGE_SIZES_CM = {'A4': (21.0, 29.7), 'Letter': (21.59, 27.94), 'Legal': (21.59, 35.56), 'A3': (29.7, 42.0)}


# --- month data -----------------------------------------------------------------------------------------

@dataclass
class Seg:
    start: str
    end: str
    activity: str
    note: str | None = None
    note_private: bool = False
    source: str = 'manual'
    evidence: str | None = None


@dataclass
class DayView:
    date: dt.date
    kind: str
    luogo: str | None  # 'In sede' / 'Remoto' / 'Ibrido' / 'Trasferta': what the day's hours say (never stored)
    permessi: int
    segments: list[Seg]
    figures: DayFigures
    future: bool  # not over yet (today counts once complete): the Real doc shows no work (§2.5)
    located: bool = False  # the place was confirmed by a location check
    site: str | None = None  # the office's name, when known and chosen to be shown (location.show_site)
    label: str | None = None  # the user's own text for this day off, instead of the kind's

    def absence(self, lab: dict = IT) -> str:
        """The text of a day off."""
        return self.label or lab['kind_labels'][self.kind]

    def place(self, lab: dict = IT) -> str:
        """The LUOGO text: 'In sede · HQ' with the office's name."""
        text = lab['places'].get(self.luogo, self.luogo or '')
        return f'{text} · {self.site}' if text and self.site else text

    @property
    def worked(self) -> list[Interval]:
        return intervals_of([(s.start, s.end) for s in self.segments])


def load_month(conn, year: int, month: int, schedule: Schedule, calendar: Calendar, now: dt.date) -> list[DayView]:
    first, last = dt.date(year, month, 1), dt.date(year, month, _cal.monthrange(year, month)[1])
    rng = (first.isoformat(), last.isoformat())
    days = {r['date']: r for r in conn.execute('SELECT * FROM day WHERE date BETWEEN ? AND ?', rng)}
    segs: dict[str, list[Seg]] = {}
    for s in conn.execute(f'SELECT * FROM segment WHERE date BETWEEN ? AND ? AND status IN {COUNTED_STATUSES}'
                          ' AND "end" IS NOT NULL ORDER BY date, start', rng):
        segs.setdefault(s['date'], []).append(Seg(s['start'], s['end'], s['activity'], s['note'],
                                                  bool(s['note_private']), s['source'], s['evidence']))
    open_from = first_uncounted(conn, now, schedule, calendar)
    places, sites = day_places(conn, first, last), get_setting(conn, 'location.show_site')
    out = []
    for n in range(last.day):
        date = first + dt.timedelta(days=n)
        d, key = days.get(date.isoformat()), date.isoformat()
        kind = d['kind'] if d else default_kind(date, schedule, calendar)
        permessi = d['permessi_min'] if d else 0
        day_segs = segs.get(key, [])
        fig = day_figures(date, kind, [(s.start, s.end) for s in day_segs], permessi, schedule)
        p = places.get(key)
        out.append(DayView(date, kind, p and p.place, permessi, day_segs, fig, date >= open_from, bool(p and p.located),
                           p.site if p and sites else None, d['label'] if d else None))
    return out


# --- placing work in MATTINO / POMERIGGIO / SERA (plan §3.1, §6.3) ---------------------------------------

def hhmm(m: int) -> str:
    m %= DAY
    return f'{m // 60:02d}:{m % 60:02d}'


def schedule_intervals(times) -> list[Interval]:
    """Schedule times as written, NOT merged: 10-14 + 14-18 keeps its 14:00 boundary for the layout."""
    return sorted(to_interval(s, e) for s, e in times)


def split_slots(worked: list[Interval], ref: list[Interval]):
    """Group worked intervals into morning, afternoon and evening using the reference schedule `ref`.

    Evening (SERA) = work starting at/after the schedule end or ending before its start. Work that runs
    through the lunch gap is split at the lunch start (shown as 13:00 | 13:00).
    """
    ref = sorted(ref)
    start, end = (ref[0][0], ref[-1][1]) if ref else (9 * 60, 18 * 60)
    # shortcut: a schedule without a lunch gap splits the day at 13:00
    lunch, after = (ref[0][1], ref[1][0]) if len(ref) >= 2 else (13 * 60, 13 * 60)
    parts = []
    for s, e in union(worked):
        parts += [(s, lunch), (lunch, e)] if s < lunch and e > after else [(s, e)]
    morning, afternoon, evening = [], [], []
    for s, e in parts:
        (evening if s >= end or e <= start else morning if e <= after else afternoon).append((s, e))
    return morning, afternoon, evening


def pair(group: list[Interval], dash: bool = False, t=hhmm) -> tuple[str, str]:
    """One interval -> (start, end); two -> ('s1-e1', 's2-e2'); three+ -> ('s1-e1', 's2-e2, s3-e3')."""
    if not group:
        return ('-', '-') if dash else ('', '')
    if len(group) == 1:
        return t(group[0][0]), t(group[0][1])
    parts = [f'{t(s)}-{t(e)}' for s, e in group]
    return parts[0], ', '.join(parts[1:])


# --- table model ----------------------------------------------------------------------------------------

@dataclass
class Cell:
    text: str = ''
    span: int = 1
    vmerge: str | None = None  # None | 'restart' | 'continue'


@dataclass
class Row:
    cells: list[Cell]
    kind: str = 'body'  # header | body (fixed row height) | plain


def _cells(*texts) -> list[Cell]:
    return [Cell(t) for t in texts]


def _hours(m: int) -> str:
    return fmt_hours(m) if m else ''


def _header(real: bool, lab: dict = IT) -> list[Row]:
    h = lab['head']
    pairs = ('MATTINO', 'POMERIGGIO') + (('SERA',) if real else ())
    top = [Cell(h['DATA'])] + [Cell(h[p], span=2) for p in pairs] + _cells(h['ORE'], h['PERMESSI'], h['FERIE'], h['LUOGO'])
    sub = [Cell()] + _cells(h['ENTRATA'], h['USCITA']) * len(pairs) + _cells('', '', '', '')
    return [Row(top, 'header'), Row(sub, 'header')]


def _total(ncols: int, ore_col: int, ore: int, permessi: int, ferie: int, lab: dict = IT) -> Row:
    cells = [Cell() for _ in range(ncols)]
    cells[4].text, cells[ore_col].text, cells[ore_col + 1].text = lab['head']['TOT'], fmt_hours(ore), _hours(permessi)
    cells[ore_col + 2].text = str(ferie or '')
    return Row(cells, 'plain')


def _merge_absence_blocks(rows: list[Row]) -> None:
    """Consecutive days off without work and with the same text become one vertical merge (blocks break at
    weekends)."""
    head = None
    for row in rows:
        c = row.cells[1] if row.cells[1].span > 4 else None  # 4: a day off with work
        if c and head and head.text == c.text:
            head.vmerge, c.vmerge, c.text = 'restart', 'continue', ''
        else:
            head = c


def contract_rows(views: list[DayView], schedule: Schedule, f: Formats = Formats(), lab: dict = IT) -> list[Row]:
    rows = _header(False, lab)
    body = []
    for v in views:
        date, luogo = f.d(v.date), v.place(lab)
        if v.kind in FULL_ABSENCE:
            body.append(Row([Cell(date), Cell(v.absence(lab), span=8)]))
            continue
        if v.kind != 'workday':
            body.append(Row(_cells(date, *[''] * 8)))
            continue
        contract = schedule_intervals(schedule.contract(v.date))
        if v.permessi:  # partial permesso: real times within the contract schedule
            times = subtract(v.worked, subtract(v.worked, contract))
            m, a, _ = split_slots(times, contract)
            dash = bool(times)
        else:
            printed = schedule_intervals(schedule.printed(v.date))
            m, a, _ = split_slots(printed, printed)
            dash = False
        body.append(Row(_cells(date, *pair(m, dash, f.t), *pair(a, dash, f.t), fmt_hours(v.figures.contract_ore),
                               _hours(v.permessi), '', luogo)))
    _merge_absence_blocks(body)
    return rows + body + [_total(9, 5, sum(v.figures.contract_ore for v in views),
                                 sum(v.permessi for v in views if v.kind not in FULL_ABSENCE),
                                 sum(v.figures.ferie for v in views), lab)]


def real_rows(views: list[DayView], schedule: Schedule, f: Formats = Formats(), lab: dict = IT) -> list[Row]:
    rows = _header(True, lab)
    body = []
    for v in views:
        date, luogo = f.d(v.date), v.place(lab)
        worked = [] if v.future else v.worked
        if v.kind in FULL_ABSENCE and not worked:
            body.append(Row([Cell(date), Cell(v.absence(lab), span=10)]))
            continue
        if v.future:
            body.append(Row(_cells(date, *[''] * 10)))
            continue
        ore, perm = _hours(total(worked)), _hours(v.permessi)
        if v.kind in FULL_ABSENCE:  # absence with some work: label over MATTINO..POMERIGGIO, work in SERA
            body.append(Row([Cell(date), Cell(v.absence(lab), span=4), *_cells(*pair(worked, t=f.t), ore, '',
                                                                                   str(v.figures.ferie or ''), luogo)]))
            continue
        ref = schedule_intervals(schedule.standard(v.date) or schedule.reference())
        m, a, e = split_slots(worked, ref)
        dash = bool(worked) and v.kind == 'workday'
        body.append(Row(_cells(date, *pair(m, dash, f.t), *pair(a, dash, f.t), *pair(e, t=f.t), ore, perm, '',
                               luogo)))
    _merge_absence_blocks(body)
    past = [v for v in views if not v.future]
    return rows + body + [_total(11, 7, sum(total(v.worked) for v in past),
                                 sum(v.permessi for v in views if v.kind not in FULL_ABSENCE),
                                 sum(v.figures.ferie for v in views), lab)]


# --- Detail document rows (plan §6.4) ----------------------------------------------------------------------

@dataclass
class DetailRow:
    start: str
    end: str
    minutes: int  # signed
    activity: str
    note: str = ''
    private: bool = False
    source: str = ''
    evidence: str = ''
    kind: str = 'work'  # work | shortfall | permesso | schedule_diff


def _evidence(ev: str | None) -> str:
    if not ev:
        return ''
    try:
        data = json.loads(ev)
    except ValueError:
        return ev[:80]
    return str(data.get('quote', data) if isinstance(data, dict) else data)[:80]


def detail_rows(v: DayView, schedule: Schedule, lab: dict = IT) -> list[DetailRow]:
    """Out-of-schedule pieces (+), schedule gaps (-), permessi (+): they always sum to the day's extra."""
    has_contract = v.kind in CONTRACT_KINDS
    std = intervals_of(schedule.standard(v.date)) if has_contract else []
    rows, covered = [], []
    for s in sorted(v.segments, key=lambda s: to_interval(s.start, s.end)):
        iv = intervals_of([(s.start, s.end)])
        for a, b in subtract(subtract(iv, std), covered):
            rows.append(DetailRow(hhmm(a), hhmm(b), b - a, lab['activities'].get(s.activity, s.activity), s.note or '',
                                  s.note_private, s.source, _evidence(s.evidence)))
        covered = union(covered + iv)
    if has_contract:
        for a, b in subtract(std, v.worked):
            label = lab['late'] if a == std[0][0] else lab['early'] if b == std[-1][1] else lab['not_worked']
            rows.append(DetailRow(hhmm(a), hhmm(b), -(b - a), label, kind='shortfall'))
        if v.permessi:
            rows.append(DetailRow('', '', v.permessi, lab['leave'], kind='permesso'))
        if diff := total(std) - v.figures.contract:
            rows.append(DetailRow('', '', diff, lab['schedule_diff'], kind='schedule_diff'))
    return sorted(rows, key=lambda r: (r.start == '', r.start))


# --- DOCX writing ---------------------------------------------------------------------------------------

def _fmt(conn) -> dict:
    return {k[len('doc.format.'):]: get_setting(conn, k) for k in DEFAULT_SETTINGS if k.startswith('doc.format.')}


def _sub(parent, tag: str, **attrs):
    el = OxmlElement(tag)
    for k, v in attrs.items():
        el.set(qn(f'w:{k}'), str(v))
    parent.append(el)
    return el


def new_document(f: dict, title: str):
    d = docx.Document()
    sec = d.sections[0]
    w, h = PAGE_SIZES_CM[f['page_size']]
    landscape = f['orientation'] == 'landscape'
    sec.orientation = WD_ORIENT.LANDSCAPE if landscape else WD_ORIENT.PORTRAIT
    sec.page_width, sec.page_height = (Cm(h), Cm(w)) if landscape else (Cm(w), Cm(h))
    sec.left_margin, sec.right_margin, sec.top_margin, sec.bottom_margin = (Cm(x) for x in f['margins_cm'])
    p = d.add_paragraph(style=f['title_style'])
    run = p.add_run(title)
    run.font.size = Pt(f['title_size_pt'])
    run.font.color.rgb = RGBColor.from_string(f['title_color'].lstrip('#'))
    if f['font_family']:
        run.font.name = f['font_family']
    return d


def text_width_twips(d) -> int:
    sec = d.sections[-1]
    return round((sec.page_width - sec.left_margin - sec.right_margin) / 635)  # 635 EMU per twip


def add_table(d, rows: list[Row], weights: list[float], f: dict):
    """Write rows as a 100 %-wide table; column widths are `weights` scaled to the page text width."""
    tw = text_width_twips(d)
    widths = [round(tw * w / sum(weights)) for w in weights]
    widths[-1] = tw - sum(widths[:-1])
    table = d.add_table(rows=0, cols=len(widths))
    table.style = f['table_style']
    tbl = table._tbl
    for gc, w in zip(tbl.tblGrid.findall(qn('w:gridCol')), widths):
        gc.set(qn('w:w'), str(w))
    pr = tbl.tblPr  # children must keep schema order: tblStyle, tblW, ..., tblLayout, ..., tblLook
    tblw = pr.find(qn('w:tblW'))
    tblw.set(qn('w:w'), str(tw))
    tblw.set(qn('w:type'), 'dxa')
    if f['fixed_layout']:
        layout = OxmlElement('w:tblLayout')
        layout.set(qn('w:type'), 'fixed')
        tblw.addnext(layout)
    halign, valign = f['align']
    height = round(f['row_height_cm'] / 2.54 * 1440)
    for row in rows:
        tr = _sub(tbl, 'w:tr')
        if row.kind == 'body' and height:
            _sub(_sub(tr, 'w:trPr'), 'w:trHeight', val=height)
        header = row.kind == 'header'
        size, bold = (f['header_size_pt'], f['header_bold']) if header else (f['cell_size_pt'], f['cell_bold'])
        col = 0
        for c in row.cells:
            tc = _sub(tr, 'w:tc')
            pr = _sub(tc, 'w:tcPr')
            _sub(pr, 'w:tcW', w=sum(widths[col:col + c.span]), type='dxa')
            if c.span > 1:
                _sub(pr, 'w:gridSpan', val=c.span)
            if c.vmerge:
                vm = _sub(pr, 'w:vMerge')
                if c.vmerge == 'restart':
                    vm.set(qn('w:val'), 'restart')
            _sub(pr, 'w:vAlign', val=valign)
            p = _sub(tc, 'w:p')
            ppr = _sub(p, 'w:pPr')
            _sub(ppr, 'w:spacing', before=0, after=0)
            _sub(ppr, 'w:jc', val=halign)
            if c.text:
                r = _sub(p, 'w:r')
                rpr = _sub(r, 'w:rPr')
                if f['font_family']:
                    _sub(rpr, 'w:rFonts', ascii=f['font_family'], hAnsi=f['font_family'], cs=f['font_family'])
                if bold:
                    _sub(rpr, 'w:b')
                _sub(rpr, 'w:sz', val=round(size * 2))
                _sub(rpr, 'w:szCs', val=round(size * 2))
                t = _sub(r, 'w:t')
                t.text = c.text
                t.set(qn('xml:space'), 'preserve')
            col += c.span
        if col != len(widths):
            raise ValueError(f'row covers {col} of {len(widths)} columns: {[c.text for c in row.cells]}')
    return table


# --- public API -----------------------------------------------------------------------------------------

def render_pattern(conn, pattern: str, year: int, month: int, suffix: str = '') -> str:
    surname, name = get_setting(conn, 'user.surname'), get_setting(conn, 'user.first_name')
    if '{SURNAME}' in pattern and not surname:
        raise ValueError('set your surname in the settings (user.surname) before exporting')
    month_name = labels(conn)['months'][month - 1]
    try:
        return pattern.format_map({'SURNAME': surname, 'NAME': name, 'Month': month_name, 'Mmm': month_name[:3],
                                   'yy': f'{year % 100:02d}', 'yyyy': str(year), 'suffix': suffix})
    except (KeyError, ValueError, IndexError) as e:
        raise ValueError(f'invalid pattern {pattern!r}: {e}') from None


@dataclass
class Context:
    schedule: Schedule
    views: list[DayView] = field(default_factory=list)


def month_context(conn, year: int, month: int, now: dt.date | None = None) -> Context:
    schedule = load_schedule(conn)
    views = load_month(conn, year, month, schedule, Calendar.from_settings(conn), now or today(conn))
    return Context(schedule, views)


def _weights(saved: list, cols: int) -> list:
    """Column weights; ones saved before the FERIE column get it as wide as PERMESSI."""
    return saved if len(saved) == cols else saved[:-1] + saved[-2:]


def build_contract(conn, year: int, month: int, now: dt.date | None = None):
    ctx, f = month_context(conn, year, month, now), _fmt(conn)
    d = new_document(f, render_pattern(conn, get_setting(conn, 'doc.title_pattern'), year, month))
    add_table(d, contract_rows(ctx.views, ctx.schedule, formats(conn), labels(conn)), _weights(f['col_weights.contract'], 9), f)
    return d


def build_real(conn, year: int, month: int, now: dt.date | None = None):
    ctx, f = month_context(conn, year, month, now), _fmt(conn)
    d = new_document(f, render_pattern(conn, get_setting(conn, 'doc.title_pattern'), year, month))
    add_table(d, real_rows(ctx.views, ctx.schedule, formats(conn), labels(conn)), _weights(f['col_weights.real'], 11), f)
    return d


def build_detail(conn, year: int, month: int, variant: str = 'employer', now: dt.date | None = None):
    """variant 'employer' (default: no source/evidence, private notes hidden) or 'internal' (all columns)."""
    if variant not in ('employer', 'internal'):
        raise ValueError(f'unknown variant {variant!r}')
    internal = variant == 'internal'
    ctx, f, fm, lab = month_context(conn, year, month, now), _fmt(conn), formats(conn), labels(conn)
    title = render_pattern(conn, get_setting(conn, 'doc.detail_title_pattern'), year, month)
    d = new_document(f, title + (f" — {lab['internal']}" if internal else ''))
    head = lab['detail_head'][:5] + (lab['detail_head'][5:] if internal else [])
    weights = [1, 1, 1.4, 2, 4] + ([1.5, 3] if internal else [])
    all_days = get_setting(conn, 'doc.detail.all_days')
    by_activity, by_source, month_extra = {}, {}, 0
    for v in ctx.views:
        if v.future:
            continue
        rows = detail_rows(v, ctx.schedule, lab)
        if not (any(r.kind == 'work' for r in rows) or v.figures.extra or all_days):
            continue
        month_extra += v.figures.extra
        names = ' — '.join(ctx.schedule.shown_variations(v.date))
        heading = (f'{fm.d(v.date)} ({lab['weekdays'][v.date.weekday()]}) — {lab['extra']} '
                   f'{fmt_hours(v.figures.extra, signed=True)} ({lab['real_minus_contract']}) — {lab['kind_names'][v.kind]}'
                   + (f" / {v.place(lab)}" if v.luogo else '') + (f' — {names}' if names else ''))
        d.add_paragraph(heading, style='Heading 2')
        table_rows = [Row(_cells(*head), 'header')]
        for r in rows:
            note = '' if (r.private and not internal) else r.note
            cells = [r.start and fm.t(r.start), r.end and fm.t(r.end), fmt_hours(r.minutes, signed=True),
                     r.activity, note]
            table_rows.append(Row(_cells(*cells, *([r.source, r.evidence] if internal else [])), 'plain'))
            key = r.activity if r.kind == 'work' else {'shortfall': lab['shortfall_group'],
                                                       'permesso': lab['leave_group']}.get(r.kind, r.activity)
            by_activity[key] = by_activity.get(key, 0) + r.minutes
            if r.kind == 'work':
                by_source[r.source] = by_source.get(r.source, 0) + r.minutes
        add_table(d, table_rows, weights, f)
    d.add_paragraph(lab['summary'], style='Heading 2')
    summary = [Row(_cells(lab['type'], lab['total']), 'header')]
    summary += [Row(_cells(k, fmt_hours(m, signed=True)), 'plain') for k, m in by_activity.items()]
    summary.append(Row(_cells(lab['total_extra'], fmt_hours(month_extra, signed=True)), 'plain'))
    add_table(d, summary, [3, 1], f)
    if internal and by_source:
        d.add_paragraph(lab['by_source'], style='Heading 2')
        add_table(d, [Row(_cells(lab['source'], lab['total']), 'header')] +
                  [Row(_cells(k, fmt_hours(m, signed=True)), 'plain') for k, m in by_source.items()], [3, 1], f)
    return d

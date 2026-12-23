import datetime as dt
import re

import docx
import pytest
from docx.oxml.ns import qn

from clockedin import db
from clockedin.docs import build_docx as b
from clockedin.importers import legacy_import as li
from clockedin.importers.legacy_docx import read_sheet
from clockedin.rules import Calendar, load_schedule

STD = [('09:00', '13:00'), ('14:00', '18:00')]
NOW = dt.date(2026, 12, 9)


def new_db(**settings):
    conn = db.connect()
    t = db.add_template(conn, 'Standard')
    db.add_rule(conn, t, range(5), STD, is_base=True)
    for k, v in {'schedule.active_template_id': t, 'user.surname': 'ROSSI', **settings}.items():
        db.set_setting(conn, k, v)
    return conn


def grid(d, table=0):
    """(grid col, span, vMerge, text) per cell; continuation cells' (hidden) text is ignored."""
    out = []
    for tr in d.tables[table]._tbl.findall(qn('w:tr')):
        row, col = [], 0
        for tc in tr.findall(qn('w:tc')):
            pr = tc.find(qn('w:tcPr'))
            gs, vm = pr.find(qn('w:gridSpan')), pr.find(qn('w:vMerge'))
            span = int(gs.get(qn('w:val'))) if gs is not None else 1
            v = None if vm is None else (vm.get(qn('w:val')) or 'continue')
            t = '' if v == 'continue' else ''.join(x.text or '' for x in tc.iter(qn('w:t'))).strip()
            row.append((col, span, v, t))
            col += span
        out.append(row)
    return out


def without_ferie(rows, ferie):
    """The grid without the FERIE column: the reference documents predate it."""
    out = []
    for r in rows:
        if r[1][1] > 4:  # a day off: its text across the row
            out.append([r[0], (1, ferie, *r[1][2:])])
        else:
            out.append([(c - (c > ferie), *rest) for c, *rest in r if c != ferie])
    return out


@pytest.fixture
def reference(examples):
    """Import the Real reference document, then regenerate the month (title gives the surname)."""
    contract_path, real_path = examples
    m = re.fullmatch(r'ORARIO (.+) \S+-\d\d', docx.Document(str(real_path)).paragraphs[0].text)
    conn = new_db(**{'user.surname': m[1], 'doc.format.page_size': 'Letter'})
    sheet = read_sheet(real_path)
    first = sheet.rows[0].date
    cut = (first.replace(day=28) + dt.timedelta(days=4)).replace(day=1)  # the whole month is in the past
    li.save(conn, li.prepare([sheet], load_schedule(conn), Calendar.from_settings(conn), cut), cut)
    return conn, first.year, first.month, cut, {'contract': contract_path, 'real': real_path}


@pytest.mark.parametrize('kind, build', [('contract', b.build_contract), ('real', b.build_real)])
def test_matches_reference_examples(reference, kind, build):
    conn, year, month, cut, paths = reference
    gen, ex = build(conn, year, month, now=cut), docx.Document(str(paths[kind]))
    assert gen.paragraphs[0].text == ex.paragraphs[0].text
    ferie = {'contract': 7, 'real': 9}[kind]
    assert without_ferie(grid(gen), ferie) == grid(ex)
    gs, es = gen.sections[0], ex.sections[0]
    for attr in ('page_width', 'page_height', 'left_margin', 'right_margin', 'top_margin', 'bottom_margin'):
        assert abs(getattr(gs, attr) - getattr(es, attr)) < 2000, attr  # EMU rounding of cm values
    gw = [int(c.get(qn('w:w'))) for c in gen.tables[0]._tbl.tblGrid.findall(qn('w:gridCol'))]
    ew = [int(c.get(qn('w:w'))) for c in ex.tables[0]._tbl.tblGrid.findall(qn('w:gridCol'))]
    assert abs(gw[0] / sum(gw) - ew[0] / sum(ew)) < 0.002  # the FERIE column doesn't squeeze the dates
    title = gen.paragraphs[0].runs[0].font
    assert (title.size.pt, str(title.color.rgb)) == (26, '5B9BD5')
    rows = gen.tables[0]._tbl.findall(qn('w:tr'))
    assert rows[0].find('.//' + qn('w:sz')).get(qn('w:val')) == '24'  # header 12 pt
    assert rows[0].find('.//' + qn('w:b')) is not None
    assert rows[4].find(qn('w:trPr') + '/' + qn('w:trHeight')).get(qn('w:val')) == '454'


def test_a4_default_fills_text_width():
    conn = new_db()
    d = b.build_real(conn, 2026, 8, now=NOW)
    tw = b.text_width_twips(d)
    assert abs(d.sections[0].page_width.cm - 21.0) < 0.01
    assert sum(int(c.get(qn('w:w'))) for c in d.tables[0]._tbl.tblGrid.findall(qn('w:gridCol'))) == tw
    assert d.tables[0]._tbl.tblPr.find(qn('w:tblW')).get(qn('w:w')) == str(tw)


def test_formatting_settings_apply():
    conn = new_db(**{'doc.format.cell_size_pt': 11, 'doc.format.font_family': 'Arial',
                     'doc.format.orientation': 'landscape', 'doc.format.title_color': '#112233'})
    d = b.build_contract(conn, 2026, 8, now=NOW)
    body = d.tables[0]._tbl.findall(qn('w:tr'))[4]
    assert body.find('.//' + qn('w:sz')).get(qn('w:val')) == '22'
    assert body.find('.//' + qn('w:rFonts')).get(qn('w:ascii')) == 'Arial'
    assert d.sections[0].page_width > d.sections[0].page_height
    assert str(d.paragraphs[0].runs[0].font.color.rgb) == '112233'


def M(h, m=0):
    return h * 60 + m


def test_split_slots():
    ref = [(M(9), M(13)), (M(14), M(18))]
    assert b.split_slots([(M(9), M(18))], ref) == ([(M(9), M(13))], [(M(13), M(18))], [])  # no lunch
    assert b.split_slots([(M(9), M(10)), (M(12), M(13)), (M(14), M(18))], ref) == (
        [(M(9), M(10)), (M(12), M(13))], [(M(14), M(18))], [])  # permesso in the morning
    assert b.split_slots([(M(9), M(13)), (M(13, 20), M(18))], ref)[1] == [(M(13, 20), M(18))]  # short lunch
    assert b.split_slots([(M(7), M(8)), (M(9), M(13)), (M(14), M(18, 12)), (M(23, 55), M(24, 55))], ref) == (
        [(M(9), M(13))], [(M(14), M(18, 12))], [(M(7), M(8)), (M(23, 55), M(24, 55))])


def test_pair_encoding():
    assert b.pair([]) == ('', '') and b.pair([], dash=True) == ('-', '-')
    assert b.pair([(M(18, 23), M(18, 26))]) == ('18:23', '18:26')
    assert b.pair([(M(18, 35), M(18, 42)), (M(22, 13), M(23, 11))]) == ('18:35-18:42', '22:13-23:11')
    assert b.pair([(M(18), M(19)), (M(20), M(21)), (M(23, 55), M(24, 55))]) == ('18:00-19:00',
                                                                             '20:00-21:00, 23:55-00:55')


def setup_days(conn):
    w = lambda d, s, e, **k: db.add_segment(conn, dt.date(2026, 7, d), s, e, k.pop('a', 'office'), 'manual',  # noqa
                                            now=NOW, **k)
    db.set_day(conn, dt.date(2026, 7, 1), 'workday', permessi_min=240)
    w(1, '14:00', '18:00', a='remote')  # the place comes from the hours
    db.set_day(conn, dt.date(2026, 7, 2), 'ferie')
    w(2, '11:11', '11:15', a='phone_call', note='cliente', note_private=True)
    db.set_day(conn, dt.date(2026, 7, 3), 'permesso_full', permessi_min=480)
    w(6, '10:00', '13:00')
    w(6, '14:00', '19:00', note='consegna')
    w(7, '09:00', '18:00')


def test_contract_and_real_special_rows():
    conn = new_db()
    setup_days(conn)
    contract, real = grid(b.build_contract(conn, 2026, 7, now=NOW)), grid(b.build_real(conn, 2026, 7, now=NOW))
    texts = lambda row: [c[3] for c in row]  # noqa: E731
    assert texts(contract[2]) == ['01/07/2026', '-', '-', '14:00', '18:00', '4', '4', '', 'Remoto']
    assert contract[3][1] == (1, 8, 'restart', 'FERIE')
    assert contract[4][1] == (1, 8, 'continue', '')  # full-day leave: the full line, one block with ferie
    assert texts(real[3]) == ['02/07/2026', 'FERIE', '11:11', '11:15', '0:04', '', '1', '']  # absence with work
    assert real[3][1][1] == 4
    assert texts(real[8]) == ['07/07/2026', '09:00', '13:00', '13:00', '18:00', '', '', '9', '', '', 'In sede']  # office hours
    assert texts(real[4]) == ['03/07/2026', 'FERIE'] and real[4][1][1] == 10
    assert texts(real[-1])[4] == 'TOT'
    assert texts(contract[-1])[6] == texts(real[-1])[8] == '4'
    assert texts(contract[-1])[7] == texts(real[-1])[9] == '2'  # days: ferie and full-day leave


def test_absence_texts():
    conn = new_db(**{'doc.absence_labels': {'permesso_full': 'PERMESSO', 'ferie': 'VACANZA'}})
    setup_days(conn)
    db.set_day(conn, dt.date(2026, 7, 8), 'permesso_full', permessi_min=480, label='ROL')  # this day only
    for build in (b.build_contract, b.build_real):
        g = grid(build(conn, 2026, 7, now=NOW))
        assert [g[1 + d][1][3] for d in (2, 3, 8)] == ['VACANZA', 'PERMESSO', 'ROL']


def test_today_on_the_real_sheet_once_complete():
    conn = new_db()
    today = dt.date(2026, 12, 9)
    db.add_segment(conn, today, '09:00', '13:00', 'remote', 'autofill')
    assert grid(b.build_real(conn, 2026, 12, now=today))[10][1][3] == ''
    db.add_segment(conn, today, '14:00', '18:00', 'remote', 'autofill')
    g = grid(b.build_real(conn, 2026, 12, now=today))
    assert [c[3] for c in g[10]][1:5] == ['09:00', '13:00', '14:00', '18:00'] and g[-1][7][3] == '8'


def test_future_days_and_absence_blocks():
    conn = new_db(**{'holidays.country': None})
    for d in (24, 28, 29, 30, 31):
        db.set_day(conn, dt.date(2026, 12, d), 'ferie')
    real = grid(b.build_real(conn, 2026, 12, now=NOW))
    assert real[2 + 9][1:] == [(1, 1, None, ''), (2, 1, None, '')] + [(c, 1, None, '') for c in range(3, 11)]
    assert real[2 + 23][1] == (1, 10, None, 'FERIE')  # 24/12 alone (Thu), 25-27 are other rows
    assert [r[1][2] for r in real[2 + 27:2 + 31]] == ['restart', 'continue', 'continue', 'continue']
    contract = grid(b.build_contract(conn, 2026, 12, now=NOW))
    assert contract[2 + 9][1][3] == '09:00'  # the Contract sheet still prints the schedule for future days


def test_detail_rows_reconcile_and_privacy():
    conn = new_db()
    setup_days(conn)
    ctx = b.month_context(conn, 2026, 7, NOW)
    for v in ctx.views:
        assert sum(r.minutes for r in b.detail_rows(v, ctx.schedule)) == v.figures.extra, v.date
    late = b.detail_rows(ctx.views[5], ctx.schedule)
    assert [(r.start, r.end, r.minutes, r.activity) for r in late] == [
        ('09:00', '10:00', -60, 'Ritardo'), ('18:00', '19:00', 60, 'Ufficio')]

    employer = b.build_detail(conn, 2026, 7, now=NOW)
    first = grid(employer)
    assert [c[3] for c in first[0]] == ['Dalle', 'Alle', 'Durata', 'Tipo attività', 'Note']
    assert 'cliente' not in ''.join(c[3] for c in first[1])  # private note hidden from the employer
    internal = b.build_detail(conn, 2026, 7, 'internal', now=NOW)
    assert internal.paragraphs[0].text.endswith('uso interno')
    assert [c[3] for c in grid(internal)[1]] == ['11:11', '11:15', '+0:04', 'Telefonata', 'cliente', 'manual', '']


def test_missing_surname_and_bad_pattern():
    conn = new_db(**{'user.surname': ''})
    with pytest.raises(ValueError, match='surname'):
        b.build_contract(conn, 2026, 8, now=NOW)
    db.set_setting(conn, 'user.surname', 'X')
    db.set_setting(conn, 'doc.title_pattern', 'ORARIO {COGNOME}')
    with pytest.raises(ValueError, match='invalid pattern'):
        b.build_contract(conn, 2026, 8, now=NOW)


def test_variation_without_lunch_gap_keeps_its_boundary():
    conn = new_db()
    t = db.get_setting(conn, 'schedule.active_template_id')
    db.add_rule(conn, t, [3], [('10:00', '14:00'), ('14:00', '18:00')], scope='real', show=False, name='Variazione')
    db.add_rule(conn, t, [4], [('08:00', '12:00'), ('12:00', '16:00')], scope='contract', show=True)
    db.add_segment(conn, dt.date(2026, 10, 8), '10:00', '18:00', 'office', 'manual', now=NOW)  # Thursday
    real = grid(b.build_real(conn, 2026, 10, now=NOW))
    assert [c[3] for c in real[2 + 7]][1:5] == ['10:00', '14:00', '14:00', '18:00']
    contract = grid(b.build_contract(conn, 2026, 10, now=NOW))
    assert [c[3] for c in contract[2 + 7]][1:5] == ['09:00', '13:00', '14:00', '18:00']  # real-only, Show off
    assert [c[3] for c in contract[2 + 8]][1:5] == ['08:00', '12:00', '12:00', '16:00']  # contract, Show on

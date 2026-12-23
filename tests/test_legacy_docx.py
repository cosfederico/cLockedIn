import datetime as dt

import docx
import pytest

from clockedin.db import DEFAULT_SETTINGS
from clockedin.docs import build_docx as b
from clockedin.docs.build_docx import Cell, Row
from clockedin.importers.legacy_docx import read_sheet

FMT = {k[len('doc.format.'):]: v for k, v in DEFAULT_SETTINGS.items() if k.startswith('doc.format.')}


def make_doc(path, header: list[Row], body: list[list], ncols: int):
    """Write a legacy-style timesheet: body rows are lists of str or Cell."""
    d = b.new_document(FMT, 'ORARIO TEST')
    rows = header + [Row([c if isinstance(c, Cell) else Cell(c) for c in r]) for r in body]
    b.add_table(d, rows, [1] * ncols, FMT)
    d.save(path)
    return path


def day(sheet, d):
    return next(r for r in sheet.rows if r.date == dt.date.fromisoformat(d))


def test_real_layout(tmp_path):
    body = [
        ['02/03/2026', '09:00', '13:00', '14:00', '18:10', '', '', '8:10', '', '', 'In sede'],
        ['03/03/2026', Cell('FERIE', span=10, vmerge='restart')],
        ['04/03/2026', Cell('09:00', span=10, vmerge='continue')],  # stale hidden text in a continuation cell
        ['05/03/2026', '09:00-10:00', '12:00-13:00', '14:00', '18:00', '', '', '6', '2', '', 'Remoto'],
        ['06/03/2026', '09:00', '13:00', '14:00', '18:12', '18:35-18:42', '22:13-23:11, 23:55-00:55', '10:17', '', '', ''],
        ['07/03/20263', '', '', '', '', '', '', '', '', '', ''],  # typo in the year
        ['08/03/2026', '', 'Malattia', '', '', '', '', '0', '', '', ''],  # label written in a time cell
        ['10/03/2026', '09:00', '13:00', '14:00', '18:00', '', '', '8', '', '', ''],  # 09/03 missing
        ['11/03/2026', Cell('', span=10)],  # merged without text
        ['', '', '', '', 'TOT', '', '', '32:27', '2', '2', ''],
    ]
    s = read_sheet(make_doc(tmp_path / 'r.docx', b._header(True), body, 11))
    assert s.columns == {'DATA': 0, 'MATTINO': 1, 'POMERIGGIO': 3, 'SERA': 5, 'ORE': 7, 'PERMESSI': 8, 'FERIE': 9,
                         'LUOGO': 10}
    assert day(s, '2026-03-02').intervals == [('09:00', '13:00'), ('14:00', '18:10')]
    for d in ('2026-03-03', '2026-03-04'):
        r = day(s, d)
        assert (r.label, r.merged, r.intervals, r.ore_min, r.luogo) == ('FERIE', True, [], None, None)
    r = day(s, '2026-03-05')
    assert r.intervals == [('09:00', '10:00'), ('12:00', '13:00'), ('14:00', '18:00')]
    assert (r.ore_min, r.permessi_min, r.luogo) == (360, 120, 'Remoto')
    assert day(s, '2026-03-06').intervals[2:] == [('18:35', '18:42'), ('22:13', '23:11'), ('23:55', '00:55')]
    sick = day(s, '2026-03-08')
    assert (sick.label, sick.merged, sick.intervals, sick.ore_min) == ('Malattia', False, [], 0)
    blank = day(s, '2026-03-11')
    assert (blank.label, blank.merged) == ('', True)
    assert {(w.code, w.date.day) for w in s.warnings} == {('date_typo', 7), ('date_gap', 10)}
    assert s.tot_ore_min == s.ore_sum == 32 * 60 + 27 and s.tot_permessi_min == 120


def test_contract_and_old_layouts(tmp_path):
    contract = read_sheet(make_doc(tmp_path / 'p.docx', b._header(False), [
        ['01/06/2026', '09:00', '13:00', '14:00', '18:00', '8', '', '', 'Remoto'],
        ['', '', '', '', 'TOT', '8', '', '', ''],
    ], 9))
    assert 'SERA' not in contract.columns and contract.rows[0].luogo == 'Remoto' and contract.tot_ore_min == 480

    old_header = [Row([Cell('DATA'), Cell('MATTINA', span=2), Cell('POMERIGGIO', span=2), Cell('ORE'),
                       Cell('PERMESSI'), Cell('FERIE'), Cell('LUOGO')], 'header'),
                  Row([Cell(t) for t in ('', 'ENTRATA', 'USCITA', 'ENTRATA', 'USCITA', '', '', '', '')], 'header')]
    old = read_sheet(make_doc(tmp_path / 'o.docx', old_header, [
        ['02/02/2026', '09:00', '13:00', '14:00', '18:00', '7.5', '', '', 'In sede'],
    ], 9))
    assert old.columns['MATTINO'] == 1 and old.columns['FERIE'] == 7 and old.columns['LUOGO'] == 8
    assert (old.rows[0].ore_min, old.rows[0].luogo) == (450, 'In sede')


def test_unknown_header_raises(tmp_path):
    d = docx.Document()
    t = d.add_table(rows=3, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = 'DATA', 'STRANO'
    d.save(tmp_path / 'x.docx')
    with pytest.raises(ValueError, match='STRANO'):
        read_sheet(tmp_path / 'x.docx')


def test_reference_documents_parse(examples):
    for path in examples:
        s = read_sheet(path)
        assert s.rows and s.tot_ore_min == s.ore_sum


def test_history_files_match_their_tot(history):
    files = sorted(history.glob('*.docx'))
    assert files
    for f in files:
        s = read_sheet(f)
        assert s.tot_ore_min == s.ore_sum, f.name

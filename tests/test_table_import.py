import datetime as dt
import os

import docx
import openpyxl
import pytest

from clockedin import db
from clockedin.importers import legacy_import as li
from clockedin.importers import table_import as ti
from clockedin.rules import Calendar, load_schedule
from test_build_docx import new_db

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')


def test_values():
    assert ti.parse_date('03/04/2026', 'DMY') == dt.date(2026, 4, 3)
    assert ti.parse_date('03/04/26', 'MDY') == dt.date(2026, 3, 4)
    assert ti.parse_date('2026-04-03', 'DMY') == dt.date(2026, 4, 3)  # a 4-digit first part is always the year
    assert ti.parse_date(dt.datetime(2026, 4, 3, 0, 0), 'DMY') == dt.date(2026, 4, 3)
    assert ti.parse_date('31/02/2026', 'DMY') is None and ti.parse_date('TOT', 'DMY') is None
    assert [ti.time_text(v) for v in (dt.time(9, 5), 0.375, '9.30', '9:00', 'Ferie', None, '09:00-10:00')] == [
        '09:05', '09:00', '09:30', '09:00', 'Ferie', '', '09:00-10:00']
    assert [ti.minutes(v) for v in (8.5, dt.timedelta(hours=7, minutes=30), '7,5', dt.time(8, 6), '', None)] == [
        510, 450, 450, 486, None, None]
    assert [ti.place(v) for v in ('Ufficio', 'smart working', 'Remote', 'Mars', None)] == [
        'In sede', 'Remoto', 'Remoto', None, None]


def xlsx(path, rows):
    wb = openpyxl.Workbook()
    for r in rows:
        wb.active.append(r)
    wb.save(path)
    return path


ROWS = [['My hours export'], [], ['Date', 'Start', 'End', 'Start', 'End', 'Hours', 'Location', 'Notes'],
        [dt.datetime(2026, 3, 2), dt.time(9), dt.time(13), dt.time(14), dt.time(18, 30), 8.5, 'Office', 'demo'],
        [dt.datetime(2026, 3, 3), 'Sick', None, None, None, 0, None, None],
        [dt.datetime(2026, 3, 4), None, None, None, None, None, None, None],
        ['Total', None, None, None, None, 8.5, None, None]]


def test_guess_and_convert(tmp_path):
    rows = ti.read_rows(xlsx(tmp_path / 'h.xlsx', ROWS))
    m = ti.guess(rows)
    assert m.header_row == 2
    assert m.columns == {0: 'date', 1: 'in1', 2: 'out1', 3: 'in2', 4: 'out2', 5: 'hours', 6: 'place', 7: 'note'}
    sheet = ti.to_sheet(rows, m, 'h.xlsx')
    assert [(r.date.day, r.intervals, r.ore_min, r.label, r.luogo, r.note) for r in sheet.rows] == [
        (2, [('09:00', '13:00'), ('14:00', '18:30')], 510, None, 'In sede', 'demo'),
        (3, [], 0, 'Sick', None, None), (4, [], None, None, None, None)]
    with pytest.raises(ValueError, match='Date'):
        ti.to_sheet(rows, ti.Mapping(2, {1: 'in1'}), 'x')
    with pytest.raises(ValueError, match='no rows'):
        ti.to_sheet(rows, ti.Mapping(2, {7: 'date'}), 'x')
    with pytest.raises(ValueError, match='only .docx'):
        ti.read_rows(tmp_path / 'x.csv')


def test_unknown_docx_layout(tmp_path):
    d = docx.Document()
    t = d.add_table(rows=3, cols=5)
    for c, text in enumerate(['Giorno', 'Inizio', 'Fine', 'Totale', 'Note']):
        t.cell(0, c).text = text
    for c, text in enumerate(['02/03/2026', '08:30', '17:30', '9', 'audit']):
        t.cell(1, c).text = text
    a, b = t.cell(2, 1), t.cell(2, 2)
    t.cell(2, 0).text = '03/03/2026'
    a.merge(b).text = 'FERIE'
    d.save(tmp_path / 'u.docx')
    rows = ti.read_rows(tmp_path / 'u.docx')
    assert rows[2][1] == rows[2][2] == 'FERIE'  # merged text repeated over its columns
    m = ti.guess(rows)
    assert m.columns == {0: 'date', 1: 'in1', 2: 'out1', 3: 'hours', 4: 'note'}
    s = ti.to_sheet(rows, m, 'u.docx')
    assert [(r.intervals, r.label) for r in s.rows] == [([('08:30', '17:30')], None), ([], 'FERIE')]


def test_profiles_and_import(tmp_path, monkeypatch):
    from clockedin.ui import mapping_dialog as md
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    conn = new_db()
    f = xlsx(tmp_path / 'h.xlsx', ROWS)
    asked = []

    def fake_exec(self):  # the user confirms the guessed mapping
        asked.append(self.path.name)
        self.accept()
        return 1
    monkeypatch.setattr(md.MappingDialog, 'exec', fake_exec)
    sheets, errors = md.load_timesheets(conn, [str(f), str(tmp_path / 'nope.xlsx')])
    assert asked == ['h.xlsx'] and len(sheets) == 1 and errors[0].startswith('nope.xlsx')
    assert db.get_setting(conn, 'import.profiles')[0]['name'] == 'h'
    sheets, _ = md.load_timesheets(conn, [str(f)])  # same header: the profile applies, no question
    assert asked == ['h.xlsx'] and len(sheets[0].rows) == 3
    s, cal = load_schedule(conn), Calendar('IT')
    p = li.prepare(sheets, s, cal, dt.date(2026, 3, 31))
    li.save(conn, p, dt.date(2026, 3, 31))
    days = {r['date']: (r['kind'], r['note']) for r in conn.execute('SELECT * FROM day')}
    assert days['2026-03-02'] == ('workday', 'demo')
    assert {r['activity'] for r in conn.execute("SELECT * FROM segment WHERE date = '2026-03-02'")} == {'office'}
    assert days['2026-03-03'][0] == 'malattia'  # English label understood
    assert {(f.code, f.date.day) for f in p.flags} == {('empty_workday', 4)}  # 8.5 h of times = 8.5 h: no mismatch

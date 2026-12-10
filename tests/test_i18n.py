import datetime as dt
import json
import os
import re

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from conftest import ROOT  # noqa: E402

from clockedin import db, i18n  # noqa: E402
from clockedin.docs import build_docx as b  # noqa: E402
from clockedin.importers.legacy_docx import read_sheet  # noqa: E402
from clockedin.importers import legacy_import as li  # noqa: E402
from clockedin.rules import Calendar, load_schedule  # noqa: E402
from test_build_docx import grid, new_db  # noqa: E402


def test_every_ui_string_is_translated():
    strings = i18n.extract(ROOT / 'clockedin')
    it = i18n.load('it')
    assert sorted(strings - set(it)) == []  # missing translations
    assert sorted(set(it) - strings) == []  # translations nobody uses
    placeholders = lambda s: sorted(re.findall(r'\{\w*\}', s))  # noqa: E731
    assert [k for k, v in it.items() if placeholders(k) != placeholders(v)] == []


def test_translator_installs():
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtWidgets import QApplication
    from clockedin.ui import translator
    app = QApplication.instance() or QApplication([])
    translator.install(app, 'it')
    try:
        assert QCoreApplication.translate('MonthModel', 'Holiday') == 'Ferie'
        assert translator.tr_error(ValueError('enter the arrival first')) == "inserisci prima l'entrata"
        assert translator.tr_error(ValueError('not in the table 12/03')) == 'not in the table 12/03'
    finally:
        app.removeTranslator(app._json_translator)


def test_documents_in_english_and_back(tmp_path):
    conn = new_db(**{'doc.language': 'en'})
    db.add_segment(conn, dt.date(2026, 7, 1), '09:00', '13:00', 'office', 'manual', now=dt.date(2026, 7, 31))
    db.add_segment(conn, dt.date(2026, 7, 1), '14:00', '19:00', 'office', 'manual', now=dt.date(2026, 7, 31))
    db.set_day(conn, dt.date(2026, 7, 1), 'workday', luogo='In sede')
    db.set_day(conn, dt.date(2026, 7, 2), 'ferie')
    now = dt.date(2026, 7, 31)
    real = b.build_real(conn, 2026, 7, now=now)
    g = grid(real)
    assert [c[3] for c in g[0]] == ['DATE', 'MORNING', 'AFTERNOON', 'EVENING', 'HOURS', 'LEAVE', 'PLACE']
    assert g[2][-1][3] == 'Office' and g[3][1][3] == 'HOLIDAY' and g[-1][4][3] == 'TOTAL'
    assert real.paragraphs[0].text == 'ORARIO ROSSI July-26'
    detail = b.build_detail(conn, 2026, 7, now=now)
    assert 'Wednesday' in detail.paragraphs[1].text and 'Real − Contract' in detail.paragraphs[1].text
    real.save(tmp_path / 'en.docx')
    sheet = read_sheet(tmp_path / 'en.docx')  # the app's English export imports back
    p = li.prepare([sheet], load_schedule(conn), Calendar('IT'), now)
    plans = {d.date.day: d for d in p.days}
    assert plans[1].luogo == 'In sede' and plans[1].segments == [('09:00', '13:00'), ('14:00', '19:00')]
    assert plans[2].kind == 'ferie'


def test_contract_column_weights_setting():
    conn = new_db(**{'doc.format.col_weights.contract': [2, 1, 1, 1, 1, 1, 1, 1]})
    d = b.build_contract(conn, 2026, 7, now=dt.date(2026, 7, 31))
    from docx.oxml.ns import qn
    w = [int(c.get(qn('w:w'))) for c in d.tables[0]._tbl.tblGrid.findall(qn('w:gridCol'))]
    assert abs(w[0] / w[1] - 2) < 0.01


def test_translations_file_is_valid_json():
    data = json.loads((ROOT / 'clockedin' / 'translations' / 'it.json').read_text(encoding='utf-8'))
    assert all(isinstance(v, str) and v for v in data.values())

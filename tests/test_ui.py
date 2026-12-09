import datetime as dt
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from clockedin import db  # noqa: E402
from clockedin.app import ensure_defaults  # noqa: E402

TODAY = dt.date(2026, 6, 17)  # Wednesday


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def win(qapp, monkeypatch, tmp_path):
    import clockedin.archive.store as store
    import clockedin.ui.day_panel as day_panel
    import clockedin.ui.dialogs as dialogs
    import clockedin.ui.main_window as main_window
    import clockedin.ui.month_model as month_model
    for mod in (db, store, day_panel, dialogs, main_window, month_model):
        monkeypatch.setattr(mod, 'today', lambda conn=None: TODAY)
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: QMessageBox.Yes)
    monkeypatch.setattr(QMessageBox, 'information', lambda *a, **k: QMessageBox.Ok)
    monkeypatch.setattr(QMessageBox, 'exec', lambda self: 0)
    conn = db.connect()
    ensure_defaults(conn)
    db.set_setting(conn, 'user.surname', 'ROSSI')
    db.set_setting(conn, 'archive.root', str(tmp_path / 'Archivio'))
    w = main_window.MainWindow(conn, tmp_path / 'backup')
    yield w
    w.close()


def cell(w, day, col):
    return w.model.data(w.model.index(day - 1, col))


def test_month_and_inline_editing(win, qapp):
    m = win.model
    assert (m.year, m.month, m.rowCount()) == (2026, 6, 30)
    assert m.data(m.index(16, 0), Qt.FontRole).bold()  # today
    assert m.setData(m.index(15, 1), '9:00') and m.setData(m.index(15, 4), '18:30')
    qapp.processEvents()
    assert [cell(win, 16, c) for c in (1, 2, 3, 4, 7, 10)] == ['09:00', '13:00', '14:00', '18:30', '8:30', '+0:30']
    assert m.setData(m.index(15, 9), 'Remoto')
    qapp.processEvents()
    assert cell(win, 16, 9) == 'Remote'
    assert not m.setData(m.index(15, 4), '08:00')  # before the afternoon start: refused, shown in the status bar
    assert win.statusBar().currentMessage().startswith('16/06')
    assert not (m.flags(m.index(17, 1)) & Qt.ItemIsEditable)  # future day
    assert m.rows[14].state == 'missing'  # past workday without times
    assert m.rows[19].state == 'off'  # Saturday


def test_absence_span_lunch_and_extra(win, qapp):
    from clockedin.ui.dialogs import AbsenceDialog, LunchDialog, SegmentDialog
    m = win.model
    a = AbsenceDialog(win.conn, m.schedule, m.calendar, dt.date(2026, 6, 1), dt.date(2026, 6, 3))
    a.accept()
    win.load(2026, 6)
    assert cell(win, 1, 1) == 'Holiday' and win.view.columnSpan(0, 1) == 4
    seg = SegmentDialog(win.conn, m.schedule, m.calendar, dt.date(2026, 6, 10))
    seg.start.setText('09:00')
    seg.end.setText('18:00')
    assert seg.preview.text() == '-8 → +1'  # empty day, then 09-18 without lunch
    seg.accept()
    LunchDialog(win.conn, m.schedule, dt.date(2026, 6, 10)).accept()  # default 13:00 for 60 min
    win.load(2026, 6)
    assert [cell(win, 10, c) for c in (1, 2, 3, 4, 10)] == ['09:00', '13:00', '14:00', '18:00', '']
    assert 'Contract' in win.totals.text()


def test_panel_confirm_and_export(win, qapp, tmp_path):
    from clockedin.ui.dialogs import ExportDialog
    db.add_segment(win.conn, dt.date(2026, 6, 9), '20:00', '21:00', 'remote', 'agent:x', status='proposed',
                   now=TODAY)
    win.load(2026, 6, select=dt.date(2026, 6, 9))
    assert win.model.rows[8].state == 'proposed'
    win.panel.table.selectRow(0)
    win.panel.confirm()
    win.load(2026, 6)
    assert win.model.rows[8].state == 'missing'  # proposal accepted; the workday itself has no times yet
    e = ExportDialog(win.conn, 2026, 6)
    e.accept()
    assert e.result_path and e.result_path.name == 'ORARIO_ROSSI_Giugno_26.docx' and e.result_path.is_file()


def test_import_dialog(win, qapp, tmp_path):
    from clockedin.ui.dialogs import ImportDialog
    from test_legacy_docx import b, make_doc
    path = make_doc(tmp_path / 'm.docx', b._header(True), [
        ['01/06/2026', '09:00', '13:00', '14:00', '18:00', '', '', '7', '', 'In sede'],
        ['', '', '', '', 'TOT', '', '', '7', '', ''],
    ], 10)
    d = ImportDialog(win.conn, win.model.schedule, win.model.calendar, [str(path), str(tmp_path / 'missing.docx')])
    assert [f.code for f in d.prepared.flags] == ['times_vs_hours']
    d.accept()
    win.load(2026, 6)
    assert cell(win, 1, 4) == '18:00' and cell(win, 1, 9) == 'Office'


def test_backup(win, tmp_path):
    win.backup()
    assert list((tmp_path / 'backup').glob('clockedin-*.db'))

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


def PATCHED_MODULES():
    """Modules that read 'today' (patched to a fixed date in the UI tests)."""
    import clockedin.archive.store as store
    import clockedin.ui.day_panel as day_panel
    import clockedin.ui.dialogs as dialogs
    import clockedin.ui.main_window as main_window
    import clockedin.ui.month_model as month_model
    import clockedin.ui.home as home
    import clockedin.archive.index as index
    return db, store, day_panel, dialogs, main_window, month_model, home, index


@pytest.fixture
def win(qapp, monkeypatch, tmp_path):
    import clockedin.ui.main_window as main_window
    for mod in PATCHED_MODULES():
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
    assert cell(win, 16, 9) == 'Office'  # the place is what the hours say: not editable
    assert not m.flags(m.index(15, 9)) & Qt.ItemIsEditable and not m.setData(m.index(15, 9), 'Remoto')
    assert not m.setData(m.index(15, 4), '08:00')  # before the afternoon start: refused, shown in the status bar
    assert win.statusBar().currentMessage().startswith('16/06')
    assert m.flags(m.index(17, 1)) & Qt.ItemIsEditable  # future days are editable too
    assert m.rows[14].state == 'missing'  # past workday without times
    assert m.rows[19].state == 'off'  # Saturday


def test_absence_span_lunch_and_extra(win, qapp):
    from clockedin.ui.dialogs import AbsenceDialog, LunchDialog, SegmentDialog
    m = win.model
    a = AbsenceDialog(win.conn, m.schedule, m.calendar, dt.date(2026, 6, 1), dt.date(2026, 6, 3))
    a.accept()
    win.load(2026, 6)
    assert cell(win, 1, 1) == 'Holiday' and win.view.columnSpan(0, 1) == 10  # the label fills the row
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
    from PySide6.QtWidgets import QFileDialog
    offered = []

    def save_dialog(parent, title, default, filters):
        offered.append(default)
        return str(tmp_path / 'chosen' / 'giugno'), filters  # user typed a name without extension

    (tmp_path / 'chosen').mkdir()
    monkey = pytest.MonkeyPatch()
    monkey.setattr(QFileDialog, 'getSaveFileName', save_dialog)
    e = ExportDialog(win.conn, 2026, 6)
    e.accept()
    monkey.undo()
    assert offered[0].endswith('ORARIO_ROSSI_Giugno_26.docx')
    assert e.result_path == tmp_path / 'chosen' / 'giugno.docx' and e.result_path.is_file()
    archived = tmp_path / 'Archivio' / '2026' / 'Documenti' / 'Contratto' / 'ORARIO_ROSSI_Giugno_26.docx'
    assert archived.read_bytes() == e.result_path.read_bytes()  # history copy in the archive
    assert db.get_setting(win.conn, 'export.last_dir') == str(tmp_path / 'chosen')


def test_import_dialog(win, qapp, tmp_path):
    from clockedin.ui.dialogs import ImportDialog
    from test_legacy_docx import b, make_doc
    path = make_doc(tmp_path / 'm.docx', b._header(True), [
        ['01/06/2026', '09:00', '13:00', '14:00', '18:00', '', '', '7', '', '', 'In sede'],
        ['', '', '', '', 'TOT', '', '', '7', '', '', ''],
    ], 11)
    from clockedin.ui.mapping_dialog import load_timesheets
    sheets, errors = load_timesheets(win.conn, [str(path), str(tmp_path / 'missing.docx')])
    assert len(sheets) == 1 and errors[0].startswith('missing.docx')
    d = ImportDialog(win.conn, win.model.schedule, win.model.calendar, sheets, errors)
    assert [f.code for f in d.prepared.flags] == ['times_vs_hours']
    d.accept()
    win.load(2026, 6)
    assert cell(win, 1, 4) == '18:00' and cell(win, 1, 9) == 'Office'


def test_backup(win, tmp_path):
    win.backup()
    assert list((tmp_path / 'backup').glob('clockedin-*.db'))


def test_typing_in_table_cells(win, qapp):
    from PySide6.QtTest import QTest
    v = win.view
    win.show()
    v.setCurrentIndex(win.model.index(15, 1))  # 16/06 morning in
    v.setFocus()
    qapp.processEvents()
    QTest.keyClick(v, '0')  # any digit opens the editor and is typed into it
    qapp.processEvents()
    editor = qapp.focusWidget()
    QTest.keyClicks(editor, '905')
    assert editor.displayText() == '09:05'
    QTest.keyClick(editor, Qt.Key_Tab)  # commit and move to the next cell, like a spreadsheet
    qapp.processEvents()
    qapp.processEvents()
    assert cell(win, 16, 1) == '09:05'


def test_autofill_dialog(win, qapp):
    from clockedin.ui.dialogs import AutofillDialog
    d = AutofillDialog(win.conn, win.model.schedule, win.model.calendar, 2026)
    d.first.setDate(d.first.date().addMonths(5))  # from 01/06/2026
    assert len(d.days) == 11 and d.days[0] == dt.date(2026, 6, 1)  # 2/6 is a holiday, today excluded
    d.accept()
    win.load(2026, 6)
    assert cell(win, 1, 1) == '09:00' and win.model.rows[0].state == 'autofill'


def test_formats_in_app_and_documents(win, qapp):
    from clockedin.docs import build_docx as b
    db.set_setting(win.conn, 'display.date_format', 'yyyy-MM-dd')
    db.set_setting(win.conn, 'display.time_format', '12h')
    db.add_segment(win.conn, dt.date(2026, 6, 15), '14:00', '18:30', 'office', 'manual', now=TODAY)
    win.load(2026, 6)
    assert cell(win, 15, 0) == 'Mon 06-15' and cell(win, 15, 3) == '2:00 PM' and cell(win, 15, 4) == '6:30 PM'
    assert win.model.data(win.model.index(14, 4), Qt.EditRole) == '18:30'  # editor gets the stored value
    real = b.build_real(win.conn, 2026, 6, now=TODAY)
    row = [c.text for c in real.tables[0].rows[16].cells]
    assert row[0] == '2026-06-15' and '6:30 PM' in row


def test_partial_leave_dialog(win, qapp):
    from clockedin.ui.dialogs import AbsenceDialog
    d = AbsenceDialog(win.conn, win.model.schedule, win.model.calendar, dt.date(2026, 6, 10), dt.date(2026, 6, 10))
    d.kind.setCurrentIndex(d.kind.findData('permesso'))
    d.partial.setChecked(True)
    assert (d.leave_from.value(), d.leave_to.value(), d.leave_hours.text()) == ('09:00', '13:00', '= 4 h')
    d.leave_from.set_value('12:00')
    d.leave_to.set_value('15:00')
    assert d.leave_hours.text() == '= 2 h'  # lunch not counted
    d.accept()
    assert win.conn.execute("SELECT permessi_min FROM day WHERE date = '2026-06-10'").fetchone()[0] == 120


def test_week_view(win, qapp):
    from PySide6.QtCore import QPointF
    from PySide6.QtTest import QTest
    db.add_segment(win.conn, dt.date(2026, 6, 16), '09:00', '13:00', 'office', 'manual', now=TODAY)
    win.resize(1200, 800)
    win.show()
    win.select_day(dt.date(2026, 6, 16))
    win.set_mode('week')
    qapp.processEvents()
    w = win.week
    assert w.monday == dt.date(2026, 6, 15) and len(w.days) == 7
    w.repaint()
    assert len(w.blocks) == 1
    clicked, added = [], []
    w.segment_clicked.connect(clicked.append)
    w.add_requested.connect(lambda d, m: added.append((d, m)))
    w.segment_clicked.disconnect(win.edit_segment)
    w.add_requested.disconnect(win.add_extra_at)
    QTest.mouseClick(w, Qt.LeftButton, pos=w.blocks[0].rect.center().toPoint())
    assert clicked and clicked[0]['start'] == '09:00'
    col = w._col(2)  # Wednesday
    QTest.mouseDClick(w, Qt.LeftButton, pos=QPointF(col.center().x(), w._y(20 * 60 + 7)).toPoint())
    assert added == [(dt.date(2026, 6, 17), 20 * 60)]  # rounded to the quarter hour
    win.shift(1)
    assert win.week.monday == dt.date(2026, 6, 22)
    win.shift(1)
    win.shift(1)  # 16/6 + 3 weeks = 7/7: the table follows into July
    assert (win.model.month, win.week.monday) == (7, dt.date(2026, 7, 6))
    win.set_mode('table')
    assert not win.week_mode()


def test_home_library_generate_and_preview(win, monkeypatch):
    """Home lists the months; a card generates a sheet into the archive and opens it in a preview tab;
    a draft previews without saving and can be saved from its tab."""
    from clockedin.ui.preview import DocumentPreview
    from clockedin.ui.home import Tile
    db.add_segment(win.conn, dt.date(2026, 6, 16), '09:00', '13:00', 'office', 'manual', now=TODAY)
    home = win.home
    assert win.tabs.currentWidget() is home
    home.select(('year', 2026))
    tiles = home.content.findChildren(Tile)
    assert len(tiles) == 12 and not tiles[6].isEnabled()  # July 2026 has not started
    home.select(('month', 2026, 6))
    win.generate('reale', 'employer', 2026, 6, 'docx')
    doc = win.conn.execute("SELECT * FROM document WHERE kind = 'reale'").fetchone()
    assert doc and doc['month'] == 6 and win.tabs.currentWidget() is home  # made in the background: you stay put
    win.preview_document(doc)
    tab = win.tabs.currentWidget()
    assert isinstance(tab, DocumentPreview) and tab.path.name.endswith('_Reale.docx') and tab.doc['id'] == doc['id']
    win.preview_document(doc)  # already open: the same tab, not a second one
    assert sum(isinstance(win.tabs.widget(i), DocumentPreview) for i in range(win.tabs.count())) == 1
    n = win.tabs.count()
    win.preview_draft('contratto', 'employer', 2026, 6)
    draft = win.tabs.currentWidget()
    assert win.tabs.count() == n + 1 and draft.draft and draft.path.exists()
    assert not win.conn.execute("SELECT 1 FROM document WHERE kind = 'contratto'").fetchone()  # nothing saved yet
    draft.save_draft.emit(draft.draft)
    assert win.conn.execute("SELECT 1 FROM document WHERE kind = 'contratto'").fetchone()
    assert win.tabs.indexOf(draft) < 0  # the draft tab gave way to the saved file
    win.close_tab(win.tabs.indexOf(win.home))  # Home and Timesheet stay
    assert win.tabs.indexOf(win.home) >= 0
    home.select(('month', 2026, 6))
    assert 'Up to date' in [lab.text() for lab in home.content.findChildren(__import__('PySide6.QtWidgets').QtWidgets.QLabel)]


def test_preview_without_libreoffice(qapp, tmp_path, monkeypatch):
    """No LibreOffice: a Word file is still readable (text and tables), with a note saying why it looks plain."""
    import clockedin.ui.preview as pv
    from clockedin.docs import build_docx as b
    from test_build_docx import new_db
    conn = new_db()
    path = tmp_path / 'x.docx'
    b.build_real(conn, 2026, 6, now=TODAY).save(path)
    monkeypatch.setattr(pv, 'find_soffice', lambda *a: None)
    w = pv.DocumentPreview(conn, path, 'x')
    w.load()
    assert w.stack.currentWidget() is w.text
    text = w.text.toPlainText()
    assert 'LibreOffice' in text and '01/06/2026' in text
    html = pv.docx_html(path)
    assert 'colspan="2"' in html  # merged header cells stay merged


def test_archive_opens_as_one_tab(win):
    n = win.tabs.count()
    win.open_archive(5)
    a = win.tabs.currentWidget()
    assert a is win.archive_dialog and a.tabs.currentIndex() == 5 and win.tabs.count() == n + 1
    win.open_archive(2)
    assert win.tabs.count() == n + 1 and a.tabs.currentIndex() == 2
    win.close_tab(win.tabs.indexOf(a))
    assert win.tabs.count() == n


def test_week_zoom_and_scroll(win):
    """Ctrl+wheel zooms around the pointer, the wheel scrolls within the day, the grid gets finer when zoomed."""
    from clockedin.ui.calendar_view import _wrap
    from PySide6.QtGui import QFont
    win.resize(1200, 800)
    win.show()
    win.set_mode('week')
    w = win.week
    w.set_zoom(0)  # back to the whole day
    assert w._pph() == w._fit_pph() and w._max_scroll() == 0
    w.set_zoom(200, anchor_y=w._y(12 * 60))
    assert abs(w._minute_at(w._y(12 * 60)) - 12 * 60) <= 1 and w._grid() == (30, 15)
    w.scroll_to(30 * 60)  # past the end: clamped
    assert w.scroll == w._max_scroll()
    lines = _wrap('one two three four five six seven eight nine ten', QFont(), 60, 2)
    assert len(lines) == 2 and lines[-1].endswith('…')
    win.set_mode('table')


def test_autofill_one_day_and_panel_delete(win):
    """Autofill fills only the selected day; deleting in the day panel updates the panel and the table at once."""
    win.load(2026, 6, select=dt.date(2026, 6, 9))
    win.autofill_day()
    assert cell(win, 9, 1) == '09:00' and not cell(win, 10, 1)  # the 10th stays empty
    win.autofill_day()  # already has times: nothing more
    assert win.conn.execute("SELECT count(*) FROM segment WHERE date = '2026-06-09'").fetchone()[0] == 2
    win.panel.table.selectAll()
    win.panel.delete()  # both intervals at once (question patched to Yes)
    assert not cell(win, 9, 1) and win.panel.table.rowCount() == 0 and win.current_date() == dt.date(2026, 6, 9)
    win.load(2026, 6, select=dt.date(2026, 6, 22))  # next Monday: days ahead can be filled too
    win.autofill_day()
    assert cell(win, 22, 1) == '09:00'
    win.load(2026, 6, select=dt.date(2026, 6, 20))  # a Saturday
    win.autofill_day()
    assert win.statusBar().currentMessage().startswith('20/06/2026: nothing to fill')


def test_pie_hours_and_percent(qapp):
    from PySide6.QtGui import QColor
    from clockedin.ui.charts import PieChart
    pie = PieChart()
    pie.set_data([('Office', 90, QColor('blue')), ('Calls', 30, QColor('orange')), ('None', 0, QColor('red'))])
    assert len(pie.items) == 2 and pie.text(90) == '1:30'  # empty slices are left out
    pie.set_percent(True)
    assert (pie.text(90), pie.text(30)) == ('75%', '25%')


def test_delete_key_clears_the_selected_day(win):
    from PySide6.QtTest import QTest
    db.add_segment(win.conn, dt.date(2026, 6, 9), '09:00', '13:00', 'office', 'manual', now=TODAY)
    win.show()
    win.select_day(dt.date(2026, 6, 9))
    win.view.setFocus()
    QTest.keyClick(win.view, Qt.Key_Delete)  # question patched to Yes
    assert not win.conn.execute("SELECT 1 FROM segment WHERE date = '2026-06-09'").fetchone()


def test_delete_generated_files(win, monkeypatch):
    """Delete from the library: the files (to the Recycle Bin, here just removed) and their open previews go."""
    from pathlib import Path
    import clockedin.ui.doc_actions as da
    monkeypatch.setattr(da, 'to_recycle_bin', lambda p: Path(p).unlink())
    win.generate('reale', 'employer', 2026, 6, 'docx')
    win.generate('contratto', 'employer', 2026, 6, 'docx')
    docs = list(win.conn.execute('SELECT * FROM document'))
    paths = [Path(d['path']) for d in docs]
    for d in docs:
        win.preview_document(d)
    assert win.tabs.count() == 4  # Home, Timesheet and the two previews
    win.delete_documents(docs)  # question patched to Yes
    assert not any(p.exists() for p in paths) and not win.conn.execute('SELECT 1 FROM document').fetchone()
    assert win.tabs.count() == 2  # their previews closed



def test_generation_in_the_background(qapp, tmp_path, monkeypatch):
    """With a database file the sheet is made on a worker thread: the button spins meanwhile, the app keeps
    working, and the result lands in the archive."""
    import time
    import clockedin.ui.main_window as main_window
    from clockedin.app import ensure_defaults
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: QMessageBox.Yes)
    conn = db.connect(str(tmp_path / 'c.db'))
    ensure_defaults(conn)
    db.set_setting(conn, 'user.surname', 'ROSSI')
    db.set_setting(conn, 'archive.root', str(tmp_path / 'Archivio'))
    w = main_window.MainWindow(conn)
    w.home.select(('month', 2026, 6))
    w.generate('reale', 'employer', 2026, 6, 'docx')
    key = ('reale', 'employer', 2026, 6)
    assert w.generator.busy(key) and w.home._gen_buttons[key]._spin  # queued: the button turns
    deadline = time.time() + 20
    while w.generator.busy(key) and time.time() < deadline:
        qapp.processEvents()
        time.sleep(0.02)
    assert not w.generator.busy(key)
    assert conn.execute("SELECT count(*) FROM document WHERE kind = 'reale'").fetchone()[0] == 1
    assert not getattr(w.home._gen_buttons[key], '_spin', None)  # the page was rebuilt: a still button
    w.close()


def test_closing_a_tab_returns_to_the_previous_one(win):
    assert not win.week_mode()  # the timesheet opens on the table
    win.open_archive()
    archive = win.tabs.currentWidget()
    win.show_home()
    win.preview_draft('reale', 'employer', 2026, 6)
    win.close_tab(win.tabs.currentIndex())
    assert win.tabs.currentWidget() is win.home  # not the neighbouring tab
    win.tabs.setCurrentWidget(archive)
    win.show_timesheet()
    win.tabs.setCurrentWidget(archive)
    win.close_tab(win.tabs.currentIndex())
    assert win.tabs.currentWidget() is win.timesheet


def test_home_and_timesheet_show_the_same_month(win):
    """A month chosen in Home opens in the timesheet; moving in the timesheet moves Home; double-click opens it."""
    win.home.select(('month', 2026, 3))
    assert (win.model.year, win.model.month) == (2026, 3) and win.tabs.currentWidget() is win.home
    assert win.current_date() == dt.date(2026, 3, 1)
    win.shift(1)
    assert win.home.place == ('month', 2026, 4)
    win.home.select(('year', 2026))
    win.shift(1)
    assert win.home.place == ('year', 2026)  # a year page stays
    item = next(win.home.tree.topLevelItem(2).child(i) for i in range(win.home.tree.topLevelItem(2).childCount())
                if win.home.tree.topLevelItem(2).child(i).data(0, Qt.UserRole) == ('month', 2026, 2))
    win.home.tree.itemDoubleClicked.emit(item, 0)
    assert win.tabs.currentWidget() is win.timesheet and win.model.month == 2


def test_ctrl_tab_cycles_tabs_in_their_order(win, qapp):
    from PySide6.QtTest import QTest
    win.open_archive()
    win.show()
    win.activateWindow()
    win.show_home()
    order = [win.tabs.widget(i) for i in range(win.tabs.count())]
    win.tabs.tabBar().moveTab(2, 0)  # dragged to the front
    order = [order[2]] + order[:2]
    seen = []
    for _ in range(3):
        QTest.keyClick(win.tabs.currentWidget(), Qt.Key_Tab, Qt.ControlModifier)
        seen.append(win.tabs.currentWidget())
    assert seen == [win.timesheet, order[0], win.home]  # home -> timesheet -> archive (moved first) -> home
    win.cycle_tab(-1)
    assert win.tabs.currentWidget() is order[0]  # backwards wraps too


def test_calendar_picker_and_autofill_month(win):
    from PySide6.QtCore import QDate
    from PySide6.QtWidgets import QCalendarWidget

    def pick(day):
        win.pick_date()
        win._picker.findChild(QCalendarWidget).clicked.emit(QDate(day.year, day.month, day.day))
    pick(dt.date(2026, 3, 5))
    assert win.current_date() == dt.date(2026, 3, 5)
    win.set_mode('week')
    pick(dt.date(2026, 6, 24))
    assert win.week.monday == dt.date(2026, 6, 22)
    win.set_mode('table')
    db.add_segment(win.conn, dt.date(2026, 6, 3), '10:00', '12:00', 'office', 'manual', now=TODAY)
    win.autofill_month()
    assert cell(win, 1, 1) == '09:00' and cell(win, 30, 4) == '18:00'  # future days too
    assert cell(win, 3, 1) == '10:00' and not cell(win, 6, 1)  # a filled day and a Saturday stay as they are
    win.autofill_month()
    assert 'nothing to fill' in win.statusBar().currentMessage()


def test_generate_a_whole_year(win, monkeypatch):
    calls = []
    monkeypatch.setattr(win, 'generate', lambda *a, **k: calls.append(a[:4]))
    db.add_segment(win.conn, dt.date(2026, 5, 4), '09:00', '13:00', 'office', 'manual', now=TODAY)
    win.generate_year(2026, only_changed=True)
    assert ('contratto', 'employer', 2026, 5) in calls and ('dettaglio', 'employer', 2026, 6) in calls
    assert not any(c[3] < 5 for c in calls)  # months before any data were never tracked
    n = len(calls)
    calls.clear()
    win.generate_year(2026, only_changed=False)
    assert len(calls) == n  # nothing made yet: the same sheets


def test_extra_above_contract_is_red(qapp):
    from PySide6.QtGui import QImage
    from clockedin.ui import theme
    from clockedin.ui.charts import BarChart
    chart = BarChart()
    chart.set_data(['Jan', 'Feb'], [600, 200], markers=[300, 300], over='chart_over')
    chart.resize(300, 220)
    img = QImage(300, 220, QImage.Format_ARGB32)
    img.fill(0)
    chart.render(img)
    colors = {img.pixelColor(x, y).name() for x in range(300) for y in range(220)}
    assert theme.color('chart_over').name() in colors and theme.color('chart_a').name() in colors


def test_hours_report_as_pdf(win, monkeypatch, tmp_path):
    import pypdfium2
    from PySide6.QtWidgets import QFileDialog, QPushButton
    db.add_segment(win.conn, dt.date(2026, 5, 4), '08:00', '20:00', 'office', 'manual', now=TODAY)
    target = tmp_path / 'report.pdf'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a, **k: (str(target), ''))
    win.home.select(('year', 2026))
    next(b for b in win.home.content.findChildren(QPushButton) if b.text() == 'Export PDF…').click()
    assert target.read_bytes().startswith(b'%PDF') and len(pypdfium2.PdfDocument(str(target))) >= 1
    # (no text check: the offscreen platform has no fonts)


def test_balance_is_red_above_and_blue_below(qapp):
    from PySide6.QtGui import QImage
    from clockedin.ui import theme
    from clockedin.ui.home import HomePage
    from types import SimpleNamespace as NS
    months = [NS(month=1, row=NS(netto=300)), NS(month=2, row=NS(netto=-200))]
    chart = HomePage._balance_chart(months)
    chart.resize(300, 220)
    img = QImage(300, 220, QImage.Format_ARGB32)
    img.fill(0)
    chart.render(img)
    colors = {img.pixelColor(x, y).name() for x in range(300) for y in range(220)}
    assert {theme.color('chart_over').name(), theme.color('chart_a').name()} <= colors
    assert theme.color('chart_b').name() not in colors


def test_about_shows_notes_only_for_a_newer_version(win, monkeypatch):
    from clockedin import updates
    from clockedin.ui.about import AboutDialog
    d = AboutDialog(win)
    d._checked(updates.Release('1.0.0', 'https://example.org', '- old', None), None)
    assert d.notes.isHidden() and d.install_btn.isHidden() and 'latest' in d.status.text()
    newer = updates.Release('99.0.0', 'https://example.org', '## 99.0.0\n- shiny\n## 1.0.0\n- old', 'x-setup.exe')
    d = AboutDialog(win, release=newer)
    assert not d.notes.isHidden() and not d.install_btn.isHidden()
    assert 'shiny' in d.notes.toPlainText() and 'old' not in d.notes.toPlainText()


def test_absence_text_in_settings_and_dialog(win):
    from clockedin.ui.dialogs import AbsenceDialog, SettingsDialog
    s = SettingsDialog(win.conn)
    assert s.absence_labels['permesso_full'].placeholderText() == 'FERIE'
    s.absence_labels['permesso_full'].setText('PERMESSO')
    s.accept()
    assert db.get_setting(win.conn, 'doc.absence_labels') == {'permesso_full': 'PERMESSO'}
    d = dt.date(2026, 6, 10)
    dialog = lambda: AbsenceDialog(win.conn, win.model.schedule, win.model.calendar, d, d)  # noqa: E731
    a = dialog()
    a.kind.setCurrentIndex(a.kind.findData('permesso'))
    assert a.label.placeholderText() == 'PERMESSO'
    a.label.setText('ROL')
    a.accept()
    win.load(2026, 6)
    assert cell(win, 10, 1) == 'ROL'
    again = dialog()  # opens on what the day is
    assert (again.kind.currentData(), again.label.text()) == ('permesso', 'ROL')

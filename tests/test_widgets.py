import datetime as dt
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QVBoxLayout, QWidget  # noqa: E402

from clockedin.ui.widgets import DateField, PlaceList, TimeEdit, _shape  # noqa: E402


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


def settle(app):
    app.processEvents()
    app.processEvents()


def test_time_edit_values(qapp):
    t = TimeEdit()
    for typed, value in (('1830', '18:30'), ('18', '18:00'), ('9', '09:00'), ('', '')):
        t.setText(typed)
        assert t.value() == value
    t.setText('2561')
    with pytest.raises(ValueError):
        t.value()
    twelve = TimeEdit('18:30', twelve=True)
    assert twelve.displayText() == '06:30 PM' and twelve.value() == '18:30'
    for typed, value in (('0630a', '06:30'), ('1200a', '00:00'), ('1215p', '12:15'), ('1830', '18:30')):
        twelve.setText(typed)
        assert twelve.value() == value


def test_keyboard_flow(qapp):
    w = QWidget()
    lay = QVBoxLayout(w)
    t, d, t2 = TimeEdit(), DateField(dt.date(2026, 1, 1)), TimeEdit()
    for x in (t, d, t2):
        lay.addWidget(x)
    w.show()
    t.setFocus()
    settle(qapp)
    QTest.keyClicks(t, '0905')
    QTest.keyClick(qapp.focusWidget(), Qt.Key_Tab)
    settle(qapp)
    assert qapp.focusWidget() is d.edit
    QTest.keyClicks(d.edit, '16122026')  # each part jumps to the next by itself
    assert d.value() == dt.date(2026, 12, 16)
    QTest.keyClick(d.edit, Qt.Key_Tab)
    settle(qapp)
    assert qapp.focusWidget() is t2
    QTest.keyClick(t2, Qt.Key_Backtab)  # back into the date: lands on its last part (year)
    settle(qapp)
    QTest.keyClick(d.edit, Qt.Key_Backtab)
    QTest.keyClick(d.edit, Qt.Key_Backtab)  # Shift+Tab walks back to the day
    QTest.keyClicks(d.edit, '03')
    QTest.keyClick(d.edit, Qt.Key_Tab)  # already moved to the month: Tab only confirms
    QTest.keyClicks(d.edit, '1')
    QTest.keyClick(d.edit, Qt.Key_Tab)  # a one-digit month: Tab moves on to the year
    QTest.keyClicks(d.edit, '2025')
    assert (t.value(), d.value()) == ('09:05', dt.date(2025, 1, 3))
    w.close()


def test_time_typing_and_steps(qapp):
    """The colon appears while typing; arrows move by 15 minutes (Shift: 1), landing on the grid first."""
    for typed, shown in (('9', '09:'), ('1', '1'), ('18', '18:'), ('183', '18:3'), ('25', '02:5'), ('187', '18:07'),
                         ('0630p', '06:30 PM')):
        assert _shape(typed, twelve=True) == shown
    t = TimeEdit('09:07')
    t.step(1)
    assert t.value() == '09:15'
    t.step(-1)
    t.step(-1)
    assert t.value() == '08:45'
    t.step(1, fine=True)
    assert t.value() == '08:46'
    t.set_value('23:50')
    t.step(1)
    assert t.value() == '00:00'
    t.clear()
    t.setFocus()
    QTest.keyClicks(t, '930')
    assert t.text() == '09:30' and t.value() == '09:30'


def test_map_picker(qapp):
    from PySide6.QtCore import QPointF
    from clockedin.ui import map_picker as mp
    x, y = mp.to_world(45.4642, 9.19, 15)
    lat, lon = mp.to_latlon(x, y, 15)
    assert abs(lat - 45.4642) < 1e-9 and abs(lon - 9.19) < 1e-9
    assert mp.parse_results(b'[{"display_name": "Milano", "lat": "45.46", "lon": "9.19"}]') == [('Milano', 45.46, 9.19)]
    d = mp.MapPicker()  # never shown: no tile is requested
    assert d.value() is None and not d.ok.isEnabled()
    d.show_results([('Duomo, Milano', 45.4641, 9.1919)])  # one result: chosen at once
    assert d.value() == (45.4641, 9.1919) and d.ok.isEnabled() and d.map.zoom == 17

    class Click:
        def __init__(self, x, y):
            self.p = QPointF(x, y)

        def position(self):
            return self.p
    d.map.resize(560, 380)
    d.map.mousePressEvent(Click(280, 190))
    d.map.mouseReleaseEvent(Click(280, 190))  # a click (no drag) on the centre: the pin goes there
    lat, lon = d.value()
    assert abs(lat - 45.4641) < 1e-4 and abs(lon - 9.1919) < 1e-4


def test_position_fetch_runs_in_background_and_cancels(qapp):
    import threading
    from clockedin.location import Fix, LocationUnavailable
    from clockedin.ui.widgets import LocationCheck
    release = threading.Event()

    def slow(timeout_s, cancel):  # Windows answering slowly: returns early when cancelled, like the real one
        while not release.is_set():
            if cancel.wait(0.01):
                raise LocationUnavailable('cancelled')
        return Fix(45.001, 9.0, 20)
    c = LocationCheck(lambda: [{'name': 'HQ', 'lat': 45.0, 'lon': 9.0}], lambda: 500)
    c.test.position = slow
    c.test.button.click()  # returns at once: the window stays responsive
    assert c.test.busy() and c.test.button.text() == 'Cancel' and 'Asking' in c.result.text()
    c.test.button.click()  # Cancel
    assert not c.test.busy() and c.result.text() == 'Cancelled.'
    release.set()
    for _ in range(20):
        settle(qapp)
    assert c.result.text() == 'Cancelled.'  # the cancelled answer is dropped
    c.test.button.click()
    while c.test.busy():
        qapp.processEvents()
    assert 'HQ' in c.result.text() and 'Office' in c.result.text()


def test_place_list_one_line_when_it_fits(qapp):
    """Name, position and remove share a line when wide enough, else the position goes under the name; values()
    gives every line as typed, and remove drops one."""
    places = PlaceList([{'name': 'HQ', 'lat': 45.5, 'lon': 9.25}, {'name': 'Lab'}], 'Office', 'Add', 'Remove')
    rows = lambda: [places.grid.getItemPosition(places.grid.indexOf(pos))[0] for _, pos, _ in places.entries]  # noqa: E731
    places.resize(places.line_width() + 50, 200)
    places.show()
    settle(qapp)
    assert places.wide and rows() == [0, 1]
    places.resize(300, 400)
    settle(qapp)
    assert not places.wide and rows() == [1, 3]
    assert places.values() == [('HQ', 45.5, 9.25), ('Lab', None, None)]
    places.entries[1][2].click()
    assert places.values() == [('HQ', 45.5, 9.25)]
    places.close()

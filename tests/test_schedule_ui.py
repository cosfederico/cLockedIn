import datetime as dt
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from clockedin import db  # noqa: E402
from clockedin.model import format_intervals, parse_intervals  # noqa: E402
from clockedin.rules import load_schedule  # noqa: E402
from test_build_docx import new_db  # noqa: E402

THU = dt.date(2026, 9, 24)


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


def test_parse_intervals():
    assert parse_intervals('9-13, 14:00-18') == [('09:00', '13:00'), ('14:00', '18:00')]
    assert format_intervals(parse_intervals('14-18;9-13')) == '09:00-13:00, 14:00-18:00'
    for bad in ('9-8', '9-13, 12-14', 'nine to five'):
        with pytest.raises(ValueError):
            parse_intervals(bad)


def test_schedule_dialog(qapp, monkeypatch):
    from clockedin.ui import schedule_dialog as sd
    monkeypatch.setattr(QMessageBox, 'warning', lambda *a, **k: pytest.fail(f'warning: {a[2]}'))
    conn = new_db()
    d = sd.ScheduleDialog(conn)
    assert d.base.days[0].value() == [('09:00', '13:00'), ('14:00', '18:00')] and d.base.days[5].value() == []
    d.base.days[4].set_value([('09:00', '13:00')])  # a short Friday
    d.variations.append({'name': 'Late Thursday', 'weekdays': [3], 'intervals': [('10:00', '14:00'), ('14:00', '18:00')],
                         'is_base': False, 'scope': 'real', 'show': False, 'valid_from': dt.date(2026, 9, 17),
                         'valid_to': None})
    d.fill_variations()
    d.preview_date.setDate(d.preview_date.date().fromString('24/09/2026', 'dd/MM/yyyy'))
    assert 'Expected: 10:00-14:00, 14:00-18:00' in d.preview_label.text()
    assert 'Contract sheet: 09:00-13:00, 14:00-18:00' in d.preview_label.text()
    d.days_off.append({'date': '12-07', 'label': 'Patron saint'})
    d.accept()
    s = load_schedule(conn)
    assert s.contract(dt.date(2026, 9, 25)) == [('09:00', '13:00')]  # Friday
    assert s.standard(THU) == [('10:00', '14:00'), ('14:00', '18:00')] and s.contract(THU) == [('09:00', '13:00'),
                                                                                              ('14:00', '18:00')]
    assert db.get_setting(conn, 'holidays.custom') == [{'date': '12-07', 'label': 'Patron saint'}]
    again = sd.ScheduleDialog(conn)  # reloads what was saved
    assert again.base.days[4].value() == [('09:00', '13:00')] and again.variations[0]['name'] == 'Late Thursday'
    bad = sd.ScheduleDialog(conn)
    bad.base.days[0].set_value([('18:00', '09:00')])
    with pytest.raises(ValueError, match='Monday'):
        bad.base.value()


def test_scope_decides_printing(qapp):
    """Contract variations are printed on the Contract sheet, real-only ones never (no separate option)."""
    from clockedin.ui import schedule_dialog as sd
    conn = new_db()
    d = sd.ScheduleDialog(conn)
    for name, scope in (('Short', 'real'), ('Long', 'contract')):
        d.variations.append({'name': name, 'weekdays': [3 if scope == 'real' else 4], 'intervals': [('10:00', '12:00')],
                             'is_base': False, 'scope': scope, 'show': scope == 'real', 'valid_from': None,
                             'valid_to': None})
    d.accept()
    s = load_schedule(conn)
    assert s.printed(THU) == [('09:00', '13:00'), ('14:00', '18:00')]  # real only: the contract stays printed
    assert s.printed(THU + dt.timedelta(days=1)) == [('10:00', '12:00')]


def test_override_dialog(qapp):
    from clockedin.ui.schedule_dialog import OverrideDialog
    conn = new_db()
    o = OverrideDialog(conn, THU)
    o.hours.set_value([('08:00', '12:00')])
    o.accept()
    assert load_schedule(conn).standard(THU) == [('08:00', '12:00')]
    o = OverrideDialog(conn, THU)
    assert o.hours.value() == [('08:00', '12:00')]
    o.remove()
    assert load_schedule(conn).standard(THU) == [('09:00', '13:00'), ('14:00', '18:00')]


def test_first_run_wizard(qapp):
    from clockedin.ui.wizard import FirstRunWizard
    conn = db.connect()
    w = FirstRunWizard(conn)
    w.first.setText('Ada')
    w.surname.setText('LOVELACE')
    w.week.days[4].set_value([('09:00', '14:00')])
    w.country.set_code('fr')
    w.office.set_value(48.85, 2.35)
    asked = []
    w.check.run = lambda: asked.append(1)  # turning it on asks Windows for the position (and its permission)
    w.use_location.setChecked(True)
    assert asked == [1]
    w.doc_lang.setCurrentIndex(w.doc_lang.findData('en'))
    w.save()
    s = load_schedule(conn)
    assert s.contract(dt.date(2026, 9, 25)) == [('09:00', '14:00')] and s.contract(dt.date(2026, 9, 26)) == []
    assert (db.get_setting(conn, 'user.surname'), db.get_setting(conn, 'holidays.country'),
            db.get_setting(conn, 'location.offices')[0]['lat'], db.get_setting(conn, 'location.enabled'),
            db.get_setting(conn, 'doc.language')) == ('LOVELACE', 'FR', 48.85, True, 'en')
    w2 = FirstRunWizard(db.connect())
    w2.office.set_value(48.85, None)  # half a position is no position
    assert w2.office.value() == (None, None)


def test_intervals_edit(qapp):
    from clockedin.ui.widgets import IntervalsEdit
    e = IntervalsEdit([('14:00', '18:00'), ('09:00', '13:00')])
    assert e.value() == [('09:00', '13:00'), ('14:00', '18:00')]  # sorted
    e.add_range()  # one hour after the last end, four hours long
    assert e.value()[-1] == ('19:00', '23:00')
    e.ranges[-1][2].set_value('')
    with pytest.raises(ValueError, match='incomplete'):
        e.value()
    e.set_value([('09:00', '13:00'), ('12:00', '14:00')])
    with pytest.raises(ValueError):
        e.value()  # overlap
    e.set_value([])
    assert e.value() == [] and e.empty.isVisibleTo(e)

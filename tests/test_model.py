import pytest

from clockedin.model import fmt_hours, interval_minutes, parse_hours, to_min


def test_parse_hours():
    assert parse_hours('8') == 480
    assert parse_hours('7.5') == 450
    assert parse_hours('7,5') == 450
    assert parse_hours('8:06') == 486
    assert parse_hours('171:56') == 171 * 60 + 56
    assert parse_hours('not a number') is None
    assert parse_hours('') is None


def test_fmt_hours():
    assert fmt_hours(480) == '8'
    assert fmt_hours(490) == '8:10'
    assert fmt_hours(4) == '0:04'
    assert fmt_hours(-67) == '-1:07'


def test_interval_minutes_crosses_midnight():
    assert interval_minutes('09:00', '13:00') == 240
    assert interval_minutes('23:55', '00:55') == 60
    assert interval_minutes('13:00', '13:00') == 0


def test_to_min_rejects_garbage():
    with pytest.raises(ValueError):
        to_min('25:00')
    with pytest.raises(ValueError):
        to_min('FERIE')


def test_interval_math():
    from clockedin.model import subtract, to_interval, total, union
    assert to_interval('23:55', '00:55') == (1435, 1495)
    assert union([(600, 720), (540, 600), (900, 960), (0, 0)]) == [(540, 720), (900, 960)]
    std = [(540, 780), (840, 1080)]  # 09-13, 14-18
    assert subtract([(600, 1140)], std) == [(780, 840), (1080, 1140)]  # lunch + after 18
    assert subtract([(27, 60)], std) == [(27, 60)]  # after-midnight work on the same calendar day
    assert total([(540, 780), (600, 700)]) == 240


def test_display_formats():
    import datetime as dt
    from clockedin.fmt import Formats
    f = Formats('MM/dd/yyyy', '12h')
    assert (f.d(dt.date(2026, 12, 31)), f.d_short(dt.date(2026, 12, 31))) == ('12/31/2026', '12/31')
    assert [f.t(x) for x in ('00:05', '09:00', '12:00', '18:30', 1495)] == [
        '12:05 AM', '9:00 AM', '12:00 PM', '6:30 PM', '12:55 AM']
    assert Formats().t('18:30') == '18:30'
    with pytest.raises(ValueError):
        Formats('dd/mm/yy')

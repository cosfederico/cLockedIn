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

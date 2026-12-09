import datetime as dt

from clockedin.rules import Calendar, Override, Rule, Schedule, day_figures, default_kind

STD = [('09:00', '13:00'), ('14:00', '18:00')]
SHIFT = [('10:00', '14:00'), ('14:00', '18:00')]
THU = dt.date(2026, 9, 24)
WED = dt.date(2026, 9, 23)


def sched(*variations, overrides=None):
    return Schedule([Rule(list(range(5)), STD, is_base=True), *variations], overrides or {})


def test_base_only():
    s = sched()
    assert s.contract(THU) == s.standard(THU) == s.printed(THU) == STD
    assert s.contract(dt.date(2026, 9, 26)) == []  # Saturday


def test_scope_and_show_combinations():
    for scope in ('contract', 'real'):
        for show in (True, False):
            s = sched(Rule([3], SHIFT, scope=scope, show=show, valid_from=dt.date(2026, 9, 17)))
            assert s.contract(THU) == (SHIFT if scope == 'contract' else STD)
            assert s.standard(THU) == SHIFT
            assert s.printed(THU) == (SHIFT if show else STD)
            f = day_figures(THU, 'workday', SHIFT, 0, s)
            assert (f.worked, f.contract_ore, f.extra) == (480, 480, 0)  # Show never changes the figures


def test_date_range_and_weekday():
    s = sched(Rule([3], SHIFT, scope='real', valid_from=dt.date(2026, 9, 17), valid_to=dt.date(2026, 9, 30)))
    assert s.standard(dt.date(2026, 9, 10)) == STD
    assert s.standard(dt.date(2026, 10, 1)) == STD
    assert s.standard(WED) == STD


def test_stacking_and_overrides():
    late = [('11:00', '13:00'), ('14:00', '20:00')]
    s = sched(Rule([3], SHIFT, scope='real', sort=0), Rule([3], late, scope='real', sort=1),
              overrides={(THU, 'real'): Override(STD, show=False)})
    assert s.standard(THU) == STD  # override wins over variations
    assert s.standard(dt.date(2026, 10, 1)) == late  # higher sort wins
    assert s.printed(THU) == late  # hidden override is not printed


def test_no_gap_means_no_lunch_window():
    s = sched(Rule([3], SHIFT, scope='real'))
    f = day_figures(THU, 'workday', [('10:00', '18:00')], 0, s)
    assert (f.extra, f.out_of_schedule, f.shortfall) == (0, [], 0)


def test_extra_rules():
    s = sched()
    cases = {  # segments, permessi -> extra
        ('late arrival, late exit'): ([('10:00', '13:00'), ('14:00', '19:00')], 0, 0),
        ('shortened lunch'): ([('09:00', '13:30'), ('14:00', '18:00')], 0, 30),
        ('skipped lunch'): ([('09:00', '18:00')], 0, 60),
        ('early exit'): ([('09:00', '13:00'), ('14:00', '17:00')], 0, -60),
        ('partial permesso'): ([('14:00', '18:00')], 240, 0),
        ('evening + after midnight'): (STD + [('23:55', '00:55')], 0, 60),
    }
    for name, (segs, permessi, extra) in cases.items():
        f = day_figures(WED, 'workday', segs, permessi, s)
        assert f.extra == extra, name
        assert sum(e - st for st, e in f.out_of_schedule) - f.shortfall == f.extra, name
    late = day_figures(WED, 'workday', [('10:00', '13:00'), ('14:00', '19:00')], 0, s)
    assert (late.out_of_schedule, late.shortfall) == ([(1080, 1140)], 60)


def test_non_working_days_count_entirely():
    s = sched()
    for kind in ('weekend', 'ferie', 'festivita', 'malattia', 'absence'):
        f = day_figures(WED, kind, [('11:11', '11:15')], 0, s)
        assert (f.contract, f.extra, f.shortfall) == (0, 4, 0), kind
    p = day_figures(WED, 'permesso_full', [], 480, s)
    assert (p.contract, p.contract_ore, p.extra, p.netto) == (480, 0, 0, 0)


def test_default_kind():
    s, cal = sched(), Calendar('IT', [{'date': '12-07', 'label': 'Patrono'}, {'date': '2026-08-14'}])
    assert default_kind(dt.date(2026, 4, 6), s, cal) == 'festivita'  # Easter Monday
    assert default_kind(dt.date(2026, 12, 7), s, cal) == 'festivita'  # yearly custom
    assert default_kind(dt.date(2027, 12, 7), s, cal) == 'festivita'
    assert default_kind(dt.date(2026, 8, 14), s, cal) == 'festivita'  # one-off custom
    assert default_kind(dt.date(2026, 8, 15), s, Calendar(None)) == 'weekend'  # Saturday, no calendar
    assert default_kind(WED, s, cal) == 'workday'
    four_days = Schedule([Rule([0, 1, 2, 3], STD, is_base=True)])
    assert default_kind(dt.date(2026, 9, 25), four_days, cal) == 'weekend'  # Friday not scheduled

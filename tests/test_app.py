import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from clockedin import app  # noqa: E402


def test_self_check(tmp_path):
    """The packaging self-test passes from source (the build runs the same check on the .exe)."""
    report = tmp_path / 'r.txt'
    assert app.self_check(report) == 0, report.read_text(encoding='utf-8')
    assert report.read_text(encoding='utf-8') == 'ok'


def test_instance_name_per_database(tmp_path):
    a, b = app.instance_name(tmp_path / 'a.db'), app.instance_name(tmp_path / 'b.db')
    assert a != b and a == app.instance_name(tmp_path / 'A.db')  # Windows paths are case-insensitive


def test_clean_temp(tmp_path):
    old, now = 1_700_000_000, 1_700_000_000 + 25 * 3600

    def make(rel, age_from=old, folder=True):
        p = tmp_path / rel
        if folder:
            (p / 'user').mkdir(parents=True)
            (p / 'user' / 'x').write_text('x')
        else:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text('x')
        os.utime(p, (age_from, age_from))
        return p
    gone = [make('clockedin-lo-abc'), make('clockedin-agent-abc'), make('cLockedIn-1.2.0-setup.exe', folder=False),
            make('cLockedIn-preview/draft-abc'), make('cLockedIn-preview/0123.pdf', folder=False)]
    kept = [make('clockedin-lo-new', now - 3600), make('cLockedIn-preview/tmp-new', now - 60),
            make('other-app-old'), make('notes.txt', folder=False)]
    assert app.clean_temp(tmp_path, now=now) == len(gone)
    assert not any(p.exists() for p in gone) and all(p.exists() for p in kept)
    assert (tmp_path / 'cLockedIn-preview').is_dir()  # the cache folder itself stays

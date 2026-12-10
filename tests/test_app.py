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

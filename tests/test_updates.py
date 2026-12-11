import io
import json
import os
import urllib.error

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest  # noqa: E402

from clockedin import __version__, updates  # noqa: E402


def test_versions():
    assert updates.parse_version('v1.2.10') == (1, 2, 10) and updates.parse_version('2.0-beta') == (2, 0)
    assert updates.is_newer('1.0.1', '1.0.0') and updates.is_newer('v1.10', '1.9.9') and updates.is_newer('2', '1.9')
    assert not updates.is_newer('1.0.0', '1.0') and not updates.is_newer('0.9.9', '1.0.0')
    with pytest.raises(ValueError):
        updates.parse_version('latest')


def test_changelog_has_this_version():
    """Release discipline: the version being built has its entry (also checked by the packaged self-test)."""
    assert f'## {__version__}' in updates.changelog()


class _Answer(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_latest_release(monkeypatch):
    sent = []
    body = {'tag_name': 'v1.4.0', 'html_url': 'https://github.com/x/y/releases/tag/v1.4.0', 'body': '- faster',
            'assets': [{'name': 'notes.txt', 'browser_download_url': 'u1'},
                       {'name': 'cLockedIn-1.4.0-setup.exe', 'browser_download_url': 'u2'}]}

    def fake(request, timeout):
        sent.append(request)
        return _Answer(json.dumps(body).encode())
    monkeypatch.setattr(updates.urllib.request, 'urlopen', fake)
    r = updates.latest()
    assert (r.version, r.installer, r.notes) == ('1.4.0', 'u2', '- faster')
    assert sent[0].get_header('User-agent') == f'cLockedIn/{__version__}'  # nothing personal is sent

    def missing(request, timeout):
        raise urllib.error.HTTPError(updates.API, 404, 'Not Found', {}, None)
    monkeypatch.setattr(updates.urllib.request, 'urlopen', missing)
    assert updates.latest() is None  # nothing released yet

    def offline(request, timeout):
        raise urllib.error.URLError('no network')
    monkeypatch.setattr(updates.urllib.request, 'urlopen', offline)
    with pytest.raises(updates.UpdateError):
        updates.latest()


def test_about_dialog(monkeypatch):
    from PySide6.QtWidgets import QApplication, QMainWindow
    from clockedin.ui.about import AboutDialog
    QApplication.instance() or QApplication([])

    class Main(QMainWindow):
        def request_quit(self):
            pass
    d = AboutDialog(Main())
    d._checked(updates.Release('99.0.0', 'https://example.org', '', None), None)
    assert '99.0.0' in d.status.text() and not d.install_btn.isHidden()
    d._checked(updates.Release(__version__, 'https://example.org', '', None), None)
    assert d.status.text() == 'You have the latest version.'
    d._checked(None, updates.UpdateError('could not reach GitHub: offline'))
    assert d.status.text().startswith('Could not check')


def test_notes_cut_to_the_version():
    whole = '# Changelog\n\n## Unreleased\n- soon\n\n## 1.2.0 — 2027-01-10\n\n### App\n- new\n\n## 1.1.0 — 2026-12-11\n- old\n'
    assert updates.notes_for(whole, '1.2.0') == '### App\n- new'
    assert updates.notes_for('- just this', '1.2.0') == '- just this'  # notes of one version: kept as they are

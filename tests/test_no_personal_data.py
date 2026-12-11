import pytest

from conftest import LOCAL, ROOT


def test_tracked_code_has_no_personal_values():
    """The values listed in the private tests/local_fixtures.json must never appear in the app or the tests."""
    personal = LOCAL.get('personal_values')
    if not personal:
        pytest.skip('no personal values configured')
    files = [*(ROOT / 'clockedin').rglob('*.py'), *(ROOT / 'tests').glob('*.py'), ROOT / 'README.md',
             ROOT / 'README.it.md', *(ROOT / 'docs').glob('*.md'), ROOT / 'pyproject.toml']
    hits = [(p.relative_to(ROOT), word) for p in files for word in personal if word in p.read_text(encoding='utf-8')]
    assert hits == []

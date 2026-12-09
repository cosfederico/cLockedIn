import json
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

# Optional private fixtures, never committed (git-ignored): tests/local_fixtures.json
#   {"examples_dir": "...", "history_dir": "...", "personal_values": ["..."]}
# Environment variables CLOCKEDIN_EXAMPLES_DIR / CLOCKEDIN_HISTORY_DIR override it.
_LOCAL_FILE = ROOT / 'tests' / 'local_fixtures.json'
LOCAL = json.loads(_LOCAL_FILE.read_text(encoding='utf-8')) if _LOCAL_FILE.is_file() else {}


def _dir(env: str, key: str, default: Path | None = None) -> Path | None:
    value = os.environ.get(env) or LOCAL.get(key)
    return Path(value) if value else default


@pytest.fixture
def examples():
    """A reference pair of one month: '<name>.docx' (Contract) and '<name>_Reale.docx' (Real)."""
    d = _dir('CLOCKEDIN_EXAMPLES_DIR', 'examples_dir', ROOT / 'examples')
    for real in sorted(d.glob('*_Reale.docx')) if d.is_dir() else []:
        contract = real.with_name(real.name.replace('_Reale', ''))
        if contract.is_file():
            return contract, real
    pytest.skip(f'no reference document pair in {d}')


@pytest.fixture
def history():
    """A folder of existing monthly timesheets (.docx) to import."""
    d = _dir('CLOCKEDIN_HISTORY_DIR', 'history_dir')
    if not d or not d.is_dir():
        pytest.skip('no history folder configured')
    return d

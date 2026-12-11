"""New versions: the latest release published on GitHub (REPOSITORY), compared with this one.

Only GitHub's public releases API is asked; the request carries nothing but the app name and version."""
import json
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from clockedin import REPOSITORY, __version__

API = f'https://api.github.com/repos/{REPOSITORY}/releases/latest'
RELEASES_PAGE = f'https://github.com/{REPOSITORY}/releases'
PROJECT_PAGE = f'https://github.com/{REPOSITORY}'


class UpdateError(RuntimeError):
    pass


@dataclass
class Release:
    version: str  # '1.2.0'
    url: str  # the release page
    notes: str  # Markdown
    installer: str | None  # download URL of the setup .exe, if attached


def parse_version(text: str) -> tuple[int, ...]:
    """'v1.2.10' -> (1, 2, 10); anything after the numbers (e.g. '-beta') is ignored."""
    m = re.match(r'\s*v?(\d+(?:\.\d+)*)', text or '')
    if not m:
        raise ValueError(f'not a version: {text!r}')
    return tuple(int(x) for x in m.group(1).split('.'))


def is_newer(candidate: str, current: str = __version__) -> bool:
    a, b = parse_version(candidate), parse_version(current)
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)) > b + (0,) * (width - len(b))


def latest(timeout: float = 8) -> Release | None:
    """The latest published release, or None when there is none yet. Raises UpdateError when GitHub can't be
    reached or answers something unexpected."""
    request = urllib.request.Request(API, headers={'Accept': 'application/vnd.github+json',
                                                   'User-Agent': f'cLockedIn/{__version__}'})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.load(response)
    except urllib.error.HTTPError as e:
        if e.code == 404:  # no release published yet
            return None
        raise UpdateError(f'GitHub answered {e.code}') from e
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise UpdateError(f'could not reach GitHub: {e}') from e
    try:
        installer = next((a['browser_download_url'] for a in data.get('assets', [])
                          if a.get('name', '').lower().endswith('-setup.exe')), None)
        return Release('.'.join(map(str, parse_version(data['tag_name']))),
                       data['html_url'], data.get('body') or '', installer)
    except (KeyError, ValueError, TypeError) as e:
        raise UpdateError(f'unexpected answer from GitHub: {e}') from e


def notes_for(notes: str, version: str) -> str:
    """Release notes cut to the section of `version` when they hold a whole changelog (## 1.2.0 ... ## 1.1.0)."""
    lines, out, inside = notes.splitlines(), [], False
    for line in lines:
        if line.startswith('## '):
            found = re.match(r'##\s*v?(\d+(?:\.\d+)*)', line)
            inside = bool(found) and parse_version(found.group(1)) == parse_version(version)
            continue
        if inside:
            out.append(line)
    return '\n'.join(out).strip() if out else notes.strip()


def changelog() -> str:
    """CHANGELOG.md: next to the package when installed (bundled), at the repository root in a checkout."""
    here = Path(__file__).resolve().parent
    for path in (here / 'CHANGELOG.md', here.parent / 'CHANGELOG.md'):
        if path.is_file():
            return path.read_text(encoding='utf-8')
    return ''

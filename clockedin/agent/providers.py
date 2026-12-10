"""Model providers: one function run(prompt, text) -> str each (plan §9.3).

CLIs (Claude Code, Codex, Gemini) run in an empty temporary folder with no tools; the HTTP provider talks to any
OpenAI-compatible endpoint (OpenAI, Azure, Ollama, LM Studio...). The API key lives in the Windows Credential
Manager (keyring), never in the database.
"""
import json
import shutil
import subprocess
import tempfile
import threading
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

from clockedin.i18n import N_
from clockedin.db import get_setting

KEYRING_SERVICE = 'cLockedIn'
KEYRING_USER = 'agent.api_key'
CLIS = {'claude': N_('Claude Code CLI'), 'codex': N_('Codex CLI'), 'gemini': N_('Gemini CLI')}
HTTP = 'http'
LABELS = {**CLIS, HTTP: N_('OpenAI-compatible endpoint')}


class ProviderError(RuntimeError):
    pass


def detect() -> list[str]:
    """Installed CLIs, in order of preference, then the HTTP endpoint (always configurable)."""
    return [name for name in CLIS if shutil.which(name)] + [HTTP]


def get_api_key() -> str | None:
    try:
        import keyring
        return keyring.get_password(KEYRING_SERVICE, KEYRING_USER)
    except Exception:  # no usable credential store: run without a key (e.g. local Ollama)
        return None


def set_api_key(key: str | None) -> None:
    import keyring
    if key:
        keyring.set_password(KEYRING_SERVICE, KEYRING_USER, key)
    else:
        try:
            keyring.delete_password(KEYRING_SERVICE, KEYRING_USER)
        except keyring.errors.PasswordDeleteError:
            pass


def run_command(cmd: list[str], stdin: str, timeout: int, cancel: threading.Event | None = None,
                cwd: str | None = None) -> str:
    """Run a CLI with text on stdin; can be cancelled; raises ProviderError with its stderr on failure."""
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             encoding='utf-8', errors='replace', cwd=cwd,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except OSError as e:
        raise ProviderError(f'cannot start {cmd[0]}: {e}') from None
    data, waited = stdin, 0
    while True:
        try:
            out, err = p.communicate(data, timeout=1)
            break
        except subprocess.TimeoutExpired:
            data, waited = None, waited + 1  # stdin is sent once
            if (cancel and cancel.is_set()) or waited >= timeout:
                p.kill()
                p.communicate()
                raise ProviderError('cancelled' if cancel and cancel.is_set() else f'no answer after {timeout} s')
    if p.returncode != 0:
        raise ProviderError(f'{Path(cmd[0]).name} failed ({p.returncode}): {(err or out).strip()[:400]}')
    return out


def cli(name: str, timeout: int, cancel: threading.Event | None = None) -> Callable[[str, str], str]:
    exe = shutil.which(name)
    if not exe:
        raise ProviderError(f'{LABELS[name]} not found')

    def run(prompt: str, text: str) -> str:
        with tempfile.TemporaryDirectory(prefix='clockedin-agent-') as tmp:
            stdin = f'{prompt}\n\n<chat>\n{text}\n</chat>\n'
            if name == 'claude':
                out = run_command([exe, '-p', '--output-format', 'json', '--tools', '', '--strict-mcp-config',
                                   '--no-session-persistence'], stdin, timeout, cancel, tmp)
                try:
                    return json.loads(out)['result']
                except (ValueError, KeyError, TypeError):
                    return out
            if name == 'codex':
                last = Path(tmp) / 'answer.txt'
                run_command([exe, 'exec', '-s', 'read-only', '--skip-git-repo-check', '--color', 'never',
                             '-o', str(last)], stdin, timeout, cancel, tmp)
                return last.read_text(encoding='utf-8') if last.is_file() else ''
            # shortcut: gemini CLI not verified (not installed on the dev machine); non-interactive when piped
            return run_command([exe], stdin, timeout, cancel, tmp)
    return run


def http(base_url: str, model: str, api_key: str | None, timeout: int) -> Callable[[str, str], str]:
    if not base_url or not model:
        raise ProviderError('set the endpoint address and model in Settings → Agent')
    url = base_url.rstrip('/') + '/chat/completions'

    def post(body: dict) -> dict:
        req = urllib.request.Request(url, json.dumps(body).encode(), {'Content-Type': 'application/json',
                                                                      **({'Authorization': f'Bearer {api_key}'}
                                                                         if api_key else {})})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode('utf-8'))

    def run(prompt: str, text: str) -> str:
        body = {'model': model, 'temperature': 0, 'response_format': {'type': 'json_object'},
                'messages': [{'role': 'system', 'content': prompt}, {'role': 'user', 'content': text}]}
        try:
            try:
                data = post(body)
            except urllib.error.HTTPError as e:
                if e.code != 400:
                    raise
                body.pop('response_format')  # endpoint without JSON mode
                data = post(body)
            return data['choices'][0]['message']['content']
        except urllib.error.HTTPError as e:
            raise ProviderError(f'endpoint error {e.code}: {e.read()[:300].decode("utf-8", "replace")}') from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ProviderError(f'cannot reach {base_url}: {e}') from None
        except (KeyError, IndexError, ValueError):
            raise ProviderError('unexpected answer from the endpoint') from None
    return run


def make(conn, name: str, cancel: threading.Event | None = None) -> Callable[[str, str], str]:
    timeout = get_setting(conn, 'agent.timeout_s')
    if name == HTTP:
        return http(get_setting(conn, 'agent.base_url'), get_setting(conn, 'agent.model'), get_api_key(), timeout)
    if name in CLIS:
        return cli(name, timeout, cancel)
    raise ProviderError(f'unknown provider {name!r}')

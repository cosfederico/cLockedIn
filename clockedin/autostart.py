"""Start at Windows logon: HKCU Run value (per user, no admin rights). No-op where winreg is missing."""
import sys
from pathlib import Path

try:
    import winreg
except ImportError:  # not Windows
    winreg = None

RUN_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'
NAME = 'cLockedIn'


def command() -> str:
    """How Windows should start the app at logon (--autostart: start in the tray)."""
    if getattr(sys, 'frozen', False):  # packaged executable
        return f'"{sys.executable}" --autostart'
    pythonw = Path(sys.executable).with_name('pythonw.exe')  # no console window
    return f'"{pythonw if pythonw.is_file() else sys.executable}" -m clockedin --autostart'


def is_enabled(key: str = RUN_KEY, name: str = NAME) -> bool:
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            winreg.QueryValueEx(k, name)
            return True
    except FileNotFoundError:
        return False


def set_enabled(enabled: bool, key: str = RUN_KEY, name: str = NAME) -> None:
    if winreg is None:
        return
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
        if enabled:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, command())
        else:
            try:
                winreg.DeleteValue(k, name)
            except FileNotFoundError:
                pass

r"""Build the Windows app (PyInstaller, one folder) and the per-user installer (Inno Setup, if installed).

    .venv\Scripts\python packaging\build.py

Output: dist\cLockedIn\cLockedIn.exe and dist\cLockedIn-<version>-setup.exe. Code signing is not done: an unsigned
installer shows a SmartScreen warning ("More info" -> "Run anyway").
"""
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD, DIST = ROOT / 'build', ROOT / 'dist'
_KEEP = []


def version() -> str:
    return tomllib.loads((ROOT / 'pyproject.toml').read_text(encoding='utf-8'))['project']['version']


def icon(path: Path) -> Path:
    """The app's tray icon, saved as .ico for the executable and the installer."""
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtWidgets import QApplication
    from clockedin.ui.tray import app_icon
    _KEEP.append(QApplication.instance() or QApplication([]))  # QPixmap needs a live application object
    path.parent.mkdir(parents=True, exist_ok=True)
    if not app_icon().pixmap(256, 256).save(str(path), 'ICO'):
        raise SystemExit('could not write the icon')
    return path


def pyinstaller(ico: Path) -> Path:
    sep = os.pathsep
    args = [sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--windowed', '--onedir',
            '--name', 'cLockedIn', '--icon', str(ico), '--distpath', str(DIST), '--workpath', str(BUILD / 'pyi'),
            '--specpath', str(BUILD),
            '--add-data', f'{ROOT / "clockedin" / "translations"}{sep}clockedin/translations',
            '--add-data', f'{ROOT / "clockedin" / "agent" / "prompt.txt"}{sep}clockedin/agent',
            '--collect-submodules', 'holidays',  # countries are imported by name at run time
            '--collect-data', 'docx', '--collect-data', 'tzdata',
            '--collect-submodules', 'winrt', '--collect-submodules', 'keyring',
            '--collect-all', 'pypdfium2', '--collect-all', 'pypdfium2_raw',  # PDFium library for the preview
            str(ROOT / 'packaging' / 'launcher.py')]
    subprocess.run(args, check=True, cwd=ROOT)
    return DIST / 'cLockedIn'


def check(app_dir: Path) -> None:
    """Run the built app's self-test (imports, holidays data, translations, a document)."""
    report = BUILD / 'check.txt'
    report.unlink(missing_ok=True)
    subprocess.run([str(app_dir / 'cLockedIn.exe'), '--check', str(report)], timeout=300,
                   env={**os.environ, 'QT_QPA_PLATFORM': 'offscreen'})
    result = report.read_text(encoding='utf-8') if report.is_file() else 'no report written'
    if result != 'ok':
        raise SystemExit(f'self-test of the built app failed:\n{result}')
    print('self-test: ok')


def iscc() -> str | None:
    for candidate in (shutil.which('ISCC'), Path(os.environ.get('LOCALAPPDATA', '')) / 'Programs/Inno Setup 6/ISCC.exe',
                      Path(os.environ.get('ProgramFiles(x86)', '')) / 'Inno Setup 6/ISCC.exe',
                      Path(os.environ.get('ProgramFiles', '')) / 'Inno Setup 6/ISCC.exe'):
        if candidate and Path(candidate).is_file():
            return str(candidate)
    return None


def installer(app_dir: Path, ico: Path) -> Path | None:
    compiler = iscc()
    if not compiler:
        print('Inno Setup not found (https://jrsoftware.org/isinfo.php): only the app folder was built.')
        return None
    subprocess.run([compiler, f'/DAppVersion={version()}', f'/DSourceDir={app_dir}', f'/DIconFile={ico}',
                    f'/DOutputDir={DIST}', str(ROOT / 'packaging' / 'clockedin.iss')], check=True)
    return DIST / f'cLockedIn-{version()}-setup.exe'


if __name__ == '__main__':
    ico = icon(BUILD / 'clockedin.ico')
    app_dir = pyinstaller(ico)
    check(app_dir)
    setup = installer(app_dir, ico)
    print('built:', app_dir, setup or '')

"""DOCX -> PDF with LibreOffice (free, open source). No paid software is used (plan §4)."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

INSTALL_HINT = ('PDF export needs LibreOffice (free): install it from https://www.libreoffice.org, '
                'or set its soffice.exe path in the settings (pdf.soffice_path). DOCX export works without it.')


class PdfUnavailable(RuntimeError):
    pass


def find_soffice(configured: str | None = None) -> str | None:
    if configured:
        return configured if Path(configured).is_file() else None
    found = shutil.which('soffice') or shutil.which('soffice.exe')
    if found:
        return found
    for base in (os.environ.get('ProgramFiles'), os.environ.get('ProgramFiles(x86)')):
        if base and (exe := Path(base) / 'LibreOffice' / 'program' / 'soffice.exe').is_file():
            return str(exe)
    return None


def to_pdf(docx_path: Path, out_dir: Path, soffice: str | None, timeout: int = 120) -> Path:
    """Convert docx_path into out_dir/<same name>.pdf and return that path."""
    if not soffice:
        raise PdfUnavailable(INSTALL_HINT)
    out_dir.mkdir(parents=True, exist_ok=True)
    # a private profile so a LibreOffice window the user has open does not swallow the conversion
    # ignore_cleanup_errors: LibreOffice's helper process may still hold the profile for a moment after exiting
    with tempfile.TemporaryDirectory(prefix='clockedin-lo-', ignore_cleanup_errors=True) as profile:
        cmd = [soffice, f'-env:UserInstallation={Path(profile).as_uri()}', '--headless', '--norestore',
               '--convert-to', 'pdf', '--outdir', str(out_dir), str(docx_path)]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise PdfUnavailable(f'LibreOffice conversion failed: {e}') from e
    pdf = out_dir / (docx_path.stem + '.pdf')
    if res.returncode != 0 or not pdf.is_file():
        raise PdfUnavailable(f'LibreOffice conversion failed: {(res.stderr or res.stdout).strip()[:300]}')
    return pdf

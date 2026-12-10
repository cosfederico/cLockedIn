"""What can be done with a generated file, shared by the Home library and the preview tabs."""
import json
import shutil
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from clockedin.archive import history, store
from clockedin.db import get_setting, set_setting
from clockedin.i18n import N_
from clockedin.ui.translator import tr_error

KINDS = {'contratto': N_('Contract'), 'reale': N_('Real'), 'dettaglio': N_('Detail'), 'report': N_('Report'),
         'esterno': N_('Added from outside')}
STATUS = {'bozza': N_('Draft'), 'definitivo': N_('Final'), 'inviato': N_('Sent'), 'superato': N_('Older version')}
STATUS_TONE = {'bozza': 'info', 'definitivo': 'good', 'inviato': 'good', 'superato': 'none'}


def tr(text: str) -> str:
    return QCoreApplication.translate('Documents', text)


def kind_label(doc) -> str:
    label = tr(KINDS.get(doc['kind'], doc['kind']))
    if doc['kind'] == 'dettaglio' and doc['variant'] == 'internal':
        label += ' · ' + tr('internal')
    return label


def save_copy(parent, conn, path: Path) -> Path | None:
    """'Download' a generated file again: copy it wherever the user wants."""
    path = Path(path)
    folder = get_setting(conn, 'export.last_dir') or str(Path.home() / 'Documents')
    target, _ = QFileDialog.getSaveFileName(parent, tr('Save a copy'), str(Path(folder) / path.name),
                                            f'{path.suffix[1:].upper()} (*{path.suffix})')
    if not target:
        return None
    try:
        shutil.copy2(path, target)
    except OSError as e:
        QMessageBox.warning(parent, tr('Save a copy'), tr_error(e))
        return None
    set_setting(conn, 'export.last_dir', str(Path(target).parent))
    return Path(target)


def open_external(path: Path) -> None:
    """Open with the program Windows uses for the file (Word, LibreOffice, a PDF reader)."""
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def show_in_folder(path: Path) -> None:
    import subprocess
    import sys
    if sys.platform == 'win32' and Path(path).exists():
        subprocess.Popen(['explorer', '/select,', str(Path(path))])  # the folder, with the file selected
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent)))


def mark(parent, conn, doc, status: str) -> bool:
    to = None
    if status == 'inviato':
        to, ok = QInputDialog.getText(parent, tr('Mark sent'), tr('Sent to (optional)'))
        if not ok:
            return False
    store.set_status(conn, doc['id'], status, to or None)
    return True


def restore_file(parent, conn, doc) -> bool:
    try:
        store.restore_file(conn, doc['id'])
    except (ValueError, OSError) as e:
        QMessageBox.warning(parent, tr('Restore'), tr_error(e))
        return False
    return True


def to_recycle_bin(path: Path) -> None:
    from PySide6.QtCore import QFile
    result = QFile.moveToTrash(str(path))
    if not (result[0] if isinstance(result, tuple) else result):
        raise OSError(f'{path}: could not be moved to the Recycle Bin')


def delete(parent, conn, docs) -> bool:
    """Delete files from the archive (to the Recycle Bin, so they can still be recovered there)."""
    docs = list(docs)
    if not docs:
        return False
    what = (tr('Delete {name}?').format(name=Path(docs[0]['path']).name) if len(docs) == 1
            else tr('Delete these {n} files?').format(n=len(docs)))
    if QMessageBox.question(parent, tr('Delete'), what + '\n\n' + tr(
            'They go to the Recycle Bin and leave the archive history.')) != QMessageBox.Yes:
        return False
    for d in docs:
        try:
            store.delete_document(conn, d['id'], remove=to_recycle_bin)
        except (OSError, ValueError) as e:
            QMessageBox.warning(parent, tr('Delete'), tr_error(e))
    return True


def restore_data(parent, conn, doc) -> bool:
    """Put the month's data back as it was when this file was made (undoable in History)."""
    if not doc['data_snapshot'] or doc['month'] is None:
        return False
    snap = json.loads(doc['data_snapshot'])
    if QMessageBox.question(parent, tr('Restore month data'), tr(
            'Replace the data of {m}/{y} with the data this document was made from '
            '({days} days, {segs} intervals)? You can undo it in History.').format(
                m=doc['month'], y=doc['year'], days=len(snap.get('days', [])),
                segs=len(snap.get('segments', [])))) != QMessageBox.Yes:
        return False
    history.restore_month(conn, snap, doc['year'], doc['month'])
    return True

"""Application entry point: `python -m clockedin` or the `clockedin` command."""
import argparse
import os
import sys
from pathlib import Path

from clockedin import db


def data_dir() -> Path:
    return Path(os.environ.get('APPDATA') or Path.home()) / 'cLockedIn'


def ensure_defaults(conn) -> None:
    """First run: a common Mon-Fri 09:00-13:00 / 14:00-18:00 template (editable later; the wizard is stage 12)."""
    if db.get_setting(conn, 'schedule.active_template_id') is None:
        with db.transaction(conn):
            t = db.add_template(conn, 'Standard')
            db.add_rule(conn, t, range(5), [('09:00', '13:00'), ('14:00', '18:00')], is_base=True, name='Base')
            db.set_setting(conn, 'schedule.active_template_id', t)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='clockedin')
    parser.add_argument('--db', type=Path, help='database file (default: %%APPDATA%%\\cLockedIn\\clockedin.db)')
    args = parser.parse_args(argv)
    from PySide6.QtWidgets import QApplication, QMessageBox  # GUI imports only when the GUI starts

    from clockedin.ui.main_window import MainWindow

    app = QApplication(sys.argv[:1])
    app.setApplicationName('cLockedIn')
    path = args.db or data_dir() / 'clockedin.db'
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = db.connect(str(path))
    ensure_defaults(conn)
    backup_dir = path.parent / 'backup'
    win = MainWindow(conn, backup_dir)
    try:
        db.backup(conn, backup_dir)  # daily copy, last 30 kept
    except OSError as e:
        QMessageBox.warning(win, 'cLockedIn', f'Daily backup failed: {e}')
    win.show()
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())

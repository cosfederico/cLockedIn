"""Application entry point: `python -m clockedin` or the `clockedin` command."""
import argparse
import hashlib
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
    if db.get_setting(conn, 'app.first_run') is None:
        db.set_setting(conn, 'app.first_run', db.today(conn).isoformat())


def instance_name(path: Path) -> str:
    """One running app per database file (and per Windows user, since local sockets are per session)."""
    return 'cLockedIn-' + hashlib.sha1(str(path.resolve()).lower().encode()).hexdigest()[:12]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='clockedin')
    parser.add_argument('--db', type=Path, help='database file (default: %%APPDATA%%\\cLockedIn\\clockedin.db)')
    parser.add_argument('--autostart', action='store_true', help='started at Windows logon: open in the tray')
    args = parser.parse_args(argv)
    from PySide6.QtNetwork import QLocalServer, QLocalSocket  # GUI imports only when the GUI starts
    from PySide6.QtWidgets import QApplication, QMessageBox

    from clockedin.ui.main_window import MainWindow
    from clockedin.ui.tray import Controller

    app = QApplication(sys.argv[:1])
    app.setApplicationName('cLockedIn')
    path = args.db or data_dir() / 'clockedin.db'
    path.parent.mkdir(parents=True, exist_ok=True)

    name = instance_name(path)
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(500):  # already running: bring it to the front and leave
        sock.write(b'show')
        sock.flush()
        sock.waitForBytesWritten(500)
        return 0
    QLocalServer.removeServer(name)  # a stale socket left by a crash
    server = QLocalServer()
    server.listen(name)

    conn = db.connect(str(path))
    ensure_defaults(conn)
    from clockedin.ui import translator
    translator.install(app, db.get_setting(conn, 'app.language'))
    backup_dir = path.parent / 'backup'
    win = MainWindow(conn, backup_dir)
    controller = Controller(app, conn, win, autostart_launch=args.autostart, manage_autostart=args.db is None)
    server.newConnection.connect(lambda: (server.nextPendingConnection(), controller.show_window()))
    try:
        db.backup(conn, backup_dir)  # daily copy, last 30 kept
    except OSError as e:
        QMessageBox.warning(win, 'cLockedIn', f'Daily backup failed: {e}')
    if not (args.autostart and win.hide_on_close):
        win.show()
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())

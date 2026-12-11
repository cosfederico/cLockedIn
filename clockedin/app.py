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


TEMP_LEFTOVERS = ('clockedin-lo-*', 'clockedin-agent-*', 'cLockedIn-*-setup.exe', 'cLockedIn-preview/*')


def clean_temp(root: Path | None = None, max_age_h: float = 24, now: float | None = None) -> int:
    """Delete what the app left in %TEMP% more than a day ago: LibreOffice profiles and chat-analysis folders of
    conversions cut short, installers downloaded by updates, the preview cache and its drafts (all made again when
    needed). Returns how many entries went; anything in use is skipped."""
    import shutil
    import tempfile
    import time
    root = Path(root or tempfile.gettempdir())
    limit = (now or time.time()) - max_age_h * 3600
    gone = 0
    for pattern in TEMP_LEFTOVERS:
        for p in root.glob(pattern):
            try:
                if p.stat().st_mtime >= limit:
                    continue
                shutil.rmtree(p) if p.is_dir() else p.unlink()
                gone += 1
            except OSError:
                pass
    return gone


def instance_name(path: Path) -> str:
    """One running app per database file (and per Windows user, since local sockets are per session)."""
    return 'cLockedIn-' + hashlib.sha1(str(path.resolve()).lower().encode()).hexdigest()[:12]


def self_check(report: Path) -> int:
    """Packaging self-test (a windowed build has no console): import every part, build a document and write
    'ok' or the error to `report`."""
    import importlib
    import tempfile
    import traceback
    try:
        import pypdfium2  # document preview: the native PDFium library must load and draw
        pypdfium2.PdfDocument.new().new_page(100, 100).render()
        for name in ('clockedin.ui.main_window', 'clockedin.ui.home', 'clockedin.ui.preview', 'clockedin.ui.about',
                     'clockedin.updates', 'clockedin.ui.tray', 'clockedin.ui.wizard', 'clockedin.ui.archive_view',
                     'clockedin.ui.agent_dialog', 'clockedin.ui.schedule_dialog', 'clockedin.ui.translator',
                     'clockedin.location', 'clockedin.importers.table_import', 'openpyxl', 'keyring',
                     'winrt.windows.devices.geolocation', 'winrt.windows.ui.notifications',
                     'winrt.windows.data.xml.dom', 'clockedin.ui.toasts'):
            importlib.import_module(name)
        import holidays

        from clockedin import i18n
        from clockedin.docs import build_docx
        assert holidays.country_holidays('IT', years=2026) and holidays.country_holidays('DE', years=2026)
        assert i18n.load('it') and 'prompt' in str(next(i18n.TRANSLATIONS.parent.glob('agent/prompt.txt')))
        conn = db.connect()
        ensure_defaults(conn)
        db.set_setting(conn, 'user.surname', 'CHECK')
        with tempfile.TemporaryDirectory() as tmp:
            build_docx.build_real(conn, 2026, 1).save(Path(tmp) / 'x.docx')
        from clockedin import __version__, updates
        assert f'## {__version__}' in updates.changelog(), 'CHANGELOG.md missing or without this version'
        report.write_text('ok', encoding='utf-8')
        return 0
    except Exception:
        report.write_text(traceback.format_exc(), encoding='utf-8')
        return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='clockedin')
    parser.add_argument('--db', type=Path, help='database file (default: %%APPDATA%%\\cLockedIn\\clockedin.db)')
    parser.add_argument('--autostart', action='store_true', help='started at Windows logon: open in the tray')
    parser.add_argument('--check', type=Path, help=argparse.SUPPRESS)  # packaging self-test, see self_check()
    args = parser.parse_args(argv)
    if args.check:
        return self_check(args.check)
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
    import threading
    threading.Thread(target=clean_temp, daemon=True).start()

    conn = db.connect(str(path))
    from clockedin.ui import theme, translator
    theme.apply(app, db.get_setting(conn, 'display.theme'))
    import_now = False
    if db.get_setting(conn, 'schedule.active_template_id') is None:  # a new, empty database: ask first
        from clockedin.ui.wizard import FirstRunWizard
        wizard = FirstRunWizard(conn)
        if wizard.exec():
            wizard.save()
            import_now = wizard.import_now.isChecked()
    ensure_defaults(conn)  # wizard cancelled: the common Mon-Fri schedule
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
    win.check_updates_quietly()
    if import_now:
        win.import_legacy()
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())

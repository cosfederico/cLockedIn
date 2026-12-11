"""About cLockedIn (version, links, what's new) and the update check against GitHub releases."""
import tempfile
import threading
import urllib.request
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QFrame, QHBoxLayout, QLabel, QProgressDialog, QPushButton,
                               QTextBrowser, QToolButton, QVBoxLayout)

from clockedin import __version__, updates
from clockedin.ui import theme
from clockedin.ui.translator import tr_error


class UpdateChecker(QObject):
    """Asks GitHub in a background thread; `result` arrives in the GUI thread: (Release or None, error or None)."""
    result = Signal(object, object)

    def check(self):
        def work():
            try:
                self.result.emit(updates.latest(), None)
            except updates.UpdateError as e:
                self.result.emit(None, e)
        threading.Thread(target=work, daemon=True).start()


class _Download(QObject):
    progress = Signal(int, int)
    done = Signal(object)  # Path or Exception


def download_and_install(parent, release: updates.Release, quit_app) -> None:
    """Fetch the installer, run it (it updates in place: same install folder, data kept) and close the app.
    Without an installer attached, or if anything fails, the release page opens instead."""
    if not release.installer:
        QDesktopServices.openUrl(QUrl(release.url))
        return
    target = Path(tempfile.gettempdir()) / f'cLockedIn-{release.version}-setup.exe'
    dialog = QProgressDialog(parent.tr('Downloading cLockedIn {v}…').format(v=release.version), parent.tr('Cancel'),
                             0, 100, parent)
    dialog.setWindowTitle(parent.tr('Update'))
    dialog.setMinimumDuration(0)
    job, state = _Download(parent), {'cancel': False}
    dialog.canceled.connect(lambda: state.update(cancel=True))

    def work():
        try:
            req = urllib.request.Request(release.installer, headers={'User-Agent': f'cLockedIn/{__version__}'})
            with urllib.request.urlopen(req, timeout=30) as r, open(target, 'wb') as f:
                total, got = int(r.headers.get('Content-Length') or 0), 0
                while chunk := r.read(256 * 1024):
                    if state['cancel']:
                        raise InterruptedError('cancelled')
                    f.write(chunk)
                    got += len(chunk)
                    job.progress.emit(got, total)
            job.done.emit(target)
        except Exception as e:  # reported in the GUI thread
            target.unlink(missing_ok=True)
            job.done.emit(e)

    def progress(got, total):
        if total:
            dialog.setValue(int(got * 100 / total))

    def finished(result):
        dialog.canceled.disconnect()
        dialog.close()
        if isinstance(result, InterruptedError):
            return
        if isinstance(result, Exception):
            QDesktopServices.openUrl(QUrl(release.url))  # download it from the page instead
            return
        if QProcess.startDetached(str(result), ['/SILENT', '/CLOSEAPPLICATIONS', '/RESTARTAPPLICATIONS']):
            quit_app()
        else:
            QDesktopServices.openUrl(QUrl(release.url))
    job.progress.connect(progress)
    job.done.connect(finished)
    threading.Thread(target=work, daemon=True).start()


class UpdateBar(QFrame):
    """A slim bar under the ribbon: a newer version is out."""

    def __init__(self, main, parent=None):
        super().__init__(parent)
        self.setObjectName('InfoBar')
        self.main, self.release = main, None
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 6, 8, 6)
        icon = QLabel()
        icon.setPixmap(theme.icon('download', 'accent', 18).pixmap(18, 18))
        row.addWidget(icon)
        self.text = QLabel()
        row.addWidget(self.text, 1)
        for text, slot, accent in ((self.tr("What's new"), self.whats_new, False),
                                   (self.tr('Download and install'), self.install, True)):
            b = QPushButton(text)
            b.setProperty('accent', accent)
            b.clicked.connect(slot)
            row.addWidget(b)
        close = QToolButton()
        close.setIcon(theme.icon('close', 'muted', 14))
        close.setToolTip(self.tr('Not now'))
        close.clicked.connect(self.hide)
        row.addWidget(close)
        self.hide()

    def offer(self, release: updates.Release):
        self.release = release
        self.text.setText(self.tr('cLockedIn {new} is available (you have {old}).').format(new=release.version,
                                                                                           old=__version__))
        self.show()

    def whats_new(self):
        self.main.show_about(release=self.release)

    def install(self):
        download_and_install(self.main, self.release, self.main.request_quit)


class AboutDialog(QDialog):
    """Version and links; once a newer version is found, its release notes and the button to install it."""

    def __init__(self, main, parent=None, release: updates.Release | None = None):
        super().__init__(parent)
        from clockedin.ui.tray import draw_icon
        self.main = main
        self.setWindowTitle(self.tr('About cLockedIn'))
        head = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(draw_icon(72))
        head.addWidget(logo)
        col = QVBoxLayout()
        col.setSpacing(2)
        name = QLabel('cLockedIn')
        name.setObjectName('Hero')
        col.addWidget(name)
        version = QLabel(self.tr('Version {v}').format(v=__version__))
        version.setObjectName('Muted')
        col.addWidget(version)
        about = QLabel(self.tr('Working hours, extra hours and absences, and the monthly timesheets made from them. '
                               'Free software under the GNU GPL v3 or later.'))
        about.setWordWrap(True)
        col.addWidget(about)
        links = QLabel(f'<a href="{updates.PROJECT_PAGE}">{self.tr("Project on GitHub")}</a> · '
                       f'<a href="{updates.PROJECT_PAGE}/issues">{self.tr("Report a problem")}</a> · '
                       f'<a href="{updates.RELEASES_PAGE}">{self.tr("All releases")}</a> · '
                       f'<a href="{updates.PROJECT_PAGE}/blob/main/LICENSE">{self.tr("License")}</a>')
        links.setOpenExternalLinks(True)
        col.addWidget(links)
        head.addLayout(col, 1)
        self.notes = QTextBrowser()
        self.notes.setOpenExternalLinks(True)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.check_btn = QPushButton(theme.icon('sync', 'text', 16), self.tr('Check for updates'))
        self.check_btn.clicked.connect(self.check)
        self.check_btn.setAutoDefault(False)  # a plain button: Enter/Esc belong to Close
        self.install_btn = QPushButton(theme.icon('download', 'accent_text', 16), self.tr('Download and install'))
        self.install_btn.setProperty('accent', True)
        self.install_btn.clicked.connect(lambda: download_and_install(self, self.release, self.main.request_quit))
        self.install_btn.hide()
        bottom = QHBoxLayout()
        bottom.addWidget(self.status, 1)
        bottom.addWidget(self.check_btn)
        bottom.addWidget(self.install_btn)
        box = QDialogButtonBox(QDialogButtonBox.Close)
        box.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(head)
        self.whats_new = QLabel()
        self.whats_new.setObjectName('H2')
        lay.addWidget(self.whats_new)
        lay.addWidget(self.notes, 1)
        lay.addLayout(bottom)
        lay.addWidget(box)
        self.whats_new.hide()  # only for a newer version: up to date, the page stays short
        self.notes.hide()
        self.checker = UpdateChecker(self)
        self.checker.result.connect(self._checked)
        self.release = None
        self.setMinimumWidth(560)
        if release is not None:
            self._checked(release, None)

    def check(self):
        self.status.setText(self.tr('Checking…'))
        self.check_btn.setEnabled(False)
        self.checker.check()

    def _checked(self, release, error):
        self.check_btn.setEnabled(True)
        if error is not None:
            self.status.setText(self.tr('Could not check: ') + tr_error(error))
        elif release is None or not updates.is_newer(release.version):
            self.status.setText(self.tr('You have the latest version.'))
        else:
            self.release = release
            self.status.setText(self.tr('cLockedIn {new} is available.').format(new=release.version))
            self.install_btn.show()
            self.check_btn.hide()
            self.whats_new.setText(self.tr("What's new in {new}").format(new=release.version))
            self.notes.setMarkdown(updates.notes_for(release.notes, release.version) or
                                   f'[{self.tr("See the release on GitHub")}]({release.url})')
            self.whats_new.show()
            self.notes.show()
            self.resize(max(self.width(), 640), 560)


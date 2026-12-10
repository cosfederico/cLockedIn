"""Chat analysis import (plan §9.3): who is "me", period, provider, privacy confirmation, progress, proposals."""
import datetime as dt
import hashlib
import threading
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QMessageBox,
                               QProgressDialog)

from clockedin.agent import providers, run
from clockedin.agent.chats import authors, guess_me, read_chat
from clockedin.db import get_setting, set_setting, today
from clockedin.fmt import formats
from clockedin.importers import common
from clockedin.ui.dialogs import date_field, qdate
from clockedin.ui.translator import tr_error


class ChatImportDialog(QDialog):
    def __init__(self, conn, path: str, schedule, calendar, parent=None):
        super().__init__(parent)
        self.conn, self.path, self.schedule, self.calendar = conn, Path(path), schedule, calendar
        self.saved, self.errors = 0, []
        self.kind, self.messages = read_chat(self.path, common.local_tz(conn))
        if not self.messages:
            raise ValueError('no messages found in this file')
        self.setWindowTitle(self.tr('Analyse a chat'))
        fm, now = formats(conn), today(conn)
        first_msg, last_msg = self.messages[0].ts.date(), self.messages[-1].ts.date()
        form = QFormLayout(self)
        form.addRow(QLabel(f'{self.path.name}: {len(self.messages)} ' + self.tr('messages') +
                           f' ({fm.d(first_msg)} – {fm.d(last_msg)})'))
        self.me = QComboBox()
        if self.kind == 'teams':
            self.me.addItem(self.tr('Marked as mine in the export'), None)
        for a in authors(self.messages):
            self.me.addItem(a, a)
        guess = None if self.kind == 'teams' else guess_me(self.messages, get_setting(conn, 'user.chat_aliases'))
        self.me.setCurrentIndex(max(0, self.me.findData(guess)) if guess else 0)
        form.addRow(self.tr('Which author is you?'), self.me)
        self.first = date_field(conn, max(dt.date(now.year, 1, 1), first_msg) if first_msg <= now else now)
        self.last = date_field(conn, min(now, last_msg))
        for w in (self.first, self.last):
            w.setMaximumDate(qdate(now))
        form.addRow(self.tr('From'), self.first)
        form.addRow(self.tr('To'), self.last)
        self.provider = QComboBox()
        for name in providers.detect():
            self.provider.addItem(self.tr(providers.LABELS[name]), name)
        self.provider.setCurrentIndex(max(0, self.provider.findData(get_setting(conn, 'agent.provider'))))
        form.addRow(self.tr('Analyse with'), self.provider)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        form.addRow(self.summary)
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Ok).setText(self.tr('Analyse'))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        form.addRow(self.buttons)
        self._refresh = QTimer(self, singleShot=True, interval=300, timeout=self.update_plan)
        for signal in (self.me.currentIndexChanged, self.first.dateChanged, self.last.dateChanged):
            signal.connect(self._refresh.start)
        self.update_plan()
        self.resize(560, 0)

    def update_plan(self):
        self.plan = run.prepare(self.conn, self.messages, self.me.currentData(), self.first.value(), self.last.value(),
                                self.schedule, self.calendar)
        self.summary.setText(self.tr('{kept} of {total} messages in the period may show out-of-hours work: '
                                     '{kb} KB in {parts} parts would be sent. The rest never leaves this computer.')
                             .format(kept=self.plan.kept, total=self.plan.total, kb=max(1, self.plan.size // 1024),
                                     parts=len(self.plan.chunks)))
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(bool(self.plan.chunks))

    def _approved(self, provider: str) -> bool:
        """Privacy: chats contain other people's messages. Ask before the first send per file and provider."""
        digest = hashlib.sha256(self.path.read_bytes()).hexdigest()
        key, approved = f'{digest}:{provider}', get_setting(self.conn, 'agent.approved')
        if key in approved:
            return True
        where = (self.tr('the endpoint {url}').format(url=get_setting(self.conn, 'agent.base_url'))
                 if provider == providers.HTTP else self.tr(providers.LABELS[provider]))
        answer = QMessageBox.question(self, self.windowTitle(), self.tr(
            'About {kb} KB of this chat, including other people\'s messages, will be sent to {where}.\n\n'
            'For an analysis that stays on this computer, use a local OpenAI-compatible server (e.g. Ollama) '
            'in Settings → Chat analysis.\n\nSend it?').format(kb=max(1, self.plan.size // 1024), where=where))
        if answer != QMessageBox.Yes:
            return False
        set_setting(self.conn, 'agent.approved', [*approved, key])
        return True

    def accept(self):
        provider = self.provider.currentData()
        if not self.plan.chunks or not self._approved(provider):
            return
        me = self.me.currentData()
        if self.kind == 'whatsapp' and me and me not in get_setting(self.conn, 'user.chat_aliases'):
            set_setting(self.conn, 'user.chat_aliases', [*get_setting(self.conn, 'user.chat_aliases'), me])
        self.cancel, self.done, self.result = threading.Event(), [], None
        try:
            fn = providers.make(self.conn, provider, self.cancel)
        except providers.ProviderError as e:
            QMessageBox.warning(self, self.windowTitle(), tr_error(e))
            return
        prompt, first, last = run.prompt_text(self.conn, self.schedule), self.first.value(), self.last.value()
        parallel = get_setting(self.conn, 'agent.parallel')

        def work():
            self.result = run.analyse(prompt, self.plan.chunks, fn, provider, first, last, parallel, self.cancel,
                                      self.done)
        self.thread = threading.Thread(target=work, daemon=True)
        self.progress = QProgressDialog(self.tr('Analysing the chat…'), self.tr('Cancel'), 0, len(self.plan.chunks),
                                        self)
        self.progress.setWindowModality(Qt.WindowModal)
        self.progress.canceled.connect(self.cancel.set)
        self.progress.show()
        self.thread.start()
        self.poll = QTimer(self, interval=300, timeout=self._poll)
        self.poll.start()

    def _poll(self):
        self.progress.setValue(len(self.done))
        if self.thread.is_alive():
            return
        self.poll.stop()
        self.progress.canceled.disconnect()  # closing a QProgressDialog emits canceled: not a user cancel
        self.progress.close()
        self.finish(*self.result)

    def finish(self, proposals, errors):
        self.errors = errors
        if self.cancel.is_set():
            QMessageBox.information(self, self.windowTitle(), self.tr('Cancelled: nothing was saved.'))
            return
        if errors and not proposals and len(errors) == len(self.plan.chunks):
            QMessageBox.warning(self, self.windowTitle(), self.tr('The analysis failed:') + '\n' + '\n'.join(errors[:5]))
            return
        try:
            src = common.register_source(self.conn, self.path, self.kind, self.messages[0].ts.date(),
                                         self.messages[-1].ts.date())
            run.store_messages(self.conn, src, self.messages, self.me.currentData())
            _, self.saved = common.save_proposals(
                self.conn, proposals, f'agent:{self.provider.currentData()}', 'agent', src,
                {'from': self.first.value().isoformat(), 'to': self.last.value().isoformat(),
                 'me': self.me.currentData(), 'errors': errors}, today(self.conn))
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, self.windowTitle(), self.tr('Nothing was saved:') + f'\n{tr_error(e)}')
            return
        if errors:
            QMessageBox.warning(self, self.windowTitle(), self.tr('Some parts could not be analysed:') + '\n' +
                                '\n'.join(errors[:5]))
        super().accept()

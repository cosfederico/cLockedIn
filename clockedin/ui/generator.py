"""Documents are generated in the background, one at a time, so the app stays usable (LibreOffice takes seconds).

The worker thread has its own database connection (SQLite connections belong to one thread). With an in-memory
database (tests) there is no second connection to open: the job runs at once, in the caller's thread."""
import queue
import threading

from PySide6.QtCore import QObject, Signal

from clockedin import db
from clockedin.archive import store
from clockedin.docs.pdf import PdfUnavailable


class Generator(QObject):
    started = Signal(tuple)
    finished = Signal(tuple, object)  # job key, list of paths or the exception

    def __init__(self, conn, parent=None):
        super().__init__(parent)
        file = conn.execute('PRAGMA database_list').fetchone()[2]
        self.path = file or None
        self.conn = conn
        self.jobs: set[tuple] = set()  # (kind, variant, year, month) queued or running
        self.queue: queue.Queue = queue.Queue()
        self.thread: threading.Thread | None = None

    def busy(self, key: tuple) -> bool:
        return key in self.jobs

    def submit(self, kind: str, variant: str, year: int, month: int, formats: list[str]) -> bool:
        """False if that sheet is already being made."""
        key = (kind, variant, year, month)
        if key in self.jobs:
            return False
        self.jobs.add(key)
        self.started.emit(key)
        if self.path is None:
            self._done(key, self._run(self.conn, key, formats))
            return True
        self.queue.put((key, formats))
        if self.thread is None or not self.thread.is_alive():
            self.thread = threading.Thread(target=self._work, daemon=True)
            self.thread.start()
        return True

    @staticmethod
    def _run(conn, key, formats):
        kind, variant, year, month = key
        try:
            return [store.export(conn, kind, year, month, f, variant) for f in formats]
        except (ValueError, PdfUnavailable, OSError, LookupError) as e:
            return e

    def _work(self):
        conn = db.connect(self.path)
        try:
            while True:
                try:
                    key, formats = self.queue.get(timeout=2)
                except queue.Empty:
                    return  # idle: the thread ends, the next job starts a new one
                self.finished.emit(key, self._run(conn, key, formats))  # queued to the GUI thread
        finally:
            conn.close()

    def _done(self, key, result):
        self.finished.emit(key, result)

    def wait(self, timeout: float = 120) -> None:
        """On exit: let the queued sheets finish, so no file is left half placed in the archive."""
        if self.jobs and self.thread is not None and self.thread.is_alive():  # idle: no need to wait
            self.thread.join(timeout)

    def forget(self, key: tuple) -> None:
        self.jobs.discard(key)

"""Document preview tab (as in Acrobat): pages on a grey desk, zoom, and what to do with the file.

PDF pages are drawn with PDFium (pypdfium2, free). A Word file is shown as LibreOffice would print it (converted to
PDF once and cached); without LibreOffice a plain reading of its text and tables is shown instead.
A draft is a month sheet built from the current data but not saved yet: the bar offers to save it to the archive.
"""
import hashlib
import html
import tempfile
import threading
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import (QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QMenu, QProgressBar,
                               QScrollArea, QStackedWidget, QTextBrowser, QToolButton, QVBoxLayout, QWidget)

from clockedin.db import get_setting
from clockedin.docs.pdf import PdfUnavailable, find_soffice, to_pdf
from clockedin.ui import doc_actions as da
from clockedin.ui import theme

CACHE = Path(tempfile.gettempdir()) / 'cLockedIn-preview'
ZOOMS = (0.5, 0.67, 0.75, 0.9, 1.0, 1.1, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0)


def docx_html(path: Path) -> str:
    """A rough reading of a .docx (paragraphs and tables, merged cells kept) for when LibreOffice is missing."""
    from docx import Document
    from docx.table import Table
    d = Document(str(path))
    out = []
    for child in d.element.body.iterchildren():
        tag = child.tag.rsplit('}', 1)[-1]
        if tag == 'p':
            text = ''.join(t.text or '' for t in child.iter('{*}t'))
            out.append(f'<p>{html.escape(text)}</p>' if text.strip() else '')
        elif tag == 'tbl':
            rows = []
            for row in Table(child, d).rows:
                cells, last = [], None
                for c in row.cells:
                    if last is not None and c._tc is last[0]:
                        last[1] += 1
                        continue
                    last = [c._tc, 1, c.text]
                    cells.append(last)
                rows.append(''.join(f'<td colspan="{n}">{html.escape(t)}</td>' for _, n, t in cells))
            out.append('<table border="1" cellspacing="0" cellpadding="3">' +
                       ''.join(f'<tr>{r}</tr>' for r in rows) + '</table>')
    return '\n'.join(out)


def cached_pdf(path: Path, soffice: str) -> Path:
    """The PDF of a .docx, converted once per file content."""
    key = hashlib.sha256(path.read_bytes()).hexdigest()[:24]
    target = CACHE / f'{key}.pdf'
    if not target.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=CACHE) as tmp:
            produced = to_pdf(path, Path(tmp), soffice)
            produced.replace(target)
    return target


class _Job(QObject):
    done = Signal(object)  # Path or Exception


class PageView(QScrollArea):
    """The pages, one under the other, each with a soft shadow."""
    page_changed = Signal(int, int)
    zoom_changed = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('PreviewArea')
        self.setWidgetResizable(True)
        self.setAlignment(Qt.AlignHCenter)
        self.inner = QWidget()
        self.inner.setObjectName('PreviewArea')
        self.pages_lay = QVBoxLayout(self.inner)
        self.pages_lay.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.pages_lay.setSpacing(18)
        self.pages_lay.setContentsMargins(24, 24, 24, 24)
        self.setWidget(self.inner)
        self.pdf, self.labels, self.zoom, self.fit = None, [], 1.0, True
        self.verticalScrollBar().valueChanged.connect(self._report_page)
        self.viewport().installEventFilter(self)

    def open(self, path: Path):
        import pypdfium2 as pdfium
        self.pdf = pdfium.PdfDocument(str(path))
        for _ in range(len(self.pdf)):
            label = QLabel()
            shadow = QGraphicsDropShadowEffect(label)
            shadow.setBlurRadius(18)
            shadow.setOffset(0, 2)
            shadow.setColor(theme.color('shadow'))
            label.setGraphicsEffect(shadow)
            self.pages_lay.addWidget(label, 0, Qt.AlignHCenter)
            self.labels.append(label)
        QTimer.singleShot(0, self.fit_width)

    def page_count(self) -> int:
        return len(self.labels)

    def fit_width(self):
        if not self.pdf:
            return
        w_pt = max(self.pdf[i].get_size()[0] for i in range(len(self.pdf)))
        self.fit = True
        self.set_zoom(min(1.0, max(0.4, (self.viewport().width() - 60) / (w_pt * 96 / 72))), keep_fit=True)

    def set_zoom(self, zoom: float, keep_fit: bool = False):
        if not self.pdf:
            return
        self.fit = keep_fit
        self.zoom = zoom
        dpr = self.devicePixelRatioF()
        for i, label in enumerate(self.labels):
            page = self.pdf[i]
            bm = page.render(scale=zoom * 96 / 72 * dpr, rev_byteorder=True)
            img = QImage(bm.buffer, bm.width, bm.height, bm.stride, QImage.Format_RGB888).copy()
            pm = QPixmap.fromImage(img)
            pm.setDevicePixelRatio(dpr)
            label.setPixmap(pm)
            label.setFixedSize(pm.size() / dpr)
        self.zoom_changed.emit(zoom)
        self._report_page()

    def step(self, direction: int):
        bigger = [z for z in ZOOMS if z > self.zoom + 0.01]
        smaller = [z for z in ZOOMS if z < self.zoom - 0.01]
        if direction > 0 and bigger:
            self.set_zoom(bigger[0])
        elif direction < 0 and smaller:
            self.set_zoom(smaller[-1])

    def _report_page(self, *_):
        if not self.labels:
            return
        middle = self.verticalScrollBar().value() + self.viewport().height() // 2
        current = next((i for i, lab in enumerate(self.labels) if lab.geometry().bottom() >= middle),
                       len(self.labels) - 1)
        self.page_changed.emit(current + 1, len(self.labels))

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Wheel and event.modifiers() & Qt.ControlModifier:  # Ctrl+wheel zooms
            self.step(1 if event.angleDelta().y() > 0 else -1)
            return True
        if event.type() == QEvent.Resize and self.fit:
            QTimer.singleShot(0, self.fit_width)
        return False


class DocumentPreview(QWidget):
    """A closable tab showing one file (doc: its `document` row) or a draft (draft: kind, variant, year, month)."""
    edit_requested = Signal(int, int)
    changed = Signal()  # saved, marked, restored: the library should refresh
    save_draft = Signal(dict, str)  # draft, format

    def __init__(self, conn, path: Path, title: str, doc=None, draft: dict | None = None, parent=None):
        super().__init__(parent)
        self.conn, self.path, self.doc, self.draft = conn, Path(path), doc, draft
        self.title = title
        bar = QFrame()
        bar.setObjectName('PreviewBar')
        row = QHBoxLayout(bar)
        row.setContentsMargins(12, 6, 12, 6)
        name = QLabel(f'<b>{html.escape(title)}</b>')
        row.addWidget(name)
        chip = QLabel()
        chip.setObjectName('Chip')
        if draft:
            chip.setText(self.tr('Draft · not saved'))
            chip.setProperty('tone', 'warn')
        elif doc is not None:
            chip.setText(f"v{doc['version']} · {da.tr(da.STATUS[doc['status']])}")
            chip.setProperty('tone', da.STATUS_TONE[doc['status']])
        row.addWidget(chip)
        row.addSpacing(16)
        self.page_label = QLabel()
        self.page_label.setObjectName('Muted')
        row.addWidget(self.page_label)
        row.addStretch()

        def tool(icon, tip, slot, text=None):
            b = QToolButton()
            b.setIcon(theme.icon(icon))
            b.setToolTip(tip)
            if text:
                b.setText(text)
                b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.clicked.connect(slot)
            row.addWidget(b)
            return b
        self.zoom_label = QLabel('100%')
        self.zoom_label.setMinimumWidth(44)
        self.zoom_label.setAlignment(Qt.AlignCenter)
        tool('zoom_out', self.tr('Zoom out (Ctrl+wheel)'), lambda: self.pages.step(-1))
        row.addWidget(self.zoom_label)
        tool('zoom_in', self.tr('Zoom in (Ctrl+wheel)'), lambda: self.pages.step(1))
        tool('fit', self.tr('Fit to width'), lambda: self.pages.fit_width())
        sep = QFrame()
        sep.setFrameShape(QFrame.VLine)
        sep.setObjectName('Faint')
        row.addWidget(sep)
        if draft:
            b = tool('save', self.tr('Generate this document and keep it in the archive'), lambda: None,
                     self.tr('Save to archive'))
            menu = QMenu(b)
            menu.addAction(theme.icon('document'), 'Word (DOCX)', lambda: self.save_draft.emit(draft, 'docx'))
            pdf = menu.addAction(theme.icon('pdf'), 'PDF', lambda: self.save_draft.emit(draft, 'pdf'))
            pdf.setEnabled(bool(find_soffice(get_setting(conn, 'pdf.soffice_path'))))
            b.setMenu(menu)
            b.setPopupMode(QToolButton.InstantPopup)
        else:
            tool('download', self.tr('Save a copy of this file where you want'),
                 lambda: da.save_copy(self, conn, self.path), self.tr('Save a copy'))
        tool('open_ext', self.tr('Open with the default program (Word, PDF reader…)'),
             lambda: da.open_external(self.path), self.tr('Open'))
        year, month = (draft['year'], draft['month']) if draft else ((doc['year'], doc['month']) if doc else (None, None))
        if month:
            tool('edit', self.tr('Change the hours this document is made from'),
                 lambda: self.edit_requested.emit(year, month), self.tr('Edit data'))
        if doc is not None:
            more = tool('more', self.tr('More'), lambda: None)
            more.setProperty('bare', True)
            more.setMenu(self._more_menu(more))
            more.setPopupMode(QToolButton.InstantPopup)

        self.stack = QStackedWidget()
        self.pages = PageView()
        self.pages.page_changed.connect(lambda i, n: self.page_label.setText(self.tr('Page {i} of {n}').format(i=i, n=n)))
        self.pages.zoom_changed.connect(lambda z: self.zoom_label.setText(f'{round(z * 100)}%'))
        self.text = QTextBrowser()
        self.text.setOpenExternalLinks(True)
        busy = QWidget()
        busy.setObjectName('PreviewArea')
        bl = QVBoxLayout(busy)
        bl.addStretch()
        self.busy_label = QLabel(self.tr('Preparing the preview…'))
        self.busy_label.setAlignment(Qt.AlignCenter)
        bar_ = QProgressBar()
        bar_.setRange(0, 0)
        bar_.setMaximumWidth(240)
        bar_.setTextVisible(False)
        bl.addWidget(self.busy_label)
        bl.addWidget(bar_, 0, Qt.AlignHCenter)
        bl.addStretch()
        for w in (self.pages, self.text, busy):
            self.stack.addWidget(w)
        self.stack.setCurrentWidget(busy)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(bar)
        lay.addWidget(self.stack, 1)
        self.job = None
        QTimer.singleShot(0, self.load)

    def _more_menu(self, parent) -> QMenu:
        menu = QMenu(parent)
        doc = self.doc

        def run(fn, *args):
            if fn(self, self.conn, doc, *args):
                self.changed.emit()
        menu.addAction(theme.icon('folder'), self.tr('Show in folder'), lambda: da.show_in_folder(self.path))
        if doc['status'] != 'superato':
            menu.addAction(theme.icon('check'), self.tr('Mark final'), lambda: run(da.mark, 'definitivo'))
            menu.addAction(theme.icon('share'), self.tr('Mark sent…'), lambda: run(da.mark, 'inviato'))
        else:
            menu.addAction(theme.icon('history'), self.tr('Make this version current again'),
                           lambda: run(da.restore_file))
        if doc['data_snapshot'] and doc['month']:
            menu.addSeparator()
            menu.addAction(theme.icon('undo'), self.tr('Restore the month data this file was made from…'),
                           lambda: run(da.restore_data))
        return menu

    # --- loading -------------------------------------------------------------------------------------------
    def load(self):
        suffix = self.path.suffix.lower()
        if not self.path.exists():
            self._show_text(f'<p>{html.escape(self.tr("The file is no longer there:"))}<br>{html.escape(str(self.path))}</p>')
        elif suffix == '.md':
            self.text.setMarkdown(self.path.read_text(encoding='utf-8'))
            self.stack.setCurrentWidget(self.text)
        elif suffix == '.pdf':
            self._show_pdf(self.path)
        elif suffix == '.docx':
            soffice = find_soffice(get_setting(self.conn, 'pdf.soffice_path'))
            if not soffice:
                self._show_fallback()
                return
            self.job = _Job()
            self.job.done.connect(self._converted)

            def work(job=self.job, path=self.path):
                try:
                    result = cached_pdf(path, soffice)
                except Exception as e:  # reported in the tab, the app goes on
                    result = e
                job.done.emit(result)
            threading.Thread(target=work, daemon=True).start()
        else:
            self._show_text(html.escape(self.tr('No preview for this kind of file.')))

    def _converted(self, result):
        if isinstance(result, Path):
            self._show_pdf(result)
        else:
            self._show_fallback(str(result) if not isinstance(result, PdfUnavailable) else '')

    def _show_pdf(self, path: Path):
        try:
            self.pages.open(path)
        except Exception as e:  # a damaged file: say so instead of failing
            self._show_text(html.escape(self.tr('This file cannot be shown: ') + str(e)))
            return
        self.stack.setCurrentWidget(self.pages)

    def _show_fallback(self, error: str = ''):
        note = self.tr('Simplified view: install LibreOffice (free) to see the pages exactly as they print.')
        if error:
            note = self.tr('The exact preview failed: ') + error
        try:
            body = docx_html(self.path)
        except Exception as e:
            body = html.escape(str(e))
        self._show_text(f'<p style="color:{theme.tokens()["warn"]}">{html.escape(note)}</p>{body}')

    def _show_text(self, content: str):
        self.text.setHtml(content)
        self.stack.setCurrentWidget(self.text)

    def close_file(self):
        if self.pages.pdf:
            self.pages.pdf.close()

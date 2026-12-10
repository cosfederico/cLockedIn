"""Column mapping for timesheet tables in an unknown layout (Word or Excel), with reusable profiles."""
from pathlib import Path

from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout)

from clockedin.importers import table_import as ti
from clockedin.importers.legacy_docx import read_sheet
from clockedin.ui.translator import tr_error

PREVIEW_ROWS = 15


class MappingDialog(QDialog):
    def __init__(self, conn, path: Path, rows: list[list], parent=None):
        super().__init__(parent)
        self.conn, self.path, self.rows = conn, path, rows
        self.mapping = ti.guess(rows)
        self.sheet = None
        self.setWindowTitle(self.tr('Which column is what?') + f' — {path.name}')
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(self.tr('This layout is new. Choose what each column holds; the rest is ignored. '
                                     'Time cells may also hold an absence (e.g. "Holiday").')))
        top = QHBoxLayout()
        self.header = QSpinBox()
        self.header.setRange(1, max(1, min(len(rows), 30)))
        self.header.setValue(self.mapping.header_row + 1)
        self.order = QComboBox()
        for key, label in (('DMY', 'day/month/year'), ('MDY', 'month/day/year'), ('YMD', 'year-month-day')):
            self.order.addItem(self.tr(label), key)
        for label, w in ((self.tr('Header row'), self.header), (self.tr('Dates written as'), self.order)):
            top.addWidget(QLabel(label))
            top.addWidget(w)
        top.addStretch()
        lay.addLayout(top)
        ncols = max(len(r) for r in rows) if rows else 0
        self.table = QTableWidget(min(len(rows), PREVIEW_ROWS) + 1, ncols)
        self.combos = []
        for c in range(ncols):
            box = QComboBox()
            box.addItem(self.tr('— ignore —'), '')
            for f in ti.FIELDS:
                box.addItem(self.tr(ti.FIELD_LABELS[f]), f)
            box.setCurrentIndex(max(0, box.findData(self.mapping.columns.get(c, ''))))
            self.table.setCellWidget(0, c, box)
            self.combos.append(box)
        for r, row in enumerate(rows[:PREVIEW_ROWS], 1):
            for c, v in enumerate(row):
                self.table.setItem(r, c, QTableWidgetItem('' if v is None else str(v)))
        self.table.resizeColumnsToContents()
        lay.addWidget(self.table)
        prof = QHBoxLayout()
        self.save = QCheckBox(self.tr('Remember this layout as'))
        self.save.setChecked(True)
        self.name = QLineEdit(path.stem)
        prof.addWidget(self.save)
        prof.addWidget(self.name)
        lay.addLayout(prof)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.resize(1000, 560)

    def current(self) -> ti.Mapping:
        return ti.Mapping(self.header.value() - 1, {c: b.currentData() for c, b in enumerate(self.combos)
                                                    if b.currentData()}, self.order.currentData())

    def accept(self):
        m = self.current()
        fields = list(m.columns.values())
        if len(fields) != len(set(fields)):
            QMessageBox.warning(self, self.windowTitle(), self.tr('Each kind of data can be chosen for one column only.'))
            return
        try:
            self.sheet = ti.to_sheet(self.rows, m, self.path.name)
        except ValueError as e:
            QMessageBox.warning(self, self.windowTitle(), tr_error(e))
            return
        self.mapping = m
        if self.save.isChecked() and self.name.text().strip():
            ti.save_profile(self.conn, self.name.text().strip(), self.rows, m)
        super().accept()


def load_timesheets(conn, paths: list[str], parent=None) -> tuple[list, list[str]]:
    """Known Word layouts are read directly; other Word tables and Excel sheets use a saved profile or ask for the
    column mapping. Returns (sheets, errors); a file that fails is reported, never fatal."""
    sheets, errors = [], []
    for p in paths:
        path = Path(p)
        try:
            if path.suffix.lower() == '.docx':
                try:
                    sheets.append(read_sheet(path))
                    continue
                except ValueError:
                    pass  # not a known layout: map its columns
            rows = ti.read_rows(path)
            mapping = ti.find_profile(conn, rows)
            if mapping is None:
                d = MappingDialog(conn, path, rows, parent)
                if not d.exec():
                    errors.append(f'{path.name}: skipped')
                    continue
                sheets.append(d.sheet)
            else:
                sheets.append(ti.to_sheet(rows, mapping, path.name))
        except Exception as e:  # any unreadable/corrupt file is reported
            errors.append(f'{path.name}: {e}')
    return sheets, errors

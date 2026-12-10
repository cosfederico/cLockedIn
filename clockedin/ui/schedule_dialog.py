"""Work schedule editor (plan §7.6): templates, base week, variations, days off, preview; per-day special schedule."""
import datetime as dt
import json

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout,
                               QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget,
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)

from clockedin import db
from clockedin.db import get_setting, set_setting
from clockedin.fmt import formats
from clockedin.i18n import N_
from clockedin.model import format_intervals
from clockedin.rules import Rule, Schedule
from clockedin.ui.dialogs import date_field
from clockedin.ui.month_model import WEEKDAYS, WEEKDAYS_LONG, tr
from clockedin.ui.translator import tr_error
from clockedin.ui.widgets import IntervalsEdit, fit_columns

SCOPES = {'contract': N_('Contract (changes contracted hours)'), 'real': N_('Real only (expected hours, not the contract)')}


class BaseWeek(QWidget):
    """One line per weekday with its time ranges (none = day off). Also used by the first-run wizard."""
    changed = Signal()

    def __init__(self, intervals_by_day: dict[int, list] | None = None, twelve: bool = False, parent=None):
        super().__init__(parent)
        grid = QGridLayout(self)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)
        self.days: list[IntervalsEdit] = []
        for d in range(7):
            name = QLabel(tr(WEEKDAYS_LONG[d]))
            name.setMinimumWidth(90)
            edit = IntervalsEdit((intervals_by_day or {}).get(d, []), twelve=twelve)
            edit.changed.connect(self.changed)
            grid.addWidget(name, d, 0)
            grid.addWidget(edit, d, 1)
            self.days.append(edit)
        copy = QPushButton(self.tr('Copy Monday to Tuesday–Friday'))
        copy.setProperty('flat', True)
        copy.clicked.connect(self.copy_monday)
        grid.addWidget(copy, 7, 1, Qt.AlignLeft)
        grid.setColumnStretch(1, 1)

    def copy_monday(self):
        try:
            monday = self.days[0].value()
        except ValueError as e:
            QMessageBox.warning(self, self.tr('Work schedule'), f'{tr(WEEKDAYS_LONG[0])}: {tr_error(e)}')
            return
        for d in range(1, 5):
            self.days[d].set_value(monday)
        self.changed.emit()

    def set_value(self, by_day: dict[int, list]) -> None:
        for d in range(7):
            self.days[d].set_value(by_day.get(d, []))

    def value(self) -> dict[int, list]:
        """Raises ValueError naming the weekday with bad hours."""
        out = {}
        for d in range(7):
            try:
                out[d] = self.days[d].value()
            except ValueError as e:
                raise ValueError(f'{tr(WEEKDAYS_LONG[d])}: {tr_error(e)}') from None
        return out

    @staticmethod
    def to_rules(by_day: dict[int, list]) -> list[dict]:
        """Weekdays with the same hours share one base rule."""
        groups: dict[tuple, list[int]] = {}
        for d, iv in by_day.items():
            if iv:
                groups.setdefault(tuple(iv), []).append(d)
        return [{'weekdays': days, 'intervals': list(iv), 'is_base': True, 'name': 'Base'} for iv, days in groups.items()]


class VariationDialog(QDialog):
    def __init__(self, conn, rule: dict | None = None, parent=None):
        super().__init__(parent)
        self.conn, rule = conn, rule or {}
        self.setWindowTitle(self.tr('Variation'))
        form = QFormLayout(self)
        self.name = QLineEdit(rule.get('name') or '')
        self.days = []
        row = QWidget()
        lay = QHBoxLayout(row)
        lay.setContentsMargins(0, 0, 0, 0)
        for d in range(7):
            box = QCheckBox(tr(WEEKDAYS[d]))
            box.setChecked(d in rule.get('weekdays', []))
            self.days.append(box)
            lay.addWidget(box)
        self.has_from, self.has_to = QCheckBox(self.tr('from')), QCheckBox(self.tr('until'))
        today = dt.date.today()
        self.from_, self.to_ = date_field(conn, rule.get('valid_from') or today), date_field(conn, rule.get('valid_to') or today)
        self.has_from.setChecked(bool(rule.get('valid_from')))
        self.has_to.setChecked(bool(rule.get('valid_to')))
        self.hours = IntervalsEdit(rule.get('intervals', []), twelve=formats(conn).time == '12h',
                                   empty_text=self.tr('No hours: a day off'))
        self.scope = QComboBox()
        for k, v in SCOPES.items():
            self.scope.addItem(self.tr(v), k)
        self.scope.setCurrentIndex(max(0, self.scope.findData(rule.get('scope', 'real'))))
        self.show_ = QCheckBox(self.tr('Print these hours on the Contract sheet'))
        self.show_.setChecked(rule.get('show', False))
        form.addRow(self.tr('Name'), self.name)
        form.addRow(self.tr('Days'), row)
        for box, field in ((self.has_from, self.from_), (self.has_to, self.to_)):
            line = QWidget()
            l2 = QHBoxLayout(line)
            l2.setContentsMargins(0, 0, 0, 0)
            l2.addWidget(box)
            l2.addWidget(field)
            form.addRow('', line)
        form.addRow(self.tr('Hours'), self.hours)
        form.addRow(self.tr('Applies to'), self.scope)
        form.addRow('', self.show_)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.rule = None

    def accept(self):
        days = [d for d, b in enumerate(self.days) if b.isChecked()]
        try:
            hours = self.hours.value()
        except ValueError as e:
            QMessageBox.warning(self, self.windowTitle(), tr_error(e))
            return
        first = self.from_.value() if self.has_from.isChecked() else None
        last = self.to_.value() if self.has_to.isChecked() else None
        if not days or not self.name.text().strip() or (first and last and last < first):
            QMessageBox.warning(self, self.windowTitle(), self.tr('Give a name, at least one day and a valid period.'))
            return
        self.rule = {'name': self.name.text().strip(), 'weekdays': days, 'intervals': hours, 'is_base': False,
                     'scope': self.scope.currentData(), 'show': self.show_.isChecked(), 'valid_from': first,
                     'valid_to': last}
        super().accept()


def _schedule(rules: list[dict]) -> Schedule:
    return Schedule([Rule(r['weekdays'], [tuple(i) for i in r['intervals']], r.get('is_base', False),
                          r.get('scope', 'contract'), r.get('show', True), r.get('valid_from'), r.get('valid_to'),
                          i, r.get('name')) for i, r in enumerate(rules)])


class ScheduleDialog(QDialog):
    """Templates (one active), base week, variations, own days off, and a preview for any date."""

    def __init__(self, conn, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.setWindowTitle(self.tr('Work schedule'))
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.template = QComboBox()
        for t in db.templates(conn):
            self.template.addItem(t['name'], t['id'])
        self.template.setCurrentIndex(max(0, self.template.findData(get_setting(conn, 'schedule.active_template_id'))))
        self.template.currentIndexChanged.connect(self.load_template)
        top.addWidget(QLabel(self.tr('Schedule in use')))
        top.addWidget(self.template, 1)
        for text, slot in ((self.tr('New…'), self.new_template), (self.tr('Rename…'), self.rename_template)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            top.addWidget(b)
        lay.addLayout(top)
        tabs = QTabWidget()
        lay.addWidget(tabs)
        self.base = BaseWeek(twelve=formats(conn).time == '12h')
        tabs.addTab(self.base, self.tr('Week'))
        var = QWidget()
        vl = QVBoxLayout(var)
        vl.addWidget(QLabel(self.tr('Variations replace the week\'s hours on some days, e.g. a different Thursday '
                                    'from a given date. "Real only" changes the expected hours but not the contract.')))
        self.var_table = QTableWidget(0, 6)
        self.var_table.setHorizontalHeaderLabels([self.tr(h) for h in ('Name', 'Days', 'Period', 'Hours', 'Applies to',
                                                                      'On the Contract sheet')])
        self.var_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.var_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.var_table.doubleClicked.connect(self.edit_variation)
        vl.addWidget(self.var_table)
        vb = QHBoxLayout()
        for text, slot in ((self.tr('Add…'), self.add_variation), (self.tr('Edit…'), self.edit_variation),
                           (self.tr('Delete'), self.delete_variation)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            vb.addWidget(b)
        vb.addStretch()
        vl.addLayout(vb)
        tabs.addTab(var, self.tr('Variations'))
        off = QWidget()
        ol = QVBoxLayout(off)
        ol.addWidget(QLabel(self.tr('Your own days off besides the public holidays: patron saint, company closures, '
                                    'bridges. "Every year" repeats the day and month.')))
        self.off_table = QTableWidget(0, 2)
        self.off_table.setHorizontalHeaderLabels([self.tr('Date'), self.tr('Description')])
        self.off_table.horizontalHeader().setStretchLastSection(True)
        ol.addWidget(self.off_table)
        ob = QHBoxLayout()
        for text, slot in ((self.tr('Add…'), self.add_day_off), (self.tr('Delete'), self.delete_day_off)):
            b = QPushButton(text)
            b.clicked.connect(slot)
            ob.addWidget(b)
        ob.addStretch()
        ol.addLayout(ob)
        tabs.addTab(off, self.tr('Days off'))
        prev = QHBoxLayout()
        self.preview_date = date_field(conn, dt.date.today())
        self.preview_date.dateChanged.connect(self.preview)
        self.base.changed.connect(self.preview)
        self.preview_label = QLabel()
        prev.addWidget(QLabel(self.tr('Preview')))
        prev.addWidget(self.preview_date)
        prev.addWidget(self.preview_label, 1)
        lay.addLayout(prev)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.days_off = list(get_setting(conn, 'holidays.custom'))
        self.fill_days_off()
        self.load_template()
        self.resize(900, 560)

    # --- templates ---------------------------------------------------------------------------------------
    def load_template(self):
        tid = self.template.currentData()
        rows = list(self.conn.execute('SELECT * FROM schedule_rule WHERE template_id = ? ORDER BY sort, id', (tid,)))
        self.variations, by_day = [], {}
        for r in rows:
            rule = {'name': r['name'], 'weekdays': json.loads(r['weekdays']),
                    'intervals': [tuple(i) for i in json.loads(r['intervals'])], 'is_base': bool(r['is_base']),
                    'scope': r['scope'], 'show': bool(r['show']),
                    'valid_from': r['valid_from'] and dt.date.fromisoformat(r['valid_from']),
                    'valid_to': r['valid_to'] and dt.date.fromisoformat(r['valid_to'])}
            if rule['is_base']:
                for d in rule['weekdays']:
                    by_day[d] = rule['intervals']
            else:
                self.variations.append(rule)
        self.base.set_value(by_day)
        self.fill_variations()

    def new_template(self):
        name, ok = QInputDialog.getText(self, self.tr('New schedule'), self.tr('Name'))
        if ok and name.strip():
            tid = db.add_template(self.conn, name.strip())
            self.template.addItem(name.strip(), tid)
            self.template.setCurrentIndex(self.template.count() - 1)

    def rename_template(self):
        name, ok = QInputDialog.getText(self, self.tr('Rename'), self.tr('Name'), text=self.template.currentText())
        if ok and name.strip():
            db.rename_template(self.conn, self.template.currentData(), name.strip())
            self.template.setItemText(self.template.currentIndex(), name.strip())

    # --- variations --------------------------------------------------------------------------------------
    def fill_variations(self):
        fm = formats(self.conn)
        self.var_table.setRowCount(len(self.variations))
        for i, r in enumerate(self.variations):
            period = ' – '.join(fm.d(d) if d else '…' for d in (r['valid_from'], r['valid_to'])) \
                if r['valid_from'] or r['valid_to'] else self.tr('always')
            for j, text in enumerate((r['name'], ' '.join(tr(WEEKDAYS[d]) for d in r['weekdays']), period,
                                      format_intervals(r['intervals']), self.tr(SCOPES[r['scope']]).split(' (')[0],
                                      self.tr('yes') if r['show'] else self.tr('no'))):
                self.var_table.setItem(i, j, QTableWidgetItem(text))
        fit_columns(self.var_table)
        self.preview()

    def _selected(self) -> int | None:
        rows = {i.row() for i in self.var_table.selectedIndexes()}
        return rows.pop() if len(rows) == 1 else None

    def add_variation(self):
        d = VariationDialog(self.conn, parent=self)
        if d.exec():
            self.variations.append(d.rule)
            self.fill_variations()

    def edit_variation(self, *_):
        i = self._selected()
        if i is not None:
            d = VariationDialog(self.conn, self.variations[i], parent=self)
            if d.exec():
                self.variations[i] = d.rule
                self.fill_variations()

    def delete_variation(self):
        i = self._selected()
        if i is not None:
            del self.variations[i]
            self.fill_variations()

    # --- days off ----------------------------------------------------------------------------------------------
    def fill_days_off(self):
        self.off_table.setRowCount(len(self.days_off))
        for i, d in enumerate(self.days_off):
            text = d['date'] if len(d['date']) == 10 else self.tr('every year') + f" {d['date'][3:]}/{d['date'][:2]}"
            self.off_table.setItem(i, 0, QTableWidgetItem(text))
            self.off_table.setItem(i, 1, QTableWidgetItem(d.get('label', '')))
        fit_columns(self.off_table)

    def add_day_off(self):
        dlg = QDialog(self)
        dlg.setWindowTitle(self.tr('Day off'))
        form = QFormLayout(dlg)
        when, yearly, label = date_field(self.conn, dt.date.today()), QCheckBox(self.tr('Every year')), QLineEdit()
        form.addRow(self.tr('Date'), when)
        form.addRow('', yearly)
        form.addRow(self.tr('Description'), label)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        form.addRow(bb)
        if dlg.exec():
            d = when.value()
            self.days_off.append({'date': d.strftime('%m-%d') if yearly.isChecked() else d.isoformat(),
                                  'label': label.text().strip()})
            self.fill_days_off()

    def delete_day_off(self):
        rows = sorted({i.row() for i in self.off_table.selectedIndexes()}, reverse=True)
        for r in rows:
            del self.days_off[r]
        self.fill_days_off()

    # --- preview / save ----------------------------------------------------------------------------------------
    def rules(self) -> list[dict]:
        return BaseWeek.to_rules(self.base.value()) + self.variations

    def preview(self, *_):
        try:
            s = _schedule(self.rules())
        except ValueError as e:
            self.preview_label.setText(str(e))
            return
        d = self.preview_date.value()
        show = lambda iv: format_intervals(iv) or self.tr('day off')  # noqa: E731
        self.preview_label.setText(self.tr('Contract: {c} · Expected: {r} · Contract sheet: {p}').format(
            c=show(s.contract(d)), r=show(s.standard(d)), p=show(s.printed(d))))

    def accept(self):
        try:
            rules = self.rules()
        except ValueError as e:
            QMessageBox.warning(self, self.windowTitle(), str(e))
            return
        if not any(r.get('is_base') for r in rules):
            QMessageBox.warning(self, self.windowTitle(), self.tr('The week needs at least one working day.'))
            return
        base = self.base.value()
        minutes = lambda iv: sum(int(e[:2]) * 60 + int(e[3:]) - int(s[:2]) * 60 - int(s[3:]) for s, e in iv)  # noqa
        odd = [r['name'] for r in self.variations if r['scope'] == 'real' and r['show']
               and any(minutes(r['intervals']) != minutes(base.get(d, [])) for d in r['weekdays'])]
        if odd and QMessageBox.question(self, self.windowTitle(), self.tr(
                'On the Contract sheet these variations print hours that do not add up to the contracted hours of '
                'their days: {names}. Save anyway?').format(names=', '.join(odd))) != QMessageBox.Yes:
            return
        db.replace_rules(self.conn, self.template.currentData(), rules)
        set_setting(self.conn, 'schedule.active_template_id', self.template.currentData())
        set_setting(self.conn, 'holidays.custom', self.days_off)
        super().accept()


class OverrideDialog(QDialog):
    """A special schedule for one day (e.g. a different shift), for the contract or only the expected hours."""

    def __init__(self, conn, date: dt.date, parent=None):
        super().__init__(parent)
        self.conn, self.date = conn, date
        self.setWindowTitle(self.tr('Special schedule for') + f' {formats(conn).d(date)}')
        form = QFormLayout(self)
        self.scope = QComboBox()
        for k, v in SCOPES.items():
            self.scope.addItem(self.tr(v), k)
        self.scope.setCurrentIndex(1)
        self.hours = IntervalsEdit(twelve=formats(conn).time == '12h', empty_text=self.tr('No hours that day'))
        self.show_ = QCheckBox(self.tr('Print these hours on the Contract sheet'))
        form.addRow(self.tr('Applies to'), self.scope)
        form.addRow(self.tr('Hours'), self.hours)
        form.addRow('', self.show_)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        remove = buttons.addButton(self.tr('Remove special schedule'), QDialogButtonBox.DestructiveRole)
        remove.clicked.connect(self.remove)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.scope.currentIndexChanged.connect(self.load)
        self.load()

    def load(self):
        row = self.conn.execute('SELECT * FROM day_schedule_override WHERE date = ? AND scope = ?',
                                (self.date.isoformat(), self.scope.currentData())).fetchone()
        self.hours.set_value([tuple(i) for i in json.loads(row['intervals'])] if row else [])
        self.show_.setChecked(bool(row['show']) if row else False)

    def remove(self):
        db.delete_override(self.conn, self.date, self.scope.currentData())
        super().accept()

    def accept(self):
        try:
            hours = self.hours.value()
        except ValueError as e:
            QMessageBox.warning(self, self.windowTitle(), tr_error(e))
            return
        db.set_override(self.conn, self.date, self.scope.currentData(), hours, self.show_.isChecked())
        super().accept()

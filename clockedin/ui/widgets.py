"""Input widgets: masked time field (__:__) and date field (__/__/____ + calendar button)."""
import datetime as dt

from PySide6.QtCore import QDate, QSize, Qt, QTimer, Signal
from PySide6.QtWidgets import (QCalendarWidget, QComboBox, QDateEdit, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel,
                               QLineEdit, QMenu, QPushButton, QToolButton, QWidget, QWidgetAction)


class TimeEdit(QLineEdit):
    """Time with the separators already there: digits only. 24 h: '1830' -> 18:30, '18' -> 18:00, '9' -> 09:00.
    12 h (AM/PM): '0630p' -> 06:30 PM; without A/P the hour is read as 24 h."""

    def __init__(self, text: str = '', parent=None, twelve: bool = False, select_on_focus: bool = True):
        super().__init__(parent)
        self.twelve, self.select_on_focus = twelve, select_on_focus
        self.setInputMask('00:00 >AA;_' if twelve else '00:00;_')
        self.setMaximumWidth(110 if twelve else 90)
        self.setAlignment(Qt.AlignCenter)
        self.set_value(text)

    def set_value(self, text: str | None) -> None:
        if not text:
            self.setText('')
        elif self.twelve:
            h, m = map(int, text.split(':'))
            self.setText(f'{h % 12 or 12:02d}{m:02d}{"AM" if h < 12 else "PM"}')
        else:
            self.setText(text.replace(':', ''))

    def value(self) -> str:
        """'HH:MM' (24 h), '' when empty. Raises ValueError for an incomplete or impossible time."""
        main, _, suffix = self.text().partition(' ')
        hh, _, mm = main.partition(':')
        hh, mm, suffix = hh.strip(), mm.strip(), suffix.strip().upper()[:1]
        if not hh and not mm:
            return ''
        if not hh:
            raise ValueError(f'incomplete time: {self.displayText()}')
        h, m = int(hh), int(mm.ljust(2, '0')) if mm else 0
        if suffix:
            if suffix not in 'AP' or not 1 <= h <= 12:
                raise ValueError(f'not a time: {self.displayText()}')
            h = h % 12 + (12 if suffix == 'P' else 0)
        if h > 23 or m > 59:
            raise ValueError(f'not a time: {self.displayText()}')
        return f'{h:02d}:{m:02d}'

    def focusInEvent(self, event):
        super().focusInEvent(event)
        if self.select_on_focus:
            QTimer.singleShot(0, self.selectAll)  # typing replaces the whole time


class DateField(QWidget):
    """Date as __/__/____ (typing 16122026 fills day, month and year) plus a calendar button."""
    dateChanged = Signal(QDate)

    def __init__(self, date: dt.date | None = None, parent=None, display_format: str = 'dd/MM/yyyy'):
        super().__init__(parent)
        self.edit = QDateEdit()
        self.edit.setDisplayFormat(display_format)
        self.edit.setCalendarPopup(False)
        self.edit.setButtonSymbols(QDateEdit.NoButtons)
        self.edit.dateChanged.connect(self.dateChanged)
        self.edit.installEventFilter(self)
        self._typed_in: int | None = None
        self.calendar = QCalendarWidget()
        self.calendar.setGridVisible(True)
        self.calendar.clicked.connect(self._picked)
        self.menu = QMenu()  # no parent: a parented popup breaks the Tab focus chain
        action = QWidgetAction(self.menu)
        action.setDefaultWidget(self.calendar)
        self.menu.addAction(action)
        from clockedin.ui import theme
        self.button = QToolButton()
        self.button.setIcon(theme.icon('calendar', 'muted', 18))
        self.button.setToolTip(self.tr('Choose from the calendar'))
        self.button.setFocusPolicy(Qt.NoFocus)  # Tab goes from date field to date field
        self.button.clicked.connect(self._open)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        lay.addWidget(self.edit)
        lay.addWidget(self.button)
        lay.addStretch()
        self.setFocusProxy(self.edit)
        if date:
            self.setDate(QDate(date.year, date.month, date.day))

    def eventFilter(self, obj, event):
        if obj is not self.edit:
            return False
        if event.type() == event.Type.FocusIn and event.reason() != Qt.BacktabFocusReason:
            QTimer.singleShot(0, lambda: self.edit.setCurrentSectionIndex(0) or self.edit.setSelectedSection(
                self.edit.sectionAt(0)))  # start from the first part (day, or year for yyyy-MM-dd)
        if event.type() == event.Type.KeyPress:
            if event.text().isdigit():
                self._typed_in = self.edit.currentSectionIndex()
            elif event.key() in (Qt.Key_Tab, Qt.Key_Backtab):
                # Tab walks the parts, then leaves the field (Shift+Tab the other way). A part filled by
                # typing already jumped to the next one: that Tab only confirms it.
                cur, typed, self._typed_in = self.edit.currentSectionIndex(), self._typed_in, None
                forward = event.key() == Qt.Key_Tab
                if forward and typed is not None and cur != typed:
                    return True
                j = cur + (1 if forward else -1)
                if 0 <= j < self.edit.sectionCount():
                    self.edit.setCurrentSectionIndex(j)
                    self.edit.setSelectedSection(self.edit.sectionAt(j))
                else:
                    self._leave(forward)
                return True
        return False

    def _leave(self, forward: bool) -> None:
        w = self.edit
        for _ in range(500):  # walk the focus chain past this field's own widgets
            w = w.nextInFocusChain() if forward else w.previousInFocusChain()
            if (w is not self and not self.isAncestorOf(w) and w.focusPolicy() & Qt.TabFocus
                    and w.isVisible() and w.isEnabled()):
                w.setFocus(Qt.TabFocusReason if forward else Qt.BacktabFocusReason)
                return

    def _open(self):
        self.calendar.setSelectedDate(self.edit.date())
        self.calendar.setMinimumDate(self.edit.minimumDate())
        self.calendar.setMaximumDate(self.edit.maximumDate())
        self.menu.exec(self.button.mapToGlobal(self.button.rect().bottomLeft()))

    def _picked(self, date: QDate):
        self.edit.setDate(date)
        self.menu.close()

    # QDateEdit-like API
    def date(self) -> QDate:
        return self.edit.date()

    def setDate(self, date: QDate) -> None:
        self.edit.setDate(date)

    def setMaximumDate(self, date: QDate) -> None:
        self.edit.setMaximumDate(date)

    def setMinimumDate(self, date: QDate) -> None:
        self.edit.setMinimumDate(date)

    def value(self) -> dt.date:
        q = self.edit.date()
        return dt.date(q.year(), q.month(), q.day())


def fit_columns(view, padding: int = 14) -> None:
    """Size columns to their contents plus room: some styles under-measure and would elide the text."""
    view.resizeColumnsToContents()
    for c in range(view.model().columnCount()):
        view.setColumnWidth(c, view.columnWidth(c) + padding)


class IntervalsEdit(QWidget):
    """Working hours as time ranges, each one two time fields: [09:00]–[13:00] ✕  [14:00]–[18:00] ✕  + Add.
    Nothing to type in a free format: an empty list is a day without hours."""
    changed = Signal()

    def __init__(self, intervals=(), twelve: bool = False, empty_text: str | None = None, parent=None):
        super().__init__(parent)
        from clockedin.ui import theme
        self.twelve = twelve
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(6)
        self.empty = QLabel(empty_text or self.tr('Day off'))
        self.empty.setObjectName('Faint')
        self.add_btn = QToolButton()
        self.add_btn.setIcon(theme.icon('add', 'accent', 16))
        self.add_btn.setText(self.tr('Add hours'))
        self.add_btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.add_btn.setToolTip(self.tr('Add a time range'))
        self.add_btn.clicked.connect(self.add_range)
        self.lay.addWidget(self.empty)
        self.lay.addWidget(self.add_btn)
        self.lay.addStretch()
        self.ranges: list[tuple[QWidget, TimeEdit, TimeEdit]] = []
        self.set_value(intervals)

    def _insert(self, start: str = '', end: str = '') -> tuple[TimeEdit, TimeEdit]:
        from clockedin.ui import theme
        box = QFrame()
        box.setObjectName('Range')
        row = QHBoxLayout(box)
        row.setContentsMargins(4, 2, 2, 2)
        row.setSpacing(4)
        a, b = TimeEdit(start, twelve=self.twelve), TimeEdit(end, twelve=self.twelve)
        dash = QLabel('–')
        remove = QToolButton()
        remove.setIcon(theme.icon('close', 'muted', 16))
        remove.setIconSize(QSize(10, 10))
        remove.setToolTip(self.tr('Remove this range'))
        remove.setFocusPolicy(Qt.NoFocus)
        for w in (a, dash, b, remove):
            row.addWidget(w)
        entry = (box, a, b)
        remove.clicked.connect(lambda: self._remove(entry))
        for w in (a, b):
            w.textChanged.connect(self.changed)
        self.lay.insertWidget(self.lay.indexOf(self.add_btn), box)
        self.ranges.append(entry)
        self.empty.setVisible(False)
        return a, b

    def _remove(self, entry):
        self.ranges.remove(entry)
        entry[0].setParent(None)
        entry[0].deleteLater()
        self.empty.setVisible(not self.ranges)
        self.changed.emit()

    def add_range(self):
        """A new range after the last one (one hour later, four hours long), or 09:00–13:00."""
        from clockedin.model import to_min
        ends = []
        for _, _, b in self.ranges:
            try:
                ends += [to_min(b.value())] if b.value() else []
            except ValueError:
                pass
        start = min(max(ends) + 60, 23 * 60) if ends else 9 * 60
        end = min(start + 4 * 60, 23 * 60 + 59)
        a, _ = self._insert(f'{start // 60:02d}:{start % 60:02d}', f'{end // 60:02d}:{end % 60:02d}')
        a.setFocus()
        self.changed.emit()

    def set_value(self, intervals) -> None:
        for entry in list(self.ranges):
            self.ranges.remove(entry)
            entry[0].setParent(None)
            entry[0].deleteLater()
        for start, end in intervals or ():
            self._insert(start, end)
        self.empty.setVisible(not self.ranges)

    def value(self) -> list[tuple[str, str]]:
        """Sorted ranges. Raises ValueError for a half-filled range, an end before its start or an overlap."""
        from clockedin.model import format_intervals, parse_intervals
        pairs = []
        for _, a, b in self.ranges:
            start, end = a.value(), b.value()
            if not start and not end:
                continue
            if not start or not end:
                raise ValueError(f'incomplete time range: {start or "__:__"}-{end or "__:__"}')
            pairs.append((start, end))
        return parse_intervals(format_intervals(pairs)) if pairs else []


class CountryBox(QComboBox):
    """Countries the holidays package knows, by name (in the app language), plus 'none'."""

    def __init__(self, code: str | None = None, parent=None):
        super().__init__(parent)
        import holidays
        from PySide6.QtCore import QLocale
        self.addItem(self.tr('No public holidays'), None)
        names = []
        for c in holidays.list_supported_countries():
            territory = QLocale.codeToTerritory(c)
            name = QLocale.territoryToString(territory) if territory != QLocale.AnyTerritory else c
            names.append((name, c))
        for name, c in sorted(names):
            self.addItem(f'{name} ({c})', c)
        self.setMaxVisibleItems(20)
        self.set_code(code)

    def set_code(self, code: str | None) -> None:
        self.setCurrentIndex(max(0, self.findData(code.upper() if code else None)))

    def code(self) -> str | None:
        return self.currentData()


class PositionField(QWidget):
    """Latitude and longitude as two number fields (degrees), each empty until set; plus 'Use current position'."""

    def __init__(self, lat: float | None = None, lon: float | None = None, parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.lat, self.lon = QDoubleSpinBox(), QDoubleSpinBox()
        for box, limit, prefix in ((self.lat, 90, self.tr('Lat ')), (self.lon, 180, self.tr('Lon '))):
            box.setDecimals(6)
            box.setRange(-limit - 1, limit)  # the lowest value means 'not set' and shows as a dash
            box.setSpecialValueText(prefix + '–')
            box.setPrefix(prefix)
            box.setSuffix('°')
            box.setSingleStep(0.0001)
            box.setMinimumWidth(150)
            lay.addWidget(box)
        self.here = QPushButton(self.tr('Use current position'))
        self.here.setToolTip(self.tr('Ask Windows for your position now (you must be at the office)'))
        self.here.clicked.connect(self._here)
        clear = QToolButton()
        clear.setText(self.tr('Clear'))
        clear.clicked.connect(lambda: self.set_value(None, None))
        lay.addWidget(self.here)
        lay.addWidget(clear)
        lay.addStretch()
        self.set_value(lat, lon)

    def set_value(self, lat: float | None, lon: float | None) -> None:
        self.lat.setValue(self.lat.minimum() if lat is None else lat)
        self.lon.setValue(self.lon.minimum() if lon is None else lon)

    def value(self) -> tuple[float | None, float | None]:
        """(lat, lon), or (None, None) unless both are set."""
        if self.lat.value() == self.lat.minimum() or self.lon.value() == self.lon.minimum():
            return None, None
        return self.lat.value(), self.lon.value()

    def _here(self):
        from PySide6.QtGui import QGuiApplication
        from PySide6.QtWidgets import QMessageBox
        from clockedin import location
        from clockedin.ui.translator import tr_error
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            lat, lon = location.current_position(timeout_s=15)
        except location.LocationUnavailable as e:
            QMessageBox.warning(self, self.tr('Office position'), tr_error(e))
            return
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.set_value(lat, lon)

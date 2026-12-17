"""Input widgets: masked time field (__:__), date field (__/__/____ + calendar button), on/off switch, position."""
import datetime as dt
import re

from PySide6.QtCore import QDate, QPointF, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPainter, QPen
from PySide6.QtWidgets import (QCalendarWidget, QCheckBox, QComboBox, QDateEdit, QDoubleSpinBox, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QToolButton, QVBoxLayout, QWidget, QWidgetAction)


class Switch(QCheckBox):
    """An on/off switch, drawn like the Windows 11 toggle: accent colour when on. Still a QCheckBox
    (isChecked, toggled, keyboard and accessibility work as usual)."""
    W, H, GAP = 40, 20, 10

    def sizeHint(self) -> QSize:
        fm = self.fontMetrics()
        return QSize(self.W + (self.GAP + fm.horizontalAdvance(self.text()) if self.text() else 0) + 2,
                     max(self.H, fm.height()) + 4)

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def paintEvent(self, _event):
        from clockedin.ui import theme
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on, enabled = self.isChecked(), self.isEnabled()
        track = QRectF(1.5, (self.height() - self.H) / 2 + 0.5, self.W - 3, self.H - 1)
        radius = track.height() / 2
        if on:
            p.setPen(Qt.NoPen)
            p.setBrush(theme.color('accent' if enabled else 'strong'))
        else:
            p.setPen(QPen(theme.color('muted' if enabled else 'strong'), 1))
            p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(track, radius, radius)
        knob = radius - (4 if on else 5) + (1 if self.underMouse() and enabled else 0)
        x = track.right() - radius if on else track.left() + radius
        p.setPen(Qt.NoPen)
        p.setBrush(theme.color('accent_text') if on else theme.color('muted' if enabled else 'strong'))
        p.drawEllipse(QPointF(x, track.center().y()), knob, knob)
        if self.hasFocus() and self.focusPolicy() != Qt.NoFocus:
            p.setPen(QPen(theme.color('text'), 1, Qt.DotLine))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(track.adjusted(-1.5, -1.5, 1.5, 1.5), radius + 1.5, radius + 1.5)
        if self.text():
            p.setPen(theme.color('text' if enabled else 'faint'))
            p.drawText(QRectF(self.W + self.GAP, 0, self.width() - self.W - self.GAP, self.height()),
                       Qt.AlignVCenter | Qt.AlignLeft, self.text())

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)


_TIME = re.compile(r'^\s*(\d{1,2})(?::?(\d{0,2}))?\s*([ap])?\.?\s*m?\.?\s*$', re.I)


def _shape(raw: str, twelve: bool) -> str:
    """Typing aid: digits become HH:MM as they are typed. '9' -> '09:', '18' -> '18:', '183' -> '18:3',
    '25' -> '02:5' (no hour 25), '18:7' -> '18:07'. In 12-hour mode a trailing a/p becomes AM/PM."""
    digits = ''.join(c for c in raw if c.isdigit())[:4]
    letter = next((c.upper() for c in reversed(raw) if c.lower() in 'ap'), '') if twelve else ''
    if not digits:
        return ''
    if digits[0] in '3456789':
        hours, rest = digits[0], digits[1:]
    elif len(digits) >= 2:
        hours, rest = (digits[:2], digits[2:]) if int(digits[:2]) <= 23 else (digits[0], digits[1:])
    else:
        return digits  # '0', '1' or '2': the hour may go on
    if rest and rest[0] in '6789':
        rest = '0' + rest
    out = f'{int(hours):02d}:{rest[:2]}'
    return out + (f' {letter}M' if letter and len(rest) >= 2 else '')


class TimeEdit(QLineEdit):
    """The time field used everywhere (dialogs, table cells, quick entry): a compact box showing 18:30 (or 6:30 PM).

    - typing digits fills it in: 1830 -> 18:30, 9 -> 09:00, 18 -> 18:00 (the colon appears by itself);
    - Up/Down (or the mouse wheel) move it by 15 minutes, with Shift by 1 minute; an empty field starts from now;
    - the clock button lists the times of the day every half hour.
    value() is always 'HH:MM' (24 h) or '' and raises ValueError for an impossible time."""
    STEPS = (15, 1)

    def __init__(self, text: str = '', parent=None, twelve: bool = False, select_on_focus: bool = True):
        super().__init__(parent)
        from clockedin.ui import theme
        self.twelve, self.select_on_focus = twelve, select_on_focus
        self.setPlaceholderText('--:--' + (' --' if twelve else ''))
        self.setAlignment(Qt.AlignCenter)
        self.setMaxLength(8)
        self.picker = self.addAction(theme.icon('clock', 'muted'), QLineEdit.TrailingPosition)
        self.picker.setToolTip(self.tr('Choose a time'))
        self.picker.triggered.connect(self._open_list)
        self.textEdited.connect(self._typed)
        self.editingFinished.connect(self._tidy)
        self._last = ''
        self.set_value(text)

    def sizeHint(self):
        hint = super().sizeHint()
        width = self.fontMetrics().horizontalAdvance('00:00 PM' if self.twelve else '00:00') + 52
        return QSize(width, hint.height())

    def minimumSizeHint(self):
        return self.sizeHint()

    # --- typing ------------------------------------------------------------------------------------------
    def _typed(self, text: str):
        growing = len(text) > len(self._last)
        self._last = text
        if growing and self.cursorPosition() == len(text):  # only while typing forward; backspace stays free
            shaped = _shape(text, self.twelve)
            if shaped != text:
                self.setText(shaped)
                self._last = shaped

    def _tidy(self):
        try:
            self.set_value(self.value())
        except ValueError:
            pass  # left as typed: value() reports it where the field is used

    def set_value(self, text: str | None) -> None:
        if not text:
            self.setText('')
        else:
            h, m = map(int, text.split(':'))
            self.setText(f'{h % 12 or 12:02d}:{m:02d} {"AM" if h < 12 else "PM"}' if self.twelve else f'{h:02d}:{m:02d}')
        self._last = self.text()

    def value(self) -> str:
        """'HH:MM' (24 h), '' when empty. Raises ValueError for an incomplete or impossible time."""
        text = self.text().strip()
        if not text:
            return ''
        m = _TIME.match(text)
        if not m:
            raise ValueError(f'not a time: {text}')
        hh, mm, suffix = m.group(1), m.group(2) or '', (m.group(3) or '').upper()
        digits = ''.join(c for c in text if c.isdigit())
        if ':' not in text and len(digits) in (3, 4):  # 930 -> 9:30, 1830 -> 18:30
            hh, mm = digits[:-2], digits[-2:]
        h, minutes = int(hh), int(mm.ljust(2, '0')) if mm else 0
        if suffix:
            if not 1 <= h <= 12:
                raise ValueError(f'not a time: {text}')
            h = h % 12 + (12 if suffix == 'P' else 0)
        if h > 23 or minutes > 59:
            raise ValueError(f'not a time: {text}')
        return f'{h:02d}:{minutes:02d}'

    # --- stepping and the list ------------------------------------------------------------------------------
    def _minutes(self) -> int:
        try:
            v = self.value()
        except ValueError:
            v = ''
        if v:
            return int(v[:2]) * 60 + int(v[3:])
        now = dt.datetime.now()
        return now.hour * 60 + now.minute // 5 * 5

    def step(self, direction: int, fine: bool = False):
        size = self.STEPS[1] if fine else self.STEPS[0]
        current = self._minutes()  # off the grid, the first step lands on it
        target = ((current // size + 1) if direction > 0 else (current - 1) // size) * size % (24 * 60)
        self.set_value(f'{target // 60:02d}:{target % 60:02d}')
        self.textEdited.emit(self.text())

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Up, Qt.Key_Down):
            self.step(1 if event.key() == Qt.Key_Up else -1, bool(event.modifiers() & Qt.ShiftModifier))
            return
        super().keyPressEvent(event)

    def wheelEvent(self, event):
        if self.hasFocus():
            self.step(1 if event.angleDelta().y() > 0 else -1, bool(event.modifiers() & Qt.ShiftModifier))
            event.accept()
        else:
            super().wheelEvent(event)

    def _open_list(self):
        from PySide6.QtWidgets import QListWidget, QListWidgetItem
        menu = QMenu(self)
        menu.setObjectName('TimeList')
        lst = QListWidget()
        lst.setFrameShape(QFrame.NoFrame)
        current, nearest = self._minutes(), None
        for m in range(0, 24 * 60, 30):
            text = f'{m // 60:02d}:{m % 60:02d}'
            item = QListWidgetItem(f'{(m // 60) % 12 or 12}:{m % 60:02d} {"AM" if m < 720 else "PM"}' if self.twelve
                                   else text)
            item.setData(Qt.UserRole, text)
            item.setTextAlignment(Qt.AlignCenter)
            lst.addItem(item)
            if nearest is None or abs(m - current) < abs(nearest[0] - current):
                nearest = (m, item)
        lst.setFixedSize(max(self.width(), 110), 260)
        lst.setCurrentItem(nearest[1])
        lst.scrollToItem(nearest[1], QListWidget.PositionAtCenter)

        def pick(item):
            self.set_value(item.data(Qt.UserRole))
            self.textEdited.emit(self.text())
            self.editingFinished.emit()
            menu.close()
        lst.itemClicked.connect(pick)
        lst.itemActivated.connect(pick)
        action = QWidgetAction(menu)
        action.setDefaultWidget(lst)
        menu.addAction(action)
        menu.exec(self.mapToGlobal(self.rect().bottomLeft()))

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


class PositionFetch(QWidget):
    """A button that asks Windows for the position in a worker thread: meanwhile a busy bar shows and the button
    becomes Cancel, which gives up at once (the wait ends within 0.1 s, the answer is dropped). Emits `found(Fix)` or
    `failed(message)`."""
    found = Signal(object)
    failed = Signal(str)
    _done = Signal(object, object)  # (run, Fix or LocationUnavailable), from the worker thread

    def __init__(self, text: str, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QProgressBar
        from clockedin import location
        self.position = location.current_position  # replaced in tests
        self.text, self.cancel = text, None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.button = QPushButton(text)
        self.button.clicked.connect(lambda: self.stop() if self.busy() else self.start())
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)  # busy, no percentage
        self.bar.setTextVisible(False)
        self.bar.setFixedWidth(80)
        self.bar.hide()
        lay.addWidget(self.button)
        lay.addWidget(self.bar)
        self._done.connect(self._finish)
        self.destroyed.connect(lambda: self.cancel and self.cancel.set())

    def busy(self) -> bool:
        return self.cancel is not None

    def start(self):
        import threading
        from clockedin import location
        cancel = self.cancel = threading.Event()
        self.button.setText(self.tr('Cancel'))
        self.bar.show()

        def work():
            try:
                result = self.position(timeout_s=15, cancel=cancel)
            except location.LocationUnavailable as e:
                result = e
            if not cancel.is_set():
                try:
                    self._done.emit(cancel, result)
                except RuntimeError:  # the window closed meanwhile
                    pass
        threading.Thread(target=work, daemon=True).start()

    def stop(self):
        if self.cancel:
            self.cancel.set()
        self._idle()

    def _idle(self):
        self.cancel = None
        self.button.setText(self.text)
        self.bar.hide()

    def _finish(self, run, result):
        from clockedin import location
        from clockedin.ui.translator import tr_error
        if run is not self.cancel:  # cancelled, or an older run
            return
        self._idle()
        if isinstance(result, location.LocationUnavailable):
            self.failed.emit(tr_error(result))
        else:
            self.found.emit(result)


class PositionField(QWidget):
    """Latitude and longitude as two number fields (degrees), each empty until set; plus a map to pick it (or find
    the address) and 'Use current position'."""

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
        on_map = QPushButton(self.tr('Map…'))
        on_map.setToolTip(self.tr('Find the address or click the place on a map (OpenStreetMap)'))
        on_map.clicked.connect(self._map)
        self.here = PositionFetch(self.tr('Use current position'))
        self.here.setToolTip(self.tr('Ask Windows for your position now (you must be at the office)'))
        self.here.found.connect(self._here)
        self.here.failed.connect(lambda message: self._tell(message, warn=True))
        clear = QToolButton()
        clear.setText(self.tr('Clear'))
        clear.clicked.connect(lambda: self.set_value(None, None))
        lay.addWidget(on_map)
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

    def _map(self):
        from clockedin.ui.map_picker import MapPicker
        d = MapPicker(*self.value(), parent=self)
        if d.exec() and d.value():
            self.set_value(*d.value())

    def _here(self, fix):
        self.set_value(fix.lat, fix.lon)
        if fix.accuracy > 100:
            self._tell(self.tr('Windows knows this position only to within {metres} m: check it with Map….').format(
                metres=round(fix.accuracy)))

    def _tell(self, text: str, warn: bool = False):
        from PySide6.QtWidgets import QMessageBox
        (QMessageBox.warning if warn else QMessageBox.information)(self, self.tr('Office position'), text)


class PlaceList(QWidget):
    """Named positions (offices, homes) as a table: name, position and remove on one line each when they fit, else
    the position under the name; an 'add' button below. `places`: [{'name', 'lat', 'lon'}]."""

    def __init__(self, places: list[dict], placeholder: str, add_text: str, remove_tip: str, parent=None):
        super().__init__(parent)
        self.placeholder, self.remove_tip = placeholder, remove_tip
        self.entries: list[tuple[QLineEdit, PositionField, QToolButton]] = []
        self.wide = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.grid = QGridLayout()
        self.grid.setContentsMargins(0, 0, 0, 0)
        outer.addLayout(self.grid)
        add = QPushButton(add_text)
        add.clicked.connect(lambda: self.add({}))
        outer.addWidget(add, 0, Qt.AlignLeft)
        for p in places:
            self.add(p)
        if not self.entries:
            self.add({})

    def add(self, place: dict) -> None:
        name = QLineEdit(place.get('name', ''))
        name.setPlaceholderText(self.placeholder)
        name.setMaximumWidth(220)
        pos = PositionField(place.get('lat'), place.get('lon'))
        remove = QToolButton()
        remove.setText('✕')
        remove.setToolTip(self.remove_tip)
        entry = (name, pos, remove)
        remove.clicked.connect(lambda: self._drop(entry))
        self.entries.append(entry)
        self._arrange()

    def values(self) -> list[tuple[str, float | None, float | None]]:
        """(name, lat, lon) of each line, as typed."""
        return [(name.text().strip(), *pos.value()) for name, pos, _ in self.entries]

    def _drop(self, entry):
        self.entries.remove(entry)
        for w in entry:
            self.grid.removeWidget(w)
            w.deleteLater()
        self._arrange()

    def line_width(self) -> int:
        """The width one line needs: the widest name, a position, the remove button."""
        if not self.entries:
            return 0
        _, pos, remove = self.entries[0]
        names = max(n.sizeHint().width() for n, _, _ in self.entries)
        return names + pos.minimumSizeHint().width() + remove.sizeHint().width() + 2 * self.grid.horizontalSpacing()

    def _arrange(self):
        for entry in self.entries:
            for w in entry:
                self.grid.removeWidget(w)
        for i, (name, pos, remove) in enumerate(self.entries):
            if self.wide:
                self.grid.addWidget(name, i, 0)
                self.grid.addWidget(pos, i, 1)
                self.grid.addWidget(remove, i, 2)
            else:
                self.grid.addWidget(name, 2 * i, 0, Qt.AlignLeft)
                self.grid.addWidget(remove, 2 * i, 1)
                self.grid.addWidget(pos, 2 * i + 1, 0, 1, 2)
        self.grid.setColumnStretch(0, 0 if self.wide else 1)
        self.grid.setColumnStretch(3, 1 if self.wide else 0)  # the slack after remove, not inside the position

    def resizeEvent(self, event):
        super().resizeEvent(event)
        wide = event.size().width() >= self.line_width()
        if wide != self.wide:
            self.wide = wide
            self._arrange()


class LocationCheck(QWidget):
    """'Test location' and its result, then what to do if Windows denies access: the steps and a shortcut to the
    Windows location settings. `offices()` gives the offices to compare with (ValueError: shown as is), `radius()`
    the radius in metres. The first test is also when Windows asks the user for permission."""

    def __init__(self, offices, radius, parent=None):
        super().__init__(parent)
        self.offices, self.radius = offices, radius
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        self.test = PositionFetch(self.tr('Test location'))
        self.test.button.clicked.connect(lambda: self.result.setText(  # runs after the button's own start / stop
            self.tr('Asking Windows for your position…') if self.test.busy() else self.tr('Cancelled.')))
        self.test.found.connect(self._show)
        self.test.failed.connect(lambda message: self.result.setText(self.tr('Not working: ') + message))
        self.result = QLabel()
        self.result.setWordWrap(True)
        row.addWidget(self.test, 0, Qt.AlignTop)
        row.addWidget(self.result, 1)
        lay.addLayout(row)
        guide = QLabel(self.tr('No access? In Windows Settings → Privacy & security → Location, turn on Location '
                               'services and "Let desktop apps access your location".'))
        guide.setWordWrap(True)
        guide.setObjectName('Muted')
        lay.addWidget(guide)
        windows = QPushButton(self.tr('Open Windows location settings'))
        windows.clicked.connect(lambda: QDesktopServices.openUrl(QUrl('ms-settings:privacy-location')))
        lay.addWidget(windows, 0, Qt.AlignLeft)

    def run(self):
        """Ask Windows for the position now, in the background (up to 15 s, Cancel stops it); the result shows here."""
        if not self.test.busy():
            self.test.start()
            self.result.setText(self.tr('Asking Windows for your position…'))

    def _show(self, fix):
        """Say what the position would mean."""
        from clockedin import location
        try:
            near = location.nearest(fix.lat, fix.lon, self.offices())
        except ValueError as e:
            return self.result.setText(str(e))
        if near is None:
            return self.result.setText(self.tr('Location works. Add an office to compare your position with.'))
        name, metres = near
        distance = f'{metres:.0f} m' if metres < 1000 else f'{metres / 1000:.1f} km'
        verdict = location.verdict(metres, fix.accuracy, self.radius())
        self.result.setText(self.tr('Location works: you are {distance} (± {accuracy} m) from {office}, so your hours '
                                    'would be {place}.').format(
            distance=distance, accuracy=round(fix.accuracy), office=name,
            place=self.tr('Office') if verdict else self.tr('Remote')) if verdict is not None else
            self.tr('Location works, but it is too imprecise here (± {accuracy} m) to tell Office from Remote: the app '
                    'will try again later.').format(accuracy=round(fix.accuracy)))

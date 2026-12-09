"""Input widgets: masked time field (__:__) and date field (__/__/____ + calendar button)."""
import datetime as dt

from PySide6.QtCore import QDate, Qt, QTimer, Signal
from PySide6.QtWidgets import (QCalendarWidget, QDateEdit, QHBoxLayout, QLineEdit, QMenu, QToolButton, QWidget,
                               QWidgetAction)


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
        self.button = QToolButton()
        self.button.setText('📅')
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

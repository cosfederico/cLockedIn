"""Office-style ribbon: a File button, tabs, and groups of large (icon over text) and small (icon beside text) buttons.
Buttons wrap QActions, so the same action also lives in menus and keeps its shortcut."""
from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLabel, QSizePolicy, QStackedWidget, QTabBar, QToolButton,
                               QVBoxLayout, QWidget)


class RibbonGroup(QFrame):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName('RibbonGroup')
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 2, 6, 2)
        outer.setSpacing(0)
        self.grid = QGridLayout()
        self.grid.setSpacing(1)
        outer.addLayout(self.grid, 1)
        caption = QLabel(title)
        caption.setObjectName('RibbonGroupTitle')
        caption.setAlignment(Qt.AlignCenter)
        outer.addWidget(caption)
        self.col, self.row = 0, 0  # next free place for small buttons

    def _button(self, action, large: bool, menu=None) -> QToolButton:
        b = QToolButton()
        b.setDefaultAction(action)
        b.setAutoRaise(True)
        if menu is not None:
            b.setMenu(menu)
            b.setPopupMode(QToolButton.InstantPopup if not action.isCheckable() else QToolButton.MenuButtonPopup)
        if large:
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setIconSize(QSize(28, 28))
            b.setMinimumWidth(58)
            b.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        else:
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setIconSize(QSize(16, 16))
            b.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        return b

    def large(self, action, menu=None) -> QToolButton:
        if self.row:
            self.col, self.row = self.col + 1, 0
        b = self._button(action, True, menu)
        self.grid.addWidget(b, 0, self.col, 3, 1)
        self.col += 1
        return b

    def small(self, action, menu=None) -> QToolButton:
        b = self._button(action, False, menu)
        self.grid.addWidget(b, self.row, self.col, Qt.AlignLeft)
        self.row += 1
        if self.row == 3:
            self.col, self.row = self.col + 1, 0
        return b


class RibbonPage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(4, 2, 4, 2)
        self.lay.setSpacing(0)
        self.lay.addStretch()

    def group(self, title: str) -> RibbonGroup:
        g = RibbonGroup(title)
        self.lay.insertWidget(self.lay.count() - 1, g)
        return g


class Ribbon(QWidget):
    """File button + tab bar on one line; the selected tab's groups below. Double-click a tab to fold the ribbon
    to its tabs (more room for the work), double-click again to unfold."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('Ribbon')
        self.setAttribute(Qt.WA_StyledBackground)
        self.file = QToolButton()
        self.file.setObjectName('FileButton')
        self.file.setPopupMode(QToolButton.InstantPopup)
        self.tabs = QTabBar()
        self.tabs.setObjectName('RibbonTabs')
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.setUsesScrollButtons(False)
        self.stack = QStackedWidget()
        self.stack.setObjectName('RibbonBody')
        self.stack.setFixedHeight(96)
        self.tabs.currentChanged.connect(self._select)
        self.tabs.tabBarDoubleClicked.connect(lambda _: self.stack.setVisible(not self.stack.isVisible()))
        self.top = QHBoxLayout()
        self.top.setContentsMargins(0, 0, 0, 0)
        self.top.setSpacing(0)
        self.top.addWidget(self.file)
        self.top.addWidget(self.tabs)
        self.top.addStretch()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addLayout(self.top)
        lay.addWidget(self.stack)

    def _select(self, i: int):
        self.stack.setCurrentIndex(i)
        self.stack.show()

    def page(self, title: str) -> RibbonPage:
        p = RibbonPage()
        self.stack.addWidget(p)
        self.tabs.addTab(title)
        return p

    def add_corner(self, widget: QWidget) -> None:
        self.top.addWidget(widget)

"""Design system: colour tokens (light / dark), one style sheet, and icons from the Windows icon font.

Everything visual goes through here so the whole app reads as one product: a ribbon on top (as in Office), document
tabs below it (as in Acrobat), white surfaces on a soft grey canvas, one accent colour for what matters.
"""
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QApplication, QStyleFactory

LIGHT = dict(canvas='#F3F3F3', surface='#FFFFFF', alt='#F9F9F9', hover='#EDEDED', pressed='#E3E3E3',
             border='#E1E1E1', strong='#C9C9C9', text='#1B1B1B', muted='#616161', faint='#9A9A9A',
             accent='#0E7A6D', accent_hover='#0B6A5E', accent_text='#FFFFFF', accent_soft='#E1F2EF',
             selection='#CBE8E3', warn='#9D5D00', warn_soft='#FFF4CE', bad='#C42B1C', bad_soft='#FDE7E9',
             good='#0F7B0F', good_soft='#DFF6DD', shadow='#00000022', page='#E6E6E6')
DARK = dict(canvas='#1C1C1C', surface='#2B2B2B', alt='#262626', hover='#353535', pressed='#3D3D3D',
            border='#3A3A3A', strong='#4D4D4D', text='#F2F2F2', muted='#B5B5B5', faint='#808080',
            accent='#3CC4B0', accent_hover='#55D1BE', accent_text='#0B1F1C', accent_soft='#1D3B37',
            selection='#24534C', warn='#FCE100', warn_soft='#433519', bad='#FF99A4', bad_soft='#442726',
            good='#6CCB5F', good_soft='#293D2A', shadow='#00000066', page='#141414')

ICONS = dict(home='E80F', calendar='E787', clock='E823', add='E710', delete='E74D', edit='E70F', save='E74E',
             save_as='E792', download='E896', folder='E8B7', open_file='E8E5', document='E8A5', pdf='EA90',
             eye='E890', search='E721', settings='E713', refresh='E72C', prev='E76B', next='E76C', history='E81C',
             import_='E8B5', export='EDE1', phone='E717', pin='E707', chat='E8BD', table='E80A', week='E8C0',
             day='E8BF', bolt='E945', plane='E709', timer='E916', undo='E7A7', warning='E7BA', check='E930',
             info='E946', close='E711', print='E749', zoom_in='E8A3', zoom_out='E71F', fit='E9A6', more='E712',
             share='E72D', cup='EC32', report='E9F9', archive='E7B8', schedule='EE93', open_ext='E8A7',
             power='E7E8', library='E8F1', copy='E8C8', chart='E9D2', review='F0E3', checklist='EADF',
             cloud='E753', person='E77B', sync='E895', clear='E894', mark='E7C1')

_tokens = dict(LIGHT)
_icon_font: str | None = None


def tokens() -> dict:
    return _tokens


def color(name: str) -> QColor:
    return QColor(_tokens[name])


def _font_family() -> str | None:
    global _icon_font
    if _icon_font is None:
        families = set(QFontDatabase.families())
        _icon_font = next((f for f in ('Segoe Fluent Icons', 'Segoe MDL2 Assets') if f in families), '')
    return _icon_font or None


def icon(name: str, tint: str = 'text', size: int = 32) -> QIcon:
    """A glyph of the Windows icon font (Segoe Fluent Icons on Windows 11, MDL2 Assets on 10) as an icon.
    Without either font the icon is empty and buttons show only their text."""
    family = _font_family()
    result = QIcon()
    if not family or name not in ICONS:
        return result
    for mode, col in ((QIcon.Normal, color(tint) if tint in _tokens else QColor(tint)),
                      (QIcon.Disabled, color('faint')), (QIcon.Active, color(tint) if tint in _tokens else QColor(tint))):
        for scale in (1, 2):
            pm = QPixmap(size * scale, size * scale)
            pm.fill(Qt.transparent)
            pm.setDevicePixelRatio(scale)
            p = QPainter(pm)
            p.setRenderHint(QPainter.TextAntialiasing)
            f = QFont(family)
            f.setPixelSize(int(size * 0.8))
            p.setFont(f)
            p.setPen(col)
            p.drawText(QRect(0, 0, size, size), Qt.AlignCenter, chr(int(ICONS[name], 16)))
            p.end()
            result.addPixmap(pm, mode)
    return result


def system_dark() -> bool:
    app = QApplication.instance()
    return bool(app) and app.styleHints().colorScheme() == Qt.ColorScheme.Dark


def apply(app: QApplication, mode: str = 'system') -> None:
    """mode: 'system', 'light' or 'dark'."""
    global _tokens
    _tokens = DARK if mode == 'dark' or (mode == 'system' and system_dark()) else LIGHT
    t = _tokens
    app.setStyle(QStyleFactory.create('Fusion'))
    pal = QPalette()
    for role, key in ((QPalette.Window, 'canvas'), (QPalette.Base, 'surface'), (QPalette.AlternateBase, 'alt'),
                      (QPalette.Button, 'surface'), (QPalette.Text, 'text'), (QPalette.WindowText, 'text'),
                      (QPalette.ButtonText, 'text'), (QPalette.ToolTipBase, 'surface'), (QPalette.ToolTipText, 'text'),
                      (QPalette.Highlight, 'selection'), (QPalette.HighlightedText, 'text'), (QPalette.Link, 'accent'),
                      (QPalette.PlaceholderText, 'faint'), (QPalette.Mid, 'strong'), (QPalette.Midlight, 'border'),
                      (QPalette.Light, 'surface'), (QPalette.Dark, 'strong'), (QPalette.Accent, 'accent')):
        pal.setColor(role, QColor(t[key]))
    for role in (QPalette.Text, QPalette.WindowText, QPalette.ButtonText):
        pal.setColor(QPalette.Disabled, role, QColor(t['faint']))
    app.setPalette(pal)
    font = QFont('Segoe UI Variable Text' if 'Segoe UI Variable Text' in QFontDatabase.families() else 'Segoe UI')
    font.setPointSizeF(9.5)
    app.setFont(font)
    app.setStyleSheet(STYLE.format(**t))


STYLE = """
QWidget {{ color: {text}; }}
QMainWindow, QDialog {{ background: {canvas}; }}
QToolTip {{ background: {surface}; color: {text}; border: 1px solid {border}; padding: 4px 6px; }}

/* --- ribbon ------------------------------------------------------------------------------------------------ */
#Ribbon {{ background: {surface}; border-bottom: 1px solid {border}; }}
#RibbonTabs {{ background: transparent; }}
#RibbonTabs::tab {{ background: transparent; border: none; padding: 7px 14px 6px 14px; margin: 0 2px;
                    color: {muted}; font-weight: 500; }}
#RibbonTabs::tab:hover {{ color: {text}; }}
#RibbonTabs::tab:selected {{ color: {accent}; border-bottom: 3px solid {accent}; font-weight: 600; }}
#FileButton {{ background: {accent}; color: {accent_text}; border: none; border-radius: 4px; padding: 5px 16px;
               font-weight: 600; margin: 4px 6px 4px 8px; }}
#FileButton:hover {{ background: {accent_hover}; }}
#FileButton::menu-indicator {{ image: none; width: 0; }}
#RibbonBody {{ background: {surface}; }}
#RibbonGroup {{ background: transparent; border-right: 1px solid {border}; }}
#RibbonGroupTitle {{ color: {faint}; font-size: 8pt; }}
#RibbonGroup QToolButton {{ background: transparent; border: 1px solid transparent; border-radius: 4px;
                            padding: 3px 5px; }}
#RibbonGroup QToolButton:hover {{ background: {hover}; }}
#RibbonGroup QToolButton:pressed, #RibbonGroup QToolButton:checked {{ background: {accent_soft};
                            border-color: {selection}; }}
#RibbonGroup QToolButton::menu-indicator {{ subcontrol-position: bottom center; bottom: -2px; }}
#SearchBox {{ background: {alt}; border: 1px solid {border}; border-radius: 4px; padding: 4px 8px;
              min-width: 260px; margin: 3px 10px; }}
#SearchBox:focus {{ border: 1px solid {accent}; background: {surface}; }}

/* --- document tabs ------------------------------------------------------------------------------------------ */
#DocTabs::pane {{ border: none; background: {canvas}; }}
#DocTabs > QTabBar {{ background: {canvas}; }}
#DocTabs > QTabBar::tab {{ background: transparent; border: 1px solid transparent; border-bottom: none;
                           border-top-left-radius: 6px; border-top-right-radius: 6px; padding: 6px 12px;
                           margin: 6px 1px 0 1px; color: {muted}; min-width: 90px; }}
#DocTabs > QTabBar::tab:hover {{ background: {hover}; color: {text}; }}
#DocTabs > QTabBar::tab:selected {{ background: {surface}; color: {text}; border-color: {border};
                                    font-weight: 600; }}
#DocTabs > QTabBar::close-button {{ subcontrol-position: right; }}

/* --- surfaces ----------------------------------------------------------------------------------------------- */
#Page {{ background: {surface}; }}
#Canvas {{ background: {canvas}; }}
#Card {{ background: {surface}; border: 1px solid {border}; border-radius: 8px; }}
#Card:hover {{ border-color: {strong}; }}
#Tile {{ background: {surface}; border: 1px solid {border}; border-radius: 8px; }}
#Tile:hover {{ border-color: {accent}; background: {alt}; }}
#Tile[future="true"] {{ background: {alt}; }}
#Hero {{ font-size: 20pt; font-weight: 600; }}
#H1 {{ font-size: 15pt; font-weight: 600; }}
#H2 {{ font-size: 11pt; font-weight: 600; }}
#Muted {{ color: {muted}; }}
#Faint {{ color: {faint}; }}
#Stat {{ font-size: 15pt; font-weight: 600; }}
#StatLabel {{ color: {muted}; font-size: 8.5pt; }}
#Chip {{ border-radius: 9px; padding: 1px 8px; font-size: 8.5pt; font-weight: 600; }}
#Chip[tone="good"] {{ background: {good_soft}; color: {good}; }}
#Chip[tone="warn"] {{ background: {warn_soft}; color: {warn}; }}
#Chip[tone="bad"] {{ background: {bad_soft}; color: {bad}; }}
#Chip[tone="info"] {{ background: {accent_soft}; color: {accent}; }}
#Chip[tone="none"] {{ background: {hover}; color: {muted}; }}
#Range {{ background: {alt}; border: 1px solid {border}; border-radius: 6px; }}
#InfoBar {{ background: {accent_soft}; border: 1px solid {selection}; border-radius: 6px; }}
#WarnBar {{ background: {warn_soft}; border: 1px solid {warn_soft}; border-radius: 6px; }}
QToolButton[bare="true"]::menu-indicator {{ image: none; width: 0; }}
#Library {{ background: {surface}; border: none; border-right: 1px solid {border}; }}
#Library::item {{ padding: 5px 4px; border-radius: 4px; }}
#Library::item:hover {{ background: {hover}; }}
#Library::item:selected {{ background: {accent_soft}; color: {text}; }}
#PreviewArea {{ background: {page}; border: none; }}
#PreviewBar {{ background: {surface}; border-bottom: 1px solid {border}; }}
#Nav {{ background: {surface}; border: none; border-right: 1px solid {border}; outline: none; }}
#Nav::item {{ padding: 8px 10px; border-radius: 4px; margin: 1px 6px; }}
#Nav::item:hover {{ background: {hover}; }}
#Nav::item:selected {{ background: {accent_soft}; color: {text}; font-weight: 600; }}

/* --- controls ----------------------------------------------------------------------------------------------- */
QPushButton {{ background: {surface}; border: 1px solid {strong}; border-radius: 4px; padding: 5px 14px;
               min-height: 18px; }}
QPushButton:hover {{ background: {hover}; }}
QPushButton:pressed {{ background: {pressed}; }}
QPushButton:disabled {{ color: {faint}; border-color: {border}; }}
QPushButton:default, QPushButton[accent="true"] {{ background: {accent}; color: {accent_text};
                                                   border-color: {accent}; font-weight: 600; }}
QPushButton:default:hover, QPushButton[accent="true"]:hover {{ background: {accent_hover}; }}
QPushButton[flat="true"] {{ border-color: transparent; background: transparent; color: {accent}; }}
QPushButton[flat="true"]:hover {{ background: {accent_soft}; }}
QPushButton::menu-indicator {{ subcontrol-position: right center; right: 6px; }}
QToolButton {{ border: 1px solid transparent; border-radius: 4px; padding: 3px; background: transparent; }}
QToolButton:hover {{ background: {hover}; }}
QToolButton:checked {{ background: {accent_soft}; border-color: {selection}; }}
#Segment QToolButton {{ border: 1px solid {strong}; border-radius: 0; padding: 4px 12px; background: {surface}; }}
#Segment QToolButton:first-child {{ border-top-left-radius: 4px; border-bottom-left-radius: 4px; }}
#Segment QToolButton:last-child {{ border-top-right-radius: 4px; border-bottom-right-radius: 4px; }}
#Segment QToolButton:checked {{ background: {accent}; color: {accent_text}; border-color: {accent}; }}
QLineEdit, QSpinBox, QDoubleSpinBox, QDateEdit, QComboBox, QTextEdit, QPlainTextEdit {{
    background: {surface}; border: 1px solid {strong}; border-bottom: 1px solid {muted}; border-radius: 4px;
    padding: 4px 6px; selection-background-color: {selection}; selection-color: {text}; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QDateEdit:focus, QComboBox:focus {{
    border-bottom: 2px solid {accent}; }}
QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled, QDateEdit:disabled, QComboBox:disabled {{
    color: {faint}; background: {alt}; border-color: {border}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: {surface}; border: 1px solid {border}; selection-background-color: {accent_soft};
                               selection-color: {text}; outline: none; }}
QCheckBox {{ spacing: 8px; }}
QTabWidget::pane {{ border: 1px solid {border}; border-radius: 6px; background: {surface}; top: -1px; }}
QTabBar::tab {{ padding: 6px 14px; border: none; color: {muted}; background: transparent; }}
QTabBar::tab:selected {{ color: {text}; border-bottom: 2px solid {accent}; font-weight: 600; }}
QTabBar::tab:hover {{ color: {text}; }}
QTableView, QTableWidget, QTreeView, QTreeWidget, QListWidget, QTextBrowser {{
    background: {surface}; border: 1px solid {border}; border-radius: 6px; gridline-color: {border};
    selection-background-color: {selection}; selection-color: {text}; alternate-background-color: {alt}; }}
QHeaderView::section {{ background: {alt}; color: {muted}; border: none; border-right: 1px solid {border};
                        border-bottom: 1px solid {border}; padding: 5px 6px; font-weight: 600; }}
QTableCornerButton::section {{ background: {alt}; border: none; }}
QMenu {{ background: {surface}; border: 1px solid {border}; padding: 4px; }}
QMenu::item {{ padding: 6px 28px 6px 12px; border-radius: 4px; }}
QMenu::item:selected {{ background: {hover}; }}
QMenu::item:disabled {{ color: {faint}; }}
QMenu::separator {{ height: 1px; background: {border}; margin: 4px 8px; }}
QMenu::icon {{ padding-left: 8px; }}
QStatusBar {{ background: {surface}; border-top: 1px solid {border}; color: {muted}; }}
QStatusBar::item {{ border: none; }}
QSplitter::handle {{ background: {canvas}; }}
QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {strong}; border-radius: 4px; min-height: 30px; margin: 2px 3px; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {strong}; border-radius: 4px; min-width: 30px; margin: 3px 2px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
QProgressBar {{ border: none; background: {hover}; border-radius: 3px; height: 6px; text-align: center; }}
QProgressBar::chunk {{ background: {accent}; border-radius: 3px; }}
QCalendarWidget QToolButton {{ color: {text}; padding: 4px 8px; }}
QCalendarWidget QWidget#qt_calendar_navigationbar {{ background: {surface}; }}
"""

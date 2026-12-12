"""Design system: colour tokens (light / dark), one style sheet, and icons from the Windows icon font.

Everything visual goes through here so the whole app reads as one product: a ribbon on top (as in Office), document
tabs below it (as in Acrobat), white cards on a warm light canvas with one clear blue for what matters (light), or
near-black surfaces on true black (dark). The theme can change while the app runs: icons are drawn on demand in the
current colours.
"""
from contextlib import contextmanager

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QIconEngine, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QApplication, QStyleFactory

# greys are pure greys (no tint) and the steps between them are small: calm, low-contrast surfaces
LIGHT = dict(canvas='#F3F3F3', surface='#FFFFFF', alt='#F8F8F8', hover='#EFEFEF', pressed='#E5E5E5',
             border='#E2E2E2', strong='#C6C6C6', text='#262626', muted='#666666', faint='#8E8E8E',
             accent='#0A66C2', accent_hover='#004182', accent_text='#FFFFFF', accent_soft='#E8F1FB',
             selection='#D3E5F8', warn='#8A5A10', warn_soft='#FBF3E2', bad='#B42318', bad_soft='#FBEDEC',
             good='#1E7A45', good_soft='#E8F4EC', shadow='#00000022', page='#EBEBEB',
             chart_a='#0A66C2', chart_b='#D9730D', chart_over='#D92D20')
DARK = dict(canvas='#202020', surface='#2B2B2B', alt='#272727', hover='#343434', pressed='#3C3C3C',
            border='#3A3A3A', strong='#525252', text='#E4E4E4', muted='#A8A8A8', faint='#7A7A7A',
            accent='#71B7FB', accent_hover='#9DCCFC', accent_text='#0E0E0E', accent_soft='#2A3440',
            selection='#2F4459', warn='#E8C170', warn_soft='#3A3426', bad='#EE8F8F', bad_soft='#3D2C2C',
            good='#8CCB9F', good_soft='#2A372E', shadow='#00000088', page='#1A1A1A',
            chart_a='#4A9FF0', chart_b='#D27A1E', chart_over='#F04438')

# one colour per activity everywhere (week view, day bar, charts), in this fixed order; validated for colour-blind
# separation between neighbours (also last-to-first, as in a pie) in both themes
ACTIVITY_ORDER = ('office', 'phone_call', 'remote', 'in_person_meeting', 'online_meeting', 'trip')
LIGHT.update(act_office='#257DE0', act_phone_call='#F47230', act_remote='#00B894', act_in_person_meeting='#F2A600',
             act_online_meeting='#EE7FAC', act_trip='#8A6A4F',
             place_hybrid='#8B6FE8')  # hybrid day: office and remote hours
DARK.update(act_office='#338CED', act_phone_call='#E76624', act_remote='#00A888', act_in_person_meeting='#D28E05',
            act_online_meeting='#E24D8B', act_trip='#A88466', place_hybrid='#9D86F0')

ICONS = dict(home='E80F', calendar='E787', clock='E823', add='E710', delete='E74D', edit='E70F', save='E74E',
             save_as='E792', download='E896', folder='E8B7', open_file='E8E5', document='E8A5', pdf='EA90',
             eye='E890', search='E721', settings='E713', refresh='E72C', prev='E76B', next='E76C', history='E81C',
             import_='E8B5', export='EDE1', phone='E717', pin='E707', chat='E8BD', table='E80A', week='E8C0',
             day='E8BF', bolt='E945', plane='E709', timer='E916', undo='E7A7', warning='E7BA', check='E930',
             info='E946', close='E711', print='E749', zoom_in='E8A3', zoom_out='E71F', fit='E9A6', more='E712',
             share='E72D', cup='EC32', report='E9F9', archive='E7B8', schedule='EE93', open_ext='E8A7',
             power='E7E8', library='E8F1', copy='E8C8', chart='E9D2', review='F0E3', checklist='EADF',
             cloud='E753', person='E77B', sync='E895', clear='E894', mark='E7C1', sun='E706', moon='E708', work='E821', people='E716', video='E714', arrow='E72A', bell='EA8F')

_tokens = dict(LIGHT)
_mode = 'light'
_icon_font: str | None = None


def tokens() -> dict:
    return _tokens


def color(name: str) -> QColor:
    return QColor(_tokens[name]) if name in _tokens else QColor(name)


@contextmanager
def light_colors():
    """Paint with the light colours whatever the app shows (for PDF and print)."""
    global _tokens
    saved, _tokens = _tokens, dict(LIGHT)
    try:
        yield
    finally:
        _tokens = saved


def activity_color(key: str) -> QColor:
    return color(f'act_{key}') if f'act_{key}' in _tokens else color('faint')


def ink_on(fill: QColor) -> QColor:
    """Readable text colour on a filled shape: near-black on light fills, white on dark ones."""
    lum = 0.2126 * fill.redF() ** 2.2 + 0.7152 * fill.greenF() ** 2.2 + 0.0722 * fill.blueF() ** 2.2
    return QColor('#1A1A1A') if lum > 0.3 else QColor('#FFFFFF')


def is_dark() -> bool:
    return _mode == 'dark'


def _font_family() -> str | None:
    global _icon_font
    if _icon_font is None:
        families = set(QFontDatabase.families())
        _icon_font = next((f for f in ('Segoe Fluent Icons', 'Segoe MDL2 Assets') if f in families), '')
    return _icon_font or None


class _Glyph(QIconEngine):
    """Draws the glyph when asked, in the colour of the current theme: a theme change needs only a repaint."""

    def __init__(self, glyph: str, tint: str):
        super().__init__()
        self.glyph, self.tint = glyph, tint

    def paint(self, painter, rect, mode, state):
        painter.save()
        painter.setRenderHint(QPainter.TextAntialiasing)
        f = QFont(_font_family())
        f.setPixelSize(max(1, int(min(rect.width(), rect.height()) * 0.8)))
        painter.setFont(f)
        painter.setPen(color('faint') if mode == QIcon.Disabled else color(self.tint))
        painter.drawText(rect, Qt.AlignCenter, self.glyph)
        painter.restore()

    def pixmap(self, size, mode, state):
        pm = QPixmap(size)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        self.paint(p, QRect(0, 0, size.width(), size.height()), mode, state)
        p.end()
        return pm

    def clone(self):
        return _Glyph(self.glyph, self.tint)


def icon(name: str, tint: str = 'text', size: int = 32) -> QIcon:
    """A glyph of the Windows icon font (Segoe Fluent Icons on Windows 11, MDL2 Assets on 10) as an icon, tinted
    with a colour token. Without either font the icon is empty and buttons show only their text."""
    if not _font_family() or name not in ICONS:
        return QIcon()
    return QIcon(_Glyph(chr(int(ICONS[name], 16)), tint))


def spin(button, name: str = 'refresh', tint: str = 'text', size: int = 18) -> None:
    """Turn a button's icon round and round (work in progress) until stop_spin() or the button goes away."""
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QTransform
    if getattr(button, '_spin', None):
        return
    base = icon(name, tint).pixmap(size * 2, size * 2)
    state = {'angle': 0}

    def turn():
        state['angle'] = (state['angle'] + 30) % 360
        pm = base.transformed(QTransform().rotate(state['angle']), Qt.SmoothTransformation)
        side = base.width()
        pm = pm.copy((pm.width() - side) // 2, (pm.height() - side) // 2, side, side)  # keep it centred
        button.setIcon(QIcon(pm))
    timer = QTimer(button)
    timer.timeout.connect(turn)
    timer.start(60)
    button._spin = (timer, button.icon())


def stop_spin(button) -> None:
    spinning = getattr(button, '_spin', None)
    if spinning:
        spinning[0].stop()
        button.setIcon(spinning[1])
        button._spin = None


def system_dark() -> bool:
    app = QApplication.instance()
    return bool(app) and app.styleHints().colorScheme() == Qt.ColorScheme.Dark


def apply(app: QApplication, mode: str = 'system') -> None:
    """mode: 'system', 'light' or 'dark'."""
    global _tokens, _mode
    _mode = 'dark' if mode == 'dark' or (mode == 'system' and system_dark()) else 'light'
    _tokens = DARK if _mode == 'dark' else LIGHT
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
    for w in app.allWidgets():  # icons and custom painting pick up the new colours
        w.update()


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
#RibbonTabs::tab:selected {{ color: {accent}; border-bottom: 3px solid {accent}; }}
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
#SearchBox {{ background: {alt}; border: 1px solid {border}; border-radius: 15px; padding: 3px 12px 3px 4px;
              min-width: 300px; min-height: 22px; }}
#SearchBox:focus {{ border: 1px solid {accent}; background: {surface}; }}
#ThemeToggle {{ margin: 4px 8px 4px 0; padding: 4px; border-radius: 15px; }}

/* --- document tabs: the tabs sit on a framed sheet; the selected one opens into it --------------------------- */
#DocTabs::pane {{ border: 1px solid {border}; border-radius: 8px; border-top-left-radius: 0; background: {surface};
                  top: -1px; }}
#DocTabs > QTabBar {{ background: transparent; }}
#DocTabs > QTabBar::tab {{ background: transparent; border: 1px solid transparent; border-bottom: none;
                           border-top-left-radius: 8px; border-top-right-radius: 8px; padding: 7px 14px;
                           margin: 0 2px 0 0; color: {muted}; min-width: 90px; }}
#DocTabs > QTabBar::tab:hover {{ background: {hover}; color: {text}; }}
#DocTabs > QTabBar::tab:selected {{ background: {surface}; color: {text}; border-color: {border};
                                    margin-bottom: -1px; }}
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
#Library {{ background: {surface}; border: none; border-right: 1px solid {border}; border-radius: 0;
            padding: 6px 4px; }}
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
/* no font-weight on states (:default, :selected): Qt sizes widgets with the plain font, bold text would be cut */
QPushButton:default, QPushButton[accent="true"] {{ background: {accent}; color: {accent_text};
                                                   border-color: {accent}; }}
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
QTabBar::tab:selected {{ color: {text}; border-bottom: 2px solid {accent}; }}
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

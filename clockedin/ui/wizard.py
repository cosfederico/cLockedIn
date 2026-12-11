"""First-run wizard (plan §11.12): an empty app asks for everything it needs; nothing personal is shipped."""
import holidays
from PySide6.QtCore import QLocale
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QLabel, QLineEdit, QMessageBox, QVBoxLayout,
                               QWizard, QWizardPage)

from clockedin import db
from clockedin.archive import store
from clockedin.db import get_setting, set_setting
from clockedin.docs.labels import LANGUAGES
from clockedin.docs.pdf import find_soffice
from clockedin.i18n import APP_LANGUAGES
from clockedin.ui.schedule_dialog import BaseWeek
from clockedin.ui.translator import tr_error
from clockedin.ui.widgets import CountryBox, PositionField, Switch

STANDARD = {d: [('09:00', '13:00'), ('14:00', '18:00')] for d in range(5)}


def system_country() -> str | None:
    """The country of the Windows region, if the holidays package knows it."""
    name = QLocale.system().name()  # e.g. it_IT
    code = name.split('_')[-1].upper() if '_' in name else None
    return code if code in holidays.list_supported_countries() else None


class Page(QWizardPage):
    def __init__(self, title: str, text: str = ''):
        super().__init__()
        self.setTitle(title)
        if text:
            self.setSubTitle(text)
        self.form = QFormLayout(self)


class FirstRunWizard(QWizard):
    def __init__(self, conn, parent=None):
        super().__init__(parent)
        self.conn = conn
        self.setWindowTitle(self.tr('Welcome to cLockedIn'))
        self.setWizardStyle(QWizard.ModernStyle)

        p = Page(self.tr('Languages'), self.tr('cLockedIn records your working hours and prepares your monthly '
                                               'timesheets. You can change everything later in Settings.'))
        self.app_lang, self.doc_lang = QComboBox(), QComboBox()
        for box, options, default in ((self.app_lang, APP_LANGUAGES, 'it' if QLocale.system().language() ==
                                       QLocale.Italian else 'en'), (self.doc_lang, LANGUAGES, 'it')):
            for code, name in options.items():
                box.addItem(name, code)
            box.setCurrentIndex(box.findData(default))
        p.form.addRow(self.tr('App language'), self.app_lang)
        p.form.addRow(self.tr('Document language'), self.doc_lang)
        self.addPage(p)

        p = Page(self.tr('About you'), self.tr('Your surname appears in the document titles and file names.'))
        self.first, self.surname = QLineEdit(), QLineEdit()
        p.form.addRow(self.tr('First name'), self.first)
        p.form.addRow(self.tr('Surname'), self.surname)
        self.addPage(p)

        p = Page(self.tr('Working hours'), self.tr('Your usual week. Different days or periods (e.g. a shorter '
                                                   'Friday) can be added later in File → Work schedule.'))
        self.week = BaseWeek(STANDARD)
        lay = QVBoxLayout()
        lay.addWidget(self.week)
        p.form.addRow(lay)
        self.addPage(p)

        p = Page(self.tr('Holidays and office'))
        self.country = CountryBox(system_country())
        self.office = PositionField()
        self.use_location = Switch(self.tr('Place from location'))
        self.use_location.setToolTip(self.tr('Office or remote, from your position; only the decision is kept, '
                                             'never the position'))
        p.form.addRow(self.tr('Public holidays (country)'), self.country)
        p.form.addRow(self.tr('Office position (optional)'), self.office)
        p.form.addRow('', self.use_location)
        self.addPage(p)

        p = Page(self.tr('Documents and reminders'))
        self.archive = QLineEdit(str(store.archive_root(conn)))
        p.form.addRow(self.tr('Archive folder'), self.archive)
        p.form.addRow(QLabel(self.tr('PDF export: LibreOffice found.') if find_soffice() else
                             self.tr('PDF export needs LibreOffice (free); DOCX works without it.')))
        self.checks = {}
        for key, label, tip in (
                ('autostart', 'Start with Windows', 'Starts in the tray when you sign in'),
                ('reminders.enabled', 'Enable notifications', 'Reminders to record arrival and departure'),
                ('autofill.enabled', 'Autofill times',
                 'Arrival = first start of the day, departure = when you quit; marked for you to check')):
            box = Switch(self.tr(label))
            box.setToolTip(self.tr(tip))
            box.setChecked(bool(get_setting(conn, key)))
            self.checks[key] = box
            p.form.addRow('', box)
        self.addPage(p)

        p = Page(self.tr('Ready'), self.tr('Existing timesheets (Word or Excel) can be imported now or any time '
                                           'from the Import button.'))
        self.import_now = QCheckBox(self.tr('Import my existing timesheets now'))
        p.form.addRow('', self.import_now)
        self.addPage(p)
        self.resize(720, 520)

    def validateCurrentPage(self) -> bool:
        try:
            if self.currentPage() is self.page(2) and not any(self.week.value().values()):
                raise ValueError(self.tr('The week needs at least one working day.'))
            if self.currentPage() is self.page(2):
                self.week.value()
        except ValueError as e:
            QMessageBox.warning(self, self.windowTitle(), tr_error(e))
            return False
        return True

    def save(self) -> None:
        """Write the answers: settings and the first work schedule."""
        lat, lon = self.office.value()
        with db.transaction(self.conn):
            t = db.add_template(self.conn, 'Standard')
            db.replace_rules(self.conn, t, BaseWeek.to_rules(self.week.value()))
            for key, value in (('schedule.active_template_id', t), ('app.language', self.app_lang.currentData()),
                               ('doc.language', self.doc_lang.currentData()),
                               ('user.first_name', self.first.text().strip()),
                               ('user.surname', self.surname.text().strip()),
                               ('holidays.country', self.country.code()),
                               ('office.lat', lat), ('office.lon', lon),
                               ('geolocation.enabled', self.use_location.isChecked() and lat is not None),
                               ('archive.root', self.archive.text().strip() or None),
                               *((k, b.isChecked()) for k, b in self.checks.items())):
                set_setting(self.conn, key, value)

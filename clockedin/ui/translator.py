"""Install the app language: the JSON translations of clockedin.i18n plus Qt's own (standard buttons, dialogs)."""
from PySide6.QtCore import QCoreApplication, QLibraryInfo, QTranslator

from clockedin import i18n


class JsonTranslator(QTranslator):
    def __init__(self, table: dict[str, str]):
        super().__init__()
        self.table = table

    def translate(self, context, source, disambiguation=None, n=-1):
        return self.table.get(source)  # None (a null string) = not translated: Qt falls back to the source

    def isEmpty(self):
        return not self.table


def install(app, lang: str) -> None:
    if lang == 'en':
        return
    qt = QTranslator(app)
    if qt.load(f'qtbase_{lang}', QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(qt)
    app._json_translator = JsonTranslator(i18n.load(lang))  # keep a reference: Qt doesn't own it
    app.installTranslator(app._json_translator)


def tr_error(e) -> str:
    """Error messages raised in the core (static English text) shown in the app language."""
    return QCoreApplication.translate('errors', str(e))

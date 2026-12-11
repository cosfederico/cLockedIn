"""Windows notifications with buttons ("toasts") through the WinRT API: nothing extra to install, the packages
are bundled. Windows shows them under the name and icon registered for AUMID in HKCU (the uninstaller removes
the key). Only one is shown at a time: a new one replaces the last."""
import ctypes
import winreg
from xml.sax.saxutils import escape, quoteattr

AUMID = 'cLockedIn'


class Toaster:
    def __init__(self, icon: str, on_activated, aumid: str = AUMID):
        """`on_activated(argument)` is called from a WinRT thread when the toast or one of its buttons is clicked."""
        from winrt.windows.ui.notifications import ToastNotificationManager
        self.aumid = aumid
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(aumid)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf'Software\Classes\AppUserModelId\{aumid}') as key:
            winreg.SetValueEx(key, 'DisplayName', 0, winreg.REG_SZ, 'cLockedIn')
            winreg.SetValueEx(key, 'IconUri', 0, winreg.REG_SZ, icon)
        self.notifier = ToastNotificationManager.create_toast_notifier_with_id(aumid)
        self.on_activated = on_activated
        self.current = None  # kept alive: its click handler must outlive this call

    @staticmethod
    def xml(text: str, body: str, buttons: list[tuple[str, str]]) -> str:
        """`body`: argument of a click on the toast itself; `buttons`: (label, argument), at most 5."""
        actions = ''.join(f'<action content={quoteattr(label)} arguments={quoteattr(arg)}/>' for label, arg in buttons)
        return (f'<toast launch={quoteattr(body)} duration="{"long" if buttons else "short"}"><visual>'
                f'<binding template="ToastGeneric"><text>{escape(text)}</text></binding></visual>'
                + (f'<actions>{actions}</actions>' if actions else '') + '</toast>')

    def show(self, text: str, body: str, buttons: list[tuple[str, str]]):
        from winrt.windows.data.xml.dom import XmlDocument
        from winrt.windows.ui.notifications import ToastActivatedEventArgs, ToastNotification
        doc = XmlDocument()
        doc.load_xml(self.xml(text, body, buttons))
        toast = ToastNotification(doc)
        toast.tag, toast.group = 'notice', 'clockedin'  # same tag: replaces the previous one
        toast.add_activated(lambda _toast, args: self.on_activated(ToastActivatedEventArgs._from(args).arguments))
        self.notifier.show(toast)
        self.current = toast

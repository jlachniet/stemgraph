import sys

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QIcon, QWindow
from PySide6.QtWidgets import QApplication

from assets import ASSET_DIR
from mvsep.api.catalog import catalog
from theme import MENU_STYLE
from ui.window.window import MainWindow

LOGO = ASSET_DIR / "logo.svg"

if sys.platform == "win32":
    # Without its own app ID, Windows groups the window under python.exe and shows Python's taskbar icon.
    import ctypes
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("stemgraph")


class MenuWindowStyle(QObject):
    """Windows 11 draws popup menus with a thin border and large rounded corners; use no border and small corners.

    Qt sets these itself when a menu's native window is shown, so they're re-applied whenever a popup window is
    exposed (drawn), which comes after that.
    """

    DWMWA_WINDOW_CORNER_PREFERENCE = 33
    DWMWCP_ROUNDSMALL = 3
    DWMWA_BORDER_COLOR = 34
    DWMWA_COLOR_NONE = 0xFFFFFFFE

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Expose and isinstance(obj, QWindow) and obj.type() == Qt.Popup:
            hwnd = int(obj.winId())
            for attribute, value in [
                (self.DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.c_int(self.DWMWCP_ROUNDSMALL)),
                (self.DWMWA_BORDER_COLOR, ctypes.c_uint(self.DWMWA_COLOR_NONE)),
            ]:
                # Fails harmlessly before Windows 11.
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(value), 4)
        return False


def project_to_open(arguments: list[str]) -> str | None:
    """The project file to open at startup, given the app's arguments after Qt has taken its own: the file Explorer
    passes when a .sgp is opened, or None to show the start panel."""
    return arguments[1] if len(arguments) > 1 else None


def main() -> int:
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(LOGO)))
    app.setStyleSheet(MENU_STYLE)
    # Qt animates an opening dropdown with a picture of its list taken before ChoiceField.showPopup has scrolled it to
    # the top or shortened it, so the list would jump when the animation ends. Open it as it will look instead.
    app.setEffectEnabled(Qt.UI_AnimateCombo, False)
    if sys.platform == "win32":
        menu_window_style = MenuWindowStyle()
        app.installEventFilter(menu_window_style)
    catalog().load_saved()  # MVSEP's models as last fetched, for MVSEP nodes, until a fresh list arrives
    catalog().refresh()
    window = MainWindow()
    window.resize(1200, 800)
    window.show()
    path = project_to_open(app.arguments())
    if not path or not window.open_file(path):
        window.show_start()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())

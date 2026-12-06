"""The app's own small dialogs: messages, questions and the Build dialog."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFileDialog, QLabel, QVBoxLayout

from document.graph import Graph
from dsp import formats
from strings import app_text, build_text, file_text
from ui import export

DIALOG_MARGIN = 16  # space around and between the contents of the app's own dialogs


def message(parent, text: str, buttons, default, labels: dict | None = None) -> QDialogButtonBox.StandardButton:
    """Show `text` with the given standard buttons, optionally relabelled; returns the one clicked, or Cancel
    for Esc and ✕.

    A plain dialog rather than a QMessageBox, which keeps space for an icon even when it has none.
    """
    dialog = QDialog(parent)
    dialog.setWindowTitle(app_text.APP_NAME)
    box = QDialogButtonBox(buttons)
    for button, label in (labels or {}).items():
        box.button(button).setText(label)
    box.button(default).setDefault(True)
    choice = QDialogButtonBox.Cancel
    def chosen(button) -> None:
        nonlocal choice
        choice = box.standardButton(button)
        dialog.accept()
    box.clicked.connect(chosen)

    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(DIALOG_MARGIN, DIALOG_MARGIN, DIALOG_MARGIN, DIALOG_MARGIN)
    layout.setSpacing(DIALOG_MARGIN)
    label = QLabel(text)
    label.setTextFormat(Qt.PlainText)  # file names could otherwise be taken for HTML
    layout.addWidget(label)
    layout.addWidget(box)
    dialog.setFixedSize(dialog.sizeHint())
    dialog.exec()
    return choice


def ask_to_save(parent, name: str) -> QDialogButtonBox.StandardButton:
    """Ask "Save changes to <name>?". Returns Save, Discard ("Don't Save") or Cancel (also for Esc and ✕)."""
    buttons = QDialogButtonBox.Save | QDialogButtonBox.Discard | QDialogButtonBox.Cancel
    labels = {QDialogButtonBox.Discard: file_text.DONT_SAVE}
    return message(parent, file_text.SAVE_CHANGES.format(name=name), buttons, QDialogButtonBox.Save, labels)


def show_error(parent, text: str) -> None:
    message(parent, text, QDialogButtonBox.Ok, QDialogButtonBox.Ok)


def ask_to_replace(parent, names: list[str]) -> bool:
    """Ask before replacing files in the export folder. True means replace them."""
    listed = "\n".join(build_text.REPLACE_ITEM.format(file=name) for name in names)
    text = (build_text.REPLACE_ONE if len(names) == 1 else build_text.REPLACE_MANY).format(files=listed)
    labels = {QDialogButtonBox.Yes: build_text.REPLACE_BUTTON}
    choice = message(parent, text, QDialogButtonBox.Yes | QDialogButtonBox.Cancel, QDialogButtonBox.Cancel, labels)
    return choice == QDialogButtonBox.Yes


def choose_export_folder(parent, start: str) -> str:
    """Ask for the folder to export to. Returns "" if cancelled."""
    return QFileDialog.getExistingDirectory(parent, file_text.EXPORT_FOLDER_TITLE, start)


def choose_build(parent, graph: Graph, name: str, folder: str,
                 chosen_format: formats.Export) -> export.BuildChoice | None:
    """Show the Build dialog: the Outputs to build, the folder and the format. None if cancelled."""
    return export.choose(parent, graph, name, folder, chosen_format,
                         lambda dialog, start: choose_export_folder(dialog, start))


def ask_to_move_to_trash(parent, text: str, button: str) -> bool:
    """Ask before moving saved MVSEP results to the Recycle Bin. True means go ahead."""
    labels = {QDialogButtonBox.Yes: button}
    choice = message(parent, text, QDialogButtonBox.Yes | QDialogButtonBox.Cancel, QDialogButtonBox.Cancel, labels)
    return choice == QDialogButtonBox.Yes

"""For NodeItem: the widgets that edit its fields, where they sit, and choosing an Input's file."""

import math
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFontMetricsF
from PySide6.QtWidgets import QApplication, QFileDialog, QGraphicsProxyWidget, QPushButton, QWidget

from canvas.node.fields import CAPTION_GAP, CheckField, TextField, auto_label, choice_field
from canvas.node.sliders import LevelField, PanField, SliderField
from document.field_values import (
    ALIGNED,
    AUTO_CHOICE,
    CHOICES,
    DEFAULT_NOT_FIRST,
    LEVELS,
    PANS,
    TOGGLES,
    checkbox_value,
    is_checked,
)
from document.graph import GRID
from document.node_types import NODE_TYPES
from preferences import LAST_AUDIO_DIR_KEY, app_settings
from strings import file_text, node_text
from theme import FIELD_STYLE
from ui.audio_files import AUDIO_FILTER

TOGGLE_LABELS = {  # checkbox fields: label, hover text
    "whiten": (node_text.WHITEN, node_text.WHITEN_TIP),
    "cuts": (node_text.FIND_CUTS, node_text.FIND_CUTS_TIP),
    "match": (node_text.MATCH_LEVEL, node_text.MATCH_LEVEL_TIP),
    "eq": (node_text.MATCH_EQ, node_text.MATCH_EQ_TIP),
    "dynamics": (node_text.MATCH_DYNAMICS, node_text.MATCH_DYNAMICS_TIP),
}
CAPTION_MAX = 0.45  # of a node's width past the indent: longer captions (an MVSEP option's) are cut short
SUBOPTION_INDENT = GRID  # how far a suboption (one another field shows or hides) sits right of the others


class FieldWidgets:
    """For NodeItem: the widgets that edit its fields, where they sit, and choosing an Input's file."""

    def _add_field(self, name: str) -> None:
        if name == "name":
            widget = self._name_field()
        elif name in CHOICES:
            widget = self._choice_field(name)
        elif name in TOGGLES:
            widget = self._check_field(name)
        elif name in LEVELS:
            widget = self._slider_field(LevelField(name, self.node.values.get(name, "")))
        elif name in PANS:
            widget = self._slider_field(PanField(name, self.node.values.get(name, "")))
        else:
            widget = self._file_field()
        self._add_widget(name, widget)

    def _add_widget(self, name: str, widget: QWidget) -> None:
        # Captioned fields sit to the right of their caption ("Name:"). A checkbox starts where captions do.
        caption = self.captions.get(name)
        indent = self._indent(name)
        left = self._box_left(name) if caption else indent + 8 if name in TOGGLES else indent + 6
        widget.setStyleSheet(FIELD_STYLE)
        # Embedded widgets are drawn over their window background colour; without this, the square behind the
        # rounded corners shows as dark specks against the node body.
        widget.setAttribute(Qt.WA_TranslucentBackground)
        widget.setFixedSize(self.width - left - 6, GRID - 4)
        proxy = QGraphicsProxyWidget(self)
        proxy.setWidget(widget)
        proxy.setPos(left, 0)  # _place_fields puts it in its row
        self.field_items[name] = proxy

    def _indent(self, name: str) -> int:
        return SUBOPTION_INDENT if name in self.suboptions else 0

    def _box_left(self, name: str) -> int:
        """Where a captioned field's box starts: after its caption, which starts 8px in, past any indent."""
        indent = self._indent(name)
        width = self._text_width(self.captions[name])
        return indent + 8 + min(width, round((self.width - indent) * CAPTION_MAX)) + CAPTION_GAP

    @staticmethod
    def _text_width(text: str) -> int:
        # Rounded up: a caption given its width rounded down is a fraction of a pixel short, and gets cut short.
        return math.ceil(QFontMetricsF(QApplication.font()).horizontalAdvance(text))

    def _later(self, action) -> None:
        """Run `action(scene)` once the field that asked has finished emitting: it may rebuild this node."""
        QTimer.singleShot(0, lambda: self.scene() and action(self.scene()))

    def _name_field(self) -> QWidget:
        field = TextField(self.node.values.get("name", ""))
        field.textChanged.connect(lambda text: self.scene().set_value(self.node.id, "name", text))
        field.editingFinished.connect(lambda: self.scene() and self.scene().commit())  # typing is one undo step
        self.name_field = field
        return field

    def show_default_name(self, name: str) -> None:
        """Show `name` greyed out in the empty Name box: what the node is called while the box is blank."""
        self.name_field.setPlaceholderText(name)

    def _choice_field(self, name: str) -> QWidget:
        field = choice_field(name, CHOICES[name], self.node.values.get(name, ""), name in DEFAULT_NOT_FIRST)
        field.currentIndexChanged.connect(
            lambda index: self.scene().set_value(self.node.id, name, field.itemData(index))
        )
        return field

    def show_auto_alignment(self, already: bool) -> None:
        """Name what a Match Stems to Mix node's Auto alignment stands for: Already aligned if every stem is known to
        be aligned with the mix, otherwise the alignment it uses on those that aren't."""
        proxy = self.field_items.get("alignment")
        if proxy is not None:
            labels = {choice: label for choice, label, _ in CHOICES["alignment"]}
            proxy.widget().show_auto_choice(auto_label("alignment", labels, ALIGNED if already else
                                                       AUTO_CHOICE["alignment"]))

    def _check_field(self, name: str) -> QWidget:
        label, tip = TOGGLE_LABELS[name]
        field = CheckField(label)
        field.setToolTip(tip)
        field.setChecked(is_checked(self.node.values.get(name, "")))  # as stored, even while hidden
        field.toggled.connect(lambda checked: self.scene().set_value(self.node.id, name, checkbox_value(checked)))
        return field

    def _slider_field(self, field: SliderField) -> QWidget:
        field.changed.connect(lambda value, done: self.scene().set_value(self.node.id, field.name, value, commit=done))
        return field

    def _file_field(self) -> QWidget:
        button = QPushButton()
        self._show_file(button, self.node.values.get("file"))
        button.clicked.connect(lambda: self._choose_file(button))
        self.file_button = button
        return button

    def show_file(self, path: str) -> None:
        self._show_file(self.file_button, path)

    def set_drop_target(self, target: bool) -> None:
        """Light up the outline while a file dragged over the node would become its file."""
        if target != self.drop_target:
            self.drop_target = target
            self.update()

    def _choose_file(self, button: QPushButton) -> None:
        window = self.scene().views()[0]
        settings = app_settings()
        start_dir = settings.value(LAST_AUDIO_DIR_KEY, "")
        path, _ = QFileDialog.getOpenFileName(window, file_text.CHOOSE_AUDIO_TITLE, start_dir, AUDIO_FILTER)
        if path:
            settings.setValue(LAST_AUDIO_DIR_KEY, str(Path(path).parent))
            self.scene().set_value(self.node.id, "file", path)
            self._show_file(button, path)

    @staticmethod
    def _show_file(button: QPushButton, path: str | None) -> None:
        if path:
            width = NODE_TYPES["input"].width * GRID - 24
            text = button.fontMetrics().elidedText(Path(path).name, Qt.ElideMiddle, width)
            button.setText(text)
            button.setToolTip(path)
        else:
            button.setText(node_text.CHOOSE_FILE)

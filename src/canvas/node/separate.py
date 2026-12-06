"""An MVSEP node's fields, which come from MVSEP's list of models."""

import math

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QGraphicsProxyWidget, QLabel, QPushButton, QWidget

from canvas.node.fields import CAPTION_GAP, CHOICE_CHROME, ChoiceField
from document.graph import GRID
from separation.mvsep.catalog import catalog
from separation.mvsep.models import values, visible_fields
from strings import node_text
from theme import FIELD_STYLE, PLACEHOLDER_TEXT, load_icon

HELP_GAP = 4  # between an MVSEP node's model list and the button beside it that opens the model's page
# An MVSEP node is as wide as its model's rows need, in whole grid cells, from its type's width up to this; past it,
# long choices and captions are cut short.
SEPARATE_MAX_WIDTH = 18


class SeparateFields:
    """For NodeItem: an MVSEP node's fields, which come from MVSEP's list of models (see
    separation/mvsep/catalog.py): its category and model, then the options that apply to that model. The node is
    rebuilt whenever they change (EditorScene.rebuild_item). It's as wide as they need (see _separate_width), so
    they're all made before any is placed."""

    def _add_separate_fields(self) -> None:
        self._make_separate_fields()
        self.width = self._separate_width()
        for name, widget in self._separate_widgets:
            if name == "note":
                self._place_note(widget)
            else:
                self._add_widget(name, widget)
            self.separate_rows.append(name)
        if self._help_url is not None:
            self._add_help_button(self._help_url)

    def _separate_width(self) -> int:
        """Wide enough for each row's caption in full and its dropdown's longest choice, in whole grid cells, from
        the type's width up to SEPARATE_MAX_WIDTH. It only changes with the model, not as options are chosen."""
        need = 0
        for name, widget in self._separate_widgets:
            if isinstance(widget, ChoiceField):
                box = max(self._text_width(widget.itemText(i)) for i in range(widget.count())) + CHOICE_CHROME
                if name == "model" and self._help_url is not None:
                    box += GRID - 4 + HELP_GAP
                need = max(need, self._indent(name) + 8 + self._text_width(self.captions[name]) + CAPTION_GAP + box + 6)
            else:
                need = max(need, 8 + self._text_width(widget.text()) + 6)
        return min(max(math.ceil(need / GRID), self.node.type.width), SEPARATE_MAX_WIDTH) * GRID

    def _make_separate_fields(self) -> None:
        models = catalog()
        model_id = self.node.values.get("model", "")
        model = models.model(model_id)
        if models.models is None:  # not known yet, or couldn't be fetched
            if model_id:
                self._add_fixed_model(removed=False)
            text = node_text.MVSEP_MODELS_UNAVAILABLE if models.failed else node_text.MVSEP_MODELS_LOADING
            self._add_note(text)
            return
        if model_id and model is None:
            self._add_fixed_model(removed=True)
            return
        node_id = self.node.id
        self.captions["category"] = node_text.CATEGORY_CAPTION
        self.captions["model"] = node_text.MODEL_CAPTION
        category = ChoiceField()
        if model is None:
            category.addItem(node_text.CHOOSE_CATEGORY, "")
        for group, _ in models.groups():
            category.addItem(group, group)
        category.setCurrentIndex(max(category.findData(model.group if model else ""), 0))
        category.currentIndexChanged.connect(
            lambda index: self._later(lambda scene: scene.choose_category(node_id, category.itemData(index))))
        self._add_separate_row("category", category)
        chooser = ChoiceField()
        if model is None:
            chooser.addItem(node_text.CHOOSE_MODEL, "")
            chooser.setEnabled(False)
        else:
            for other in dict(models.groups())[model.group]:
                chooser.addItem(other.name, other.id)
                chooser.setItemData(chooser.count() - 1, other.description, Qt.ToolTipRole)
            chooser.setCurrentIndex(max(chooser.findData(model.id), 0))
            chooser.setToolTip(model.description)
        chooser.currentIndexChanged.connect(
            lambda index: self._later(lambda scene: scene.choose_model(node_id, chooser.itemData(index))))
        self._add_separate_row("model", chooser)
        self._help_url = model.help_url if model else ""
        if model is None:
            return
        current = values(model, self.node.values)
        for option_field in visible_fields(model, self.node.values):
            self.captions[option_field.name] = node_text.OPTION_CAPTION.format(label=option_field.label)
            self.suboptions.add(option_field.name)  # it's the chosen model's, so under Model
            field = ChoiceField()
            for key, label in option_field.options:
                field.addItem(label, key)
            field.view().setMinimumWidth(field.view().sizeHintForColumn(0) + GRID // 2)
            field.setCurrentIndex(max(field.findData(current[option_field.name]), 0))
            field.setToolTip(option_field.label)
            name = option_field.name
            field.currentIndexChanged.connect(
                lambda index, name=name, field=field: self._later(
                    lambda scene: scene.set_option(node_id, name, field.itemData(index))))
            self._add_separate_row(name, field)

    def _add_separate_row(self, name: str, widget: QWidget) -> None:
        if isinstance(widget, ChoiceField):
            widget.view().setMinimumWidth(max(widget.view().minimumWidth(),
                                              widget.view().sizeHintForColumn(0) + GRID // 2))
        self._separate_widgets.append((name, widget))

    def _add_fixed_model(self, removed: bool) -> None:
        """The node's model, as saved, when it can't be looked up: shown, but not changeable."""
        self.captions["model"] = node_text.MODEL_CAPTION
        name = self.node.values.get("model_name") or self.node.values.get("model", "")
        field = ChoiceField()
        field.addItem(node_text.MODEL_REMOVED.format(name=name) if removed else name, "")
        field.setEnabled(False)
        field.setToolTip(node_text.MODEL_REMOVED_TIP if removed else name)
        self._add_separate_row("model", field)
        self._help_url = ""

    def _add_help_button(self, url: str) -> None:
        """A button at the end of the model row that opens MVSEP's page about the model in the browser, greyed out
        when there's none (or the model isn't known). It's a child of the row, so it shows and moves with it."""
        row = self.field_items["model"]
        size = GRID - 4
        row.widget().setFixedWidth(row.widget().width() - size - HELP_GAP)
        button = QPushButton()
        # The icon fills the button, centered on it by load_icon (FIELD_STYLE puts a button's content at its left).
        button.setStyleSheet(FIELD_STYLE + "QPushButton { padding: 0; text-align: center; }")
        button.setAttribute(Qt.WA_TranslucentBackground)
        button.setIcon(load_icon("info-circled", size))
        button.setIconSize(QSize(size, size))
        button.setFixedSize(size, size)
        button.setEnabled(bool(url))
        button.setToolTip(node_text.MODEL_HELP_TIP if url else node_text.MODEL_NO_HELP_TIP)
        button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(url)))
        proxy = QGraphicsProxyWidget(row)
        proxy.setWidget(button)
        proxy.setPos(row.widget().width() + HELP_GAP, 0)
        self.help_button = button

    def _add_note(self, text: str) -> None:
        label = QLabel(text)
        label.setStyleSheet(f"color: {PLACEHOLDER_TEXT.name()}; background: transparent;")
        label.setAttribute(Qt.WA_TranslucentBackground)
        self._separate_widgets.append(("note", label))

    def _place_note(self, label: QLabel) -> None:
        label.setFixedSize(self.width - 14, GRID - 4)
        proxy = QGraphicsProxyWidget(self)
        proxy.setWidget(label)
        proxy.setPos(8, 0)
        self.field_items["note"] = proxy

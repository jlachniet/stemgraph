"""The widgets that edit a node's fields: dropdowns, text boxes, checkboxes and sliders."""


from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QLineEdit,
    QStyle,
    QStyleOptionComboBox,
    QStylePainter,
    QToolTip,
    QWidget,
)

from document.field_values import ALIGNED, AUTO, AUTO_CHOICE, AUTO_HIDES
from document.graph import GRID
from strings import node_text
from theme import FIELD_BACKGROUND, FIELD_BORDER, FIELD_BORDER_ACTIVE, TEXT, load_icon

CAPTION_GAP = 8  # space between a caption and its text box
# A dropdown's width besides its text: its border, its padding (FIELD_STYLE) and the chevron (ChoiceField.paintEvent).
CHOICE_CHROME = 2 + 8 + (GRID - 4)
CHECK_BOX_SIZE = GRID - 8
OPEN_POPUP_Z = 10  # stacking level of a node with an open dropdown, and of that dropdown's field
MAX_LIST_ROWS = 12  # an opened dropdown list longer than this scrolls


class ChoiceField(QComboBox):
    """A dropdown node field. The platform style's arrow is hidden (see FIELD_STYLE); this draws a Radix chevron.

    An item can have a shorter label for the closed box (SHORT_LABEL_ROLE), so the opened list can say more:
    "Auto (Paulus–Torcoli)" in the list, "Auto" on the node.
    """

    SHORT_LABEL_ROLE = Qt.UserRole + 1
    _chevrons: dict[int, QIcon] = {}  # by box size, shared by every dropdown

    # Qt embeds the opened list in the scene as a child of the field, so ports and other nodes would draw over it.
    # While it's open, lift the field above its node's ports and the node above other nodes.
    def show_auto_choice(self, text: str) -> None:
        """Change what Auto is labelled in the opened list (see auto_label), when what it stands for changes."""
        index = self.findData(AUTO)
        if index >= 0 and self.itemText(index) != text:
            self.setItemText(index, text)
            self.view().setMinimumWidth(self.view().sizeHintForColumn(0) + GRID // 2)

    def showPopup(self) -> None:
        self._lift(OPEN_POPUP_Z)
        super().showPopup()
        if self.count() > MAX_LIST_ROWS:
            self._shorten_list()
        else:
            self._fit_list()

    def _fit_list(self) -> None:
        """Scroll the opened list to the top, where Qt may have scrolled it towards the current item, out of reach of
        a list with no scroll bar (see choice_field). A list less than a row short of its rows is made tall enough
        for them: with a separator among them, Qt makes it a pixel short, and the wheel then scrolls it a whole row
        past its end. One Qt cut shorter, to fit the space it has, is left to scroll."""
        view = self.view()
        view.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)  # so the scroll range is the shortfall in pixels
        shortfall = view.verticalScrollBar().maximum()
        if 0 < shortfall < view.sizeHintForRow(0):
            container = view.window()
            container.resize(container.width(), container.height() + shortfall)
        view.scrollToTop()

    def _shorten_list(self) -> None:
        """Make the opened list MAX_LIST_ROWS rows tall, with a scroll bar: in the scene Qt makes it as tall as all its
        rows, which can run far off the window. Keep the current choice over the box, as Qt places it."""
        view = self.view()
        container = view.window()
        for scroller in container.findChildren(QWidget):  # Qt's arrow strips, for a list with no scroll bar
            if scroller.metaObject().className() == "QComboBoxPrivateScroller":
                scroller.setMaximumHeight(0)
        rows = [view.sizeHintForRow(row) for row in range(self.count())]
        container.resize(container.width(), container.height() - sum(rows) + sum(rows[:MAX_LIST_ROWS]))
        view.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        view.scrollTo(view.currentIndex(), QAbstractItemView.PositionAtCenter)
        current = view.visualRect(view.currentIndex()).top() + view.viewport().mapTo(container, QPoint(0, 0)).y()
        container.move(container.x(), self.mapToGlobal(QPoint(0, 0)).y() - current)

    def hidePopup(self) -> None:
        super().hidePopup()
        self._lift(0)

    def _lift(self, z: float) -> None:
        field = self.graphicsProxyWidget()
        if field:
            field.setZValue(z)
            if field.parentItem():
                field.parentItem().setZValue(z)

    def paintEvent(self, event) -> None:
        painter = QStylePainter(self)
        option = QStyleOptionComboBox()
        self.initStyleOption(option)
        short = self.currentData(self.SHORT_LABEL_ROLE)
        if short:
            option.currentText = short
        painter.drawComplexControl(QStyle.CC_ComboBox, option)
        painter.drawControl(QStyle.CE_ComboBoxLabel, option)
        box = self.height()
        if box not in self._chevrons:
            self._chevrons[box] = load_icon("chevron-down", box)
        mode = QIcon.Normal if self.isEnabled() else QIcon.Disabled
        self._chevrons[box].paint(painter, QRect(self.width() - box, 0, box, box), Qt.AlignCenter, mode)
        painter.end()


def auto_label(name: str, labels: dict[str, str], choice: str) -> str:
    """What Auto is labelled in the opened list of the dropdown `name`, standing for `choice`: "Auto (Paulus–Torcoli)",
    or for one that hides settings, "Auto (Drift correction, defaults)". `labels` are the choices' labels."""
    settings = name in AUTO_HIDES and choice != ALIGNED  # (Already aligned uses none of them)
    text = node_text.AUTO_SETTINGS_LIST_LABEL if settings else node_text.AUTO_LIST_LABEL
    return text.format(choice=labels[choice])


def choice_field(name: str, choices: tuple, value: str, mark_default: bool = False) -> ChoiceField:
    """A dropdown of `choices` ((value, label, tip), as in graph.CHOICES and graph.SETTINGS) for the field or
    setting `name`, showing `value` (the first choice if it isn't one). With `mark_default`, the default (stored as
    "") is labelled as such in the opened list, though not in the closed box."""
    field = ChoiceField()
    labels = {choice: label for choice, label, _ in choices}
    settings = name in AUTO_HIDES  # Auto hides the settings below
    for choice, label, tip in choices:
        if choice == AUTO and name in AUTO_CHOICE:
            field.addItem(auto_label(name, labels, AUTO_CHOICE[name]), choice)
            tip = (tip or node_text.AUTO_SETTINGS_TIP) if settings else tip
        elif choice == "" and mark_default:
            field.addItem(node_text.DEFAULT_LIST_LABEL.format(choice=label), choice)
        else:
            field.addItem(label, choice)
        if field.itemText(field.count() - 1) != label:
            field.setItemData(field.count() - 1, label, ChoiceField.SHORT_LABEL_ROLE)
        field.setItemData(field.count() - 1, tip, Qt.ToolTipRole)
        if choice == AUTO and settings:
            field.insertSeparator(field.count())
            # Qt sizes a list with a separator a pixel short of its rows, which shows a needless scroll bar.
            field.view().setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    # The opened list may be wider than the box, so longer list labels aren't cut off.
    field.view().setMinimumWidth(field.view().sizeHintForColumn(0) + GRID // 2)
    field.setCurrentIndex(max(field.findData(value), 0))
    return field


class TextField(QLineEdit):
    """A text node field that shows its whole text on hover when the box is too narrow for it, or while it's
    empty, its greyed-out placeholder."""

    def event(self, event) -> bool:
        if event.type() == QEvent.ToolTip:
            text = self.text() or self.placeholderText()
            # The border, the style sheet's padding and QLineEdit's own text margin take ~5px each side.
            if self.fontMetrics().horizontalAdvance(text) > self.width() - 10:
                QToolTip.showText(event.globalPos(), text, self)
            else:
                QToolTip.hideText()
                event.ignore()
            return True
        return super().event(event)


class CheckField(QCheckBox):
    """A checkbox node field, drawn to match the text boxes: a box with a Radix check in it, then the label, which
    starts where other fields' captions do. Clicking anywhere on the row toggles it."""

    _check: QIcon | None = None  # shared by every checkbox

    def __init__(self, text: str) -> None:
        super().__init__(text)
        self.setAttribute(Qt.WA_Hover)  # repaint the border on hover

    def hitButton(self, pos) -> bool:
        return self.rect().contains(pos)

    def paintEvent(self, event) -> None:
        if CheckField._check is None:
            CheckField._check = load_icon("check", CHECK_BOX_SIZE)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        box = QRect(0, (self.height() - CHECK_BOX_SIZE) // 2, CHECK_BOX_SIZE, CHECK_BOX_SIZE)
        lit = self.underMouse() or self.hasFocus()
        painter.setPen(QPen(QColor(FIELD_BORDER_ACTIVE if lit else FIELD_BORDER), 1))
        painter.setBrush(QColor(FIELD_BACKGROUND))
        painter.drawRoundedRect(QRectF(box).adjusted(0.5, 0.5, -0.5, -0.5), 3, 3)
        if self.isChecked():
            CheckField._check.paint(painter, box, Qt.AlignCenter)
        painter.setPen(TEXT)
        label = QRect(CHECK_BOX_SIZE + CAPTION_GAP, 0, self.width(), self.height())
        painter.drawText(label, Qt.AlignLeft | Qt.AlignVCenter, self.text())
        painter.end()

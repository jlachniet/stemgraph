"""Fields that set a level or pan position with a slider and a number box beside it."""

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QValidator
from PySide6.QtWidgets import QAbstractSpinBox, QDoubleSpinBox, QHBoxLayout, QSlider, QSpinBox, QWidget

from document.field_values import LEVEL_DECIMALS, LEVELS, PAN_RANGE, level_value, pan_value, parse_level, parse_pan
from strings import node_text


class SliderField(QWidget):
    """A node field set with a slider and a number box, kept in step. The number box may take a wider range than the
    slider, which then rests at its end. Tab goes to the number box, as the slider takes no keyboard focus. Subclasses
    give the box and convert between the box's number and the value as stored."""

    # The value as stored, and whether that ends an undo step: dragging the slider is one step, ended when it's let
    # go, and the number box makes one when Enter is pressed or it's left.
    changed = Signal(str, bool)
    SCALE = 1  # slider positions per unit of the box's number
    BOX_GAP = 6  # between the slider and the number box

    def __init__(self, name: str, value: str, box: QAbstractSpinBox, low: float, high: float, page: float) -> None:
        """`low` and `high` are the slider's ends and `page` how far a click beside its knob moves it, in the box's
        units."""
        super().__init__()
        self.name = name
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(self.BOX_GAP)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(round(low * self.SCALE), round(high * self.SCALE))
        self.slider.setPageStep(round(page * self.SCALE))
        self.slider.setFocusPolicy(Qt.NoFocus)
        self.box = box
        box.setButtonSymbols(QAbstractSpinBox.NoButtons)
        box.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        box.setKeyboardTracking(False)  # a value each time Enter is pressed or the box is left, not per key
        metrics = box.fontMetrics()
        widest = max(metrics.horizontalAdvance(box.textFromValue(end) + box.suffix())
                     for end in (box.minimum(), box.maximum()))
        box.setFixedWidth(widest + 16)
        layout.addWidget(self.slider, 1)
        layout.addWidget(box)
        self.setFocusProxy(box)
        self.show_value(value)
        self.slider.valueChanged.connect(self._slid)
        self.slider.sliderReleased.connect(lambda: self.changed.emit(self.value(), True))
        box.valueChanged.connect(self._typed)

    def stored(self, number: float) -> str:
        """The box's number as stored."""
        raise NotImplementedError

    def parsed(self, value: str) -> float:
        """A stored value as the box's number."""
        raise NotImplementedError

    def from_slider(self, position: int) -> float:
        """A slider position as the box's number."""
        return position / self.SCALE

    def value(self) -> str:
        return self.stored(self.box.value())

    def show_value(self, value: str) -> None:
        number = self.parsed(value)
        for widget in (self.slider, self.box):
            widget.blockSignals(True)
        self.slider.setValue(round(number * self.SCALE))
        self.box.setValue(number)
        for widget in (self.slider, self.box):
            widget.blockSignals(False)

    def _slid(self, position: int) -> None:
        self.box.blockSignals(True)
        self.box.setValue(self.from_slider(position))
        self.box.blockSignals(False)
        self.changed.emit(self.value(), not self.slider.isSliderDown())

    def _typed(self, number: float) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(round(number * self.SCALE))
        self.slider.blockSignals(False)
        self.changed.emit(self.value(), True)


class LevelField(SliderField):
    """A level field in dB (see graph.LEVELS)."""

    SCALE = 10 ** LEVEL_DECIMALS

    def __init__(self, name: str, value: str) -> None:
        (low, high), (box_low, box_high) = LEVELS[name]
        box = QDoubleSpinBox()
        box.setRange(box_low, box_high)
        box.setDecimals(LEVEL_DECIMALS)
        box.setSingleStep(0.5)
        box.setSuffix(node_text.DB_SUFFIX)
        super().__init__(name, value, box, low, high, page=1)

    def stored(self, number: float) -> str:
        return level_value(number)

    def parsed(self, value: str) -> float:
        return parse_level(self.name, value)


class PanBox(QSpinBox):
    """A pan position's number box, in percent: "30L", "C", "30R". It also takes "L30", "R30", or a number,
    negative to the left."""

    def textFromValue(self, percent: int) -> str:
        if percent == 0:
            return node_text.PAN_CENTER_LETTER
        letter = node_text.PAN_LEFT_LETTER if percent < 0 else node_text.PAN_RIGHT_LETTER
        return f"{abs(percent)}{letter}"

    def valueFromText(self, text: str) -> int:
        percent = self._read(text)
        return self.value() if percent is None else percent

    def validate(self, text: str, pos: int):
        percent = self._read(text)
        if percent is not None and abs(percent) <= PAN_RANGE:
            state = QValidator.Acceptable
        elif percent is not None or self._partial(text):
            state = QValidator.Intermediate
        else:
            state = QValidator.Invalid
        return state, text, pos

    @staticmethod
    def _letters() -> tuple[str, str, str]:
        return (node_text.PAN_LEFT_LETTER.upper(), node_text.PAN_RIGHT_LETTER.upper(),
                node_text.PAN_CENTER_LETTER.upper())

    @classmethod
    def _read(cls, text: str) -> int | None:
        """The position typed, in percent, if it's complete (it may be out of range)."""
        left, right, center = cls._letters()
        text = "".join(text.split()).upper()
        if text == center:
            return 0
        if match := re.fullmatch(r"[-+]?\d{1,3}", text):
            return int(match[0])
        for letter, sign in ((left, -1), (right, 1)):
            if match := re.fullmatch(rf"{re.escape(letter)}(\d{{1,3}})|(\d{{1,3}}){re.escape(letter)}", text):
                return sign * int(match[1] or match[2])
        return None

    @classmethod
    def _partial(cls, text: str) -> bool:
        """Whether `text` could become a position by typing more."""
        left, right, _ = cls._letters()
        text = "".join(text.split()).upper()
        return text in ("", "-", "+", left, right)


class PanField(SliderField):
    """A pan position field (see graph.PANS), in percent."""

    def __init__(self, name: str, value: str) -> None:
        box = PanBox()
        box.setRange(-PAN_RANGE, PAN_RANGE)
        box.setSingleStep(5)
        super().__init__(name, value, box, -PAN_RANGE, PAN_RANGE, page=10)
        self.setToolTip(node_text.PAN_TIP)

    def from_slider(self, position: int) -> int:
        return position

    def stored(self, number: float) -> str:
        return pan_value(int(number))

    def parsed(self, value: str) -> float:
        return parse_pan(value)

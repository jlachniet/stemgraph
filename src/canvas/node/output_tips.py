"""For NodeItem: tooltips on outputs, over their ports and labels."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGraphicsRectItem

from document.graph import GRID


class OutputTips:
    """For NodeItem: tooltips on outputs, over their ports and labels."""

    _tip_items: tuple[QGraphicsRectItem, ...] = ()  # invisible, over the labels of outputs with tips

    def show_output_tips(self, tips: dict[int, str]) -> None:
        """Show each output's tip, by output index, while hovering over its port or label. Outputs not in `tips`
        get none. Only outputs that share their row with an input can have one, as their labels take the right
        half of it."""
        for item in self._tip_items:
            self._remove_child(item)
        for output, port in enumerate(self.outputs):
            port.setToolTip(tips.get(output, ""))
        items = []
        for output, tip in tips.items():
            label = QGraphicsRectItem(self.width / 2, GRID * (self.first_port_row + self.output_rows[output]),
                                      self.width / 2, GRID, self)
            label.setPen(Qt.NoPen)
            label.setAcceptedMouseButtons(Qt.NoButton)  # clicks go on to the port or node below
            label.setToolTip(tip)
            items.append(label)
        self._tip_items = tuple(items)

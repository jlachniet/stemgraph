"""For EditorScene: adding Inputs from audio files, and dropping a file on an Input."""

from pathlib import Path

from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QFileDialog

from canvas.node.item import NodeItem
from document.graph import GRID
from document.node_types import NODE_TYPES
from preferences import LAST_AUDIO_DIR_KEY, app_settings
from strings import file_text
from ui.audio_files import AUDIO_FILTER

INPUT_SPACING = (len(NODE_TYPES["input"].fields) + 3) * GRID  # between added Inputs: their height and a cell



class SceneInputs:
    """For EditorScene: adding Inputs from audio files, and dropping a file on an Input."""

    def _choose_inputs(self, pos: QPointF) -> None:
        settings = app_settings()
        window = self.views()[0]
        paths, _ = QFileDialog.getOpenFileNames(
            window, file_text.CHOOSE_AUDIO_FILES_TITLE, settings.value(LAST_AUDIO_DIR_KEY, ""), AUDIO_FILTER)
        if paths:
            settings.setValue(LAST_AUDIO_DIR_KEY, str(Path(paths[0]).parent))
            self.files_chosen.emit(paths, pos)

    def add_inputs(self, paths: list[str], pos: QPointF) -> None:
        """Add an Input for each file, in a column with its top-left corner at `pos`, and select them. One undo
        step."""
        self.clearSelection()
        for i, path in enumerate(paths):
            node = self.graph.add_node("input", pos.x(), pos.y() + i * INPUT_SPACING)
            self.graph.set_value(node.id, "file", path)
            self._add_item(node)
            self.node_items[node.id].setSelected(True)
        self.nodes_changed.emit()
        self.edited.emit()
        self.commit()

    def input_at(self, pos: QPointF) -> int | None:
        """The id of the Input node at a scene point, if there is one."""
        for item in self.items(pos):
            node_item = item.topLevelItem()
            if isinstance(node_item, NodeItem):
                return node_item.node.id if node_item.node.type_key == "input" else None
        return None

    def set_input_file(self, node_id: int, path: str) -> None:
        self.set_value(node_id, "file", path)
        self.node_items[node_id].show_file(path)

    def show_drop_target(self, node_id: int | None) -> None:
        """Light up the Input a dragged file would go into (or none)."""
        for item in self.node_items.values():
            item.set_drop_target(item.node.id == node_id)

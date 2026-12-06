"""Copying, cutting, pasting and duplicating nodes."""

import json
import uuid

from PySide6.QtCore import QByteArray, QMimeData, QPointF
from PySide6.QtWidgets import QApplication

from document.graph import GRID, Graph, load_fragment

CLIPBOARD_FORMAT = "application/x-stemgraph-nodes"  # MIME type of copied nodes: Graph.fragment as UTF-8 JSON


def clipboard_fragment() -> tuple[Graph, str] | None:
    """The copied nodes on the clipboard and the id of that copy, or None if it holds no stemgraph nodes."""
    mime = QApplication.clipboard().mimeData()
    if mime is None or not mime.hasFormat(CLIPBOARD_FORMAT):
        return None
    try:
        data = json.loads(bytes(mime.data(CLIPBOARD_FORMAT)).decode("utf-8"))
    except ValueError:  # includes UnicodeDecodeError
        return None
    piece = load_fragment(data)
    return (piece, str(data.get("copy", ""))) if piece else None


class SceneClipboard:
    """Copying, cutting, pasting and duplicating nodes."""

    # The clipboard copy pasted last and how many times, so each paste of it lands one grid cell further on.
    _pasted: tuple[str, int] = ("", 0)

    def copy(self) -> None:
        """Put the selected nodes, and the wires between them, on the clipboard."""
        ids = self._selected_ids()
        if not ids:
            return
        data = self.graph.fragment(ids)
        data["copy"] = uuid.uuid4().hex
        mime = QMimeData()
        mime.setData(CLIPBOARD_FORMAT, QByteArray(json.dumps(data, ensure_ascii=False).encode("utf-8")))
        QApplication.clipboard().setMimeData(mime)

    def cut(self) -> None:
        if self.has_selected_nodes():
            self.copy()
            self.delete_selected()

    def can_paste(self) -> bool:
        return clipboard_fragment() is not None

    def paste(self, pos: QPointF | None = None) -> None:
        """Paste the copied nodes with their top-left corner at `pos`. With no `pos`, one grid cell further on from
        where they were copied than the last paste of them."""
        found = clipboard_fragment()
        if not found:
            return
        piece, copy_id = found
        if pos is None:
            last_id, count = SceneClipboard._pasted
            count = count + 1 if last_id == copy_id else 1
            SceneClipboard._pasted = (copy_id, count)
            x, y = self._corner(piece)
            pos = QPointF(x + count * GRID, y + count * GRID)
        self._add_piece(piece, pos)

    def duplicate(self) -> None:
        """Copy the selected nodes, and the wires between them, one grid cell down and right of them."""
        ids = self._selected_ids()
        if ids:
            piece = load_fragment(self.graph.fragment(ids))
            x, y = self._corner(piece)
            self._add_piece(piece, QPointF(x + GRID, y + GRID))

    @staticmethod
    def _corner(piece: Graph) -> tuple[int, int]:
        """The top-left corner of a piece's nodes."""
        return min(n.x for n in piece.nodes.values()), min(n.y for n in piece.nodes.values())

    def _add_piece(self, piece: Graph, pos: QPointF) -> None:
        """Add copies of `piece`'s nodes and wires with their top-left corner at `pos`, and select them."""
        ids = set(self.graph.paste(piece, pos.x(), pos.y()))
        for node_id in ids:
            self._add_item(self.graph.nodes[node_id])
        self.sync_wires()
        self.clearSelection()
        for node_id in ids:
            self.node_items[node_id].setSelected(True)
        for connection, wire in self.wire_items.items():
            if connection.src in ids and connection.dst in ids:
                wire.setSelected(True)
        self.nodes_changed.emit()
        self.edited.emit()
        self.commit()

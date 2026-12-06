"""For EditorScene: the right-click menus."""

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QAction, QKeySequence, QTransform
from PySide6.QtWidgets import QGraphicsProxyWidget, QMenu

from document.node_types import NODE_TYPES
from strings import canvas_text

# Edit commands: shortcuts, used by the main window's Edit menu and shown in the right-click menus.
EDIT_SHORTCUTS = {
    "undo": ("Ctrl+Z",),
    "redo": ("Ctrl+Y",),
    "cut": ("Ctrl+X",),
    "copy": ("Ctrl+C",),
    "paste": ("Ctrl+V",),
    "duplicate": ("Ctrl+D",),
    "delete": ("Del", "Backspace"),
    "select_all": ("Ctrl+A",),
}
# Right-click "add node" menu, with a divider between groups. Input and Output come first; keep every other
# group sorted alphabetically by node title (what the menu shows), not by type key, when adding a node type.
MENU_GROUPS = [
    ["input", "output"],
    ["align", "gain", "invert", "map_channels", "match", "mix", "mvsep", "pan", "split_mid_side", "subtract"],
]


class SceneMenus:
    """For EditorScene: the right-click menus."""

    def contextMenuEvent(self, event) -> None:
        pos = event.scenePos()
        item = self.itemAt(pos, QTransform())
        if isinstance(item, QGraphicsProxyWidget):
            super().contextMenuEvent(event)  # a text box's own copy/paste menu
            return
        if item is None:
            menu = self.canvas_menu(pos)
            chosen = menu.exec(event.screenPos())  # also returns what was chosen in the Add Node submenu
            if chosen and chosen.data():
                self.add_node(chosen.data(), pos)
            return
        menu = QMenu()
        clicked = item.topLevelItem()  # a port belongs to its node
        if not clicked.isSelected():
            self.clearSelection()
            clicked.setSelected(True)
        nodes = self.has_selected_nodes()
        self._menu_action(menu, canvas_text.MENU_CUT, "cut", self.cut, nodes)
        self._menu_action(menu, canvas_text.MENU_COPY, "copy", self.copy, nodes)
        self._menu_action(menu, canvas_text.MENU_DUPLICATE, "duplicate", self.duplicate, nodes)
        self._menu_action(menu, canvas_text.MENU_DELETE, "delete", self.delete_selected, True)
        menu.exec(event.screenPos())

    def canvas_menu(self, pos: QPointF) -> QMenu:
        """The right-click menu for empty canvas at scene point `pos`. Its Add Node submenu's actions hold the node
        type to add as their data."""
        menu = QMenu()
        menu.addAction(canvas_text.MENU_ADD_INPUTS).triggered.connect(lambda: self._choose_inputs(pos))
        nodes = menu.addMenu(canvas_text.MENU_ADD_NODE)
        for i, group in enumerate(MENU_GROUPS):
            if i:
                nodes.addSeparator()
            for key in group:
                nodes.addAction(NODE_TYPES[key].title).setData(key)
        menu.addSeparator()
        self._menu_action(menu, canvas_text.MENU_PASTE, "paste", lambda: self.paste(pos), self.can_paste())
        return menu

    @staticmethod
    def _menu_action(menu: QMenu, text: str, command: str, slot, enabled: bool) -> None:
        action = QAction(text, menu)
        action.setShortcut(QKeySequence(EDIT_SHORTCUTS[command][0]))  # for show: the Edit menu's actions do the work
        action.setShortcutContext(Qt.WidgetShortcut)
        action.setEnabled(enabled)
        action.triggered.connect(slot)
        menu.addAction(action)

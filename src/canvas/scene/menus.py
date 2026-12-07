"""For EditorScene: the right-click menus."""

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QAction, QKeySequence, QTransform
from PySide6.QtWidgets import QGraphicsProxyWidget, QMenu

from document.node_types import NODE_TYPES
from strings import canvas_text
from theme import NODE_CATEGORIES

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
# Right-click "add node" menu: the node categories, with a divider between groups. Input and Output share one, as
# the ends of every graph. Within a group, nodes go by category, then by title (what the menu shows).
MENU_CATEGORY_GROUPS = [("input", "output"), ("separate",), ("line_up",), ("mix",)]
MENU_GROUPS = [
    sorted((key for key, category in NODE_CATEGORIES.items() if category in group),
           key=lambda key, group=group: (group.index(NODE_CATEGORIES[key]), NODE_TYPES[key].title))
    for group in MENU_CATEGORY_GROUPS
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
        clicked = item.topLevelItem()  # a port belongs to its node
        if not clicked.isSelected():
            self.clearSelection()
            clicked.setSelected(True)
        self.selection_menu().exec(event.screenPos())

    def selection_menu(self) -> QMenu:
        """The right-click menu for the selected nodes and wires."""
        menu = QMenu()
        add_outputs = menu.addAction(canvas_text.MENU_MAP_TO_OUTPUTS)
        add_outputs.setEnabled(bool(self.unmapped_outputs()))
        add_outputs.triggered.connect(self.add_outputs)
        menu.addSeparator()
        nodes = self.has_selected_nodes()
        self._menu_action(menu, canvas_text.MENU_CUT, "cut", self.cut, nodes)
        self._menu_action(menu, canvas_text.MENU_COPY, "copy", self.copy, nodes)
        self._menu_action(menu, canvas_text.MENU_DUPLICATE, "duplicate", self.duplicate, nodes)
        self._menu_action(menu, canvas_text.MENU_DELETE, "delete", self.delete_selected, True)
        return menu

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

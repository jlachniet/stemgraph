"""For EditorScene: the right-click menus."""

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QAction, QKeySequence, QTransform
from PySide6.QtWidgets import QGraphicsProxyWidget, QMenu

from canvas.node.item import NodeItem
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
        picked = any(port.isSelected() for port in getattr(clicked, "outputs", ()))
        if not clicked.isSelected() and not picked:
            self.clearSelection()
            clicked.setSelected(True)
        self.selection_menu().exec(event.screenPos())

    def selection_menu(self) -> QMenu:
        """The right-click menu for the selected nodes, wires and output ports."""
        menu = QMenu()
        sources = self.selected_sources()
        self.add_map_menus(menu, sources)
        menu.addSeparator()
        nodes = self.has_selected_nodes()
        self._menu_action(menu, canvas_text.MENU_CUT, "cut", self.cut, nodes)
        self._menu_action(menu, canvas_text.MENU_COPY, "copy", self.copy, nodes)
        self._menu_action(menu, canvas_text.MENU_DUPLICATE, "duplicate", self.duplicate, nodes)
        self._menu_action(menu, canvas_text.MENU_DELETE, "delete", self.delete_selected, self.can_delete())
        return menu

    def add_map_menus(self, menu: QMenu, sources: list[tuple[int, int]], at: QPointF | None = None) -> None:
        """Add the Map Each Output To and Map All Outputs To submenus to `menu`, mapping `sources` (see map_to), at
        `at` if given. For one source (or none) there's nothing to choose between, so just Map Output To."""
        if len(sources) <= 1:
            menu.addMenu(self._map_menu(menu, canvas_text.MENU_MAP_OUTPUT_TO, sources, at, all_in_one=False))
            return
        menu.addMenu(self._map_menu(menu, canvas_text.MENU_MAP_EACH_TO, sources, at, all_in_one=False))
        menu.addMenu(self._map_menu(menu, canvas_text.MENU_MAP_ALL_TO, sources, at, all_in_one=True))

    def _map_menu(self, parent: QMenu, title: str, sources: list[tuple[int, int]], at: QPointF | None,
                  all_in_one: bool) -> QMenu:
        """A submenu of the node types `sources` can be mapped to, grouped as in Add Node: each type with inputs,
        or with `all_in_one`, each whose inputs grow. A type is greyed out if it would map none of them."""
        menu = QMenu(title, parent)
        for group in MENU_GROUPS:
            keys = [key for key in group
                    if NODE_TYPES[key].map_input is not None and (NODE_TYPES[key].growing or not all_in_one)]
            if keys and menu.actions():
                menu.addSeparator()
            for key in keys:
                action = menu.addAction(NODE_TYPES[key].title)
                action.setEnabled(bool(self.mappable(key, sources)))
                action.triggered.connect(lambda _=False, key=key: self.map_to(key, sources, at, all_in_one))
        return menu

    def drop_on_canvas(self, ports: list, pos: QPointF, screen_pos: QPoint) -> None:
        """Wires dragged from several output ports were dropped at scene point `pos`: if it's empty canvas, offer
        the Map Each To and Map All To menus there."""
        if any(isinstance(item.topLevelItem(), NodeItem) for item in self.items(pos)):
            return
        menu = QMenu()
        self.add_map_menus(menu, [(port.node_item.node.id, port.index) for port in ports], pos)
        menu.exec(screen_pos)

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

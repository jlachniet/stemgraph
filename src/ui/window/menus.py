"""For MainWindow: the menu bar, and keeping its Edit and View items in step with the canvas."""

from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import QApplication, QMenu

from canvas.scene.menus import EDIT_SHORTCUTS
from canvas.scene.scene import EditorScene
from canvas.view.controls import DRAG, EDIT, ZOOM_LEVELS
from strings import canvas_text


class Menus:
    """For MainWindow: the menu bar, and keeping its Edit and View items in step with the canvas."""

    # --- Menu ---

    def _build_menu(self) -> None:
        menu = self.menuBar().addMenu(canvas_text.MENU_FILE)
        self._action(menu, canvas_text.MENU_NEW, "Ctrl+N", self.new)
        self._action(menu, canvas_text.MENU_OPEN, "Ctrl+O", self.open)
        self.recent_menu = menu.addMenu(canvas_text.MENU_OPEN_RECENT)
        self.recent_menu.setToolTipsVisible(True)
        menu.addSeparator()
        self._action(menu, canvas_text.MENU_SAVE, "Ctrl+S", self.save)
        self._action(menu, canvas_text.MENU_SAVE_AS, "Ctrl+Shift+S", self.save_as)
        menu.addSeparator()
        self._action(menu, canvas_text.MENU_SETTINGS, "Ctrl+,", self.show_settings)
        self._action(menu, canvas_text.MENU_PROJECT_SETTINGS, "Ctrl+Alt+,", self.show_project_settings)
        self.build_action = self._action(menu, canvas_text.MENU_BUILD_ACTION, "Ctrl+B", self.build)
        menu.addSeparator()
        self._action(menu, canvas_text.MENU_EXIT, "Ctrl+Q", self.close)
        self._update_recent_menu()

        menu = self.menuBar().addMenu(canvas_text.MENU_EDIT)
        self.edit_actions: dict[str, QAction] = {}
        for group in [
            [("undo", canvas_text.MENU_UNDO), ("redo", canvas_text.MENU_REDO)],
            [("cut", canvas_text.MENU_CUT), ("copy", canvas_text.MENU_COPY), ("paste", canvas_text.MENU_PASTE),
             ("duplicate", canvas_text.MENU_DUPLICATE), ("delete", canvas_text.MENU_DELETE)],
            [("select_all", canvas_text.MENU_SELECT_ALL)],
        ]:
            if self.edit_actions:
                menu.addSeparator()
            for command, text in group:
                keys = EDIT_SHORTCUTS[command]
                slot = lambda checked=False, c=command: self.edit(c)  # noqa: E731
                self.edit_actions[command] = self._action(menu, text, keys[0], slot, *keys[1:])
        menu.aboutToShow.connect(self._update_edit_actions)
        QApplication.clipboard().dataChanged.connect(self._update_edit_actions)

        menu = self.menuBar().addMenu(canvas_text.MENU_VIEW)
        self.zoom_in_action = self._action(menu, canvas_text.MENU_ZOOM_IN, "Ctrl+=", self.view.zoom_in, "Ctrl++")
        self.zoom_out_action = self._action(menu, canvas_text.MENU_ZOOM_OUT, "Ctrl+-", self.view.zoom_out)
        self._action(menu, canvas_text.MENU_ACTUAL_SIZE, "Ctrl+0", self.view.reset_zoom)
        self._action(menu, canvas_text.MENU_ZOOM_TO_FIT, "Ctrl+1", self.view.zoom_to_fit)
        menu.addSeparator()
        modes = QActionGroup(self)  # exactly one checked
        self.mode_actions = {}
        for mode, text, key in [(EDIT, canvas_text.MENU_EDIT_MODE, "V"), (DRAG, canvas_text.MENU_DRAG_MODE, "H")]:
            action = self._action(menu, text, key, lambda checked=False, m=mode: self.view.set_mode(m))
            action.setCheckable(True)
            modes.addAction(action)
            self.mode_actions[mode] = action
        menu = self.menuBar().addMenu(canvas_text.MENU_HELP)
        menu.addAction(canvas_text.MENU_ABOUT).triggered.connect(self.show_about)

        self.view.zoom_changed.connect(self._show_zoom)
        self.view.mode_changed.connect(self._show_mode)
        self._show_zoom(self.view.zoom_index())
        self._show_mode(self.view.mode())

    def _action(self, menu: QMenu, text: str, keys: str, slot, *more_keys: str) -> QAction:
        action = QAction(text, self)
        action.setShortcuts([QKeySequence(k) for k in (keys, *more_keys)])
        action.triggered.connect(slot)
        menu.addAction(action)
        return action

    def edit(self, command: str) -> None:
        """Do an Edit menu command: on the text while typing in a Name box, otherwise on the graph."""
        field = self.view.text_field()
        if field:
            text_commands = {
                "undo": field.undo, "redo": field.redo, "cut": field.cut, "copy": field.copy,
                "paste": field.paste, "delete": field.del_, "select_all": field.selectAll,
            }
            if command in text_commands:
                text_commands[command]()
            return
        scene = self.view.scene()
        if command == "paste":
            scene.paste(self.view.mouse_scene_pos())
        else:
            getattr(scene, "delete_selected" if command == "delete" else command)()

    def _update_edit_actions(self) -> None:
        if not isinstance(self.view.scene(), EditorScene):
            return  # the scene is being destroyed as the app quits, and still sends selectionChanged
        field = self.view.text_field()
        if field:
            selected = field.hasSelectedText()
            enabled = {
                "undo": field.isUndoAvailable(), "redo": field.isRedoAvailable(), "cut": selected, "copy": selected,
                "paste": bool(QApplication.clipboard().text()), "duplicate": False, "delete": selected,
                "select_all": bool(field.text()),
            }
        else:
            scene = self.view.scene()
            nodes = scene.has_selected_nodes()
            enabled = {
                "undo": scene.can_undo(), "redo": scene.can_redo(), "cut": nodes, "copy": nodes,
                "paste": scene.can_paste(), "duplicate": nodes, "delete": bool(scene.selectedItems()),
                "select_all": bool(scene.graph.nodes),
            }
        for command, action in self.edit_actions.items():
            action.setEnabled(enabled[command])

    def _show_zoom(self, index: int) -> None:
        self.zoom_in_action.setEnabled(index < len(ZOOM_LEVELS) - 1)
        self.zoom_out_action.setEnabled(index > 0)

    def _show_mode(self, mode: str) -> None:
        self.mode_actions[mode].setChecked(True)

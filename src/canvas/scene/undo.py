"""The undo history."""

from document.node import Connection


class SceneUndo:
    """For EditorScene: the undo history. Each finished edit calls `commit`, which records everything changed since
    the previous commit as one undo step."""

    def commit(self) -> None:
        """End the current undo step: everything changed since the last commit becomes one step."""
        state = self.graph.state()
        if state != self._committed:
            self._undo.append(self._committed)
            self._redo.clear()
            self._committed = state
            self.history_changed.emit()

    def can_undo(self) -> bool:
        return bool(self._undo) or self.graph.state() != self._committed

    def can_redo(self) -> bool:
        return bool(self._redo) and self.graph.state() == self._committed

    def undo(self) -> None:
        self.commit()
        if self._undo:
            self._redo.append(self._committed)
            self._go_to(self._undo.pop())

    def redo(self) -> None:
        self.commit()
        if self._redo:
            self._undo.append(self._committed)
            self._go_to(self._redo.pop())

    def _go_to(self, state: tuple) -> None:
        """Put the graph in an earlier or later state, then select and show what that changed."""
        before = self._committed
        self._committed = state
        self.graph.set_state(state)
        for item in [*self.node_items.values(), *self.wire_items.values()]:
            self.removeItem(item)
        self.node_items.clear()
        self.wire_items.clear()
        for node in self.graph.nodes.values():
            self._add_item(node)
        self.sync_wires()

        old_nodes, old_wires = set(before[0]), set(before[1])
        changed = [self.node_items[n[0]] for n in state[0] if n not in old_nodes]
        changed += [self.wire_items[Connection(*c)] for c in state[1] if c not in old_wires]
        for item in changed:
            item.setSelected(True)
        self.nodes_changed.emit()
        self.edited.emit()
        self.history_changed.emit()
        if changed:
            area = changed[0].sceneBoundingRect()
            for item in changed[1:]:
                area = area.united(item.sceneBoundingRect())
            self.reveal.emit(area)

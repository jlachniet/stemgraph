"""For EditorScene: choosing an MVSEP node's model and options."""

from document.field_values import FREE_FIELDS, SEPARATE_OPTIONS
from separation.mvsep import models as mvsep_models
from separation.mvsep.catalog import catalog


class SeparateEdits:
    """For EditorScene: choosing an MVSEP node's model and options."""

    def choose_category(self, node_id: int, group: str) -> None:
        """Choose the first of an MVSEP group's models for a Separate node, unless its model is already in it."""
        node = self.graph.nodes.get(node_id)
        models = dict(catalog().groups()).get(group)
        current = catalog().model(node.values.get("model", "")) if node else None
        if models and not (current and current.group == group):
            self.choose_model(node_id, models[0].id)

    def choose_model(self, node_id: int, model_id: str) -> None:
        """Choose a Separate node's model, with its default options. One undo step."""
        self._set_separation(node_id, catalog().model(model_id), {})

    def set_option(self, node_id: int, name: str, key: str) -> None:
        """Choose one of a Separate node's options. One undo step."""
        node = self.graph.nodes.get(node_id)
        if node is None:
            return
        chosen = {option: node.values.get(option, "") for option in SEPARATE_OPTIONS}
        chosen[name] = key
        self._set_separation(node_id, catalog().model(node.values.get("model", "")), chosen)

    def _set_separation(self, node_id: int, model: mvsep_models.Model | None, chosen: dict[str, str]) -> None:
        """Set a Separate node's model and every option of it (the defaults where not chosen), and its outputs to
        what that makes: wires stay on outputs that remain."""
        if node_id not in self.graph.nodes or model is None:
            return
        current = mvsep_models.values(model, chosen)
        values = {"model": model.id, "model_name": model.name, **current}
        for name in sorted(FREE_FIELDS):
            self.graph.set_value(node_id, name, values.get(name, ""))
        self.graph.set_outputs(node_id, catalog().outputs(model, current))
        self.rebuild_item(node_id)
        self.nodes_changed.emit()
        self.edited.emit()
        self.commit()

    def use_returned_outputs(self, node_id: int, returned: list[tuple[str, str]]) -> None:
        """Give an MVSEP node the outputs its separation really returned, where they differ from those it lists:
        wires stay on outputs that remain. One undo step."""
        node = self.graph.nodes.get(node_id)
        if node is None:
            return
        outputs = mvsep_models.merge_outputs(list(node.outputs), returned)
        if tuple(outputs) == tuple(node.outputs):
            return
        self.graph.set_outputs(node_id, outputs)
        self.rebuild_item(node_id)
        self.nodes_changed.emit()
        self.edited.emit()
        self.commit()

    def _catalog_changed(self) -> None:
        """MVSEP's list of models is known, or changed: show Separate nodes' models and options as they now are.
        The graph itself is left alone."""
        for node_id, node in self.graph.nodes.items():
            if node.type_key == "mvsep":
                self.rebuild_item(node_id)
        self.nodes_changed.emit()

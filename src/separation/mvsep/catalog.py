"""MVSEP's list of models, as the app knows it: the copy saved last time at once, then MVSEP's current one once it
has been fetched in the background. Shared by every window."""

import json
import os

from PySide6.QtCore import QObject, QStandardPaths, Signal

from separation.mvsep import models, mvsep, parse
from tasks import Task

FILE_NAME = "mvsep-algorithms.json"
OUTPUTS_FILE_NAME = "mvsep-outputs.json"  # the outputs MVSEP has really returned, for each model and its options


def data_folder() -> str:
    """stemgraph's own folder of data kept on this computer (on Windows, %LOCALAPPDATA%/stemgraph). Not
    AppLocalDataLocation: the app has no name of its own, so that would be named after Python."""
    return os.path.join(QStandardPaths.writableLocation(QStandardPaths.GenericDataLocation), "stemgraph")


def catalog_path() -> str:
    return os.path.join(data_folder(), FILE_NAME)


def outputs_path() -> str:
    return os.path.join(data_folder(), OUTPUTS_FILE_NAME)


def _returned_key(model_id: str, options: dict[str, str]) -> str:
    return json.dumps([model_id, sorted(options.items())])


class Catalog(QObject):
    changed = Signal()  # the models, or whether they could be fetched, changed

    def __init__(self) -> None:
        super().__init__()
        self.models: list[models.Model] | None = None  # None until known
        self.by_id: dict[str, models.Model] = {}
        self.failed = False    # MVSEP couldn't be reached, and no saved copy was found
        self.fetching = False
        self.task: Task | None = None
        self.returned: dict[str, list[tuple[str, str]]] = {}  # see outputs()
        self.returned_path: str | None = None  # where they're saved, once loaded

    def set_data(self, data: list) -> None:
        """Use MVSEP's list of algorithms, as it sends it."""
        self.models = parse.parse_catalog(data)
        self.by_id = {model.id: model for model in self.models}
        self.failed = False
        self.changed.emit()

    def model(self, model_id: str) -> models.Model | None:
        return self.by_id.get(model_id)

    def outputs(self, model: models.Model, chosen: dict[str, str]) -> list[tuple[str, str]]:
        """The outputs a separation makes with these choices, as (key, label): MVSEP's description of them, or what
        it really returned the last time they were used, where it has been."""
        described = models.resolve_outputs(model, chosen)
        returned = self.returned.get(_returned_key(model.id, models.request_options(model, chosen)))
        return models.merge_outputs(described, returned) if returned else described

    def learn(self, model_id: str, options: dict[str, str], outputs: list[tuple[str, str]]) -> None:
        """Remember the outputs a separation really returned, with the options it was sent."""
        key = _returned_key(model_id, options)
        if not outputs or self.returned.get(key) == outputs:
            return
        self.returned[key] = list(outputs)
        if self.returned_path:
            try:
                os.makedirs(os.path.dirname(self.returned_path), exist_ok=True)
                temp = self.returned_path + ".tmp"
                with open(temp, "w", encoding="utf-8") as file:
                    json.dump(self.returned, file, ensure_ascii=False)
                os.replace(temp, self.returned_path)
            except OSError:
                pass  # remembered for this session only

    def groups(self) -> list[tuple[str, list[models.Model]]]:
        """The models by MVSEP's groups, in MVSEP's order."""
        groups: dict[str, list[models.Model]] = {}
        for model in self.models or []:
            groups.setdefault(model.group, []).append(model)
        return list(groups.items())

    def load_saved(self, path: str | None = None, returned_path: str | None = None) -> None:
        """Use the copy saved by the last successful fetch, if there is one and nothing newer is known, and the
        outputs separations have really returned."""
        data = load_catalog_file(path or catalog_path())
        if data is not None and self.models is None:
            self.set_data(data)
        self.returned_path = returned_path or outputs_path()
        try:
            with open(self.returned_path, encoding="utf-8") as file:
                saved = json.load(file)
            self.returned = {
                key: [(str(k), str(label)) for k, label in outputs]
                for key, outputs in saved.items() if isinstance(outputs, list)} | self.returned
        except (OSError, ValueError, TypeError, AttributeError):
            pass  # none yet, or unreadable: they're learned again

    def refresh(self, path: str | None = None) -> None:
        """Fetch MVSEP's current list in the background, then save and use it."""
        if self.fetching:
            return
        self.fetching = True
        path = path or catalog_path()

        def fetch() -> list:
            data = mvsep.fetch_catalog()
            parse.parse_catalog(data)  # check it before saving over the copy that works
            save_catalog_file(path, data)
            return data

        self.task = Task(fetch)
        self.task.finished.connect(self._fetched)
        self.task.start()

    def _fetched(self, data, error) -> None:
        self.fetching = False
        self.task = None
        if error is None:
            self.set_data(data)
        elif self.models is None:
            self.failed = True
            self.changed.emit()


_catalog: Catalog | None = None


def catalog() -> Catalog:
    """The app's one Catalog."""
    global _catalog
    if _catalog is None:
        _catalog = Catalog()
    return _catalog


def load_catalog_file(path: str) -> list | None:
    """MVSEP's list of algorithms as last saved by `save_catalog_file`, or None."""
    try:
        with open(path, encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, list) else None


def save_catalog_file(path: str, data: list) -> None:
    """Save MVSEP's list of algorithms for `load_catalog_file`, whole or not at all."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False)
    os.replace(path + ".tmp", path)

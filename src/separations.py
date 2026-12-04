"""Separation results from MVSEP, kept so that nothing paid for is ever separated twice. No Qt.

A separation is found by its key: a hash of everything that decides its result (see build.separation_key). Its
stems live in one of two places:

- the open project file (a zip, see project.py), under separations/<key>/<output>.wav;
- the per-user store, a folder holding <key>/manifest.json and <key>/<output>.wav for every separation made on
  this computer, saved into a project or not, so that a crash before saving loses nothing. It also holds a record
  of each job started on MVSEP and not yet downloaded (pending/<key>.json), so that a cancelled or crashed build
  picks up the same job instead of paying for a new one.

SeparationCache ties the two together for the open project.
"""

import json
import os
import re
import shutil
import tempfile
import time
import zipfile
from contextlib import contextmanager
from dataclasses import dataclass, field

KEY = re.compile(r"[0-9a-f]{64}")
# An output's key, which names its file: MVSEP's own keys ("vocals", "back-instrum", "vocals-fullness-level-1").
OUTPUT_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
MANIFEST = "manifest.json"
PENDING = "pending"
MEMBER_DIR = "separations"
STORE_DAYS = 30  # separations in the per-user store not used for this long are deleted


def member(key: str, output: str) -> str:
    """The name of an output's file in a project file."""
    return f"{MEMBER_DIR}/{key}/{output}.wav"


@dataclass
class Separation:
    key: str
    model: str                  # MVSEP's render_id, as a string
    model_name: str
    options: dict[str, str]     # add_opt1… -> option key
    job: str                    # MVSEP's job hash
    date: str                   # when it was made, "YYYY-MM-DD HH:MM:SS" UTC
    outputs: dict[str, str] = field(default_factory=dict)  # output key -> label, one WAV each

    def to_json(self) -> dict:
        return {"model": self.model, "model_name": self.model_name, "options": self.options, "job": self.job,
                "date": self.date, "outputs": self.outputs}

    @classmethod
    def from_json(cls, key: str, data) -> "Separation":
        """Raises ValueError if `data` isn't a valid separation, whatever it holds."""
        if not KEY.fullmatch(key) or not isinstance(data, dict):
            raise ValueError("invalid separation")
        model, model_name, job, date = (data.get(name) for name in ("model", "model_name", "job", "date"))
        options, outputs = data.get("options"), data.get("outputs")
        if not all(isinstance(s, str) for s in (model, model_name, job, date)):
            raise ValueError("invalid separation")
        if not _str_dict(options) or not _str_dict(outputs) or not outputs:
            raise ValueError("invalid separation")
        if not all(OUTPUT_KEY.fullmatch(k) for k in outputs):
            raise ValueError("invalid separation")
        return cls(key, model, model_name, dict(options), job, date, dict(outputs))


def _str_dict(value) -> bool:
    return isinstance(value, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in value.items())


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())


# --- The per-user store ---

class SeparationStore:
    """The per-user folder of separations made on this computer, and of jobs started and not yet downloaded."""

    def __init__(self, folder: str) -> None:
        self.folder = folder

    def _dir(self, key: str) -> str:
        return os.path.join(self.folder, key)

    def get(self, key: str) -> Separation | None:
        """The separation with this key, if the store has it and all of its files."""
        try:
            with open(os.path.join(self._dir(key), MANIFEST), encoding="utf-8") as file:
                separation = Separation.from_json(key, json.load(file))
        except (OSError, ValueError):
            return None
        if not all(os.path.isfile(self.path(key, output)) for output in separation.outputs):
            return None
        return separation

    def path(self, key: str, output: str) -> str:
        return os.path.join(self._dir(key), f"{output}.wav")

    def begin(self, key: str) -> str:
        """A new empty folder to download a separation's files into; `finish` makes it the separation's."""
        os.makedirs(self.folder, exist_ok=True)
        return tempfile.mkdtemp(prefix=f".{key[:8]}-", dir=self.folder)

    def finish(self, folder: str, separation: Separation) -> None:
        """Make the files downloaded into `folder` (by `begin`) the separation's, with its manifest."""
        with open(os.path.join(folder, MANIFEST), "w", encoding="utf-8") as file:
            json.dump(separation.to_json(), file, ensure_ascii=False, indent=1)
        target = self._dir(separation.key)
        if os.path.isdir(target):
            shutil.rmtree(target, ignore_errors=True)
        os.replace(folder, target)

    def put_from(self, separation: Separation, read_output) -> None:
        """Store a separation whose files come from elsewhere: `read_output(output)` opens each as a binary file."""
        folder = self.begin(separation.key)
        try:
            for output in separation.outputs:
                with read_output(output) as source, open(os.path.join(folder, f"{output}.wav"), "wb") as target:
                    shutil.copyfileobj(source, target, 1 << 20)
            self.finish(folder, separation)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise

    # Pending jobs: started on MVSEP (so paid for) but not yet downloaded.

    def _pending_path(self, key: str) -> str:
        return os.path.join(self.folder, PENDING, f"{key}.json")

    def pending(self, key: str) -> str | None:
        """The MVSEP job hash of a job started for this key and not yet downloaded, if any."""
        try:
            with open(self._pending_path(key), encoding="utf-8") as file:
                job = json.load(file).get("job")
        except (OSError, ValueError, AttributeError):
            return None
        return job if isinstance(job, str) and job else None

    def set_pending(self, key: str, job: str) -> None:
        os.makedirs(os.path.join(self.folder, PENDING), exist_ok=True)
        path = self._pending_path(key)
        with open(path + ".tmp", "w", encoding="utf-8") as file:
            json.dump({"job": job, "date": now()}, file)
        os.replace(path + ".tmp", path)

    def clear_pending(self, key: str) -> None:
        try:
            os.remove(self._pending_path(key))
        except OSError:
            pass

    def prune(self, days: int = STORE_DAYS) -> None:
        """Delete separations not used for `days` days, and leftovers of downloads that never finished."""
        cutoff = time.time() - days * 86400
        try:
            names = os.listdir(self.folder)
        except OSError:
            return
        for name in names:
            path = os.path.join(self.folder, name)
            # A separation, or a download that never finished (see `begin`). A recent one of those may still be
            # under way in another window, so they get the same time.
            if KEY.fullmatch(name) or name.startswith("."):
                try:
                    if os.path.getmtime(path) < cutoff:
                        shutil.rmtree(path, ignore_errors=True)
                except OSError:
                    pass

    def touch(self, key: str) -> None:
        """Mark a separation as just used, so `prune` keeps it."""
        try:
            os.utime(self._dir(key))
        except OSError:
            pass


# --- The open project's separations ---

@dataclass
class Index:
    """What a project file records about its separations: every one it holds, and which each node used last."""

    entries: dict[str, Separation] = field(default_factory=dict)
    latest: dict[int, str] = field(default_factory=dict)  # node id -> key


class SeparationCache:
    """The separations of the open project: those in its file, and those made since it was saved, which are in the
    per-user store until saving copies them into the file.

    Saving keeps, for each node that still exists, the separation it used last (see `retained`).
    """

    def __init__(self, store: SeparationStore | None, project: str | None = None, index: Index | None = None) -> None:
        self.store = store
        self.project = project                   # the project file holding `in_project`, or None
        index = index or Index()
        self.entries: dict[str, Separation] = dict(index.entries)
        self.in_project: set[str] = set(index.entries)  # keys whose files are in the project file
        self.latest: dict[int, str] = dict(index.latest)
        self.dirty = False                       # changed since the project was saved

    def get(self, key: str) -> Separation | None:
        """The separation with this key: from the project, or else from the per-user store."""
        if key in self.entries and (key in self.in_project or self._in_store(key)):
            return self.entries[key]
        separation = self.store.get(key) if self.store else None
        if separation:
            self.entries[key] = separation
        return separation

    def _in_store(self, key: str) -> bool:
        return bool(self.store and self.store.get(key))

    def add(self, separation: Separation) -> None:
        """A separation just made (already in the per-user store)."""
        self.entries[separation.key] = separation

    def use(self, node_id: int, key: str) -> None:
        """Record that a node's latest build used this separation, so saving keeps it."""
        if self.latest.get(node_id) != key:
            self.latest[node_id] = key
            self.dirty = True
        if key not in self.in_project:
            self.dirty = True
        if self.store and key not in self.in_project:
            self.store.touch(key)

    def retained(self, node_ids) -> Index:
        """What saving a project with these nodes keeps: each one's latest separation, if it can still be found."""
        node_ids = set(node_ids)
        latest = {node_id: key for node_id, key in self.latest.items() if node_id in node_ids and self.get(key)}
        return Index({key: self.entries[key] for key in sorted(set(latest.values()))}, latest)

    @contextmanager
    def open(self, key: str, output: str):
        """An output's WAV file, opened for reading in binary."""
        if key in self.in_project and self.project:
            with zipfile.ZipFile(self.project) as archive, archive.open(member(key, output)) as file:
                yield file
        else:
            with open(self.store.path(key, output), "rb") as file:
                yield file

    def saved(self, project: str, index: Index) -> None:
        """The project was saved to `project`, holding `index`."""
        self.project = project
        self.entries = dict(index.entries)
        self.in_project = set(index.entries)
        self.latest = dict(index.latest)
        self.dirty = False

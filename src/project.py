"""Reading and writing .sgp project files. No Qt.

A project file is UTF-8 JSON:

    {
      "format": "stemgraph-project",
      "version": 1,
      "nodes": [{"id": 1, "type": "input", "x": 0, "y": 0, "values": {"name": "Song", "file": "stems/a.wav"}}],
      "connections": [{"src": 1, "src_output": 0, "dst": 2, "dst_input": 0}],
      "settings": {"resampling": "exact"},
      "view": {"zoom": 1.0, "center": [0, 0]}
    }

"settings" holds the project-wide settings (see graph.SETTINGS) that aren't on their defaults, and is left out
when none are. MVSEP separations and alignments aren't kept in the file but on this computer, whichever project
made them (see separations.py and alignments.py).

Project files used to be zip archives holding project.json, the stems of the project's separations (under
separations/<key>/<output>.wav) and, in project.json, its alignments. Opening one adds those to what this computer
keeps; saving it writes JSON.

File paths in node values are stored relative to the project file where possible, so a project folder can be
moved together with its audio. In memory they are always absolute.
"""

import io
import json
import math
import os
import tempfile
import zipfile
import zlib
from dataclasses import dataclass

import soundfile

import strings
from alignments import AlignmentStore
from graph import AUTO, AUTO_CHOICE, AUTO_HIDES, NODE_TYPES, SETTINGS, Graph, in_order, parse_outputs
from separations import NotAudio, Separation, SeparationStore

EXTENSION = ".sgp"
FORMAT = "stemgraph-project"
VERSION = 1
PROJECT_MEMBER = "project.json"  # in a project file from before they were JSON
PATH_FIELDS = ("file",)  # node fields that hold a file path


class ProjectError(Exception):
    """A project file that can't be loaded. The message is shown to the user."""


@dataclass
class ViewState:
    zoom: float = 1.0
    center_x: float = 0.0
    center_y: float = 0.0


def snapshot(graph: Graph) -> tuple:
    """Everything about a graph that saving would record. Two graphs with equal snapshots save the same."""
    return graph.state()


# --- Paths ---

def _slashes(path: str) -> str:
    return path.replace("\\", "/")


def path_to_file(path: str, project_dir: str) -> str:
    """An absolute path as stored in a project file in `project_dir`: relative if possible."""
    try:
        return _slashes(os.path.relpath(path, project_dir))
    except ValueError:  # on another drive
        return _slashes(path)


def path_from_file(path: str, project_dir: str) -> str:
    """A path read from a project file in `project_dir`, made absolute."""
    return _slashes(os.path.normpath(os.path.join(project_dir, path)))


# --- Writing ---

def dumps(graph: Graph, view: ViewState, project_path: str) -> str:
    """The project file's text for a project saved at `project_path`."""
    project_dir = os.path.dirname(os.path.abspath(project_path))
    nodes = []
    for node in sorted(graph.nodes.values(), key=lambda n: n.id):
        values = {}
        for name in node.type.fields:  # in the type's field order, for stable files
            value = node.values.get(name)
            if value:
                values[name] = path_to_file(value, project_dir) if name in PATH_FIELDS else value
        entry = {"id": node.id, "type": node.type_key, "x": node.x, "y": node.y, "values": values}
        if node.type.dynamic_outputs:
            entry["outputs"] = [list(output) for output in node.outputs]
        nodes.append(entry)
    connections = [
        {"src": c.src, "src_output": c.src_output, "dst": c.dst, "dst_input": c.dst_input}
        for c in sorted(graph.connections, key=lambda c: (c.src, c.src_output, c.dst, c.dst_input))
    ]
    data = {
        "format": FORMAT,
        "version": VERSION,
        "nodes": nodes,
        "connections": connections,
    }
    settings = {name: graph.setting(name) for name in SETTINGS if graph.setting(name)}  # in SETTINGS order
    if settings:
        data["settings"] = settings
    data |= {
        "view": {"zoom": view.zoom, "center": [round(view.center_x, 2), round(view.center_y, 2)]},
    }
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def save(graph: Graph, view: ViewState, path: str) -> None:
    """Write a project file. Writes a temporary file first, so a failed save never damages an existing file.

    Raises OSError if the file can't be written.
    """
    text = dumps(graph, view, path)
    directory = os.path.dirname(os.path.abspath(path))
    fd, temp = tempfile.mkstemp(prefix=".", suffix=EXTENSION + ".tmp", dir=directory)
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(text.encode("utf-8"))
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, path)
    except BaseException:
        try:
            os.remove(temp)
        except OSError:
            pass
        raise


# --- Reading ---

def _int(value) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProjectError(strings.INVALID_VALUE)
    return value


def _number(value) -> float:
    # json accepts NaN and Infinity, which no position or zoom can be.
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ProjectError(strings.INVALID_VALUE)
    return float(value)


def _dict(value) -> dict:
    if not isinstance(value, dict):
        raise ProjectError(strings.INVALID_VALUE)
    return value


def _list(value) -> list:
    if not isinstance(value, list):
        raise ProjectError(strings.INVALID_VALUE)
    return value


def _parse(text: str) -> dict:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise ProjectError(strings.NOT_A_PROJECT_OR_DAMAGED) from None
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ProjectError(strings.NOT_A_PROJECT)
    if _int(data.get("version")) > VERSION:
        raise ProjectError(strings.NEWER_VERSION)
    return data


def loads(text: str, project_path: str) -> tuple[Graph, ViewState]:
    """Parse project.json. Raises ProjectError if it isn't a valid project this version can read."""
    return _graph(_parse(text), project_path)


def _graph(data: dict, project_path: str) -> tuple[Graph, ViewState]:
    project_dir = os.path.dirname(os.path.abspath(project_path))
    graph = Graph()
    for entry in _list(data.get("nodes", [])):
        entry = _dict(entry)
        type_key = entry.get("type")
        if type_key not in NODE_TYPES:
            raise ProjectError(strings.UNKNOWN_NODE.format(type=type_key))
        node_id = _int(entry.get("id"))
        if node_id < 1 or node_id in graph.nodes:
            raise ProjectError(strings.INVALID_NODE)
        node = graph.add_node(type_key, _int(entry.get("x")), _int(entry.get("y")), node_id=node_id)
        values = _dict(entry.get("values", {}))
        # Older files may pair Auto with settings of their own, which Auto now resets: name the choice it stood
        # for, which keeps them.
        for name, hides in AUTO_HIDES.items():
            if name in node.type.fields and values.get(name, AUTO) == AUTO and any(values.get(f) for f in hides):
                values = {**values, name: AUTO_CHOICE[name]}
        for name, value in values.items():
            if name not in node.type.fields or not isinstance(value, str):
                raise ProjectError(strings.INVALID_NODE)
            try:
                graph.set_value(node.id, name, path_from_file(value, project_dir) if name in PATH_FIELDS else value)
            except ValueError:  # not one of a dropdown's choices
                raise ProjectError(strings.INVALID_NODE) from None
        if node.type.dynamic_outputs:
            try:
                graph.set_outputs(node.id, parse_outputs(entry.get("outputs", [])))
            except ValueError:
                raise ProjectError(strings.INVALID_NODE) from None

    connections = []
    for entry in _list(data.get("connections", [])):
        entry = _dict(entry)
        connections.append([_int(entry.get(key)) for key in ("src", "src_output", "dst", "dst_input")])
    # Inputs before outputs, and growing inputs in order: some ports only exist once others are connected.
    try:
        ordered = in_order(connections)
    except ValueError:  # a loop
        raise ProjectError(strings.INVALID_CONNECTION) from None
    for ends in ordered:
        before = len(graph.connections)
        # Graph.connect enforces the same rules as the editor; it also silently replaces a wire on the same
        # input, which a valid file never needs.
        if graph.connect(*ends) is None or len(graph.connections) != before + 1:
            raise ProjectError(strings.INVALID_CONNECTION)

    for name, value in _dict(data.get("settings", {})).items():
        if not isinstance(value, str):
            raise ProjectError(strings.INVALID_VALUE)
        try:
            graph.set_setting(name, value)
        except ValueError:  # not a setting, or not one of its choices
            raise ProjectError(strings.INVALID_VALUE) from None

    view = ViewState()
    if "view" in data:
        view_data = _dict(data["view"])
        view.zoom = _number(view_data.get("zoom", 1.0))
        center = _list(view_data.get("center", [0, 0]))
        if len(center) != 2 or view.zoom <= 0:
            raise ProjectError(strings.INVALID_VALUE)
        view.center_x, view.center_y = (_number(v) for v in center)
    return graph, view


def load(path: str, store: SeparationStore | None = None,
         alignments: AlignmentStore | None = None) -> tuple[Graph, ViewState]:
    """Read a project file: the graph and the view. The separations and alignments of a project file from before
    they were kept on this computer are added to `store` and `alignments`. Raises ProjectError for invalid files and
    OSError if it can't be read, or if its separations can't be added to `store`."""
    with open(path, "rb") as file:
        raw = file.read()
    if zipfile.is_zipfile(io.BytesIO(raw)):
        return _load_zip(path, store, alignments)
    data = _parse(_text(raw))
    return _graph(data, path)


def _text(raw: bytes) -> str:
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ProjectError(strings.NOT_A_PROJECT_OR_DAMAGED) from None


def _load_zip(path: str, store: SeparationStore | None,
              alignments: AlignmentStore | None) -> tuple[Graph, ViewState]:
    """Read a project file from before they were JSON (see the module's docstring)."""
    try:
        with zipfile.ZipFile(path) as archive:
            data = _parse(_text(archive.read(PROJECT_MEMBER)))
            graph, view = _graph(data, path)
            if store is not None:
                _add_separations(archive, data, store)
    except KeyError:  # a zip, but not a project
        raise ProjectError(strings.NOT_A_PROJECT) from None
    except (zipfile.BadZipFile, zlib.error, EOFError):
        raise ProjectError(strings.NOT_A_PROJECT_OR_DAMAGED) from None
    if alignments is not None:
        alignments.add_from_project(data.get("alignments"))
        try:
            alignments.save()
        except OSError:
            pass  # they can be searched for again
    return graph, view


def _add_separations(archive: zipfile.ZipFile, data: dict, store: SeparationStore) -> None:
    """Add the separations an old project file holds to `store`. One that isn't valid, whose stems aren't all
    there, or whose stems aren't audio, is left out: it's as if it had never been made."""
    section = data.get("separations")
    entries = section.get("entries") if isinstance(section, dict) else None
    members = set(archive.namelist())
    for key, entry in (entries.items() if isinstance(entries, dict) else ()):
        try:
            separation = Separation.from_json(key, entry)
        except ValueError:
            continue
        stems = {output: f"separations/{key}/{output}.wav" for output in separation.outputs}
        if store.get(key) or not all(name in members for name in stems.values()):
            continue
        try:
            store.put_from(separation, lambda output, stems=stems: archive.open(stems[output]))
        except (NotAudio, soundfile.LibsndfileError, RuntimeError):
            continue

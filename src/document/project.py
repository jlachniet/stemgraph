"""Reading and writing .sgp project files. No Qt.

A project file is UTF-8 JSON:

    {
      "format": "stemgraph-project",
      "version": 2,
      "nodes": [{"id": 1, "type": "input", "x": 0, "y": 0, "values": {"name": "Song", "file": "stems/a.wav"}}],
      "connections": [{"src": 1, "src_output": 0, "dst": 2, "dst_input": 0}],
      "settings": {"resampling": "exact"},
      "view": {"zoom": 1.0, "center": [0, 0]}
    }

"settings" holds the project-wide settings (see graph.SETTINGS) that aren't on their defaults, and is left out
when none are. MVSEP results and alignments aren't kept in the file but on this computer, whichever project
made them (see mvsep/store and alignment/alignments.py).

File paths in node values are stored relative to the project file where possible, so a project folder can be
moved together with its audio. In memory they are always absolute.
"""

import json
import math
import os
import tempfile
from dataclasses import dataclass

from document.field_values import SETTINGS
from document.graph import Graph
from document.node_types import NODE_TYPES
from document.old_nodes import replace_old_nodes
from document.saved_graph import in_order, parse_outputs
from strings import file_text

EXTENSION = ".sgp"
FORMAT = "stemgraph-project"
# 2: Match EQ, Match Dynamics, Match Mastering and Match Stems to Mix nodes, which 0.1.0 (version 1) can't read, and
# Match Level nodes that match loudness. Version 1's Aligns, Subtracts and Match Levels are read as Match Stems to
# Mix nodes (see old_nodes.py).
VERSION = 2
PATH_FIELDS = ("file",)  # node fields that hold a file path


class ProjectError(Exception):
    """A project file that can't be loaded. The message is shown to the user."""


@dataclass
class ViewState:
    zoom: float = 1.0
    center_x: float = 0.0
    center_y: float = 0.0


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
    data["view"] = {"zoom": view.zoom, "center": [round(view.center_x, 2), round(view.center_y, 2)]}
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
        raise ProjectError(file_text.INVALID_VALUE)
    return value


def _number(value) -> float:
    # json accepts NaN and Infinity, which no position or zoom can be.
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ProjectError(file_text.INVALID_VALUE)
    return float(value)


def _dict(value) -> dict:
    if not isinstance(value, dict):
        raise ProjectError(file_text.INVALID_VALUE)
    return value


def _list(value) -> list:
    if not isinstance(value, list):
        raise ProjectError(file_text.INVALID_VALUE)
    return value


def _parse(text: str) -> dict:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise ProjectError(file_text.NOT_A_PROJECT_OR_DAMAGED) from None
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ProjectError(file_text.NOT_A_PROJECT)
    if _int(data.get("version")) > VERSION:
        raise ProjectError(file_text.NEWER_VERSION)
    return data


def loads(text: str, project_path: str) -> tuple[Graph, ViewState]:
    """Parse project.json. Raises ProjectError if it isn't a valid project this version can read."""
    return _graph(_parse(text), project_path)


def _graph(data: dict, project_path: str) -> tuple[Graph, ViewState]:
    project_dir = os.path.dirname(os.path.abspath(project_path))
    graph = Graph()
    connections = [[_int(_dict(entry).get(key)) for key in ("src", "src_output", "dst", "dst_input")]
                   for entry in _list(data.get("connections", []))]
    nodes, connections = replace_old_nodes(_list(data.get("nodes", [])), connections)
    for entry in nodes:
        entry = _dict(entry)
        type_key = entry.get("type")
        if type_key not in NODE_TYPES:
            raise ProjectError(file_text.UNKNOWN_NODE.format(type=type_key))
        node_id = _int(entry.get("id"))
        if node_id < 1 or node_id in graph.nodes:
            raise ProjectError(file_text.INVALID_NODE)
        node = graph.add_node(type_key, _int(entry.get("x")), _int(entry.get("y")), node_id=node_id)
        for name, value in _dict(entry.get("values", {})).items():
            if name not in node.type.fields or not isinstance(value, str):
                raise ProjectError(file_text.INVALID_NODE)
            try:
                graph.set_value(node.id, name, path_from_file(value, project_dir) if name in PATH_FIELDS else value)
            except ValueError:  # not one of a dropdown's choices
                raise ProjectError(file_text.INVALID_NODE) from None
        if node.type.dynamic_outputs:
            try:
                graph.set_outputs(node.id, parse_outputs(entry.get("outputs", [])))
            except ValueError:
                raise ProjectError(file_text.INVALID_NODE) from None

    # Inputs before outputs, and growing inputs in order: some ports only exist once others are connected.
    try:
        ordered = in_order(connections)
    except ValueError:  # a loop
        raise ProjectError(file_text.INVALID_CONNECTION) from None
    for ends in ordered:
        before = len(graph.connections)
        # Graph.connect enforces the same rules as the editor; it also silently replaces a wire on the same
        # input, which a valid file never needs.
        if graph.connect(*ends) is None or len(graph.connections) != before + 1:
            raise ProjectError(file_text.INVALID_CONNECTION)

    for name, value in _dict(data.get("settings", {})).items():
        if not isinstance(value, str):
            raise ProjectError(file_text.INVALID_VALUE)
        try:
            graph.set_setting(name, value)
        except ValueError:  # not a setting, or not one of its choices
            raise ProjectError(file_text.INVALID_VALUE) from None

    view = ViewState()
    if "view" in data:
        view_data = _dict(data["view"])
        view.zoom = _number(view_data.get("zoom", 1.0))
        center = _list(view_data.get("center", [0, 0]))
        if len(center) != 2 or view.zoom <= 0:
            raise ProjectError(file_text.INVALID_VALUE)
        view.center_x, view.center_y = (_number(v) for v in center)
    return graph, view


def load(path: str) -> tuple[Graph, ViewState]:
    """Read a project file: the graph and the view. Raises ProjectError for invalid files and OSError if it can't
    be read."""
    with open(path, "rb") as file:
        raw = file.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ProjectError(file_text.NOT_A_PROJECT_OR_DAMAGED) from None
    return loads(text, path)

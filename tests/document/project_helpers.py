"""Helpers the project file tests share."""

import json

from document.project import FORMAT, VERSION


def project_text(**overrides) -> str:
    data = {"format": FORMAT, "version": VERSION, "nodes": [], "connections": []}
    data.update(overrides)
    return json.dumps(data)

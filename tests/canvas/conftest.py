"""Fixtures for the canvas tests."""

import pytest

from canvas.view.view import EditorView
from document.graph import Graph


@pytest.fixture
def view(qapp):
    v = EditorView(Graph())
    v.resize(800, 600)
    v.show()
    qapp.processEvents()
    yield v
    v.hide()
    v.deleteLater()

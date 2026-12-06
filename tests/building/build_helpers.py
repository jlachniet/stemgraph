"""Helpers the build tests share: graphs, audio files to build them from, and running a build."""

import numpy as np
import pytest
import soundfile

from alignment.drift import drift
from building.build import make_plan
from building.plan import BuildProblems
from building.run import run as run_build
from document.graph import Graph
from dsp import audio


def tone(path, rate=44100, channels=2, frames=4410, silent_start=0) -> str:
    rng = np.random.default_rng(len(str(path)))
    data = rng.uniform(-0.5, 0.5, (frames, channels)).astype(np.float32)
    data[:silent_start] = 0
    soundfile.write(path, data, rate, subtype="FLOAT")
    return str(path)


def add_input(g: Graph, name: str = "", file: str | None = None, x=0, y=0) -> int:
    node = g.add_node("input", x, y)
    if name:
        g.set_value(node.id, "name", name)
    if file:
        g.set_value(node.id, "file", file)
    return node.id


def add_output(g: Graph, name: str, source: int | None = None, src_output=0, y=0) -> int:
    node = g.add_node("output", 500, y)
    g.set_value(node.id, "name", name)
    if source is not None:
        g.connect(source, src_output, node.id, 0)
    return node.id


def add_split(g: Graph, source: int | None) -> int:
    node = g.add_node("split_mid_side", 250, 0)
    if source is not None:
        g.connect(source, 0, node.id, 0)
    return node.id


def finish(*files: str) -> list[str]:
    """The steps that end a build, once every file is prepared."""
    return ["Checking levels", *(f"Writing {file}" for file in files)]


def problems(g: Graph) -> list[str]:
    with pytest.raises(BuildProblems) as raised:
        make_plan(g)
    return raised.value.problems


def run(plan, folder, cancel_at: int | None = None):
    labels, lines = [], []

    def started(index, label):
        labels.append((index, label))

    ok = run_build(plan, str(folder), started, lambda kind, text: lines.append((kind, text)),
                   lambda: cancel_at is not None and len(labels) > cancel_at)
    return ok, labels, lines


def set_alignment(g: Graph, node: int, algorithm: str, mode: str = "") -> None:
    """Set an Align's or Subtract's alignment: "whole_sample" or "subsample" (Correlation at that Precision),
    "drift" (Drift correction in Drift mode `mode`), or "" (Auto)."""
    if algorithm in ("whole_sample", "subsample"):
        g.set_value(node, "alignment", "correlation")
        g.set_value(node, "precision", "whole_sample" if algorithm == "whole_sample" else "")
    else:
        g.set_value(node, "alignment", algorithm)
        if algorithm == "drift":
            g.set_value(node, "drift", mode)


def offset_copy(path, source, lag, frames=6000, invert=False) -> str:
    """A file holding `source` moved `lag` frames later (cut to fit), maybe inverted."""
    x = soundfile.read(source, dtype="float32")[0]
    y = np.zeros((frames, 2), dtype=np.float32)
    start, stop = max(lag, 0), min(frames, len(x) + lag)
    y[start:stop] = x[start - lag:stop - lag]
    soundfile.write(path, -y if invert else y, 44100, subtype="FLOAT")
    return str(path)


def drifted_copy(path, source, speed, lag) -> str:
    """A file holding `source` played at `speed` about its pivot, then moved `lag` frames later."""
    x = soundfile.read(source, dtype="float64")[0]
    soundfile.write(path, drift.warp(x, speed, lag), 44100, subtype="DOUBLE")
    return str(path)


def noise(path, seed, frames=4410, data=None) -> str:
    data = np.random.default_rng(seed).uniform(-0.25, 0.25, (frames, 2)) if data is None else data
    soundfile.write(path, data.astype(np.float32), 44100, subtype="FLOAT")
    return str(path)


def read(path) -> np.ndarray:
    data, rate = soundfile.read(path, dtype="float32")
    assert rate == audio.RATE
    return data


def add_align(g: Graph, source: int | None, reference: int | None, algorithm="subsample", mode="") -> int:
    """An Align node aligning `source` to `reference` (its second and first inputs, as a Subtract's); it finds a
    sub-sample lag without correcting clock drift unless asked to, so the lag-only tests stay exact."""
    node = g.add_node("align", 250, 0)
    set_alignment(g, node.id, algorithm, mode)
    if reference is not None:
        g.connect(reference, 0, node.id, 0)
    if source is not None:
        g.connect(source, 0, node.id, 1)
    return node.id


def add_subtract(g: Graph, source: int | None, minus: int | None, align="", algorithm="subsample", match="") -> int:
    node = g.add_node("subtract", 250, 0)
    set_alignment(g, node.id, algorithm)
    if source is not None:
        g.connect(source, 0, node.id, 0)
    if minus is not None:
        g.connect(minus, 0, node.id, 1)
    g.set_value(node.id, "align", align)
    g.set_value(node.id, "match", match)
    return node.id

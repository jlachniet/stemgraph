"""MVSEP nodes in a build: what decides an MVSEP result, what it costs, and whether MVSEP takes it."""

import hashlib
import json
import os

import numpy as np

from alignment.drift import geometry
from alignment.fast_drift import fast_drift
from building.names import output_feeds
from building.plan import file_key
from document.field_values import DRIFT, EXHAUSTIVE, MVSEP_OPTIONS, RATES
from document.graph import Graph
from document.node import Node
from dsp import audio, resampler
from mvsep.api import mvsep
from mvsep.store.store import ResultStore

_file_hashes: dict[tuple, str] = {}  # (file key, size, modification time) -> sha256 of the file's contents
# result key -> how long its audio turned out to be, in frames, when longer than planned for (see
# actions/mvsep_run.submit), so that the next build prices it at that length
measured_frames: dict[str, int] = {}


def file_hash(path: str) -> str:
    """The sha256 of a file's contents, remembered while the file stays the same size and age."""
    stat = os.stat(path)
    memo = (file_key(path), stat.st_size, stat.st_mtime_ns)
    if memo not in _file_hashes:
        digest = hashlib.sha256()
        with open(path, "rb") as file:
            while chunk := file.read(1 << 20):
                digest.update(chunk)
        _file_hashes[memo] = digest.hexdigest()
    return _file_hashes[memo]


class Unknown(Exception):
    """Something a result depends on can't be known: a problem already reported."""


class Recipes:
    """What decides each MVSEP node's result, and how long its audio can be. With `cache`, a node's key is the one
    its result is saved under, if the node's audio is known to be another's (see mvsep/store/aliases.py)."""

    def __init__(self, graph: Graph, feeds: dict, file_info: dict, cache: ResultStore | None = None) -> None:
        self.graph = graph
        self.cache = cache
        self.feeds = feeds
        self.file_info = file_info
        self.rate = RATES[graph.setting("rate")]
        self.resampling = graph.setting("resampling")
        self.keys: dict[int, str] = {}

    def _input(self, node: Node) -> tuple:
        found = self.file_info.get(file_key(node.values.get("file") or ""))
        if found is None:
            raise Unknown
        return found

    def recipe(self, node_id: int, output: int):
        """What comes out of a node's output, as plain data: everything that decides it, and nothing else (no
        names, positions or file paths)."""
        node = self.graph.nodes[node_id]
        if node.type_key == "input":
            path, file_rate, _, _ = self._input(node)
            try:
                found = {"file": file_hash(path)}
            except OSError:
                raise Unknown from None
            if file_rate != self.rate:
                found["resampled"] = [file_rate, self.resampling]
            return found
        if node.type_key == "mvsep":
            return {"result": self.key(node_id), "output": node.outputs[output][0]}
        sources = [self.recipe(*source) for source in output_feeds(self.graph, node_id, output)]
        if node.type_key == "subtract" and output >= 1 and not node.is_on("align") and node.is_on("match"):
            # Made as 0.1.0's Match Level made its output, and what old projects' Match Levels became (see
            # saved_graph.replace_old_match_levels): its recipe, so that results and alignments saved then are found.
            return {"type": "match", "output": 0, "values": {}, "sources": sources}
        values = {name: node.choice(name) for name in node.type.fields if name != "name"}
        if self.graph.output_input(node_id, output) is not None:
            # Every per-input output is made alike, wherever it is: give it the index the first one has, so that
            # removing another input, which moves it up, doesn't change what depends on it.
            output = len(node.type.outputs)
        return {"type": node.type_key, "output": output, "values": values, "sources": sources}

    def key(self, node_id: int) -> str:
        """An MVSEP node's result key: the sha256 of its recipe, or the key that leads to."""
        if node_id not in self.keys:
            node = self.graph.nodes[node_id]
            feed = self.feeds.get((node_id, 0))
            if feed is None:
                raise Unknown
            recipe = _job(node.values.get("model", ""), node.values, self.rate) | {"audio": self.recipe(*feed)}
            key = _hash(recipe)
            self.keys[node_id] = self.cache.resolve(key) if self.cache else key
        return self.keys[node_id]

    def frames(self, node_id: int, output: int) -> tuple[int, bool]:
        """The longest a node's output can be, in frames at the project's rate, and whether that is exactly how
        long it is. An alignment can move audio later, past the end of what it's aligned to, by as much as only
        running it tells (see _aligned), so what it feeds is counted at the longest it can be. A Match Level's,
        Match EQ's, Match Dynamics' or Match Mastering's output is as long as its audio, and any other node's as
        its longest source; a result's stems are taken to be as long as what was sent, which MVSEP doesn't promise
        (see actions/mvsep_run.submit)."""
        node = self.graph.nodes[node_id]
        if node.type_key == "input":
            _, file_rate, _, frames = self._input(node)
            return resampler.resampled_length(frames, file_rate, self.rate), True
        if node.type_key == "align":
            return self._aligned(node, self.graph.output_input(node_id, output))
        if node.type_key in ("level_match", "eq_match", "dynamics_match", "mastering_match"):
            return self._fed(node_id, 1)
        if node.type_key == "subtract":
            if output >= 1:
                return self._subtracted(node, self.graph.output_input(node_id, output))
            minuses = [c.dst_input for c in self.graph.sources(node_id) if c.dst_input >= node.type.fixed_inputs]
            parts = [self._fed(node_id, 0), *(self._subtracted(node, index) for index in minuses)]
        else:
            parts = [self.frames(*source) for source in output_feeds(self.graph, node_id, output)]
        return max((frames for frames, _ in parts), default=0), all(exact for _, exact in parts)

    def _fed(self, node_id: int, index: int) -> tuple[int, bool]:
        """frames() of what feeds a node's input, or (0, True) if nothing does."""
        source = self.feeds.get((node_id, index))
        return self.frames(*source) if source else (0, True)

    def _aligned(self, node: Node, index: int) -> tuple[int, bool]:
        """frames() of the audio on an Align's or Subtract's input `index`, aligned to the one on its first input,
        by the node's Alignment and Drift mode: the longest the search it uses can make it."""
        frames, _ = self._fed(node.id, index)
        reference, _ = self._fed(node.id, 0)
        if node.choice("alignment") != DRIFT:
            return audio.longest_aligned(frames, reference), False
        if node.choice("drift") == EXHAUSTIVE:
            return geometry.longest_aligned(frames, reference), False
        return fast_drift.longest_aligned(frames, reference), False

    def _subtracted(self, node: Node, index: int) -> tuple[int, bool]:
        """frames() of what a Subtract takes away for the minus on input `index`: aligned unless the node says not
        to (matching its level doesn't change its length)."""
        if node.is_on("align"):
            return self._aligned(node, index)
        return self._fed(node.id, index)


def audio_key(model: str, chosen: dict[str, str], rate: int, samples: np.ndarray) -> str:
    """The key of an MVSEP job that sends `samples` (float32, as sent) to `model` with the options `chosen`: as
    Recipes.key, but from the audio itself rather than from what made it."""
    samples = np.ascontiguousarray(samples)
    digest = hashlib.sha256(memoryview(samples).cast("B")).hexdigest()
    return _hash(_job(model, chosen, rate) | {"audio": {"samples": digest, "shape": list(samples.shape)}})


def _job(model: str, values: dict, rate: int) -> dict:
    """What decides an MVSEP job's result, besides its audio."""
    options = {name: values[name] for name in MVSEP_OPTIONS if values.get(name)}
    return {"model": model, "options": options, "format": mvsep.OUTPUT_FORMAT, "rate": rate}


def _hash(recipe: dict) -> str:
    text = json.dumps(recipe, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode()).hexdigest()


# Bump when a change to the alignment searches changes what they find, so that alignments saved before are searched
# for again.
ALIGNMENT_SEARCH = 1


def alignment_key(recipes: Recipes, source: tuple[int, int], reference: tuple[int, int], phat: bool,
                  subsample: bool, mode: str | None) -> str | None:
    """The key an alignment of the node output `source` to `reference` is saved under (see alignment/alignments.py): the
    sha256 of everything that decides what the search finds. `phat`, `subsample` and `mode` are as for _align. None
    if it can't be known (an Input file can't be read)."""
    try:
        recipe = {
            "search": ALIGNMENT_SEARCH,
            "source": recipes.recipe(*source),
            "reference": recipes.recipe(*reference),
            "rate": recipes.rate,
            "whiten": phat,
            "drift": mode,
            "subsample": subsample if mode is None else None,  # (drift correction has no choice of precision)
        }
    except Unknown:
        return None
    return _hash(recipe)

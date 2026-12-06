"""Separate nodes in a build: what decides a separation's result, what it costs, and whether MVSEP takes it."""

import hashlib
import json
import os

from alignment.drift import geometry
from alignment.fast_drift import fast_drift
from building.names import output_feeds
from building.plan import file_key
from document.field_values import DRIFT, EXHAUSTIVE, RATES, SEPARATE_OPTIONS
from document.graph import Graph
from document.node import Node
from dsp import audio, resampler
from separation.mvsep import mvsep

_file_hashes: dict[tuple, str] = {}  # (file key, size, modification time) -> sha256 of the file's contents
# separation key -> how long its audio turned out to be, in frames, when longer than planned for (see
# build_mvsep.submit), so that the next build prices it at that length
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
    """Something a separation depends on can't be known: a problem already reported."""


class Recipes:
    """What decides each Separate node's result, and how long its audio can be."""

    def __init__(self, graph: Graph, feeds: dict, file_info: dict) -> None:
        self.graph = graph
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
            return {"separation": self.key(node_id), "output": node.outputs[output][0]}
        sources = [self.recipe(*source) for source in output_feeds(self.graph, node_id, output)]
        values = {name: node.choice(name) for name in node.type.fields if name != "name"}
        if self.graph.output_input(node_id, output) is not None:
            # Every per-input output is made alike, wherever it is: give it the index the first one has, so that
            # removing another input, which moves it up, doesn't change what depends on it.
            output = len(node.type.outputs)
        return {"type": node.type_key, "output": output, "values": values, "sources": sources}

    def key(self, node_id: int) -> str:
        """A Separate node's separation key: the sha256 of its recipe."""
        if node_id not in self.keys:
            node = self.graph.nodes[node_id]
            feed = self.feeds.get((node_id, 0))
            if feed is None:
                raise Unknown
            recipe = {
                "model": node.values.get("model", ""),
                "options": {name: node.values[name] for name in SEPARATE_OPTIONS if node.values.get(name)},
                "format": mvsep.OUTPUT_FORMAT,
                "rate": self.rate,
                "audio": self.recipe(*feed),
            }
            text = json.dumps(recipe, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
            self.keys[node_id] = hashlib.sha256(text.encode()).hexdigest()
        return self.keys[node_id]

    def frames(self, node_id: int, output: int) -> tuple[int, bool]:
        """The longest a node's output can be, in frames at the project's rate, and whether that is exactly how
        long it is. An alignment can move audio later, past the end of what it's aligned to, by as much as only
        running it tells (see _aligned), so what it feeds is counted at the longest it can be. Any other node's
        output is as long as its longest source; a separation's stems are taken to be as long as what was sent,
        which MVSEP doesn't promise (see build_mvsep.submit)."""
        node = self.graph.nodes[node_id]
        if node.type_key == "input":
            _, file_rate, _, frames = self._input(node)
            return resampler.resampled_length(frames, file_rate, self.rate), True
        if node.type_key == "align":
            return self._aligned(node, self.graph.output_input(node_id, output))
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


def separation_key(graph: Graph, node_id: int) -> str | None:
    """The key a Separate node's separation is saved under (see separation/store), or None if it can't be known yet
    (an input file missing or unreadable, or nothing connected)."""
    feeds = {(c.dst, c.dst_input): (c.src, c.src_output) for c in graph.connections}
    file_info = {}
    for node in graph.nodes.values():
        if node.type_key == "input" and node.values.get("file"):
            try:
                rate, channels, frames = audio.info(node.values["file"])
            except audio.AudioError:
                continue
            file_info[file_key(node.values["file"])] = (node.values["file"], rate, channels, frames)
    try:
        return Recipes(graph, feeds, file_info).key(node_id)
    except Unknown:
        return None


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
    text = json.dumps(recipe, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode()).hexdigest()







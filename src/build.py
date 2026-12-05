"""Building: turning a graph into exported audio files. No Qt.

make_plan() checks the graph and lists the steps; run() carries them out. Only the Outputs chosen to be built (see
graph.Node.builds) and what feeds them are checked or computed. Each Output's audio is first written as a 32-bit
float file, its levels then checked (the user may turn every file down, or let them clip), and only then encoded in
the export format (see formats.py). Files are written under temporary names and renamed into place only once every
output has been written, so a failed or cancelled build leaves the export folder as it was.
"""

import hashlib
import heapq
import json
import math
import os
import re
import tempfile
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import soundfile

import audio
import drift
import fast_drift
import formats
import mvsep
import remote
import strings
from alignments import Alignment, AlignmentStore
from graph import (
    DRIFT,
    EXHAUSTIVE,
    KEEP,
    LEFT,
    MID_SIDE,
    MONO,
    PAN_RANGE,
    RATES,
    RIGHT,
    SEPARATE_OPTIONS,
    SETTINGS,
    SOXR_QUALITY,
    WHOLE_SAMPLE,
    Graph,
    Node,
    level_value,
)
from separations import Separation, SeparationStore

MIX_NAMED_SOURCES = 3  # a Mix of more sources than this is named after the first two: "Drums + Bass + 4 more"
MAX_FILE_NAME = 255  # characters, including the extension
INVALID_CHARACTERS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL"} | {f"{p}{n}" for p in ("COM", "LPT") for n in "123456789¹²³"}

# MVSEP's limits on a file a premium account sends
MAX_MINUTES = 100
MAX_MEGABYTES = 1000
WAV_HEADER = 80  # bytes, at most, of a 32-bit float WAV's header (see audio.write_wav)

# Log line kinds
INFO = "info"
WARNING = "warning"
ERROR = "error"
DONE = "done"  # the line that says the build finished and every file was written

# Step kinds, which decide the order steps run in (see _prioritised)
SUBMIT = "submit"    # sends audio to MVSEP, or picks up a separation sent before
COLLECT = "collect"  # waits for a separation and loads its stems


class BuildProblems(Exception):
    """The graph can't be built. `problems` are sentences shown to the user."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


# --- File names ---

def export_name(name: str, extension: str = formats.DEFAULT.extension) -> str | None:
    """The file name an Output called `name` is saved as, with `extension`, or None if the name is blank.

    Characters Windows doesn't allow in file names, and trailing dots and spaces, become "-". A name Windows
    reserves for devices (CON, NUL, COM1, …) gets "-" after it: "CON" is saved as "CON-.wav".
    """
    if not name.strip():
        return None
    name = INVALID_CHARACTERS.sub("-", name)
    stripped = name.rstrip(". ")
    name = stripped + "-" * (len(name) - len(stripped))
    first, dot, rest = name.partition(".")
    if first.rstrip(" ").upper() in RESERVED_NAMES:  # Windows ignores what follows the first dot, and spaces
        name = first + "-" + dot + rest
    return name + extension


# --- Plan ---

@dataclass
class Context:
    """What the steps of a running build share."""

    folder: str
    cancelled: Callable[[], bool]
    rate: int                                       # the project's sample rate, which every step works at
    store: dict = field(default_factory=dict)      # results so far, by key
    temps: dict = field(default_factory=dict)      # export file name -> temporary file holding it
    prepared: dict = field(default_factory=dict)   # export file name -> temporary float WAV of its audio
    peaks: dict = field(default_factory=dict)      # export file name -> its peak, in dBFS
    # Asked, with (file name, peak) of each file that would clip, how many dB to turn every file down by; None to
    # cancel the build.
    choose_gain: Callable[[list[tuple[str, float]]], float | None] = lambda peaks: 0.0
    gain: float = 0.0                              # dB every file is turned down by
    cache: SeparationStore | None = None           # the MVSEP separations made on this computer
    runner: remote.SeparationRunner | None = None  # gets separations from MVSEP in the background
    alignments: AlignmentStore | None = None       # the alignments found on this computer, which steps use and add to


@dataclass
class Step:
    label: str                                      # shown as the current step and logged when it starts
    action: Callable[[Context], list]               # does the work; returns extra log lines as (kind, text)
    uses: tuple = ()                                # store keys it reads
    notes: tuple = ()                               # log lines as (kind, text), logged as it starts
    makes: tuple | list = ()                        # store keys it writes
    kind: str = ""                                  # SUBMIT, COLLECT or "" for local work
    activity: str = strings.ACTIVITY_PROCESSING     # what it waits on, shown next to the step count
    # The key of the MVSEP job it waits for, if it does. Such a step is shown but not logged: it starts while the
    # job may still be uploading, which the runner logs.
    waits_for: str | None = None


@dataclass
class PaidJob:
    """A separation a build would send to MVSEP, for the user to confirm."""

    source: str                                     # what is separated: "Song"
    model: str                                      # the model's name
    seconds: float                                  # how long the audio is, or at most if not `exact`
    credits: int                                    # what it costs, at most; 0 if an earlier build already paid
    resumed: bool = False                           # an earlier build's job, still running or not downloaded
    exact: bool = True                              # False if the audio may turn out shorter (see _Recipes.frames)
    evicted: str | None = None                      # when it was moved to the Recycle Bin, if it was made before


@dataclass
class SeparateNode:
    """What a build does for a Separate node: use a saved separation, pick up a job, or start one."""

    key: str                                        # see separation_key
    cached: Separation | None = None
    pending: str | None = None                      # the MVSEP job hash of a job an earlier build started
    evicted: str | None = None                      # when, if `pending` is the job of a separation moved to the
                                                    # Recycle Bin, which MVSEP may still have
    model: mvsep.Model | None = None
    chosen: dict[str, str] = field(default_factory=dict)  # the node's option values
    credits: int = 0                                # what a new job was confirmed to cost


@dataclass
class Plan:
    steps: list[Step]
    files: list[str]                                # export file names, in the order they are written
    rate: int                                       # the project's sample rate, which every step works at
    export: formats.Export = field(default_factory=formats.Export)  # the format files are written in
    paid: list[PaidJob] = field(default_factory=list)  # separations to confirm, those already paid for included
    separations: dict[int, str] = field(default_factory=dict)  # Separate node id -> the key of its separation
    cache: SeparationStore | None = None
    alignments: AlignmentStore | None = None

    @property
    def credits(self) -> int:
        """What the build costs, in MVSEP credits."""
        return sum(job.credits for job in self.paid)


def input_name(node: Node) -> str:
    """What an Input is called: its name, or for a blank one its file's name without the extension ("Song"),
    or "Input" if it has no file."""
    name = node.values.get("name", "").strip()
    if name:
        return name
    file = node.values.get("file")
    return Path(file).stem if file else strings.NODE_INPUT


def _output_inputs(graph: Graph, node_id: int, output: int) -> list[int]:
    """The inputs a node's output depends on, by index: for a per-input output, the node's first input (an Align's
    reference, a Subtract's audio) and its own input; otherwise all of them, a growing node's empty one included."""
    own = graph.output_input(node_id, output)
    if own is not None:
        return [0, own]
    return list(range(graph.input_count(node_id)))


def _source_name(graph: Graph, feeds: dict, node_id: int, output: int) -> str:
    """A name for what comes out of a node's output: "Song" for an Input, "Song center" for a split of it."""
    node = graph.nodes[node_id]
    if node.type_key == "input":
        return input_name(node)
    sources = []
    for index in _output_inputs(graph, node_id, output):
        source = feeds.get((node_id, index))
        if source:
            sources.append(_source_name(graph, feeds, *source))
        elif index < node.type.fixed_inputs:  # a growing node's empty input isn't a source
            sources.append(node.type.title)
    return _derived_name(graph, node, output, sources)


def _derived_name(graph: Graph, node: Node, output: int, sources: list[str]) -> str:
    """What comes out of a processing node's output, named after what feeds the inputs it depends on (see
    _output_inputs): "Song center", "Song inverted", "Song − Instrumental"."""
    if node.type_key == "invert":
        return strings.SOURCE_INVERTED.format(source=sources[0])
    if node.type_key == "map_channels":
        return _channels_name(node, sources[0])
    if node.type_key == "gain":
        return strings.SOURCE_GAIN.format(source=sources[0], gain=signed_db(node.level("gain")))
    if node.type_key == "pan":
        return strings.SOURCE_PAN.format(source=sources[0], pan=pan_words(node.pan("pan")))
    if node.type_key == "align":
        return strings.SOURCE_ALIGNED.format(source=sources[1])  # (sources[0] is the reference)
    if node.type_key == "mix":
        return _mix_name(node, sources)
    if node.type_key == "subtract":
        if output >= 1:  # what was subtracted: a minus input, aligned and its level matched unless told not to
            if node.is_on("align"):
                return strings.SOURCE_ALIGNED.format(source=sources[1])
            return strings.SOURCE_MATCHED.format(source=sources[1]) if node.is_on("match") else sources[1]
        return _subtract_name(node, sources)
    if node.type_key == "match":
        return strings.SOURCE_MATCHED.format(source=sources[1])  # (sources[0] is the reference)
    return strings.SOURCE_OUTPUT.format(source=sources[0], port=graph.output_labels(node.id)[output])


def _routing(node: Node) -> tuple[int | None, int | None]:
    """What a Map Channels node's left and right output channels are taken from, as audio.route_channels takes them: an
    input channel's index, or None for their average."""
    def channel(name: str, default: int) -> int | None:
        return {"": default, LEFT: 0, RIGHT: 1, MONO: None}[node.choice(name)]
    return channel("left", 0), channel("right", 1)


def _channels_name(node: Node, source: str) -> str:
    """A Map Channels node's output named after its source and what it does: "Song channels swapped", "Song left
    channel", "Song mono"; just "Song" if it leaves the channels as they are."""
    routing = _routing(node)
    if routing == (0, 1):
        return source
    if routing == (1, 0):
        return strings.SOURCE_SWAPPED.format(source=source)
    if routing == (None, None):
        return strings.SOURCE_MONO.format(source=source)
    if routing[0] == routing[1]:
        channel = strings.CHANNEL_LEFT if routing[0] == 0 else strings.CHANNEL_RIGHT
        return strings.SOURCE_CHANNEL.format(source=source, channel=channel)
    return strings.SOURCE_REROUTED.format(source=source)


def _channels_step(routing: tuple[int | None, int | None], source: str) -> str:
    """The step label of a Map Channels node that changes its source's channels (see _channels_name)."""
    if routing == (1, 0):
        return strings.STEP_SWAP.format(source=source)
    if routing == (None, None):
        return strings.STEP_MONO.format(source=source)
    if routing[0] == routing[1]:
        channel = strings.CHANNEL_LEFT if routing[0] == 0 else strings.CHANNEL_RIGHT
        return strings.STEP_COPY_CHANNEL.format(source=source, channel=channel)
    return strings.STEP_REROUTE.format(source=source)


def _subtract_name(node: Node, sources: list[str]) -> str:
    """A Subtract's result named after its audio and minuses: "Song − Vocals − Drums", or past MIX_NAMED_SOURCES
    minuses, "Song − Vocals − 3 more". A minus with nothing connected is named "Subtract"."""
    minuses = sources[1:] or [node.type.title]
    named = minuses if len(minuses) <= MIX_NAMED_SOURCES else minuses[:MIX_NAMED_SOURCES - 1]
    name = sources[0]
    for minus in named:
        name = strings.SOURCE_SUBTRACTED.format(source=name, minus=minus)
    if len(named) < len(minuses):
        name = strings.SUBTRACT_MORE.format(source=name, count=len(minuses) - len(named))
    return name


def signed_db(db: float) -> str:
    """A level change as shown in names and steps: "+3", "−6", "0"."""
    text = level_value(db) or "0"
    return ("+" + text if db > 0 else text).replace("-", "−")


def pan_words(percent: int) -> str:
    """A pan position as shown in names and steps: "30% left", "center"."""
    if percent == 0:
        return strings.PAN_CENTER
    return (strings.PAN_LEFT if percent < 0 else strings.PAN_RIGHT).format(percent=abs(percent))


def _mix_name(node: Node, sources: list[str]) -> str:
    """A Mix named after its sources: "Drums + Bass", or past MIX_NAMED_SOURCES of them, "Drums + Bass + 4 more".
    "Mix" if nothing is connected."""
    return _joined(sources) if sources else node.type.title


def _joined(sources: list[str]) -> str:
    """Names joined as a Mix of them is named: "Drums + Bass", "Drums + Bass + 4 more"."""
    named = sources if len(sources) <= MIX_NAMED_SOURCES else sources[:MIX_NAMED_SOURCES - 1]
    name = named[0]
    for source in named[1:]:
        name = strings.MIX_ADDED.format(mix=name, source=source)
    if len(named) < len(sources):
        name = strings.MIX_MORE.format(mix=name, count=len(sources) - len(named))
    return name


def _describe(graph: Graph, node_id: int, output: int) -> str:
    """What comes out of a node's output, as the build log names it: as on the canvas ("Song aligned"). Only steps
    that read a file itself name it by the file ("Loading song.wav")."""
    node = graph.nodes[node_id]
    if node.type_key == "input":
        return input_name(node)
    return _derived_name(graph, node, output, [_describe(graph, *source) for source in _feeds(graph, node_id, output)])


def _feeds(graph: Graph, node_id: int, output: int) -> list[tuple[int, int]]:
    """What feeds the inputs a node's output depends on (see _output_inputs), as (node id, output), for those that
    are connected."""
    feeds = {c.dst_input: (c.src, c.src_output) for c in graph.sources(node_id)}
    return [feeds[index] for index in _output_inputs(graph, node_id, output) if index in feeds]


def output_names(graph: Graph) -> dict[int, str]:
    """The name each Output is saved under, by node id.

    An Output with a name keeps it. A blank one is named after its source ("Song center"), or "Output" if nothing
    is connected; " 2", " 3", … is added if that file name is already taken, so defaults never clash with each
    other or with named Outputs. Taken names are claimed in build order (top to bottom).
    """
    outputs = sorted((n for n in graph.nodes.values() if n.type_key == "output"), key=lambda n: (n.y, n.x, n.id))
    feeds = {(c.dst, c.dst_input): (c.src, c.src_output) for c in graph.connections}
    names: dict[int, str] = {}
    taken: set[str] = set()
    for node in outputs:
        name = node.values.get("name", "")
        if export_name(name) is not None:
            names[node.id] = name
            taken.add(export_name(name).casefold())
    for node in outputs:
        if node.id in names:
            continue
        source = feeds.get((node.id, 0))
        base = _source_name(graph, feeds, *source) if source else strings.NODE_OUTPUT
        name, number = base, 1
        while export_name(name).casefold() in taken:
            number += 1
            name = strings.NUMBERED_NAME.format(name=base, number=number)
        names[node.id] = name
        taken.add(export_name(name).casefold())
    return {node.id: names[node.id] for node in outputs}


def _file_key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _needed(graph: Graph, outputs: list[Node]) -> tuple[set[int], set[tuple[int, int]]]:
    """What reaches the given Outputs: the ids of the nodes (the Outputs included), and the node outputs, as (node id,
    output). Only the inputs a node's output depends on are followed (see _output_inputs): one row of an Align
    doesn't need what feeds its other rows."""
    feeds = {(c.dst, c.dst_input): (c.src, c.src_output) for c in graph.connections}
    nodes = {n.id for n in outputs}
    ports: set[tuple[int, int]] = set()
    stack = [feeds[(n.id, 0)] for n in outputs if (n.id, 0) in feeds]
    while stack:
        port = stack.pop()
        if port not in ports:
            ports.add(port)
            nodes.add(port[0])
            stack.extend(_feeds(graph, *port))
    return nodes, ports


def make_plan(graph: Graph, catalog=None, cache: SeparationStore | None = None, has_key: bool = False,
              export: formats.Export | None = None, alignments: AlignmentStore | None = None) -> Plan:
    """Check the graph and list the steps to build the Outputs chosen to be built, in the format `export`
    (formats.DEFAULT if None). Raises BuildProblems listing everything that's wrong.

    Reads the header of each audio file used, to check it. For Separate nodes, `catalog` is MVSEP's list of models
    (see catalog.Catalog: `models`, None while unknown, and `model(id)`), `cache` the separations made on this
    computer and `has_key` whether an MVSEP API key is saved; separating an Input's audio also reads the whole file,
    to tell whether it has been separated before.

    `alignments` are the alignments found on this computer: one found before is applied again rather than searched
    for, and each one the build uses is added (see alignments.py). Telling whether one was found before reads the
    whole of every Input file it depends on.
    """
    export = export or formats.DEFAULT
    every = sorted((n for n in graph.nodes.values() if n.type_key == "output"), key=lambda n: (n.y, n.x, n.id))
    if not every:
        raise BuildProblems([strings.NOTHING_TO_BUILD])
    outputs = [n for n in every if n.builds]
    if not outputs:
        raise BuildProblems([strings.NOTHING_CHOSEN])
    names = output_names(graph)  # of every Output, so that a default name doesn't depend on which are built
    needed, needed_ports = _needed(graph, outputs)
    feeds = {(c.dst, c.dst_input): (c.src, c.src_output) for c in graph.connections}
    problems: list[str] = []

    # Nodes with an input left unconnected.
    for node in sorted((graph.nodes[i] for i in needed), key=lambda n: n.id):
        for index in range(node.type.fixed_inputs):
            if (node.id, index) not in feeds:
                if node.type_key == "output":
                    problems.append(strings.OUTPUT_NOT_CONNECTED.format(output=names[node.id].strip()))
                elif len(node.type.inputs) > 1:
                    problems.append(strings.NODE_INPUT_NOT_CONNECTED.format(
                        node=node.type.title, port=node.type.inputs[index]))
                else:
                    problems.append(strings.NODE_NOT_CONNECTED.format(node=node.type.title))
        # A growing input's empty one is meant to be empty, but it needs something.
        if node.type.growing and (node.id, node.type.fixed_inputs) not in feeds:
            if node.type.fixed_inputs:
                problems.append(strings.NODE_INPUT_NOT_CONNECTED.format(node=node.type.title,
                                                                        port=node.type.inputs[-1]))
            else:
                problems.append(strings.NODE_NOTHING_CONNECTED.format(node=node.type.title))

    # Input files.
    file_info: dict[str, tuple[str, int, int, int]] = {}  # file key -> (path, rate, channels, frames)
    for node in sorted((graph.nodes[i] for i in needed if graph.nodes[i].type_key == "input"), key=lambda n: n.id):
        path = node.values.get("file")
        label = input_name(node)
        if not path:
            problems.append(strings.INPUT_NO_FILE.format(input=label))
            continue
        key = _file_key(path)
        if key in file_info:
            continue
        if not os.path.isfile(path):
            problem = strings.INPUT_FILE_NOT_FOUND.format(file=Path(path).name)
            problems.append(strings.INPUT_PROBLEM.format(input=label, problem=problem))
            continue
        try:
            rate, channels, frames = audio.info(path)
        except audio.AudioError as error:
            problems.append(strings.INPUT_PROBLEM.format(input=label, problem=error))
            continue
        if channels > 2:
            problem = strings.AUDIO_TOO_MANY_CHANNELS.format(file=Path(path).name, channels=channels)
            problems.append(strings.INPUT_PROBLEM.format(input=label, problem=problem))
            continue
        file_info[key] = (path, rate, channels, frames)

    separates, paid = _check_separates(graph, needed, needed_ports, feeds, file_info, catalog, cache, has_key,
                                       problems)

    # Output names. Blank names got defaults that can't clash, so only names the user typed can.
    claimed: dict[str, int] = {}  # case-folded file name -> first Output saved under it
    for node in outputs:
        file_name = export_name(names[node.id], export.extension)
        if len(file_name) > MAX_FILE_NAME:
            problems.append(strings.OUTPUT_NAME_TOO_LONG.format(output=names[node.id].strip()))
            continue
        other = claimed.get(file_name.casefold())
        if other is not None:
            problems.append(strings.OUTPUTS_CLASH.format(
                first=names[other].strip(), second=names[node.id].strip(),
                file=export_name(names[other], export.extension)))
        else:
            claimed[file_name.casefold()] = node.id

    if problems:
        raise BuildProblems(problems)
    plan = _steps(graph, outputs, feeds, file_info, names, separates, export, _Recipes(graph, feeds, file_info),
                  alignments)
    plan.paid = paid
    plan.cache = cache
    plan.alignments = alignments
    plan.separations = {node_id: separate.key for node_id, separate in separates.items()}
    return plan


# --- Separations ---

_file_hashes: dict[tuple, str] = {}  # (file key, size, modification time) -> sha256 of the file's contents
_measured: dict[str, int] = {}  # separation key -> the length its audio turned out to be, in frames, when longer
#                                 than planned for (see _submit), so that the next build prices it at that


def file_hash(path: str) -> str:
    """The sha256 of a file's contents, remembered while the file stays the same size and age."""
    stat = os.stat(path)
    memo = (_file_key(path), stat.st_size, stat.st_mtime_ns)
    if memo not in _file_hashes:
        digest = hashlib.sha256()
        with open(path, "rb") as file:
            while chunk := file.read(1 << 20):
                digest.update(chunk)
        _file_hashes[memo] = digest.hexdigest()
    return _file_hashes[memo]


class _Unknown(Exception):
    """Something a separation depends on can't be known: a problem already reported."""


class _Recipes:
    """What decides each Separate node's result, and how long its audio can be."""

    def __init__(self, graph: Graph, feeds: dict, file_info: dict) -> None:
        self.graph = graph
        self.feeds = feeds
        self.file_info = file_info
        self.rate = RATES[graph.setting("rate")]
        self.resampling = graph.setting("resampling")
        self.keys: dict[int, str] = {}

    def _input(self, node: Node) -> tuple:
        found = self.file_info.get(_file_key(node.values.get("file") or ""))
        if found is None:
            raise _Unknown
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
                raise _Unknown from None
            if file_rate != self.rate:
                found["resampled"] = [file_rate, self.resampling]
            return found
        if node.type_key == "mvsep":
            return {"separation": self.key(node_id), "output": node.outputs[output][0]}
        sources = [self.recipe(*source) for source in _feeds(self.graph, node_id, output)]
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
                raise _Unknown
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
        which MVSEP doesn't promise (see _submit)."""
        node = self.graph.nodes[node_id]
        if node.type_key == "input":
            _, file_rate, _, frames = self._input(node)
            return audio.resampled_length(frames, file_rate, self.rate), True
        if node.type_key == "align":
            return self._aligned(node, self.graph.output_input(node_id, output))
        if node.type_key == "subtract":
            if output >= 1:
                return self._subtracted(node, self.graph.output_input(node_id, output))
            minuses = [c.dst_input for c in self.graph.sources(node_id) if c.dst_input >= node.type.fixed_inputs]
            parts = [self._fed(node_id, 0), *(self._subtracted(node, index) for index in minuses)]
        else:
            parts = [self.frames(*source) for source in _feeds(self.graph, node_id, output)]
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
            return drift.longest_aligned(frames, reference), False
        return fast_drift.longest_aligned(frames, reference), False

    def _subtracted(self, node: Node, index: int) -> tuple[int, bool]:
        """frames() of what a Subtract takes away for the minus on input `index`: aligned unless the node says not
        to (matching its level doesn't change its length)."""
        if node.is_on("align"):
            return self._aligned(node, index)
        return self._fed(node.id, index)


def separation_key(graph: Graph, node_id: int) -> str | None:
    """The key a Separate node's separation is saved under (see separations.py), or None if it can't be known yet
    (an input file missing or unreadable, or nothing connected)."""
    feeds = {(c.dst, c.dst_input): (c.src, c.src_output) for c in graph.connections}
    file_info = {}
    for node in graph.nodes.values():
        if node.type_key == "input" and node.values.get("file"):
            try:
                rate, channels, frames = audio.info(node.values["file"])
            except audio.AudioError:
                continue
            file_info[_file_key(node.values["file"])] = (node.values["file"], rate, channels, frames)
    try:
        return _Recipes(graph, feeds, file_info).key(node_id)
    except _Unknown:
        return None


# Bump when a change to the alignment searches changes what they find, so that alignments saved before are searched
# for again.
ALIGNMENT_SEARCH = 1


def alignment_key(recipes: _Recipes, source: tuple[int, int], reference: tuple[int, int], phat: bool,
                  subsample: bool, mode: str | None) -> str | None:
    """The key an alignment of the node output `source` to `reference` is saved under (see alignments.py): the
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
    except _Unknown:
        return None
    text = json.dumps(recipe, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode()).hexdigest()


def _check_separates(graph: Graph, needed: set[int], needed_ports: set[tuple[int, int]], feeds: dict,
                     file_info: dict, catalog, cache: SeparationStore | None, has_key: bool,
                     problems: list[str]) -> tuple[dict[int, SeparateNode], list[PaidJob]]:
    """Check the Separate nodes a build needs (see _needed), adding to `problems`, and say what the build does for
    each."""
    recipes = _Recipes(graph, feeds, file_info)
    separates: dict[int, SeparateNode] = {}
    paid: list[PaidJob] = []
    by_key: dict[str, SeparateNode] = {}
    needs_key = False
    for node in sorted((graph.nodes[i] for i in needed if graph.nodes[i].type_key == "mvsep"), key=lambda n: n.id):
        model_id = node.values.get("model", "")
        if not model_id:
            problems.append(strings.SEPARATE_NO_MODEL.format(node=node.type.title))
            continue
        model_name = node.values.get("model_name") or model_id
        try:
            key = recipes.key(node.id)
            frames, exact = recipes.frames(*feeds[(node.id, 0)])
        except _Unknown:
            continue  # its input isn't connected, or an input file can't be read: already reported
        source = _describe(graph, *feeds[(node.id, 0)])
        connected = sorted(output for node_id, output in needed_ports if node_id == node.id)
        if key in by_key:  # another node separates the same audio the same way
            separates[node.id] = by_key[key]
            continue
        cached = cache.get(key) if cache else None
        if cached:
            cache.touch(key)
            separates[node.id] = by_key[key] = SeparateNode(key, cached=cached)
            for index in connected:
                if node.outputs[index][0] not in cached.outputs:
                    problems.append(strings.SEPARATE_OUTPUT_GONE.format(model=cached.model_name,
                                                                         output=node.outputs[index][1]))
            continue
        model = catalog.model(model_id) if catalog is not None else None
        if model is None:
            if catalog is None or catalog.models is None:
                problems.append(strings.SEPARATE_NO_CATALOG.format(source=source, model=model_name))
            else:
                problems.append(strings.SEPARATE_MODEL_REMOVED.format(source=source, model=model_name))
            continue
        chosen = {name: node.values.get(name, "") for name in SEPARATE_OPTIONS}
        invalid = mvsep.invalid_options(model, chosen)
        for option in invalid:
            problems.append(strings.SEPARATE_OPTION_REMOVED.format(option=option.rstrip(":"), model=model.name))
        if invalid:
            continue
        produced = {output_key for output_key, _ in catalog.outputs(model, chosen)}
        for index in connected:
            if node.outputs[index][0] not in produced:
                problems.append(strings.SEPARATE_OUTPUT_GONE.format(model=model.name, output=node.outputs[index][1]))
        if key in _measured and _measured[key] > frames:
            frames = _measured[key]
        if not exact:
            # It may turn out shorter, so it's only refused for MVSEP's limits once it's known (see _submit): the
            # most it can cost is what audio at those limits would.
            frames = min(frames, _largest_sendable(recipes.rate))
        seconds = frames / recipes.rate
        pending = cache.pending(key) if cache else None
        evicted = cache.evicted(key) if cache and not pending else None
        separate = SeparateNode(key, pending=pending, model=model, chosen=chosen)
        separates[node.id] = by_key[key] = separate
        if evicted and evicted["job"]:
            # Made before, and moved to the Recycle Bin: MVSEP may still have it, free (see remote._follow).
            separate.pending, separate.evicted = evicted["job"], evicted["date"]
        if separate.pending:
            paid.append(PaidJob(source, model.name, seconds, 0, resumed=True, exact=exact))
            continue
        needs_key = needs_key or not has_key
        problem = _too_large(source, frames, recipes.rate) if exact else None
        if problem:
            problems.append(problem)
        separate.credits = mvsep.credits(model, chosen, seconds)
        paid.append(PaidJob(source, model.name, seconds, separate.credits, exact=exact,
                            evicted=evicted["date"] if evicted else None))
    if needs_key:
        problems.append(strings.SEPARATE_NO_KEY)
    return separates, paid


def _too_large(source: str, frames: int, rate: int) -> str | None:
    """Why MVSEP won't take audio this long as a 32-bit float stereo WAV, if it won't."""
    if frames > MAX_MINUTES * 60 * rate:
        return strings.SEPARATE_TOO_LONG.format(source=source, minutes=MAX_MINUTES)
    if frames * audio.CHANNELS * 4 + WAV_HEADER > MAX_MEGABYTES * 1_000_000:
        return strings.SEPARATE_TOO_BIG.format(source=source, size=MAX_MEGABYTES)
    return None


def _largest_sendable(rate: int) -> int:
    """The most frames MVSEP takes as a 32-bit float stereo WAV (see _too_large)."""
    return min(MAX_MINUTES * 60 * rate, (MAX_MEGABYTES * 1_000_000 - WAV_HEADER) // (audio.CHANNELS * 4))


def _steps(graph: Graph, outputs: list[Node], feeds: dict, file_info: dict, names: dict[int, str],
           separates: dict[int, SeparateNode], export: formats.Export, recipes: "_Recipes",
           alignments: AlignmentStore | None) -> Plan:
    """The steps for a graph that passed the checks: what each Output needs, computed as late as possible, then
    ordered so that separations start as early as they can (see _prioritised). Each Output's audio is prepared as a
    float file; once all are, their levels are checked, then each is written in the export format."""
    steps: list[Step] = []
    done: set = set()  # store keys some step already produces
    subtracted: dict[tuple, tuple] = {}  # by (Subtract node id, minus input), the store key of what it subtracts
    sent: set[str] = set()  # separation keys some step sends or picks up
    collects: dict[int, tuple[Step, list]] = {}  # by Separate node id, its Collect step and the outputs it loads
    rate = RATES[graph.setting("rate")]
    resampling = graph.setting("resampling")
    quality = SOXR_QUALITY.get(resampling)  # None for exact resampling
    if quality is None:
        method = strings.METHOD_EXACT
    else:
        label = next(label for value, label, _ in SETTINGS["resampling"] if value == resampling)
        method = strings.METHOD_SOXR.format(quality=label.lower())

    def describe(node_id: int, output: int) -> str:
        return _describe(graph, node_id, output)

    def add_align(source: tuple, reference: tuple, key: tuple, name: str, reference_name: str, node: Node,
                  index: int, match: bool) -> None:
        """Align the audio on the node's input `index` (store key `source`) to that on its first (`reference`)."""
        phat = node.is_on("whiten")
        mode = node.choice("drift") if node.choice("alignment") == DRIFT else None
        subsample = node.choice("precision") != WHOLE_SAMPLE  # (Precision is hidden with drift correction)
        found = alignment_key(recipes, feeds[(node.id, index)], feeds[(node.id, 0)], phat, subsample, mode)
        # Steps that can take over a minute on a song of a few minutes: the exhaustive drift search, and GCC-PHAT's
        # sub-sample search over the whole file. Applying an alignment found before is quick.
        slow = mode == EXHAUSTIVE or (mode is None and phat and subsample)
        known = found is not None and alignments is not None and alignments.get(found) is not None
        notes = ((WARNING, strings.LOG_SLOW),) if slow and not known else ()
        steps.append(Step(strings.STEP_ALIGN.format(source=name, reference=reference_name),
                          _align(source, reference, key, name, reference_name, phat, subsample, match, mode,
                                 quality, found),
                          uses=(source, reference), notes=notes, makes=(key,)))

    def add_match(source: tuple, reference: tuple, key: tuple, name: str, reference_name: str) -> None:
        steps.append(Step(strings.STEP_MATCH.format(source=name, reference=reference_name),
                          _match(source, reference, key, name, reference_name), uses=(source, reference),
                          makes=(key,)))

    def require(node_id: int, output: int) -> tuple:
        """Add the steps that produce this node output, if not already there; return its store key."""
        node = graph.nodes[node_id]
        if node.type_key == "input":
            path, file_rate, _, _ = file_info[_file_key(node.values["file"])]
            key = ("file", _file_key(path))
            if key not in done:
                done.add(key)
                raw = ("raw", key[1])
                steps.append(Step(strings.STEP_LOAD.format(file=Path(path).name),
                                  _load(path, key, file_rate != rate), makes=(raw if file_rate != rate else key,),
                                  activity=strings.ACTIVITY_READING))
                if file_rate != rate:
                    label = strings.STEP_RESAMPLE.format(file=Path(path).name, rate=file_rate, target=rate,
                                                         method=method)
                    steps.append(Step(label, _resample(path, raw, key, file_rate, quality), uses=(raw,),
                                      makes=(key,)))
            return key
        if node.type_key == "split_mid_side":
            keys = (("node", node_id, 0), ("node", node_id, 1))
            if keys[0] not in done:
                source = require(*feeds[(node_id, 0)])
                done.update(keys)
                name = describe(*feeds[(node_id, 0)])
                label = strings.STEP_SPLIT.format(source=name)
                algorithm = node.choice("algorithm")
                steps.append(Step(label, _split(source, keys, name, algorithm), uses=(source,), makes=keys))
            return keys[output]
        if node.type_key == "invert":
            key = ("node", node_id, 0)
            if key not in done:
                source = require(*feeds[(node_id, 0)])
                done.add(key)
                name = describe(*feeds[(node_id, 0)])
                channels = {LEFT: (0,), RIGHT: (1,)}.get(node.choice("channels"), (0, 1))
                steps.append(Step(strings.STEP_INVERT.format(source=name), _invert(source, key, name, channels),
                                  uses=(source,), makes=(key,)))
            return key
        if node.type_key == "map_channels":
            source = require(*feeds[(node_id, 0)])
            routing = _routing(node)
            if routing == (0, 1):  # nothing to change
                return source
            key = ("node", node_id, 0)
            if key not in done:
                done.add(key)
                name = describe(*feeds[(node_id, 0)])
                steps.append(Step(_channels_step(routing, name), _route(source, key, name, *routing),
                                  uses=(source,), makes=(key,)))
            return key
        if node.type_key == "gain":
            source = require(*feeds[(node_id, 0)])
            db = node.level("gain")
            if not db:  # nothing to change
                return source
            key = ("node", node_id, 0)
            if key not in done:
                done.add(key)
                name = describe(*feeds[(node_id, 0)])
                steps.append(Step(strings.STEP_GAIN.format(source=name, gain=signed_db(db)),
                                  _gain(source, key, name, db), uses=(source,), makes=(key,)))
            return key
        if node.type_key == "pan":
            source = require(*feeds[(node_id, 0)])
            percent = node.pan("pan")
            if not percent:  # nothing to change
                return source
            key = ("node", node_id, 0)
            if key not in done:
                done.add(key)
                name = describe(*feeds[(node_id, 0)])
                steps.append(Step(strings.STEP_PAN.format(source=name, pan=pan_words(percent)),
                                  _pan(source, key, name, percent / PAN_RANGE), uses=(source,), makes=(key,)))
            return key
        if node.type_key == "align":  # each output is the audio input on its row, aligned to the reference
            key = ("node", node_id, output)
            if key not in done:
                index = graph.output_input(node_id, output)
                reference = require(*feeds[(node_id, 0)])
                source = require(*feeds[(node_id, index)])
                done.add(key)
                reference_name = describe(*feeds[(node_id, 0)])
                name = describe(*feeds[(node_id, index)])
                add_align(source, reference, key, name, reference_name, node, index,
                          match=node.choice("polarity") != KEEP)
            return key
        if node.type_key == "match":
            key = ("node", node_id, 0)
            if key not in done:
                reference = require(*feeds[(node_id, 0)])
                source = require(*feeds[(node_id, 1)])
                done.add(key)
                add_match(source, reference, key, describe(*feeds[(node_id, 1)]), describe(*feeds[(node_id, 0)]))
            return key
        if node.type_key == "subtract":
            # The outputs after the first are what was subtracted, one beside each minus, so that adding them all to
            # the first gives back the audio.
            if output >= 1:
                return require_minus(node, graph.output_input(node_id, output))
            key = ("node", node_id, 0)
            if key not in done:
                source = require(*feeds[(node_id, 0)])
                indices = [c.dst_input for c in graph.sources(node_id) if c.dst_input >= node.type.fixed_inputs]
                minuses = tuple(require_minus(node, index) for index in indices)
                done.add(key)
                name = describe(*feeds[(node_id, 0)])
                minus_name = _joined([describe(*feeds[(node_id, index)]) for index in indices])
                steps.append(Step(strings.STEP_SUBTRACT.format(source=name, minus=minus_name),
                                  _subtract(source, minuses, key, name, minus_name), uses=(source, *minuses),
                                  makes=(key,)))
            return key
        if node.type_key == "mix":
            key = ("node", node_id, 0)
            if key not in done:
                sources = graph.sources(node_id)
                tracks = tuple(require(c.src, c.src_output) for c in sources)
                done.add(key)
                name = describe(node_id, 0)
                steps.append(Step(strings.STEP_MIX.format(sources=name), _mix(tracks, key, name),
                                  uses=tracks, makes=(key,)))
            return key
        if node.type_key == "mvsep":
            return require_separation(node, output)
        raise ValueError(f"can't compute a {node.type.title} node")

    def require_minus(node: Node, index: int) -> tuple:
        """What a Subtract takes away for the minus on input `index`: the minus, aligned to the audio and its level
        matched to it unless the node says not to, each minus on its own. Returns its store key."""
        if (node.id, index) not in subtracted:
            source = require(*feeds[(node.id, 0)])
            minus = require(*feeds[(node.id, index)])
            name = describe(*feeds[(node.id, 0)])
            minus_name = describe(*feeds[(node.id, index)])
            if node.is_on("align"):
                # Subtracting an inverted copy would add it, so polarity is always matched.
                aligned = ("aligned", node.id, index)
                add_align(minus, source, aligned, minus_name, name, node, index, match=True)
                minus = aligned
            if node.is_on("match"):
                matched = ("matched", node.id, index)
                add_match(minus, source, matched, minus_name, name)
                minus = matched
            subtracted[(node.id, index)] = minus
        return subtracted[(node.id, index)]

    def require_separation(node: Node, output: int) -> tuple:
        """A Separate node's output: sent to MVSEP (once for all nodes separating the same audio the same way) by
        a Submit step, then waited for and loaded by the node's Collect step."""
        separate = separates[node.id]
        key = ("node", node.id, output)
        if node.id not in collects:
            name = describe(*feeds[(node.id, 0)])
            labels = dict(node.outputs)
            submitted = ("submitted", separate.key)
            if separate.cached:
                label, uses = strings.STEP_CACHED.format(source=name), ()
            else:
                if separate.key not in sent:
                    sent.add(separate.key)
                    if separate.pending:
                        steps.append(Step(strings.STEP_RESUME.format(source=name),
                                          _resume(separate, name, labels), makes=(submitted,), kind=SUBMIT))
                    else:
                        source = require(*feeds[(node.id, 0)])
                        steps.append(Step(strings.STEP_SEND.format(source=name, model=separate.model.name),
                                          _submit(source, separate, name, labels), uses=(source,),
                                          makes=(submitted,), kind=SUBMIT, activity=strings.ACTIVITY_WRITING))
                label, uses = strings.STEP_COLLECT.format(source=name), (submitted,)
            wanted: list = []  # (output index, output key, label) of each output to load
            step = Step(label, _collect(node.id, separate, wanted, name, quality), uses=uses, makes=[], kind=COLLECT,
                        waits_for=None if separate.cached else separate.key, activity=strings.ACTIVITY_READING)
            collects[node.id] = (step, wanted)
            steps.append(step)
        step, wanted = collects[node.id]
        if key not in done:
            done.add(key)
            wanted.append((output, *node.outputs[output]))
            step.makes.append(key)
        return key

    files = []
    prepared = []
    file_rate = export.file_rate(rate)
    for node in outputs:
        file_name = export_name(names[node.id], export.extension)
        key = require(*feeds[(node.id, 0)])
        made = ("prepared", file_name)
        if file_rate == rate:
            label = strings.STEP_PREPARE.format(file=file_name)
        else:
            label = strings.STEP_PREPARE_RESAMPLE.format(file=file_name, rate=rate, target=file_rate, method=method)
        steps.append(Step(label, _prepare(key, file_name, file_rate, quality), uses=(key,), makes=(made,),
                          activity=strings.ACTIVITY_WRITING))
        prepared.append(made)
        files.append(file_name)
    levels = ("levels",)
    steps.append(Step(strings.STEP_LEVELS, _levels(files, export.floating), uses=tuple(prepared), makes=(levels,)))
    for file_name in files:
        steps.append(Step(strings.STEP_WRITE.format(file=file_name), _encode(file_name, export, file_rate),
                          uses=(levels,), activity=strings.ACTIVITY_WRITING))
    return Plan(_prioritised(steps), files, rate, export)


def _dependencies(steps: list[Step]) -> tuple[list[set[int]], list[list[int]]]:
    """For each step, the steps it needs, and the steps that need it, by index."""
    producer = {key: index for index, step in enumerate(steps) for key in step.makes}
    needs = [{producer[key] for key in step.uses if key in producer} for step in steps]
    needed_by: list[list[int]] = [[] for _ in steps]
    for index, found in enumerate(needs):
        for other in found:
            needed_by[other].append(index)
    return needs, needed_by


def _priorities(steps: list[Step], needs: list[set[int]], needed_by: list[list[int]]) -> list[tuple[int, int]]:
    """How urgent each step is, most urgent lowest. MVSEP is nearly always the slowest part of a build, and the one
    most likely to fail, so separations start as early as they can: first what sends audio to MVSEP (and the steps
    it needs), then local work that doesn't need a separation, then waiting for separations and what needs them.
    Within each, waiting for MVSEP comes after anything that can run at once."""
    def closure(start: list[int], links: list) -> set[int]:
        found, stack = set(), list(start)
        while stack:
            index = stack.pop()
            if index not in found:
                found.add(index)
                stack.extend(links[index])
        return found

    early = closure([i for i, step in enumerate(steps) if step.kind == SUBMIT], needs)
    late = closure([i for i, step in enumerate(steps) if step.kind == COLLECT], needed_by)
    tier = [0 if i in early else 2 if i in late else 1 for i in range(len(steps))]
    return [(tier[i], int(step.waits_for is not None)) for i, step in enumerate(steps)]


def _prioritised(steps: list[Step]) -> list[Step]:
    """The steps in the order a build expects to run them (see _priorities): a step always comes after those it
    needs; otherwise steps keep their order. A build may still run steps that wait for MVSEP in another order, as
    their results arrive (see run)."""
    needs, needed_by = _dependencies(steps)
    priority = _priorities(steps, needs, needed_by)
    waiting = [len(found) for found in needs]
    ready = [(*priority[i], i) for i in range(len(steps)) if not waiting[i]]
    heapq.heapify(ready)
    ordered = []
    while ready:
        *_, index = heapq.heappop(ready)
        ordered.append(steps[index])
        for other in needed_by[index]:
            waiting[other] -= 1
            if not waiting[other]:
                heapq.heappush(ready, (*priority[other], other))
    return ordered


# --- Step actions ---

class BuildError(Exception):
    """A build that failed part way. The message is shown to the user."""


def _load(path: str, key: tuple, needs_resampling: bool):
    def action(ctx: Context) -> list:
        try:
            data, rate, channels = audio.read(path)
        except audio.AudioError as error:
            raise BuildError(str(error)) from None
        except MemoryError:
            raise BuildError(strings.NO_MEMORY_LOAD.format(file=Path(path).name)) from None
        ctx.store[("raw", key[1]) if needs_resampling else key] = data
        lines = []
        if channels == 1:
            lines.append((INFO, strings.LOG_MONO.format(file=Path(path).name)))
        return lines
    return action


def _resample(path: str, raw: tuple, key: tuple, rate: int, quality: str | None):
    """Resample from `rate` to the project's, with soxr at `quality` (see audio.SOXR_QUALITIES), or exactly if it's
    None."""
    def action(ctx: Context) -> list:
        try:
            if quality is None:
                ctx.store[key] = audio.resample(ctx.store[raw], rate, ctx.rate, ctx.cancelled)
            else:
                ctx.store[key] = audio.resample_soxr(ctx.store[raw], rate, ctx.rate, quality, ctx.cancelled)
        except MemoryError:
            raise BuildError(strings.NO_MEMORY_RESAMPLE.format(file=Path(path).name)) from None
        return []
    return action


def _split(source: tuple, keys: tuple, name: str, algorithm: str):
    def action(ctx: Context) -> list:
        try:
            if algorithm == MID_SIDE:
                halves = audio.split_mid_side(ctx.store[source])
            else:
                halves = audio.split_paulus_torcoli(ctx.store[source], ctx.cancelled, ctx.rate)
            ctx.store[keys[0]], ctx.store[keys[1]] = halves
        except MemoryError:
            raise BuildError(strings.NO_MEMORY_SPLIT.format(source=name)) from None
        return []
    return action


def _invert(source: tuple, key: tuple, name: str, channels: tuple[int, ...]):
    def action(ctx: Context) -> list:
        try:
            ctx.store[key] = audio.invert(ctx.store[source], channels)
        except MemoryError:
            raise BuildError(strings.NO_MEMORY_INVERT.format(source=name)) from None
        return []
    return action


def _route(source: tuple, key: tuple, name: str, left: int | None, right: int | None):
    def action(ctx: Context) -> list:
        try:
            ctx.store[key] = audio.route_channels(ctx.store[source], left, right)
        except MemoryError:
            raise BuildError(strings.NO_MEMORY_CHANNELS.format(source=name)) from None
        return []
    return action


def _gain(source: tuple, key: tuple, name: str, db: float):
    def action(ctx: Context) -> list:
        try:
            ctx.store[key] = audio.gain(ctx.store[source], db)
        except MemoryError:
            raise BuildError(strings.NO_MEMORY_GAIN.format(source=name)) from None
        return []
    return action


def _pan(source: tuple, key: tuple, name: str, position: float):
    def action(ctx: Context) -> list:
        try:
            ctx.store[key] = audio.pan(ctx.store[source], position)
        except MemoryError:
            raise BuildError(strings.NO_MEMORY_PAN.format(source=name)) from None
        return []
    return action


def _mix(tracks: tuple, key: tuple, name: str):
    def action(ctx: Context) -> list:
        try:
            ctx.store[key] = audio.mix([ctx.store[track] for track in tracks], [False] * len(tracks))
        except MemoryError:
            raise BuildError(strings.NO_MEMORY_MIX.format(sources=name)) from None
        return []
    return action


def _subtract(source: tuple, minuses: tuple, key: tuple, name: str, minus_name: str):
    def action(ctx: Context) -> list:
        try:
            tracks = [ctx.store[source], *(ctx.store[minus] for minus in minuses)]
            ctx.store[key] = audio.mix(tracks, [False] + [True] * len(minuses))
        except MemoryError:
            raise BuildError(strings.NO_MEMORY_SUBTRACT.format(source=name, minus=minus_name)) from None
        return []
    return action


def _match(source: tuple, reference: tuple, key: tuple, name: str, reference_name: str):
    """Scale source by the gain that best matches it to reference, keeping its polarity (see audio.matching_gain)."""
    def action(ctx: Context) -> list:
        x = ctx.store[source]
        g, sign = audio.matching_gain(x, ctx.store[reference])
        if sign == 0:
            ctx.store[key] = x
            return [(WARNING, strings.LOG_MATCH_NOTHING_IN_COMMON.format(source=name, reference=reference_name))]
        try:
            ctx.store[key] = x * g
        except MemoryError:
            raise BuildError(strings.NO_MEMORY_MATCH.format(source=name)) from None
        db = 20 * math.log10(g)
        gain = (f"{db:+.2f}" if round(db, 2) else "0").replace("-", "−")
        lines = [(INFO, strings.LOG_MATCH.format(source=name, gain=gain, reference=reference_name))]
        if sign < 0:
            lines.append((INFO, strings.LOG_MATCH_OPPOSITE.format(source=name, reference=reference_name)))
        return lines
    return action


def _align(source: tuple, reference: tuple, key: tuple, name: str, reference_name: str, phat: bool,
           subsample: bool, match: bool, mode: str | None, quality: str | None, found: str | None = None):
    """Align source to reference. `mode` is the Drift mode choice, None without drift correction; a change of speed
    is done by soxr at `quality`, or exactly for None (see SOXR_QUALITY).

    `found` is the alignment's key: one found before under that key is applied without searching, and the one used
    is kept under it (see alignments.py). None if it can't be known."""
    def action(ctx: Context) -> list:
        x, b = ctx.store[source], ctx.store[reference]
        known = ctx.alignments.get(found) if found and ctx.alignments else None
        unsure = False
        sure = True
        try:
            if known:
                speed, lag, sign, sure = known.speed, known.lag, known.sign, known.sure
                unsure = sign != 0 and not sure
            elif mode is None:
                speed = 1.0
                lag, sign = audio.find_offset(x, b, phat, ctx.cancelled, subsample)
            elif mode == EXHAUSTIVE and quality is None:
                y, speed, lag, sign = drift.align(x, b, phat, ctx.cancelled)  # reuses the search's warp of x
            elif mode == EXHAUSTIVE:
                speed, lag, sign = drift.find_speed_and_offset(x, b, phat, ctx.cancelled)
            else:
                speed, lag, sign, sure = fast_drift.find_speed_and_offset_fast(x, b, phat, ctx.cancelled)
                unsure = sign != 0 and not sure
            if mode == EXHAUSTIVE and quality is None and not known:
                pass  # drift.align made y
            elif speed == 1:
                y = audio.shift(x, lag, ctx.cancelled)
            elif quality is None:
                y = drift.warp(x, speed, lag, ctx.cancelled)
            else:
                y = drift.warp_soxr(x, speed, lag, quality, ctx.cancelled)
            if match and sign < 0:
                y *= -1
        except MemoryError:
            raise BuildError(strings.NO_MEMORY_ALIGN.format(source=name)) from None
        ctx.store[key] = y
        if found and ctx.alignments:
            ctx.alignments.use(found, Alignment(float(speed), float(lag), int(sign), sure))
        lines = [(INFO, strings.LOG_ALIGN_SAVED.format(source=name, reference=reference_name))] if known else []
        if sign == 0:
            lines.append((WARNING, strings.LOG_ALIGN_NOTHING_IN_COMMON.format(source=name, reference=reference_name)))
            return lines
        if unsure:
            lines.append((WARNING, strings.LOG_DRIFT_UNSURE.format(source=name, reference=reference_name)))
        if speed != 1:
            text = strings.LOG_ALIGN_FASTER if speed > 1 else strings.LOG_ALIGN_SLOWER
            lines.append((INFO, text.format(source=name, reference=reference_name, ppm=abs(speed - 1) * 1e6)))
        if lag == 0:
            if speed == 1:
                lines.append((INFO, strings.LOG_ALIGN_ALREADY.format(source=name, reference=reference_name)))
        else:
            count = abs(lag)
            if count == 1:
                samples = strings.LOG_ALIGN_ONE_SAMPLE
            elif count == int(count):
                samples = strings.LOG_ALIGN_SAMPLES.format(count=int(count))
            else:
                samples = strings.LOG_ALIGN_SAMPLES.format(count=f"{count:.3f}")
            if speed == 1:
                moved = strings.LOG_ALIGN_LATER if lag > 0 else strings.LOG_ALIGN_EARLIER
            else:  # the lag is that of the source's pivot, its middle
                moved = strings.LOG_ALIGN_MIDDLE_LATER if lag > 0 else strings.LOG_ALIGN_MIDDLE_EARLIER
            lines.append((INFO, moved.format(source=name, samples=samples, ms=count * 1000 / ctx.rate)))
        if sign < 0:
            text = strings.LOG_ALIGN_INVERTED if match else strings.LOG_ALIGN_OPPOSITE
            lines.append((INFO, text.format(source=name, reference=reference_name)))
        return lines
    return action


def _temp_file(ctx: Context, file_name: str) -> str:
    """A new temporary file in the export folder, for the file `file_name`, so that renaming it into place is
    quick. Raises BuildError if it can't be made."""
    try:
        fd, temp = tempfile.mkstemp(prefix=".stemgraph-", suffix=".tmp", dir=ctx.folder)
        os.close(fd)
    except OSError as error:
        raise BuildError(strings.CANT_WRITE_FILE.format(file=file_name, reason=error.strerror or error)) from None
    return temp


def _prepare(key: tuple, file_name: str, rate: int, quality: str | None):
    """Write an Output's audio as a temporary float WAV at `rate` (resampled from the project's rate if it differs,
    with soxr at `quality` or exactly for None), noting its peak."""
    def action(ctx: Context) -> list:
        try:
            samples = ctx.store[key]
            if rate != ctx.rate:
                if quality is None:
                    samples = audio.resample(samples, ctx.rate, rate, ctx.cancelled)
                else:
                    samples = audio.resample_soxr(samples, ctx.rate, rate, quality, ctx.cancelled)
            samples = audio.to_float32(samples)
        except MemoryError:
            raise BuildError(strings.NO_MEMORY_WRITE.format(file=file_name)) from None
        temp = ctx.prepared[file_name] = _temp_file(ctx, file_name)
        try:
            audio.write_wav(temp, samples, rate)
        except OSError as error:
            raise BuildError(strings.CANT_WRITE_FILE.format(file=file_name, reason=error.strerror or error)) from None
        ctx.peaks[file_name] = audio.peak_dbfs(samples)
        return []
    return action


def _listed(files: list[str]) -> str:
    """Files named in a log line: "Vocals.wav", "Vocals.wav and Drums.wav", "3 files"."""
    if len(files) == 1:
        return files[0]
    if len(files) == 2:
        return strings.FILES_TWO.format(first=files[0], second=files[1])
    return strings.FILES_COUNT.format(count=len(files))


def _levels(files: list[str], floating: bool):
    """If any file would peak above 0 dBFS, ask how far to turn every file down (see Context.choose_gain)."""
    def action(ctx: Context) -> list:
        loud = [(file_name, ctx.peaks[file_name]) for file_name in files if ctx.peaks[file_name] > 0]
        if not loud:
            return []
        gain = ctx.choose_gain(loud)
        if gain is None:
            raise audio.Cancelled
        ctx.gain = max(0.0, gain)
        lines = []
        if ctx.gain:
            lines.append((INFO, strings.LOG_TURNED_DOWN.format(db=level_value(ctx.gain) or "0")))
        still = [file_name for file_name, peak in loud if peak - ctx.gain > 0]
        if still:
            text = strings.LOG_LEFT_LOUD if floating else strings.LOG_LEFT_CLIPPING
            lines.append((WARNING, text.format(files=_listed(still))))
        return lines
    return action


def _encode(file_name: str, export: formats.Export, rate: int):
    """Write a prepared file in the export format, turned down as the levels step decided."""
    def action(ctx: Context) -> list:
        prepared = ctx.prepared[file_name]
        if export.floating and not ctx.gain:  # already as it should be
            ctx.temps[file_name] = ctx.prepared.pop(file_name)
            return []
        temp = ctx.temps[file_name] = _temp_file(ctx, file_name)
        try:
            samples, _, _ = audio.read(prepared, file_name)
            if ctx.gain:
                samples *= 10 ** (-ctx.gain / 20)
            formats.write(temp, samples, rate, export)
        except audio.AudioError as error:
            raise BuildError(strings.CANT_ENCODE.format(file=file_name, reason=error)) from None
        except OSError as error:
            raise BuildError(strings.CANT_WRITE_FILE.format(file=file_name, reason=error.strerror or error)) from None
        except MemoryError:
            raise BuildError(strings.NO_MEMORY_WRITE.format(file=file_name)) from None
        _remove(ctx.prepared.pop(file_name))
        return []
    return action


def _submit(source: tuple, separate: SeparateNode, name: str, labels: dict[str, str]):
    """Write the audio to separate to a temporary WAV and queue it to be sent to MVSEP, unless it would cost more
    than the user confirmed. It was confirmed at the longest it could be (see _Recipes.frames), which it can pass
    only if a separation before it returned stems longer than what was sent, or a fast drift search moved audio
    further than its stages' reach (see fast_drift.longest_aligned)."""
    def action(ctx: Context) -> list:
        samples = ctx.store[source]
        model, chosen = separate.model, separate.chosen
        seconds = len(samples) / ctx.rate
        problem = _too_large(name, len(samples), ctx.rate)
        if problem:
            raise BuildError(problem)
        credits = mvsep.credits(model, chosen, seconds)
        if credits > separate.credits:
            _measured[separate.key] = len(samples)
            raise BuildError(strings.SEPARATE_LONGER_THAN_CONFIRMED.format(
                source=name, credits=credits, confirmed=separate.credits))
        try:
            fd, temp = tempfile.mkstemp(prefix="stemgraph-", suffix=".wav")
            os.close(fd)
        except OSError as error:
            raise BuildError(strings.CANT_WRITE_TEMP.format(source=name, reason=error.strerror or error)) from None
        try:
            audio.write_wav(temp, audio.to_float32(samples), ctx.rate)
        except OSError as error:
            _remove(temp)
            raise BuildError(strings.CANT_WRITE_TEMP.format(source=name, reason=error.strerror or error)) from None
        except BaseException:
            _remove(temp)
            raise
        ctx.runner.upload(remote.Job(
            separate.key, name, model.id, model.name, mvsep.request_options(model, chosen), labels, wav=temp))
        return []
    return action


def _resume(separate: SeparateNode, name: str, labels: dict[str, str]):
    """Pick up the job an earlier build started for this separation, which MVSEP may still be working on."""
    def action(ctx: Context) -> list:
        model, chosen = separate.model, separate.chosen
        ctx.runner.resume(remote.Job(separate.key, name, model.id, model.name, mvsep.request_options(model, chosen),
                                     labels, hash=separate.pending, evicted=separate.evicted))
        return []
    return action


def _collect(node_id: int, separate: SeparateNode, wanted: list, name: str, quality: str | None):
    """Wait for a separation (or find it saved), then load the stems `wanted` as (output index, output key,
    label), resampled to the project's rate."""
    def action(ctx: Context) -> list:
        if separate.cached:
            separation = ctx.cache.get(separate.key)
            if separation is None:
                raise BuildError(strings.SEPARATION_MISSING.format(source=name))
        else:
            separation = ctx.runner.wait(separate.key)
        for index, output, label in wanted:
            if output not in separation.outputs:
                raise BuildError(strings.SEPARATION_OUTPUT_MISSING.format(
                    source=name, output=label, outputs=", ".join(separation.outputs.values())))
            try:
                # Always the stored stem, never what MVSEP sent: the same audio however long ago it was made.
                samples, rate = ctx.cache.read(separate.key, output)
                if not len(samples):
                    raise audio.AudioError(strings.AUDIO_UNREADABLE.format(file=f"{output}.flac"))
                samples = audio.stereo(samples, f"{output}.flac")
                if rate != ctx.rate:
                    if quality is None:
                        samples = audio.resample(samples, rate, ctx.rate, ctx.cancelled)
                    else:
                        samples = audio.resample_soxr(samples, rate, ctx.rate, quality, ctx.cancelled)
            except audio.AudioError as error:
                raise BuildError(str(error)) from None
            except (OSError, KeyError, soundfile.LibsndfileError, RuntimeError):  # gone from the store, or damaged
                raise BuildError(strings.SEPARATION_MISSING.format(source=name)) from None
            except MemoryError:
                raise BuildError(strings.NO_MEMORY_COLLECT.format(source=name)) from None
            ctx.store[("node", node_id, index)] = samples
        return []
    return action


def _remove(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


# --- Running ---

def run(plan: Plan, folder: str, step_started: Callable[[int, str], None], log: Callable[[str, str], None],
        cancelled: Callable[[], bool], token: str | None = None, client=mvsep,
        activity: Callable[[str], None] = lambda text: None,
        choose_gain: Callable[[list[tuple[str, float]]], float | None] = lambda peaks: 0.0) -> bool:
    """Carry out the plan, writing the files into `folder`. Returns True if every file was written.

    `step_started(index, label)` is called as each step starts (index from 0), and also as the build starts waiting
    for MVSEP to finish what the next step needs. `activity(text)` is called whenever what the build waits on
    changes: an ACTIVITY_ string, which follows the awaited separation's phase while waiting for MVSEP.
    `log(kind, text)` is called for each log line. `cancelled()` is checked between steps and during long ones; a
    cancelled build writes nothing.

    Separations are sent to MVSEP with the API key `token`, and got in the background while local steps run (see
    remote.py), with `client` (the mvsep module, or a stand-in for tests). `log` is then also called from other
    threads. A failed separation fails the build at once. Steps run in the plan's order, except that those waiting
    for MVSEP run as their results arrive.

    Once every file's audio is ready, if any would peak above 0 dBFS, `choose_gain(peaks)` is called with (file
    name, peak in dBFS) of each, and returns how many dB to turn every file down by (0 to let them clip), or None to
    cancel the build.
    """
    steps = plan.steps
    needs, needed_by = _dependencies(steps)
    priority = _priorities(steps, needs, needed_by)
    waiting = [len(found) for found in needs]
    ready = {index for index in range(len(steps)) if not waiting[index]}
    users = Counter(key for step in steps for key in step.uses)  # steps yet to run that read each result

    runner = None
    if any(step.kind == SUBMIT for step in plan.steps):
        runner = remote.SeparationRunner(token or "", plan.cache, log, cancelled, client)

    def stopped() -> bool:  # cancelled, or a separation failed
        return cancelled() or (runner is not None and runner.failure is not None)

    shown = [None]  # the activity last passed on

    def show(text: str) -> None:
        if text != shown[0]:
            shown[0] = text
            activity(text)

    def next_step(count: int) -> int:
        """The most urgent step that can run. If that's waiting for MVSEP, wait for whichever of the results
        awaited as urgently comes first, so what it unblocks (another separation, say) can start at once."""
        best = min(ready, key=lambda index: (priority[index], index))
        if steps[best].waits_for is None or runner is None:
            return best
        awaited = sorted(index for index in ready if priority[index] == priority[best])
        step_started(count, steps[best].label if len(awaited) == 1 else strings.STEP_WAITING_MVSEP)
        keys = [steps[index].waits_for for index in awaited]
        key = runner.wait_any(keys, tick=lambda: show(runner.activity(keys)))
        return next(index for index in awaited if steps[index].waits_for == key)

    ctx = Context(folder, stopped, plan.rate, cache=plan.cache, runner=runner, choose_gain=choose_gain,
                  alignments=plan.alignments)
    try:
        for count in range(len(steps)):
            if runner:
                runner.check()
            if stopped():
                raise audio.Cancelled
            index = next_step(count)
            ready.remove(index)
            step = steps[index]
            step_started(count, step.label)
            show(step.activity)
            if step.waits_for is None:
                log(INFO, step.label)
            for kind, text in step.notes:
                log(kind, text)
            for kind, text in step.action(ctx):
                log(kind, text)
            for key in step.uses:
                users[key] -= 1
                if not users[key]:
                    ctx.store.pop(key, None)  # nothing later needs it; free the memory
            for other in needed_by[index]:
                waiting[other] -= 1
                if not waiting[other]:
                    ready.add(other)

        if runner:
            runner.check()
        if stopped():
            raise audio.Cancelled
        for file_name, temp in list(ctx.temps.items()):
            os.replace(temp, os.path.join(folder, file_name))
            del ctx.temps[file_name]
    except audio.Cancelled:
        if runner and runner.failure and not cancelled():
            log(ERROR, str(runner.failure))
        else:
            log(INFO, strings.LOG_CANCELLED)
        return False
    except (BuildError, remote.BuildFailure) as error:
        log(ERROR, str(error))
        return False
    except OSError as error:
        log(ERROR, strings.CANT_WRITE_FOLDER.format(reason=error.strerror or error))
        return False
    except MemoryError:
        log(ERROR, strings.NO_MEMORY_BUILD)
        return False
    finally:
        if runner:
            runner.stop()
        if plan.alignments:
            try:
                plan.alignments.save()
            except OSError:
                pass  # they can be searched for again
        for temp in [*ctx.temps.values(), *ctx.prepared.values()]:
            _remove(temp)
    count = len(plan.files)
    log(DONE, (strings.LOG_DONE_ONE if count == 1 else strings.LOG_DONE_MANY).format(count=count, folder=folder))
    return True


def existing_files(plan: Plan, folder: str) -> list[str]:
    """The plan's export files that already exist in `folder`."""
    return [name for name in plan.files if os.path.lexists(os.path.join(folder, name))]

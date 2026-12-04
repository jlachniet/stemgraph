"""Building: turning a graph into exported WAV files. No Qt.

make_plan() checks the graph and lists the steps; run() carries them out. Only nodes that feed an Output are
checked or computed. Files are written under temporary names and renamed into place only once every output has
been written, so a failed or cancelled build leaves the export folder as it was.
"""

import math
import os
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import audio
import drift
import fast_drift
import strings
from graph import (
    CROSS_CORRELATION,
    EXHAUSTIVE,
    KEEP,
    LEFT,
    MID_SIDE,
    NO_DRIFT,
    RATES,
    RIGHT,
    SETTINGS,
    SOXR_QUALITY,
    WHOLE_SAMPLE,
    Graph,
    Node,
)

MIX_NAMED_SOURCES = 3  # a Mix of more sources than this is named after the first two: "Drums + Bass + 4 more"
EXPORT_EXTENSION = ".wav"
MAX_FILE_NAME = 255  # characters, including the extension
INVALID_CHARACTERS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL"} | {f"{p}{n}" for p in ("COM", "LPT") for n in "123456789¹²³"}

# Log line kinds
INFO = "info"
WARNING = "warning"
ERROR = "error"


class BuildProblems(Exception):
    """The graph can't be built. `problems` are sentences shown to the user."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


# --- File names ---

def export_name(name: str) -> str | None:
    """The file name an Output called `name` is saved as, or None if the name is blank.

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
    return name + EXPORT_EXTENSION


# --- Plan ---

@dataclass
class Context:
    """What the steps of a running build share."""

    folder: str
    cancelled: Callable[[], bool]
    rate: int                                       # the project's sample rate, which every step works at
    store: dict = field(default_factory=dict)      # results so far, by key
    temps: dict = field(default_factory=dict)      # export file name -> temporary file holding it


@dataclass
class Step:
    label: str                                      # shown as the current step and logged when it starts
    action: Callable[[Context], list]               # does the work; returns extra log lines as (kind, text)
    uses: tuple = ()                                # store keys it reads
    notes: tuple = ()                               # log lines as (kind, text), logged as it starts


@dataclass
class Plan:
    steps: list[Step]
    files: list[str]                                # export file names, in the order they are written
    rate: int                                       # the project's sample rate, which every file is written at


def _input_label(node: Node) -> str:
    name = node.values.get("name", "").strip()
    if name:
        return name
    file = node.values.get("file")
    return Path(file).name if file else strings.NODE_INPUT


def input_name(node: Node) -> str:
    """What an Input is called: its name, or for a blank one its file's name without the extension ("Song"),
    or "Input" if it has no file."""
    name = node.values.get("name", "").strip()
    if name:
        return name
    file = node.values.get("file")
    return Path(file).stem if file else strings.NODE_INPUT


def _source_name(graph: Graph, feeds: dict, node_id: int, output: int) -> str:
    """A name for what comes out of a node's output: "Song" for an Input, "Song center" for a split of it."""
    node = graph.nodes[node_id]
    if node.type_key == "input":
        return input_name(node)
    sources = []
    for index in range(graph.input_count(node_id)):
        source = feeds.get((node_id, index))
        if source:
            sources.append(_source_name(graph, feeds, *source))
        elif not node.type.growing:  # a growing node's empty input isn't a source
            sources.append(node.type.title)
    return _derived_name(node, output, sources)


def _derived_name(node: Node, output: int, sources: list[str]) -> str:
    """What comes out of a processing node's output, named after what feeds its inputs: "Song center",
    "Song inverted", "Song − Instrumental"."""
    if node.type_key == "invert":
        return strings.SOURCE_INVERTED.format(source=sources[0])
    if node.type_key == "align":
        return strings.SOURCE_ALIGNED.format(source=sources[1])  # (sources[0] is the reference)
    if node.type_key == "mix":
        return _mix_name(node, sources)
    if node.type_key == "subtract":
        if output == 1:  # what was subtracted: the minus input, aligned first unless told not to
            return strings.SOURCE_ALIGNED.format(source=sources[1]) if node.is_on("align") else sources[1]
        return strings.SOURCE_SUBTRACTED.format(source=sources[0], minus=sources[1])
    return strings.SOURCE_OUTPUT.format(source=sources[0], port=node.type.outputs[output])


def _mix_name(node: Node, sources: list[str]) -> str:
    """A Mix named after its sources: "Drums + Bass", or past MIX_NAMED_SOURCES of them, "Drums + Bass + 4 more".
    "Mix" if nothing is connected."""
    if not sources:
        return node.type.title
    named = sources if len(sources) <= MIX_NAMED_SOURCES else sources[:MIX_NAMED_SOURCES - 1]
    name = named[0]
    for source in named[1:]:
        name = strings.MIX_ADDED.format(mix=name, source=source)
    if len(named) < len(sources):
        name = strings.MIX_MORE.format(mix=name, count=len(sources) - len(named))
    return name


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


def _needed(graph: Graph, outputs: list[Node]) -> set[int]:
    """Ids of the nodes whose results reach an Output."""
    sources = {}
    for c in graph.connections:
        sources.setdefault(c.dst, []).append(c.src)
    needed, stack = set(), [n.id for n in outputs]
    while stack:
        node_id = stack.pop()
        if node_id not in needed:
            needed.add(node_id)
            stack.extend(sources.get(node_id, []))
    return needed


def make_plan(graph: Graph) -> Plan:
    """Check the graph and list the steps to build it. Raises BuildProblems listing everything that's wrong.

    Reads the header of each audio file used, to check it.
    """
    outputs = sorted((n for n in graph.nodes.values() if n.type_key == "output"), key=lambda n: (n.y, n.x, n.id))
    if not outputs:
        raise BuildProblems([strings.NOTHING_TO_BUILD])
    names = output_names(graph)
    needed = _needed(graph, outputs)
    feeds = {(c.dst, c.dst_input): (c.src, c.src_output) for c in graph.connections}
    problems: list[str] = []

    # Nodes with an input left unconnected.
    for node in sorted((graph.nodes[i] for i in needed), key=lambda n: n.id):
        if node.type.growing:  # its empty input is meant to be empty, but it needs something
            if not graph.sources(node.id):
                problems.append(strings.NODE_NOTHING_CONNECTED.format(node=node.type.title))
            continue
        for index in range(len(node.type.inputs)):
            if (node.id, index) not in feeds:
                if node.type_key == "output":
                    problems.append(strings.OUTPUT_NOT_CONNECTED.format(output=names[node.id].strip()))
                elif len(node.type.inputs) > 1:
                    problems.append(strings.NODE_INPUT_NOT_CONNECTED.format(
                        node=node.type.title, port=node.type.inputs[index]))
                else:
                    problems.append(strings.NODE_NOT_CONNECTED.format(node=node.type.title))

    # Input files.
    file_info: dict[str, tuple[str, int, int]] = {}  # file key -> (path, rate, channels)
    for node in sorted((graph.nodes[i] for i in needed if graph.nodes[i].type_key == "input"), key=lambda n: n.id):
        path = node.values.get("file")
        label = _input_label(node)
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
            rate, channels = audio.info(path)
        except audio.AudioError as error:
            problems.append(strings.INPUT_PROBLEM.format(input=label, problem=error))
            continue
        if channels > 2:
            problem = strings.AUDIO_TOO_MANY_CHANNELS.format(file=Path(path).name, channels=channels)
            problems.append(strings.INPUT_PROBLEM.format(input=label, problem=problem))
            continue
        file_info[key] = (path, rate, channels)

    # Output names. Blank names got defaults that can't clash, so only names the user typed can.
    claimed: dict[str, int] = {}  # case-folded file name -> first Output saved under it
    for node in outputs:
        file_name = export_name(names[node.id])
        if len(file_name) > MAX_FILE_NAME:
            problems.append(strings.OUTPUT_NAME_TOO_LONG.format(output=names[node.id].strip()))
            continue
        other = claimed.get(file_name.casefold())
        if other is not None:
            problems.append(strings.OUTPUTS_CLASH.format(
                first=names[other].strip(), second=names[node.id].strip(), file=export_name(names[other])))
        else:
            claimed[file_name.casefold()] = node.id

    if problems:
        raise BuildProblems(problems)
    return _steps(graph, outputs, feeds, file_info, names)


def _steps(graph: Graph, outputs: list[Node], feeds: dict, file_info: dict, names: dict[int, str]) -> Plan:
    """The steps for a graph that passed the checks: what each Output needs, computed as late as possible."""
    steps: list[Step] = []
    done: set = set()  # store keys some step already produces
    subtracted: dict[int, tuple] = {}  # by Subtract node id, the store key of what it subtracted
    rate = RATES[graph.setting("rate")]
    resampling = graph.setting("resampling")
    quality = SOXR_QUALITY.get(resampling)  # None for exact resampling
    if quality is None:
        method = strings.METHOD_EXACT
    else:
        label = next(label for value, label, _ in SETTINGS["resampling"] if value == resampling)
        method = strings.METHOD_SOXR.format(quality=label.lower())

    def describe(node_id: int, output: int) -> str:
        node = graph.nodes[node_id]
        if node.type_key == "input":
            return _input_label(node)
        sources = [describe(c.src, c.src_output) for c in graph.sources(node_id)]
        return _derived_name(node, output, sources)

    def add_align(source: tuple, reference: tuple, key: tuple, name: str, reference_name: str, node: Node,
                  match: bool) -> None:
        phat = node.choice("alignment") != CROSS_CORRELATION
        mode = node.choice("drift")
        subsample = mode != NO_DRIFT or node.choice("precision") != WHOLE_SAMPLE  # (Precision is hidden then)
        # Steps that can take over a minute on a song of a few minutes: the exhaustive drift search, and GCC-PHAT's
        # sub-sample search over the whole file.
        slow = mode == EXHAUSTIVE or (mode == NO_DRIFT and phat and subsample)
        notes = ((WARNING, strings.LOG_SLOW),) if slow else ()
        steps.append(Step(strings.STEP_ALIGN.format(source=name, reference=reference_name),
                          _align(source, reference, key, name, reference_name, phat, subsample, match, mode,
                                 quality),
                          uses=(source, reference), notes=notes))

    def require(node_id: int, output: int) -> tuple:
        """Add the steps that produce this node output, if not already there; return its store key."""
        node = graph.nodes[node_id]
        if node.type_key == "input":
            path, file_rate, channels = file_info[_file_key(node.values["file"])]
            key = ("file", _file_key(path))
            if key not in done:
                done.add(key)
                steps.append(Step(strings.STEP_LOAD.format(file=Path(path).name),
                                  _load(path, key, file_rate != rate)))
                if file_rate != rate:
                    raw = ("raw", key[1])
                    label = strings.STEP_RESAMPLE.format(file=Path(path).name, rate=file_rate, target=rate,
                                                         method=method)
                    steps.append(Step(label, _resample(path, raw, key, file_rate, quality), uses=(raw,)))
            return key
        if node.type_key == "split_mid_side":
            keys = (("node", node_id, 0), ("node", node_id, 1))
            if keys[0] not in done:
                source = require(*feeds[(node_id, 0)])
                done.update(keys)
                name = describe(*feeds[(node_id, 0)])
                label = strings.STEP_SPLIT.format(source=name)
                algorithm = node.choice("algorithm")
                steps.append(Step(label, _split(source, keys, name, algorithm), uses=(source,)))
            return keys[output]
        if node.type_key == "invert":
            key = ("node", node_id, 0)
            if key not in done:
                source = require(*feeds[(node_id, 0)])
                done.add(key)
                name = describe(*feeds[(node_id, 0)])
                channels = {LEFT: (0,), RIGHT: (1,)}.get(node.choice("channels"), (0, 1))
                steps.append(Step(strings.STEP_INVERT.format(source=name), _invert(source, key, name, channels),
                                  uses=(source,)))
            return key
        if node.type_key == "align":
            key = ("node", node_id, 0)
            if key not in done:
                reference = require(*feeds[(node_id, 0)])
                source = require(*feeds[(node_id, 1)])
                done.add(key)
                reference_name = describe(*feeds[(node_id, 0)])
                name = describe(*feeds[(node_id, 1)])
                add_align(source, reference, key, name, reference_name, node, match=node.choice("polarity") != KEEP)
            return key
        if node.type_key == "subtract":
            key = ("node", node_id, 0)
            if key not in done:
                source = require(*feeds[(node_id, 0)])
                minus = require(*feeds[(node_id, 1)])
                done.add(key)
                name = describe(*feeds[(node_id, 0)])
                minus_name = describe(*feeds[(node_id, 1)])
                if node.is_on("align"):
                    # Subtracting an inverted copy would add it, so polarity is always matched.
                    aligned = ("aligned", node_id)
                    add_align(minus, source, aligned, minus_name, name, node, match=True)
                    minus = aligned
                subtracted[node_id] = minus
                steps.append(Step(strings.STEP_SUBTRACT.format(source=name, minus=minus_name),
                                  _subtract(source, minus, key, name, minus_name), uses=(source, minus)))
            # The second output is what was subtracted, so that adding it to the first gives back the audio.
            return key if output == 0 else subtracted[node_id]
        if node.type_key == "mix":
            key = ("node", node_id, 0)
            if key not in done:
                sources = graph.sources(node_id)
                tracks = tuple(require(c.src, c.src_output) for c in sources)
                done.add(key)
                name = describe(node_id, 0)
                steps.append(Step(strings.STEP_MIX.format(sources=name), _mix(tracks, key, name),
                                  uses=tracks))
            return key
        raise ValueError(f"can't compute a {node.type.title} node")

    files = []
    for node in outputs:
        file_name = export_name(names[node.id])
        key = require(*feeds[(node.id, 0)])
        steps.append(Step(strings.STEP_WRITE.format(file=file_name), _write(key, file_name), uses=(key,)))
        files.append(file_name)
    return Plan(steps, files, rate)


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


def _mix(tracks: tuple, key: tuple, name: str):
    def action(ctx: Context) -> list:
        try:
            ctx.store[key] = audio.mix([ctx.store[track] for track in tracks], [False] * len(tracks))
        except MemoryError:
            raise BuildError(strings.NO_MEMORY_MIX.format(sources=name)) from None
        return []
    return action


def _subtract(source: tuple, minus: tuple, key: tuple, name: str, minus_name: str):
    def action(ctx: Context) -> list:
        try:
            ctx.store[key] = audio.mix([ctx.store[source], ctx.store[minus]], [False, True])
        except MemoryError:
            raise BuildError(strings.NO_MEMORY_SUBTRACT.format(source=name, minus=minus_name)) from None
        return []
    return action


def _align(source: tuple, reference: tuple, key: tuple, name: str, reference_name: str, phat: bool,
           subsample: bool, match: bool, mode: str, quality: str | None):
    """Align source to reference. `mode` is the Drift correction choice; a change of speed is done by soxr at `quality`,
    or exactly for None (see SOXR_QUALITY)."""
    def action(ctx: Context) -> list:
        x, b = ctx.store[source], ctx.store[reference]
        unsure = False
        try:
            if mode == NO_DRIFT:
                speed = 1.0
                lag, sign = audio.find_offset(x, b, phat, ctx.cancelled, subsample)
            elif mode == EXHAUSTIVE and quality is None:
                y, speed, lag, sign = drift.align(x, b, phat, ctx.cancelled)  # reuses the search's warp of x
            elif mode == EXHAUSTIVE:
                speed, lag, sign = drift.find_speed_and_offset(x, b, phat, ctx.cancelled)
            else:
                speed, lag, sign, sure = fast_drift.find_speed_and_offset_fast(x, b, phat, ctx.cancelled)
                unsure = sign != 0 and not sure
            if mode == EXHAUSTIVE and quality is None:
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
        if sign == 0:
            return [(WARNING, strings.LOG_ALIGN_NOTHING_IN_COMMON.format(source=name, reference=reference_name))]
        lines = [(WARNING, strings.LOG_DRIFT_UNSURE.format(source=name, reference=reference_name))] if unsure else []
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


def _write(key: tuple, file_name: str):
    def action(ctx: Context) -> list:
        samples = audio.to_float32(ctx.store[key])
        try:
            fd, temp = tempfile.mkstemp(prefix=".stemgraph-", suffix=".tmp", dir=ctx.folder)
            os.close(fd)
            ctx.temps[file_name] = temp
            audio.write_wav(temp, samples, ctx.rate)
        except OSError as error:
            raise BuildError(strings.CANT_WRITE_FILE.format(file=file_name, reason=error.strerror or error)) from None
        peak = audio.peak_dbfs(samples)
        if peak > 0:
            return [(WARNING, strings.LOG_PEAK.format(file=file_name, db=math.floor(peak * 10 + 0.5) / 10))]
        return []
    return action


# --- Running ---

def run(plan: Plan, folder: str, step_started: Callable[[int, str], None], log: Callable[[str, str], None],
        cancelled: Callable[[], bool]) -> bool:
    """Carry out the plan, writing the files into `folder`. Returns True if every file was written.

    `step_started(index, label)` is called as each step starts (index from 0), and `log(kind, text)` for each log
    line. `cancelled()` is checked between steps and during long ones; a cancelled build writes nothing.
    """
    last_use: dict = {}
    for index, step in enumerate(plan.steps):
        for key in step.uses:
            last_use[key] = index

    ctx = Context(folder, cancelled, plan.rate)
    try:
        for index, step in enumerate(plan.steps):
            if cancelled():
                raise audio.Cancelled
            step_started(index, step.label)
            log(INFO, step.label)
            for kind, text in step.notes:
                log(kind, text)
            for kind, text in step.action(ctx):
                log(kind, text)
            for key in [k for k, last in last_use.items() if last == index]:
                ctx.store.pop(key, None)  # nothing later needs it; free the memory

        if cancelled():
            raise audio.Cancelled
        for file_name, temp in list(ctx.temps.items()):
            os.replace(temp, os.path.join(folder, file_name))
            del ctx.temps[file_name]
    except audio.Cancelled:
        log(INFO, strings.LOG_CANCELLED)
        return False
    except BuildError as error:
        log(ERROR, str(error))
        return False
    except OSError as error:
        log(ERROR, strings.CANT_WRITE_FOLDER.format(reason=error.strerror or error))
        return False
    except MemoryError:
        log(ERROR, strings.NO_MEMORY_BUILD)
        return False
    finally:
        for temp in ctx.temps.values():
            try:
                os.remove(temp)
            except OSError:
                pass
    count = len(plan.files)
    log(INFO, (strings.LOG_DONE_ONE if count == 1 else strings.LOG_DONE_MANY).format(count=count, folder=folder))
    return True


def existing_files(plan: Plan, folder: str) -> list[str]:
    """The plan's export files that already exist in `folder`."""
    return [name for name in plan.files if os.path.lexists(os.path.join(folder, name))]

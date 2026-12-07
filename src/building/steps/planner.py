"""Listing a build's steps, and the order they run in."""

from pathlib import Path

from alignment.alignments import AlignmentStore
from building.actions import processing, write
from building.names import channel_routing, channels_step_label, describe, export_name, pan_words, signed_db
from building.plan import MvsepNode, Plan, Step, file_key
from building.recipes import Recipes
from building.steps.align import AlignSteps
from building.steps.mvsep_run import MvsepSteps
from building.steps.order import prioritised
from document.field_values import LEFT, PAN_RANGE, RATES, RIGHT, SETTINGS, SOXR_QUALITY
from document.graph import Graph
from document.node import Node
from dsp import formats
from strings import progress_text


def plan_steps(graph: Graph, outputs: list[Node], feeds: dict, file_info: dict, names: dict[int, str],
               mvsep_nodes: dict[int, MvsepNode], export: formats.Export, recipes: Recipes,
               alignments: AlignmentStore | None) -> Plan:
    """The steps for a graph that passed the checks: what each Output needs, computed as late as possible, then
    ordered so that MVSEP jobs start as early as they can (see prioritised). Each Output's audio is prepared as a
    float file; once all are, their levels are checked, then each is written in the export format."""
    planner = StepPlanner(graph, feeds, file_info, mvsep_nodes, recipes, alignments)
    steps, rate = planner.steps, planner.rate
    files = []
    prepared = []
    file_rate = export.file_rate(rate)
    for node in outputs:
        file_name = export_name(names[node.id], export.extension)
        key = planner.require(*feeds[(node.id, 0)])
        made = ("prepared", file_name)
        if file_rate == rate:
            label = progress_text.STEP_PREPARE.format(file=file_name)
        else:
            label = progress_text.STEP_PREPARE_RESAMPLE.format(file=file_name, rate=rate, target=file_rate,
                                                         method=planner.method)
        steps.append(Step(label, write.prepare(key, file_name, file_rate, planner.quality), uses=(key,),
                          makes=(made,), activity=progress_text.ACTIVITY_WRITING))
        prepared.append(made)
        files.append(file_name)
    levels = ("levels",)
    steps.append(Step(progress_text.STEP_LEVELS, write.levels(files, export.floating), uses=tuple(prepared),
                      makes=(levels,)))
    for file_name in files:
        steps.append(Step(progress_text.STEP_WRITE.format(file=file_name),
                          write.encode(file_name, export, file_rate),
                          uses=(levels,), activity=progress_text.ACTIVITY_WRITING))
    return Plan(prioritised(steps), files, rate, export)


class StepPlanner(MvsepSteps, AlignSteps):
    """Adds the steps that compute node outputs to `steps`, each step only once however many things need it."""

    def __init__(self, graph: Graph, feeds: dict, file_info: dict, mvsep_nodes: dict[int, MvsepNode],
                 recipes: Recipes, alignments: AlignmentStore | None) -> None:
        self.graph = graph
        self.feeds = feeds
        self.file_info = file_info
        self.mvsep_nodes = mvsep_nodes
        self.recipes = recipes
        self.alignments = alignments
        self.steps: list[Step] = []
        self.done: set = set()  # store keys some step already produces
        self.subtracted: dict[tuple, tuple] = {}  # by (Subtract node id, minus input), the store key of what it takes
        self.sent: set[str] = set()  # result keys some step sends or picks up
        self.collects: dict[int, tuple[Step, list]] = {}  # by MVSEP node id, its Collect step and what it loads
        self.rate = RATES[graph.setting("rate")]
        resampling = graph.setting("resampling")
        self.quality = SOXR_QUALITY.get(resampling)  # None for exact resampling
        if self.quality is None:
            self.method = progress_text.METHOD_EXACT
        else:
            label = next(label for value, label, _ in SETTINGS["resampling"] if value == resampling)
            self.method = progress_text.METHOD_SOXR.format(quality=label.lower())
        self._by_type = {
            "input": self._require_input,
            "split_mid_side": self._require_split,
            "invert": self._require_invert,
            "map_channels": self._require_map_channels,
            "gain": self._require_gain,
            "pan": self._require_pan,
            "align": self._require_align,
            "level_match": self._require_level_match,
            "eq_match": self._require_eq_match,
            "dynamics_match": self._require_dynamics_match,
            "mastering_match": self._require_mastering_match,
            "subtract": self._require_subtract,
            "mix": self._require_mix,
            "mvsep": self._require_mvsep,
        }

    def require(self, node_id: int, output: int) -> tuple:
        """Add the steps that produce this node output, if not already there; return its store key."""
        node = self.graph.nodes[node_id]
        if node.type_key not in self._by_type:
            raise ValueError(f"can't compute a {node.type.title} node")
        return self._by_type[node.type_key](node, output)

    def _source(self, node: Node, index: int) -> tuple:
        """The store key of what feeds the node's input `index`, adding the steps that produce it."""
        return self.require(*self.feeds[(node.id, index)])

    def _name(self, node: Node, index: int) -> str:
        """What feeds the node's input `index`, as the build log names it."""
        return describe(self.graph, *self.feeds[(node.id, index)])

    def _require_input(self, node: Node, output: int) -> tuple:
        path, file_rate, _, _ = self.file_info[file_key(node.values["file"])]
        key = ("file", file_key(path))
        if key in self.done:
            return key
        self.done.add(key)
        resampled = file_rate != self.rate
        raw = ("raw", key[1])
        self.steps.append(Step(progress_text.STEP_LOAD.format(file=Path(path).name),
                               processing.load(path, key, resampled), makes=(raw if resampled else key,),
                               activity=progress_text.ACTIVITY_READING))
        if resampled:
            label = progress_text.STEP_RESAMPLE.format(file=Path(path).name, rate=file_rate, target=self.rate,
                                                 method=self.method)
            self.steps.append(Step(label, processing.resample(path, raw, key, file_rate, self.quality),
                                   uses=(raw,), makes=(key,)))
        return key

    def _require_split(self, node: Node, output: int) -> tuple:
        keys = (("node", node.id, 0), ("node", node.id, 1))
        if keys[0] not in self.done:
            source = self._source(node, 0)
            self.done.update(keys)
            name = self._name(node, 0)
            action = processing.split(source, keys, name, node.choice("algorithm"))
            self.steps.append(Step(progress_text.STEP_SPLIT.format(source=name), action, uses=(source,), makes=keys))
        return keys[output]

    def _add_once(self, node: Node, source: tuple, make_step) -> tuple:
        """The store key of a one-input node's output, adding the step `make_step(name, key)` makes for it unless
        it's there already. `name` names what feeds the node."""
        key = ("node", node.id, 0)
        if key not in self.done:
            self.done.add(key)
            self.steps.append(make_step(self._name(node, 0), key))
        return key

    def _require_invert(self, node: Node, output: int) -> tuple:
        source = self._source(node, 0)
        channels = {LEFT: (0,), RIGHT: (1,)}.get(node.choice("channels"), (0, 1))
        return self._add_once(node, source, lambda name, key: Step(
            progress_text.STEP_INVERT.format(source=name), processing.invert(source, key, name, channels),
            uses=(source,), makes=(key,)))

    def _require_map_channels(self, node: Node, output: int) -> tuple:
        source = self._source(node, 0)
        routing = channel_routing(node)
        if routing == (0, 1):  # nothing to change
            return source
        return self._add_once(node, source, lambda name, key: Step(
            channels_step_label(routing, name), processing.route(source, key, name, *routing),
            uses=(source,), makes=(key,)))

    def _require_gain(self, node: Node, output: int) -> tuple:
        source = self._source(node, 0)
        db = node.level("gain")
        if not db:  # nothing to change
            return source
        return self._add_once(node, source, lambda name, key: Step(
            progress_text.STEP_GAIN.format(source=name, gain=signed_db(db)), processing.gain(source, key, name, db),
            uses=(source,), makes=(key,)))

    def _require_pan(self, node: Node, output: int) -> tuple:
        source = self._source(node, 0)
        percent = node.pan("pan")
        if not percent:  # nothing to change
            return source
        return self._add_once(node, source, lambda name, key: Step(
            progress_text.STEP_PAN.format(source=name, pan=pan_words(percent)),
            processing.pan(source, key, name, percent / PAN_RANGE), uses=(source,), makes=(key,)))

    def _require_mix(self, node: Node, output: int) -> tuple:
        key = ("node", node.id, 0)
        if key not in self.done:
            tracks = tuple(self.require(c.src, c.src_output) for c in self.graph.sources(node.id))
            self.done.add(key)
            name = describe(self.graph, node.id, 0)
            self.steps.append(Step(progress_text.STEP_MIX.format(sources=name), processing.mix(tracks, key, name),
                                   uses=tracks, makes=(key,)))
        return key

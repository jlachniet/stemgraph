"""What things are called in a build: Outputs' file names, and what comes out of each node."""

import re
from pathlib import Path

from document.field_values import LEFT, MONO, RIGHT, level_value
from document.graph import Graph
from document.node import Node
from document.timelines import stem_alignment
from dsp import formats
from strings import build_text, node_text, progress_text

MIX_NAMED_SOURCES = 3  # a Mix of more sources than this is named after the first two: "Drums + Bass + 4 more"
INVALID_CHARACTERS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL"} | {f"{p}{n}" for p in ("COM", "LPT") for n in "123456789¹²³"}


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


def input_name(node: Node) -> str:
    """What an Input is called: its name, or for a blank one its file's name without the extension ("Song"),
    or "Input" if it has no file."""
    name = node.values.get("name", "").strip()
    if name:
        return name
    file = node.values.get("file")
    return Path(file).stem if file else node_text.NODE_INPUT


def _output_inputs(graph: Graph, node_id: int, output: int) -> list[int]:
    """The inputs a node's output depends on, by index: for a per-input output, the node's first input (a Match
    Stems to Mix node's mix) and its own input; otherwise all of them, a growing node's empty one included."""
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
    per_input = graph.output_input(node_id, output) is not None
    for index in _output_inputs(graph, node_id, output):
        source = feeds.get((node_id, index))
        if source:
            sources.append(_source_name(graph, feeds, *source))
        elif index < node.type.fixed_inputs or per_input:  # a growing node's empty input isn't a source of the rest
            sources.append(node.type.title)
    return _derived_name(graph, node, output, sources)


def _derived_name(graph: Graph, node: Node, output: int, sources: list[str]) -> str:
    """What comes out of a processing node's output, named after what feeds the inputs it depends on (see
    _output_inputs): "Song center", "Song inverted", "Song − Instrumental"."""
    if node.type_key == "invert":
        return progress_text.SOURCE_INVERTED.format(source=sources[0])
    if node.type_key == "map_channels":
        return _channels_name(node, sources[0])
    if node.type_key == "gain":
        return progress_text.SOURCE_GAIN.format(source=sources[0], gain=signed_db(node.level("gain")))
    if node.type_key == "pan":
        return progress_text.SOURCE_PAN.format(source=sources[0], pan=pan_words(node.pan("pan")))
    if node.type_key == "mix":
        return _mix_name(node, sources)
    if node.type_key == "match_stems":
        if output >= 1:  # a stem, lined up with the mix (sources[0])
            return _stem_name(graph, node, graph.output_input(node.id, output), sources[1])
        return _residual_name(node, sources)
    if node.type_key == "level_match":
        return progress_text.SOURCE_MATCHED.format(source=sources[1])  # (sources[0] is the reference)
    if node.type_key == "eq_match":
        return progress_text.SOURCE_EQ_MATCHED.format(source=sources[1])
    if node.type_key == "dynamics_match":
        return progress_text.SOURCE_DYNAMICS_MATCHED.format(source=sources[1])
    if node.type_key == "mastering_match":  # named for what it matches, if anything
        named = {(True, True): progress_text.SOURCE_MASTERING_MATCHED, (True, False): progress_text.SOURCE_EQ_MATCHED,
                 (False, True): progress_text.SOURCE_DYNAMICS_MATCHED, (False, False): "{source}"}
        return named[node.is_on("eq"), node.is_on("dynamics")].format(source=sources[1])
    return progress_text.SOURCE_OUTPUT.format(source=sources[0], port=graph.output_labels(node.id)[output])


def channel_routing(node: Node) -> tuple[int | None, int | None]:
    """What a Map Channels node's left and right output channels are taken from, as audio.route_channels takes them: an
    input channel's index, or None for their average."""
    def channel(name: str, default: int) -> int | None:
        return {"": default, LEFT: 0, RIGHT: 1, MONO: None}[node.choice(name)]
    return channel("left", 0), channel("right", 1)


def _channels_name(node: Node, source: str) -> str:
    """A Map Channels node's output named after its source and what it does: "Song channels swapped", "Song left
    channel", "Song mono"; just "Song" if it leaves the channels as they are."""
    routing = channel_routing(node)
    if routing == (0, 1):
        return source
    if routing == (1, 0):
        return progress_text.SOURCE_SWAPPED.format(source=source)
    if routing == (None, None):
        return progress_text.SOURCE_MONO.format(source=source)
    if routing[0] == routing[1]:
        channel = progress_text.CHANNEL_LEFT if routing[0] == 0 else progress_text.CHANNEL_RIGHT
        return progress_text.SOURCE_CHANNEL.format(source=source, channel=channel)
    return progress_text.SOURCE_REROUTED.format(source=source)


def channels_step_label(routing: tuple[int | None, int | None], source: str) -> str:
    """The step label of a Map Channels node that changes its source's channels (see _channels_name)."""
    if routing == (1, 0):
        return progress_text.STEP_SWAP.format(source=source)
    if routing == (None, None):
        return progress_text.STEP_MONO.format(source=source)
    if routing[0] == routing[1]:
        channel = progress_text.CHANNEL_LEFT if routing[0] == 0 else progress_text.CHANNEL_RIGHT
        return progress_text.STEP_COPY_CHANNEL.format(source=source, channel=channel)
    return progress_text.STEP_REROUTE.format(source=source)


def _stem_name(graph: Graph, node: Node, index: int, source: str) -> str:
    """A Match Stems to Mix node's stem output, named for what the node does to the stem: "Vocals aligned" if it
    aligns it, "Vocals matched" if it only matches its level, "Vocals" if neither."""
    if stem_alignment(graph, node, index) is not None:
        return progress_text.SOURCE_ALIGNED.format(source=source)
    return progress_text.SOURCE_MATCHED.format(source=source) if node.is_on("match") else source


def _residual_name(node: Node, sources: list[str]) -> str:
    """A Match Stems to Mix node's residual, named after its mix and stems: "Song − Vocals − Drums", or past
    MIX_NAMED_SOURCES stems, "Song − Vocals − 3 more". With no stem connected, the stem is named after the node."""
    minuses = sources[1:] or [node.type.title]
    named = minuses if len(minuses) <= MIX_NAMED_SOURCES else minuses[:MIX_NAMED_SOURCES - 1]
    name = sources[0]
    for minus in named:
        name = progress_text.SOURCE_SUBTRACTED.format(source=name, minus=minus)
    if len(named) < len(minuses):
        name = progress_text.SUBTRACT_MORE.format(source=name, count=len(minuses) - len(named))
    return name


def signed_db(db: float) -> str:
    """A level change as shown in names and steps: "+3", "−6", "0"."""
    text = level_value(db) or "0"
    return ("+" + text if db > 0 else text).replace("-", "−")


def pan_words(percent: int) -> str:
    """A pan position as shown in names and steps: "30% left", "center"."""
    if percent == 0:
        return progress_text.PAN_CENTER
    return (progress_text.PAN_LEFT if percent < 0 else progress_text.PAN_RIGHT).format(percent=abs(percent))


def _mix_name(node: Node, sources: list[str]) -> str:
    """A Mix named after its sources: "Drums + Bass", or past MIX_NAMED_SOURCES of them, "Drums + Bass + 4 more".
    "Mix" if nothing is connected."""
    return joined_names(sources) if sources else node.type.title


def joined_names(sources: list[str]) -> str:
    """Names joined as a Mix of them is named: "Drums + Bass", "Drums + Bass + 4 more"."""
    named = sources if len(sources) <= MIX_NAMED_SOURCES else sources[:MIX_NAMED_SOURCES - 1]
    name = named[0]
    for source in named[1:]:
        name = progress_text.MIX_ADDED.format(mix=name, source=source)
    if len(named) < len(sources):
        name = progress_text.MIX_MORE.format(mix=name, count=len(sources) - len(named))
    return name


def describe(graph: Graph, node_id: int, output: int) -> str:
    """What comes out of a node's output, as the build log names it: as on the canvas ("Song aligned"). Only steps
    that read a file itself name it by the file ("Loading song.wav")."""
    node = graph.nodes[node_id]
    if node.type_key == "input":
        return input_name(node)
    sources = [describe(graph, *source) for source in output_feeds(graph, node_id, output)]
    return _derived_name(graph, node, output, sources)


def per_input_sources(graph: Graph, node_id: int) -> dict[int, str]:
    """By output, what feeds the input beside each of a node's per-input outputs (see NodeType.per_input_output), as
    describe names it: "Drums" beside a Match Stems to Mix node's Drums input. An output whose input isn't connected
    has none."""
    feeds = {c.dst_input: (c.src, c.src_output) for c in graph.sources(node_id)}
    found = {}
    for output in range(len(graph.output_labels(node_id))):
        own = graph.output_input(node_id, output)
        if own in feeds:
            found[output] = describe(graph, *feeds[own])
    return found


def output_feeds(graph: Graph, node_id: int, output: int) -> list[tuple[int, int]]:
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
        base = _source_name(graph, feeds, *source) if source else node_text.NODE_OUTPUT
        name, number = base, 1
        while export_name(name).casefold() in taken:
            number += 1
            name = build_text.NUMBERED_NAME.format(name=base, number=number)
        names[node.id] = name
        taken.add(export_name(name).casefold())
    return {node.id: names[node.id] for node in outputs}

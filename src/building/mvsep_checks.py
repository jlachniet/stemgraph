"""Checking a build's MVSEP nodes before it runs: what each costs, and whether MVSEP can take its audio. No Qt."""

from building.names import describe
from building.plan import MvsepNode, PaidJob
from building.recipes import Recipes, Unknown, measured_frames
from document.field_values import MVSEP_OPTIONS
from document.graph import Graph
from dsp import audio
from mvsep.api import models
from mvsep.store.store import ResultStore
from strings import build_text

# MVSEP's limits on a file a premium account sends
MAX_MINUTES = 100
MAX_MEGABYTES = 1000
WAV_HEADER = 80  # bytes, at most, of a 32-bit float WAV's header (see audio.write_wav)


def check_mvsep_nodes(graph: Graph, needed: set[int], needed_ports: set[tuple[int, int]], feeds: dict,
                      file_info: dict, catalog, cache: ResultStore | None, has_key: bool,
                      problems: list[str]) -> tuple[dict[int, MvsepNode], list[PaidJob]]:
    """Check the MVSEP nodes a build needs (see _needed), adding to `problems`, and say what the build does for
    each."""
    recipes = Recipes(graph, feeds, file_info)
    mvsep_nodes: dict[int, MvsepNode] = {}
    paid: list[PaidJob] = []
    by_key: dict[str, MvsepNode] = {}
    needs_key = False
    for node in sorted((graph.nodes[i] for i in needed if graph.nodes[i].type_key == "mvsep"), key=lambda n: n.id):
        model_id = node.values.get("model", "")
        if not model_id:
            problems.append(build_text.MVSEP_NO_MODEL.format(node=node.type.title))
            continue
        model_name = node.values.get("model_name") or model_id
        try:
            key = recipes.key(node.id)
            frames, exact = recipes.frames(*feeds[(node.id, 0)])
        except Unknown:
            continue  # its input isn't connected, or an input file can't be read: already reported
        source = describe(graph, *feeds[(node.id, 0)])
        connected = sorted(output for node_id, output in needed_ports if node_id == node.id)
        if key in by_key:  # another node processes the same audio the same way
            mvsep_nodes[node.id] = by_key[key]
            continue
        cached = cache.get(key) if cache else None
        if cached:
            cache.touch(key)
            mvsep_nodes[node.id] = by_key[key] = MvsepNode(key, cached=cached)
            for index in connected:
                if node.outputs[index][0] not in cached.outputs:
                    problems.append(build_text.MVSEP_OUTPUT_GONE.format(model=cached.model_name,
                                                                         output=node.outputs[index][1]))
            continue
        model = catalog.model(model_id) if catalog is not None else None
        if model is None:
            if catalog is None or catalog.models is None:
                problems.append(build_text.MVSEP_NO_CATALOG.format(source=source, model=model_name))
            else:
                problems.append(build_text.MVSEP_MODEL_REMOVED.format(source=source, model=model_name))
            continue
        chosen = {name: node.values.get(name, "") for name in MVSEP_OPTIONS}
        invalid = models.invalid_options(model, chosen)
        for option in invalid:
            problems.append(build_text.MVSEP_OPTION_REMOVED.format(option=option.rstrip(":"), model=model.name))
        if invalid:
            continue
        produced = {output_key for output_key, _ in catalog.outputs(model, chosen)}
        for index in connected:
            if node.outputs[index][0] not in produced:
                problems.append(build_text.MVSEP_OUTPUT_GONE.format(model=model.name, output=node.outputs[index][1]))
        if key in measured_frames and measured_frames[key] > frames:
            frames = measured_frames[key]
        if not exact:
            # It may turn out shorter, so it's only refused for MVSEP's limits once it's known (see
            # build_mvsep.submit): the most it can cost is what audio at those limits would.
            frames = min(frames, _largest_sendable(recipes.rate))
        seconds = frames / recipes.rate
        pending = cache.pending(key) if cache else None
        evicted = cache.evicted(key) if cache and not pending else None
        mvsep_node = MvsepNode(key, pending=pending, model=model, chosen=chosen)
        mvsep_nodes[node.id] = by_key[key] = mvsep_node
        if evicted and evicted["job"]:
            # Made before, and moved to the Recycle Bin: MVSEP may still have it, free (see remote._follow).
            mvsep_node.pending, mvsep_node.evicted = evicted["job"], evicted["date"]
        if mvsep_node.pending:
            paid.append(PaidJob(source, model.name, seconds, 0, resumed=True, exact=exact))
            continue
        needs_key = needs_key or not has_key
        problem = too_large(source, frames, recipes.rate) if exact else None
        if problem:
            problems.append(problem)
        mvsep_node.credits = models.credits(model, chosen, seconds)
        paid.append(PaidJob(source, model.name, seconds, mvsep_node.credits, exact=exact,
                            evicted=evicted["date"] if evicted else None))
    if needs_key:
        problems.append(build_text.MVSEP_NO_KEY)
    return mvsep_nodes, paid


def too_large(source: str, frames: int, rate: int) -> str | None:
    """Why MVSEP won't take audio this long as a 32-bit float stereo WAV, if it won't."""
    if frames > MAX_MINUTES * 60 * rate:
        return build_text.MVSEP_TOO_LONG.format(source=source, minutes=MAX_MINUTES)
    if frames * audio.CHANNELS * 4 + WAV_HEADER > MAX_MEGABYTES * 1_000_000:
        return build_text.MVSEP_TOO_BIG.format(source=source, size=MAX_MEGABYTES)
    return None


def _largest_sendable(rate: int) -> int:
    """The most frames MVSEP takes as a 32-bit float stereo WAV (see too_large)."""
    return min(MAX_MINUTES * 60 * rate, (MAX_MEGABYTES * 1_000_000 - WAV_HEADER) // (audio.CHANNELS * 4))

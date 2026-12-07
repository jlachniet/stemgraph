"""Building: turning a graph into exported audio files. No Qt.

make_plan() checks the graph and lists the steps; run.run() carries them out. Only the Outputs chosen to be
built (see node.Node.builds) and what feeds them are checked or computed. Each Output's audio is first written as a
32-bit float file, its levels then checked (the user may turn every file down, or let them clip), and only then
encoded in the export format (see formats.py). Files are written under temporary names and renamed into place only
once every output has been written, so a failed or cancelled build leaves the export folder as it was.
"""

import os
from pathlib import Path

from alignment.alignments import AlignmentStore
from building.mvsep_checks import check_mvsep_nodes
from building.names import export_name, input_name, output_feeds, output_names
from building.plan import BuildProblems, Plan, file_key
from building.recipes import Recipes
from building.steps.planner import plan_steps
from document.graph import Graph
from document.node import Node
from dsp import audio, formats
from mvsep.store.store import ResultStore
from strings import build_text, file_text

MAX_FILE_NAME = 255  # characters, including the extension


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
            stack.extend(output_feeds(graph, *port))
    return nodes, ports


def make_plan(graph: Graph, catalog=None, cache: ResultStore | None = None, has_key: bool = False,
              export: formats.Export | None = None, alignments: AlignmentStore | None = None) -> Plan:
    """Check the graph and list the steps to build the Outputs chosen to be built, in the format `export`
    (formats.DEFAULT if None). Raises BuildProblems listing everything that's wrong.

    Reads the header of each audio file used, to check it. For MVSEP nodes, `catalog` is MVSEP's list of models
    (see catalog.Catalog: `models`, None while unknown, and `model(id)`), `cache` the results made on this
    computer and `has_key` whether an MVSEP API key is saved; processing an Input's audio with MVSEP also reads the
    whole file, to tell whether it has been processed before.

    `alignments` are the alignments found on this computer: one found before is applied again rather than searched
    for, and each one the build uses is added (see alignment/alignments.py). Telling whether one was found before
    reads the whole of every Input file it depends on.
    """
    export = export or formats.DEFAULT
    every = sorted((n for n in graph.nodes.values() if n.type_key == "output"), key=lambda n: (n.y, n.x, n.id))
    if not every:
        raise BuildProblems([build_text.NOTHING_TO_BUILD])
    outputs = [n for n in every if n.builds]
    if not outputs:
        raise BuildProblems([build_text.NOTHING_CHOSEN])
    names = output_names(graph)  # of every Output, so that a default name doesn't depend on which are built
    needed, needed_ports = _needed(graph, outputs)
    feeds = {(c.dst, c.dst_input): (c.src, c.src_output) for c in graph.connections}
    problems = _connection_problems(graph, needed, needed_ports, feeds, names)
    file_info = _read_inputs(graph, needed, problems)
    mvsep_nodes, paid = check_mvsep_nodes(graph, needed, needed_ports, feeds, file_info, catalog, cache, has_key,
                                       problems)
    problems += _name_problems(outputs, names, export)
    if problems:
        raise BuildProblems(problems)
    plan = plan_steps(graph, outputs, feeds, file_info, names, mvsep_nodes, export,
                      Recipes(graph, feeds, file_info, cache), alignments)
    plan.paid = paid
    plan.cache = cache
    plan.alignments = alignments
    plan.result_keys = {node_id: mvsep_node.key for node_id, mvsep_node in mvsep_nodes.items()}
    return plan


def _connection_problems(graph: Graph, needed: set[int], needed_ports: set[tuple[int, int]], feeds: dict,
                         names: dict[int, str]) -> list[str]:
    """The needed nodes' inputs that are left unconnected, and those of the needed node outputs (see _needed)."""
    problems = []
    for node in sorted((graph.nodes[i] for i in needed), key=lambda n: n.id):
        for index in range(node.type.fixed_inputs):
            if (node.id, index) not in feeds:
                if node.type_key == "output":
                    problems.append(build_text.OUTPUT_NOT_CONNECTED.format(output=names[node.id].strip()))
                elif len(node.type.inputs) > 1:
                    problems.append(build_text.NODE_INPUT_NOT_CONNECTED.format(
                        node=node.type.title, port=node.type.inputs[index]))
                else:
                    problems.append(build_text.NODE_NOT_CONNECTED.format(node=node.type.title))
        # A growing input's empty one is meant to be empty, but it needs something.
        if node.type.growing and (node.id, node.type.fixed_inputs) not in feeds:
            if node.type.fixed_inputs:
                problems.append(build_text.NODE_INPUT_NOT_CONNECTED.format(node=node.type.title,
                                                                        port=node.type.inputs[-1]))
            else:
                problems.append(build_text.NODE_NOTHING_CONNECTED.format(node=node.type.title))
    for node_id, output in sorted(needed_ports):
        own = graph.output_input(node_id, output)
        if own is None or (node_id, own) in feeds:
            continue
        # The output beside an empty input (see NodeType.empty_input_output).
        node = graph.nodes[node_id]
        problem = build_text.NODE_INPUT_NOT_CONNECTED.format(node=node.type.title, port=node.type.inputs[-1])
        if problem not in problems:
            problems.append(problem)
    return problems


def _read_inputs(graph: Graph, needed: set[int], problems: list[str]) -> dict[str, tuple[str, int, int, int]]:
    """The needed Inputs' files, by file key: (path, rate, channels, frames). Adds to `problems` those that can't be
    used."""
    file_info: dict[str, tuple[str, int, int, int]] = {}
    for node in sorted((graph.nodes[i] for i in needed if graph.nodes[i].type_key == "input"), key=lambda n: n.id):
        path = node.values.get("file")
        label = input_name(node)
        if not path:
            problems.append(build_text.INPUT_NO_FILE.format(input=label))
            continue
        key = file_key(path)
        if key in file_info:
            continue
        if not os.path.isfile(path):
            problem = build_text.INPUT_FILE_NOT_FOUND.format(file=Path(path).name)
            problems.append(build_text.INPUT_PROBLEM.format(input=label, problem=problem))
            continue
        try:
            rate, channels, frames = audio.info(path)
        except audio.AudioError as error:
            problems.append(build_text.INPUT_PROBLEM.format(input=label, problem=error))
            continue
        if channels > 2:
            problem = file_text.AUDIO_TOO_MANY_CHANNELS.format(file=Path(path).name, channels=channels)
            problems.append(build_text.INPUT_PROBLEM.format(input=label, problem=problem))
            continue
        file_info[key] = (path, rate, channels, frames)
    return file_info


def _name_problems(outputs: list[Node], names: dict[int, str], export: formats.Export) -> list[str]:
    """Output names too long for a file, or that would be saved as the same file. Blank names got defaults that
    can't clash, so only names the user typed can."""
    problems = []
    claimed: dict[str, int] = {}  # case-folded file name -> first Output saved under it
    for node in outputs:
        file_name = export_name(names[node.id], export.extension)
        if len(file_name) > MAX_FILE_NAME:
            problems.append(build_text.OUTPUT_NAME_TOO_LONG.format(output=names[node.id].strip()))
            continue
        other = claimed.get(file_name.casefold())
        if other is not None:
            problems.append(build_text.OUTPUTS_CLASH.format(
                first=names[other].strip(), second=names[node.id].strip(),
                file=export_name(names[other], export.extension)))
        else:
            claimed[file_name.casefold()] = node.id
    return problems


def existing_files(plan: Plan, folder: str) -> list[str]:
    """The plan's export files that already exist in `folder`."""
    return [name for name in plan.files if os.path.lexists(os.path.join(folder, name))]

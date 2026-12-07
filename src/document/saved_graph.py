"""Reading the parts of a saved graph that project files and clipboard data share: its connections, in the order
to make them, and its nodes' dynamic outputs. No Qt."""

from document.node import Connection


def in_order(connections) -> list:
    """Connections, or (src, src_output, dst, dst_input) sequences, in the order to connect them: those into a node
    before those out of it, since a per-input output only exists once its input is connected; then by destination
    input, since a growing node's input only exists once the inputs above it are connected. Raises ValueError if
    they make a loop."""
    connections = list(connections)

    def ends(c) -> tuple:
        return (c.src, c.src_output, c.dst, c.dst_input) if isinstance(c, Connection) else tuple(c)

    after: dict[int, set[int]] = {}  # node -> nodes it feeds
    nodes = set()
    for src, _, dst, _ in map(ends, connections):
        after.setdefault(src, set()).add(dst)
        nodes.update((src, dst))
    feeding = {node: 0 for node in nodes}  # how many nodes feed each node, of those not yet ranked
    for dsts in after.values():
        for dst in dsts:
            feeding[dst] += 1
    rank: dict[int, int] = {}
    ready = sorted(node for node, count in feeding.items() if not count)
    while ready:
        node = ready.pop(0)
        rank[node] = len(rank)
        for dst in sorted(after.get(node, ())):
            feeding[dst] -= 1
            if not feeding[dst]:
                ready.append(dst)
    if len(rank) != len(nodes):
        raise ValueError("the connections make a loop")
    return sorted(connections, key=lambda c: (rank[ends(c)[2]], ends(c)[3], ends(c)[0], ends(c)[1]))


OLD_MATCH_LEVEL = "match"  # 0.1.0's Match Level, which matched levels as Subtract does


def replace_old_match_levels(nodes: list, connections: list) -> tuple[list, list]:
    """Saved nodes and (src, src_output, dst, dst_input) connections, with 0.1.0's Match Levels made into Subtracts
    that give the same audio. Such a Match Level found the gain that leaves the least of its audio when subtracted
    from its reference: the minus of a Subtract that doesn't align it, whose subtracted output is that audio with
    that gain. So the reference goes on the Subtract's audio input, the audio on its first minus, and the wires
    from the output move to that minus's output, or go if nothing feeds the audio and that output doesn't exist.

    Nothing is checked here: what isn't valid stays as it is, for the reader to reject."""
    def is_old(entry) -> bool:
        return isinstance(entry, dict) and entry.get("type") == OLD_MATCH_LEVEL and isinstance(entry.get("id"), int)

    old = {entry["id"] for entry in nodes if is_old(entry)}
    if not old:
        return nodes, connections
    nodes = [dict(entry, type="subtract", values={"align": "off"}) if is_old(entry) else entry for entry in nodes]
    fed = {dst for _, _, dst, dst_input in connections if dst in old and dst_input == 1}
    moved = [[src, 1, dst, dst_input] if src in old and src_output == 0 else [src, src_output, dst, dst_input]
             for src, src_output, dst, dst_input in connections]
    return nodes, [c for c in moved if c[0] not in old or c[0] in fed]


def parse_outputs(data) -> list[tuple[str, str]]:
    """Dynamic outputs as saved: a list of [key, label] pairs. Raises ValueError if they aren't."""
    if not isinstance(data, list) or not all(
        isinstance(pair, list) and len(pair) == 2 and all(isinstance(s, str) for s in pair) for pair in data
    ):
        raise ValueError("invalid outputs")
    return [(key, label) for key, label in data]

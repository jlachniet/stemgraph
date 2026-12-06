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


def parse_outputs(data) -> list[tuple[str, str]]:
    """Dynamic outputs as saved: a list of [key, label] pairs. Raises ValueError if they aren't."""
    if not isinstance(data, list) or not all(
        isinstance(pair, list) and len(pair) == 2 and all(isinstance(s, str) for s in pair) for pair in data
    ):
        raise ValueError("invalid outputs")
    return [(key, label) for key, label in data]

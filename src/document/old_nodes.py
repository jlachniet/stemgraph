"""Reading the nodes of 0.1.0's saved graphs that later versions replaced: its Align, Subtract and Match Level, which
are read as Match Stems to Mix nodes that give the same audio. No Qt.

Each works on saved nodes (dicts) and (src, src_output, dst, dst_input) connections, as project files and clipboard
data hold them. Nothing is checked here: what isn't valid stays as it is, for the reader to reject.
"""

from document.field_values import ALIGNED, AUTO, AUTO_HIDES, DRIFT, OFF

# 0.1.0 didn't look for cuts, so its Aligns and Subtracts are read with Find cuts unchecked: the same audio, and the
# same recipes (see building/stem_recipes.py), so that MVSEP results made from them are still found.

# 0.1.0's Auto alignment always aligned. Today's Auto skips a stem known to be aligned, which changes the audio, so
# an old Auto is read as the choice it stood for: the same audio, and the same recipe, so that MVSEP results made
# from it are still found (see building/stem_recipes.py).
OLD_AUTO_ALIGNMENT = DRIFT


def replace_old_nodes(nodes: list, connections: list) -> tuple[list, list]:
    """Saved nodes and connections, with 0.1.0's Aligns, Subtracts and Match Levels made into Match Stems to Mix
    nodes."""
    nodes, connections = _replace_match_levels(nodes, connections)
    nodes = [_from_subtract(entry) if _is(entry, "subtract") else entry for entry in nodes]
    return _replace_aligns(nodes, connections)


def _is(entry, type_key: str) -> bool:
    return isinstance(entry, dict) and entry.get("type") == type_key and isinstance(entry.get("id"), int)


def _values(entry: dict) -> dict:
    values = entry.get("values", {})
    return dict(values) if isinstance(values, dict) else values


def _replace_match_levels(nodes: list, connections: list) -> tuple[list, list]:
    """0.1.0's Match Level found the gain that leaves the least of its audio when subtracted from its reference: the
    stem of a Match Stems to Mix node that takes it as already aligned, whose stem output is that audio with that
    gain. So the reference goes on the mix input and the audio on the first stem, as they were, and the wires from
    the output move to that stem's output, or go if nothing feeds the audio and that output doesn't exist."""
    old = {entry["id"] for entry in nodes if _is(entry, "match")}
    if not old:
        return nodes, connections
    nodes = [dict(entry, type="match_stems", values={"alignment": ALIGNED}) if _is(entry, "match") else entry
             for entry in nodes]
    fed = {dst for _, _, dst, dst_input in connections if dst in old and dst_input == 1}
    moved = [[src, 1, dst, dst_input] if src in old and src_output == 0 else [src, src_output, dst, dst_input]
             for src, src_output, dst, dst_input in connections]
    return nodes, [c for c in moved if c[0] not in old or c[0] in fed]


def _from_subtract(entry: dict) -> dict:
    """A Subtract's ports are a Match Stems to Mix node's: the audio its mix, the minuses its stems. Not aligning
    first is taking them as already aligned."""
    values = _values(entry)
    if isinstance(values, dict):
        if values.pop("align", "") == OFF:
            values["alignment"] = ALIGNED
        else:
            _resolve_auto(values)
            values["cuts"] = OFF
    return dict(entry, type="match_stems", values=values)


def _replace_aligns(nodes: list, connections: list) -> tuple[list, list]:
    """An Align's ports are a Match Stems to Mix node's, the reference its mix, but its outputs come after the
    residual: wires from them move down one. An Align also had an output beside its empty input, with nothing
    coming out of it; wires from it go. Its Match level was unchecked by default."""
    old = {entry["id"] for entry in nodes if _is(entry, "align")}
    if not old:
        return nodes, connections
    nodes = [_from_align(entry) if _is(entry, "align") else entry for entry in nodes]
    stems = {node_id: sum(1 for _, _, dst, dst_input in connections if dst == node_id and dst_input >= 1)
             for node_id in old}
    kept = [c for c in connections if c[0] not in old or c[1] < stems[c[0]]]
    return nodes, [[src, src_output + 1 if src in old else src_output, dst, dst_input]
                   for src, src_output, dst, dst_input in kept]


def _from_align(entry: dict) -> dict:
    values = _values(entry)
    if isinstance(values, dict):
        _resolve_auto(values)
        values["cuts"] = OFF
        values["match"] = "" if values.pop("match_level", "") == "on" else OFF
    return dict(entry, type="match_stems", values=values)


def _resolve_auto(values: dict) -> None:
    """Make an old Auto alignment the choice it stood for, with the default settings it used."""
    if values.get("alignment", AUTO) == AUTO:
        values["alignment"] = OLD_AUTO_ALIGNMENT
        for hidden in AUTO_HIDES["alignment"]:
            values.pop(hidden, None)

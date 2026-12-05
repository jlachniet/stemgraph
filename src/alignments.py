"""Alignments found by builds, kept in the project file so that a build doesn't search for one again. No Qt.

Only what an alignment found is kept, never the aligned audio: the speed, lag and polarity that take the source to
the reference, which the build applies again in a moment (see build._align). An alignment is found by its key: a
hash of everything that decides it (see build.alignment_key), so it's used again whatever node asks for it.

The project keeps, for each Align or Subtract input, the alignment its latest build used.
"""

import math
import re
from dataclasses import dataclass

KEY = re.compile(r"[0-9a-f]{64}")
SLOT = re.compile(r"([1-9][0-9]*)/([0-9]+)")  # "<node id>/<input>", as project files write them


@dataclass(frozen=True)
class Alignment:
    """What an alignment search found: play the source at `speed` about its pivot (1 without drift correction),
    then move it `lag` frames later, at the project's rate. `sign` is −1 if it's then in opposite polarity to the
    reference, 0 if the two have nothing in common. `sure` is False if a fast drift search wasn't confident."""

    speed: float
    lag: float
    sign: int
    sure: bool = True

    def to_json(self) -> dict:
        return {"speed": self.speed, "lag": self.lag, "sign": self.sign, "sure": self.sure}

    @classmethod
    def from_json(cls, data) -> "Alignment":
        """Raises ValueError if `data` isn't a valid alignment, whatever it holds."""
        if not isinstance(data, dict):
            raise ValueError("invalid alignment")
        speed, lag, sign, sure = (data.get(name) for name in ("speed", "lag", "sign", "sure"))
        if not all(_finite(value) for value in (speed, lag)) or speed <= 0:
            raise ValueError("invalid alignment")
        if sign not in (-1, 0, 1) or isinstance(sign, bool) or not isinstance(sure, bool):
            raise ValueError("invalid alignment")
        return cls(float(speed), float(lag), sign, sure)


def _finite(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


class AlignmentCache:
    """The open project's alignments: by key, and which each node input's latest build used (see `retained`).

    A build adds to it from its own thread, while the window waits for the build to end.
    """

    def __init__(self, entries: dict[str, Alignment] | None = None,
                 latest: dict[tuple[int, int], str] | None = None) -> None:
        self.entries: dict[str, Alignment] = dict(entries or {})
        self.latest: dict[tuple[int, int], str] = dict(latest or {})  # (node id, input) -> key
        self.dirty = False  # changed since the project was saved

    def get(self, key: str) -> Alignment | None:
        return self.entries.get(key)

    def use(self, node_id: int, index: int, key: str, alignment: Alignment) -> None:
        """Record that a build aligned the audio on a node's input `index` by this alignment, so saving keeps it."""
        if self.entries.get(key) != alignment:
            self.entries[key] = alignment
            self.dirty = True
        if self.latest.get((node_id, index)) != key:
            self.latest[(node_id, index)] = key
            self.dirty = True

    def retained(self, node_ids) -> "AlignmentCache":
        """What saving a project with these nodes keeps: the alignment each of their inputs used last."""
        node_ids = set(node_ids)
        latest = {slot: key for slot, key in self.latest.items() if slot[0] in node_ids and key in self.entries}
        return AlignmentCache({key: self.entries[key] for key in sorted(set(latest.values()))}, latest)

    def saved(self, kept: "AlignmentCache") -> None:
        """The project was saved, keeping `kept` (see `retained`)."""
        self.entries = dict(kept.entries)
        self.latest = dict(kept.latest)
        self.dirty = False

    def to_json(self) -> dict:
        return {
            "entries": {key: alignment.to_json() for key, alignment in sorted(self.entries.items())},
            "latest": {f"{node_id}/{index}": key for (node_id, index), key in sorted(self.latest.items())},
        }

    @classmethod
    def from_json(cls, data) -> "AlignmentCache":
        """Raises ValueError if `data` isn't a valid list of alignments. Latest entries naming an alignment that
        isn't there are left out."""
        if not isinstance(data, dict):
            raise ValueError("invalid alignments")
        entries, latest = data.get("entries", {}), data.get("latest", {})
        if not isinstance(entries, dict) or not isinstance(latest, dict):
            raise ValueError("invalid alignments")
        found = {}
        for key, entry in entries.items():
            if not KEY.fullmatch(key):
                raise ValueError("invalid alignments")
            found[key] = Alignment.from_json(entry)
        used = {}
        for slot, key in latest.items():
            match = SLOT.fullmatch(slot)
            if not match or not isinstance(key, str):
                raise ValueError("invalid alignments")
            if key in found:
                used[(int(match[1]), int(match[2]))] = key
        return cls(found, used)

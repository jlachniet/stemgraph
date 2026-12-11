"""Alignments found by builds, kept on this computer so that a build doesn't search for one again. No Qt.

Only what an alignment found is kept, never the aligned audio: the speed, lag and polarity that take the source to
the reference, which the build applies again in a moment (see building/actions/align.py). An alignment is found
by its key: a hash of everything that decides it (see recipes.alignment_key), so it's used again whatever node
asks for it.

They're kept in one file in stemgraph's data folder, whichever project found them, up to MAX_ENTRIES of them: past
that, those used longest ago are forgotten, and searched for again if they're needed.
"""

import json
import math
import os
import re
import threading
import time
from dataclasses import dataclass

KEY = re.compile(r"[0-9a-f]{64}")
MAX_ENTRIES = 20_000  # about 2 MB


@dataclass(frozen=True)
class Cut:
    """Where a search with Find cuts on moved the rest of the source: from output frame `position` on, it's moved
    `lag` frames later instead (see alignment/cuts/stitch.py)."""

    position: int
    lag: float


@dataclass(frozen=True)
class Alignment:
    """What an alignment search found: play the source at `speed` about its pivot (1 without drift correction),
    then move it `lag` frames later, at the project's rate, up to its first cut, and by each cut's lag after it.
    `sign` is −1 if it's then in opposite polarity to the reference, 0 if the two have nothing in common. `sure` is
    False if a fast drift search wasn't confident. 0.1.0 saved no cuts: it never looked for them."""

    speed: float
    lag: float
    sign: int
    sure: bool = True
    cuts: tuple[Cut, ...] = ()

    def to_json(self) -> dict:
        cuts = [[cut.position, cut.lag] for cut in self.cuts]
        return {"speed": self.speed, "lag": self.lag, "sign": self.sign, "sure": self.sure, "cuts": cuts}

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
        return cls(float(speed), float(lag), sign, sure, _cuts(data.get("cuts", [])))


def _cuts(data) -> tuple[Cut, ...]:
    """Saved cuts, which must be in order. Raises ValueError if they aren't valid."""
    if not isinstance(data, list):
        raise ValueError("invalid cuts")
    cuts = []
    for entry in data:
        if not isinstance(entry, list) or len(entry) != 2 or not _finite(entry[1]):
            raise ValueError("invalid cut")
        position = entry[0]
        if not isinstance(position, int) or isinstance(position, bool) or position <= 0:
            raise ValueError("invalid cut")
        if cuts and position <= cuts[-1].position:
            raise ValueError("cuts out of order")
        cuts.append(Cut(position, float(entry[1])))
    return tuple(cuts)


def _finite(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


class AlignmentStore:
    """The alignments builds found, by key, each with when it was last used. Kept in the JSON file `path`, or only
    in memory if None.

    A build adds to it from its own thread. Saving merges with what the file holds by then, so two stemgraph
    windows each keep what the other found.
    """

    def __init__(self, path: str | None = None, limit: int = MAX_ENTRIES) -> None:
        self.path = path
        self.limit = limit
        self._lock = threading.Lock()
        self._entries: dict[str, tuple[Alignment, float]] = self._read()  # key -> (alignment, when last used)
        self._dirty = False

    def _read(self) -> dict[str, tuple[Alignment, float]]:
        """What the file holds. Entries that aren't valid are left out, and an unreadable file holds nothing:
        alignments can always be searched for again."""
        if self.path is None:
            return {}
        try:
            with open(self.path, encoding="utf-8") as file:
                data = json.load(file)
        except (OSError, ValueError):
            return {}
        entries = {}
        for key, entry in (data.items() if isinstance(data, dict) else ()):
            try:
                if not KEY.fullmatch(key) or not isinstance(entry, dict) or not _finite(entry.get("used")):
                    raise ValueError("invalid alignment")
                entries[key] = (Alignment.from_json(entry), float(entry["used"]))
            except ValueError:
                continue
        return entries

    def count(self) -> int:
        """How many alignments it holds."""
        with self._lock:
            return len(self._entries)

    def get(self, key: str) -> Alignment | None:
        with self._lock:
            found = self._entries.get(key)
        return found[0] if found else None

    def use(self, key: str, alignment: Alignment) -> None:
        """Record that a build aligned audio by this alignment, found under `key`."""
        with self._lock:
            self._entries[key] = (alignment, time.time())
            self._dirty = True

    def save(self) -> None:
        """Write what's changed to the file, merged with what it holds by now. Raises OSError if it can't be
        written."""
        if self.path is None:
            return
        with self._lock:
            if not self._dirty:
                return
            merged = self._read()
            for key, (alignment, used) in self._entries.items():
                if key not in merged or merged[key][1] <= used:
                    merged[key] = (alignment, used)
            kept = sorted(merged.items(), key=lambda item: item[1][1], reverse=True)[:self.limit]
            self._entries = dict(kept)
            data = {key: {**alignment.to_json(), "used": used} for key, (alignment, used) in sorted(kept)}
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            temp = self.path + ".tmp"
            with open(temp, "w", encoding="utf-8") as file:
                json.dump(data, file, separators=(",", ":"))
            os.replace(temp, self.path)
            self._dirty = False

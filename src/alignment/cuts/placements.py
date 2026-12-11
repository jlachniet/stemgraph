"""The stem placed at each offset the search tries, kept so that it's moved once however often it's looked at."""

import math
from collections.abc import Callable

import numpy as np

from alignment.lag.search import shift


class Placements:
    """y moved δ frames later, for any δ: an ideal band-limited delay of its fraction (see lag.search.shift), and
    a whole number of frames that `frames` counts in."""

    def __init__(self, y: np.ndarray, cancelled: Callable[[], bool] | None) -> None:
        self.y = y
        self.cancelled = cancelled
        self._moved: dict[float, np.ndarray] = {}

    def _fraction(self, fraction: float) -> np.ndarray:
        if fraction not in self._moved:
            self._moved[fraction] = self.y if fraction == 0 else shift(self.y, fraction, self.cancelled)
        return self._moved[fraction]

    def frames(self, offset: float, low: int, high: int) -> np.ndarray:
        """y moved `offset` frames later, at the mix's frames low … high − 1 (silence outside y)."""
        whole = math.floor(offset)
        moved = self._fraction(offset - whole)
        out = np.zeros((max(high - low, 0), self.y.shape[1]))
        first, last = max(low - whole, 0), min(high - whole, len(moved))
        if first < last:
            out[first + whole - low:last + whole - low] = moved[first:last]
        return out

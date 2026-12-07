"""What Match Dynamics measures of audio to tell how it was limited and clipped. No Qt.

Each measure is of peaks near a ceiling, in the loud sections of a song, so that its quiet parts don't water it
down: how often the peaks reach the ceiling (how hard it was limited), and how long a peak that reaches it spends
there (clipping flattens peaks; a limiter turns down the audio around them instead). They're measured on levels (see
limiter.levels_db): one per frame, or one per block of frames at a rate to match.
"""

import numpy as np

CEILING_WINDOW = 0.01  # in seconds: the ceiling is found among the peaks of windows this long
CEILING_TOP = 0.01  # the share of those windows, loudest first, whose median peak is the ceiling
SECTION = 3.0  # in seconds: the pieces a song is split into to find its loud sections
WINDOW = 0.05  # in seconds: the windows whose peaks are counted
ACTIVE_DB = 1.0  # a window whose peak comes within this of the ceiling is one the limiter was working on
WIDTH_DB = 0.5  # the samples of a peak within this of the ceiling count toward its width


def _windows(levels: np.ndarray, width: int) -> np.ndarray:
    """Per-frame `levels` cut into whole windows of `width` frames: (windows, width)."""
    whole = len(levels) // width * width
    return levels[:whole].reshape(-1, width)


def ceiling_db(levels: np.ndarray, rate: float) -> float | None:
    """The level, in dB, that the peaks pile up under: the median of the loudest of the 10 ms windows' peaks. Most
    limited audio has many peaks right at it; a few loud strays, or the overshoots lossy encoding adds, don't move a
    median. None if it's silent or too short."""
    windows = _windows(levels, max(1, round(CEILING_WINDOW * rate)))
    if not len(windows):
        return None
    peaks = np.sort(windows.max(axis=1))[::-1]
    top = peaks[:max(1, round(len(peaks) * CEILING_TOP))]
    level = float(np.median(top))
    return level if level > 20 * np.log10(1e-6) else None


def loud_sections(y: np.ndarray, rate: int) -> list[tuple[int, int]]:
    """The (start, stop) frames of y's loud sections: the 3-second pieces whose RMS is at least the RMS of all the
    pieces'. A song shorter than a piece is one section."""
    size = round(SECTION * rate)
    if len(y) <= size:
        return [(0, len(y))]
    starts = range(0, len(y) - size + 1, size)
    power = np.array([np.mean(y[start:start + size] ** 2) for start in starts])
    return [(start, start + size) for start, p in zip(starts, power, strict=True) if p >= power.mean()]


def _in_sections(levels: np.ndarray, sections: list[tuple[int, int]], rate: float) -> np.ndarray:
    """The levels in the sections, as (windows, levels per window): whole windows only."""
    width = max(1, round(WINDOW * rate))
    parts = [_windows(levels[start:stop], width) for start, stop in sections]
    return np.concatenate(parts) if parts else np.zeros((0, width))


def activity(levels: np.ndarray, ceiling: float, sections: list[tuple[int, int]], rate: float) -> float:
    """The share of the 50 ms windows in the sections whose peak comes within ACTIVE_DB of `ceiling` (in dB)."""
    windows = _in_sections(levels, sections, rate)
    return float(np.mean(windows.max(axis=1) >= ceiling - ACTIVE_DB)) if len(windows) else 0.0


def peak_width(levels: np.ndarray, ceiling: float, sections: list[tuple[int, int]], rate: float) -> float:
    """How many levels, on average, the 50 ms windows in the sections that come within WIDTH_DB of `ceiling` (in dB)
    have that close to it. 0 if none come that close."""
    windows = _in_sections(levels, sections, rate)
    near = windows >= ceiling - WIDTH_DB
    counts = near.sum(axis=1)
    reached = counts > 0
    return float(counts[reached].mean()) if reached.any() else 0.0


def rms_db(y: np.ndarray, sections: list[tuple[int, int]]) -> float:
    """The RMS level of y's sections, in dB, over both channels."""
    power = sum(float(np.sum(y[start:stop] ** 2)) for start, stop in sections)
    frames = sum(stop - start for start, stop in sections) * y.shape[1]
    return 10 * np.log10(max(power / max(frames, 1), 1e-24))

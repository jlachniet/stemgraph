"""Matching the limiting and clipping of audio to a reference's, from how its peaks behave: the two needn't be
aligned, or even the same song. No Qt.

The audio goes through a limiter.Chain whose settings are searched for until the result's peaks behave like the
reference's (see stats): its ceiling is the reference's, its drive makes the limiter work as often, and its
headroom splits the work between the limiter and the clipper so that peaks are as flat. The search tries settings on
an excerpt of the audio's loud sections, working out only the levels each would give, then runs the chain it
settles on over the whole of the audio. Both are measured, and the settings tried, on the loudest of every BLOCK
frames, which is all the measures look at and makes each try that many times quicker.
"""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from dsp.audio import Cancelled
from dsp.dynamics import stats
from dsp.dynamics.limiter import Chain, levels_db, output_levels, run

MAX_DRIVE = 24.0  # in dB, past the drive at which the audio's peaks first reach the ceiling
MAX_HEADROOM = 12.0  # in dB
ROUNDS = 3  # the drive and the headroom are each searched for this often, in turn
STEPS = 12  # halvings of the range each search narrows down
EXCERPT_SECTIONS = 20  # loud sections the excerpt is made of, at most
LEAD_IN = 0.5  # in seconds, before each, so the limiter has settled by the start of the section
BLOCK = 8  # frames


@dataclass(frozen=True)
class DynamicsReport:
    drive_db: float  # how much the audio was turned up going into the limiter
    ceiling_db: float  # the level nothing comes out above
    limit_db: float  # the most the limiter turned it down
    clip_db: float  # the most the clipper took off a peak
    loudness_db: float  # how much louder the audio's loud sections came out
    limited: bool  # whether it was limited at all; if not, it was only brought to the reference's peak level


@dataclass(frozen=True)
class _Target:
    ceiling_db: float
    activity: float
    width: float


def match_dynamics(x: np.ndarray, reference: np.ndarray, rate: int,
                   cancelled: Callable[[], bool] | None = None) -> tuple[np.ndarray, DynamicsReport | None]:
    """(frames, 2) audio `x` driven, limited and clipped so that its peaks behave like `reference`'s, and what was
    done. If either is silent, `x` itself and None. Raises Cancelled if `cancelled` returns True while it runs."""
    reference_levels, levels = _blocks(levels_db(reference)), _blocks(levels_db(x))
    block_rate = rate / BLOCK
    ceiling = stats.ceiling_db(reference_levels, block_rate)
    own = stats.ceiling_db(levels, block_rate)
    if ceiling is None or own is None:
        return x, None
    sections = _in_blocks(stats.loud_sections(reference, rate))
    target = _Target(ceiling, stats.activity(reference_levels, ceiling, sections, block_rate),
                     stats.peak_width(reference_levels, ceiling, sections, block_rate))
    loud = stats.loud_sections(x, rate)
    excerpt, cores = _excerpt(levels, _in_blocks(loud), block_rate)
    chain = _fit(excerpt, cores, target, ceiling - own, block_rate, cancelled)
    y = run(x, chain, rate)
    return y, _report(x, y, levels, chain, ceiling - own, loud)


def _blocks(levels: np.ndarray) -> np.ndarray:
    """The loudest of each BLOCK of `levels`, the last block perhaps shorter."""
    padded = np.pad(levels, (0, -len(levels) % BLOCK), constant_values=-np.inf)
    return padded.reshape(-1, BLOCK).max(axis=1)


def _in_blocks(sections: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Sections in frames, in blocks."""
    return [(start // BLOCK, -(-stop // BLOCK)) for start, stop in sections]


def _excerpt(levels: np.ndarray, sections: list[tuple[int, int]],
             rate: float) -> tuple[np.ndarray, list[tuple[int, int]]]:
    """The levels of up to EXCERPT_SECTIONS of the sections, spread over the song, each with LEAD_IN before it,
    joined; and where each section is in the excerpt, without its lead-in."""
    if len(sections) > EXCERPT_SECTIONS:
        picks = np.linspace(0, len(sections) - 1, EXCERPT_SECTIONS).round().astype(int)
        sections = [sections[i] for i in picks]
    lead = round(LEAD_IN * rate)
    parts, cores, offset = [], [], 0
    for start, stop in sections:
        first = max(start - lead, 0)
        parts.append(levels[first:stop])
        cores.append((offset + start - first, offset + stop - first))
        offset += stop - first
    return np.concatenate(parts), cores


def _fit(levels: np.ndarray, cores: list[tuple[int, int]], target: _Target, base: float, rate: float,
         cancelled: Callable[[], bool] | None) -> Chain:
    """The chain whose result on audio with these levels has, in `cores`, the target's activity and peak width.
    `base` is the drive at which its peaks reach the ceiling."""
    def measured(drive: float, headroom: float, measure: Callable) -> float:
        if cancelled and cancelled():
            raise Cancelled
        out = output_levels(levels, Chain(drive, target.ceiling_db, headroom), rate)
        return measure(out, target.ceiling_db, cores, rate)

    if measured(base, 0.0, stats.activity) >= target.activity:
        return Chain(base, target.ceiling_db, 0.0)
    drive, headroom = base, 0.0
    for _ in range(ROUNDS):
        drive = _search(lambda d, h=headroom: measured(d, h, stats.activity), target.activity, base,
                        base + MAX_DRIVE)
        headroom = _search(lambda h, d=drive: measured(d, h, stats.peak_width), target.width, 0.0, MAX_HEADROOM)
    return Chain(drive, target.ceiling_db, headroom)


def _search(measure: Callable[[float], float], goal: float, low: float, high: float) -> float:
    """The setting between low and high at which `measure`, which grows with it, reaches `goal`, by bisection."""
    for _ in range(STEPS):
        middle = (low + high) / 2
        if measure(middle) < goal:
            low = middle
        else:
            high = middle
    return (low + high) / 2


def _report(x: np.ndarray, y: np.ndarray, levels: np.ndarray, chain: Chain, base: float,
            loud: list[tuple[int, int]]) -> DynamicsReport:
    loudest = float(levels.max()) + chain.drive_db
    limit = max(loudest - chain.ceiling_db - chain.headroom_db, 0.0)
    clip = min(max(loudest - chain.ceiling_db, 0.0), chain.headroom_db)
    loudness = stats.rms_db(y, loud) - stats.rms_db(x, loud)
    return DynamicsReport(chain.drive_db, chain.ceiling_db, limit, clip, loudness, chain.drive_db > base)

"""Checking a cut against the sound of the piece it moves (see keeps): whether that piece's residual gets quieter
by enough, and by more than fake cuts manage by chance."""

import math
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from alignment.cuts.limits import CLEAR_DB, MIN_GAIN_DB, NULL_LONGEST, NULLS, TRADE_DB
from alignment.lag.search import best_lag, shift
from dsp.resampler import fast_length

TINY = 1e-300  # the least residual energy counted, so that a perfect fit gains a finite amount
FRAME = 4096  # frames per spectrum of band_levels
BATCH = 64  # spectra band_levels takes at once
LOWEST_BIN = 4  # band_levels' lowest band starts at this bin: below it, a band holds too few bins to be measured
SUBSAMPLE_REACH = 2  # frames either side of the best whole lag that refine looks between for a better one
SOUNDING = 0.01  # a spectrum frame where the piece has less than this share of its mean power has nothing to hear
QUIET = 1e-6  # a band this much quieter than the whole residual is near silent: its changes don't count


@dataclass(frozen=True)
class Span:
    """A piece of the stem: its frames start … end − 1, moved `offset` frames later."""

    start: int
    end: int
    offset: float


def refine(y: np.ndarray, b: np.ndarray, start: int, end: int, offset: float, reach: int, phat: bool,
           subsample: bool, sign: int, cancelled: Callable[[], bool] | None) -> float | None:
    """The offset within `reach` frames of `offset` at which y's frames start … end − 1 best line up with b:
    find_offset's search (whole or sub-sample, GCC-PHAT or not) over that stretch of the mix, the whole lag first
    and then, if `subsample`, the lag between whole ones within SUBSAMPLE_REACH of it, which is far quicker than a
    search between every pair of whole lags in reach. None if the best match there is in the other polarity to
    `sign`, or there's none, or it's at the edge of the range: then the best is beyond it, and what's at the edge
    is no answer."""
    segment = y[start:end]
    if not len(segment):
        return None
    at, value, inside = _best_near(segment, b, start + offset, reach, phat, False, cancelled)
    if subsample and value * sign > 0 and inside:
        at, value, _ = _best_near(segment, b, at, SUBSAMPLE_REACH, phat, True, cancelled)
    return at - start if value * sign > 0 and inside else None


def _best_near(segment: np.ndarray, b: np.ndarray, centre: float, reach: int, phat: bool, subsample: bool,
               cancelled: Callable[[], bool] | None) -> tuple[float, float, bool]:
    """(at, r, inside): the frame of b at which segment's first frame best lines up with it within `reach` frames
    of `centre`, the correlation there, and whether that's short of the ends of the range. The stretch of b
    searched is padded to a length whose transform is quick, with silence past b's ends."""
    low = math.floor(centre) - reach
    width = fast_length(2 * len(segment) + 2 * reach + 1) - len(segment) + 1
    piece = np.zeros((width, b.shape[1]))
    first, last = max(low, 0), min(low + width, len(b))
    if first < last:
        piece[first - low:last - low] = b[first:last]
    lags = (math.ceil(centre - reach) - low, math.floor(centre + reach) - low)
    lag, value = best_lag(segment, piece, phat, cancelled, subsample, lags)
    return low + lag, value, lags[0] + 1 <= lag <= lags[1] - 1


def _residual(segment: np.ndarray, b: np.ndarray, at: float, places: list[tuple[int, int]],
              sign: int) -> tuple[np.ndarray, np.ndarray]:
    """(residual, placed): b's frames in `places`, end to end, less `segment` placed with its first frame at `at`,
    at its least-squares gain over them in the polarity `sign` (0 in the other); and the segment so placed."""
    whole = math.floor(at)
    moved = segment if at == whole else shift(segment, at - whole)
    mix, under = [], []
    for low, high in places:
        part = np.zeros((high - low, b.shape[1]))
        first, last = max(low, whole), min(high, whole + len(moved))
        if first < last:
            part[first - low:last - low] = moved[first - whole:last - whole]
        mix.append(b[low:high])
        under.append(part)
    mix, under = np.concatenate(mix), np.concatenate(under)
    dot, energy = float(np.sum(under * mix)), float(np.sum(under * under))
    return (mix - (dot / energy) * under if dot * sign > 0 and energy > 0 else mix), under


def _starts(frames: int) -> np.ndarray:
    """Where band_levels' spectrum frames start, in audio of `frames` frames."""
    return np.arange(0, max(frames, FRAME) + FRAME // 2 - FRAME + 1, FRAME // 2)


def _sounding(frames: int, *placed: np.ndarray) -> np.ndarray:
    """Which of band_levels' spectrum frames hold some of the piece, at any of its placements: at least SOUNDING of
    the mean power of those that hold any."""
    power = np.zeros(frames + FRAME)
    for under in placed:
        power[:frames] = np.maximum(power[:frames], np.sum(under * under, axis=1))
    sums = np.concatenate(([0.0], np.cumsum(power)))
    starts = _starts(frames)
    energy = sums[np.minimum(starts + FRAME, len(power))] - sums[starts]
    some = energy > 0
    return energy > SOUNDING * float(np.mean(energy[some])) if some.any() else np.ones(len(starts), dtype=bool)


def band_levels(x: np.ndarray, keep: np.ndarray | None = None) -> np.ndarray:
    """x's power in third-octave bands (IEC 61260's spacing, as a ratio of the rate, from about 40 Hz at 44.1 kHz
    up), summed over Hann-windowed frames of FRAME frames, those `keep` marks if given, and over channels."""
    padded = np.concatenate((x, np.zeros((max(FRAME - len(x), 0) + FRAME // 2, x.shape[1]))))
    starts = _starts(len(x)) if keep is None else _starts(len(x))[keep]
    window = np.hanning(FRAME)[None, :, None]
    power = np.zeros(FRAME // 2 + 1)
    for first in range(0, len(starts), BATCH):
        frames = np.stack([padded[start:start + FRAME] for start in starts[first:first + BATCH]])
        power += (np.abs(np.fft.rfft(frames * window, axis=1)) ** 2).sum(axis=(0, 2))
    edges = np.unique(np.round(LOWEST_BIN * 2.0 ** (np.arange(0, 64) / 3)).astype(int))
    edges = np.append(edges[edges < len(power)], len(power))
    return np.add.reduceat(power, edges[:-1])


@dataclass(frozen=True)
class Gain:
    """How much quieter, in dB, a piece's residual gets: in the band where it's heard most (see gain), and in all."""

    heard: float
    total: float


def gain(y: np.ndarray, b: np.ndarray, span: Span, offset: float, sign: int, dropped: int = 0) -> Gain:
    """How much quieter the residual where y's span lands is with it moved `offset` frames later than with it at
    its own offset, and without the `dropped` frames of y before it, which a move earlier leaves out to keep the
    pieces in order: a piece that fits better further back can cost more than it gains. Measured over the frames
    either placement covers where the piece has sound, and nowhere else, so that neither a long jump nor the
    piece's own silences weigh the mix between against it.

    `heard` is the gain in the third-octave band where it's greatest: a change is heard once any band's level
    changes enough (the excitation-pattern model of loudness discrimination), and a quiet stem's piece out of place
    is heard in the bands where it's loud, however little it adds to the mix's total power. It's -inf if any band
    gets TRADE_DB louder: that's a trade between bands, not a better fit, as where a master's filters delay some
    frequencies more than others, so that no one offset fits them all."""
    segment, first = y[span.start:span.end], span.start - dropped
    if not len(segment):
        return Gain(-math.inf, 0.0)  # nothing to hear
    places = sorted([(math.floor(first + span.offset), math.ceil(span.end + span.offset) + 1),
                     (math.floor(span.start + offset), math.ceil(span.end + offset) + 1)])
    if places[1][0] <= places[0][1]:
        places = [(places[0][0], max(places[0][1], places[1][1]))]
    places = [(max(low, 0), min(high, len(b))) for low, high in places if max(low, 0) < min(high, len(b))]
    if not places:
        return Gain(0.0, 0.0)
    old, before = _residual(y[first:span.end], b, first + span.offset, places, sign)
    new, after = _residual(segment, b, span.start + offset, places, sign)
    keep = _sounding(len(old), before, after)
    old, new = band_levels(old, keep), band_levels(new, keep)
    floor = max(float(old.sum()) * QUIET, TINY)
    bands = 10 * np.log10((old + floor) / (new + floor))
    total = 10 * math.log10((float(old.sum()) + floor) / (float(new.sum()) + floor))
    return Gain(float(bands.max()) if bands.min() > -TRADE_DB else -math.inf, total)


def null_length(length: int, rate: int) -> int:
    """How long chance_gain's stretches are for a piece of `length` frames."""
    return 1 << (max(min(length, round(NULL_LONGEST * rate)), 1).bit_length() - 1)


def chance_gain(y: np.ndarray, b: np.ndarray, spans: list[Span], length: int, sign: int, rate: int,
                move: Callable[[int, int, float], float | None]) -> float | None:
    """The most total gain that NULLS fake cuts make (see gain): stretches of `length` frames, at most NULL_LONGEST
    seconds and rounded down to a power of 2 (a shorter stretch gains more by chance, so this only makes it
    stricter), at random places inside the pieces, each moved to move(start, end, its piece's offset), the offset
    that lines it up best as a real cut's piece is, if there's one. None if no piece is long enough. The same
    stretches every time."""
    length = null_length(length, rate)
    fitting = [span for span in spans if span.end - span.start >= length]
    if not fitting or length <= 0:
        return None
    room = np.array([span.end - span.start - length + 1 for span in fitting], dtype=np.float64)
    rng = np.random.default_rng(0)
    gains = []
    for _ in range(NULLS):
        span = fitting[int(rng.choice(len(fitting), p=room / room.sum()))]
        start = span.start + int(rng.integers(0, span.end - span.start - length + 1))
        stretch = Span(start, start + length, span.offset)
        found = move(start, start + length, span.offset)
        if found is not None:
            gains.append(gain(y, b, stretch, found, sign).total)
    return max(gains, default=None)


def keeps(y: np.ndarray, b: np.ndarray, before: Span, moved: Span, chance: Callable[[int], float | None],
          sign: int) -> bool:
    """Whether the cut that moves `moved` from the offset of the piece `before` it to its own is kept: its residual,
    over the moved piece alone, must get at least MIN_GAIN_DB quieter where it's heard (see gain), and quieter in
    all than chance(its length), the total gain of fake cuts on stretches as long (see chance_gain), or by at least
    CLEAR_DB. The two are measured apart because one band is what the ear goes by, but too few numbers to tell a
    real cut from chance."""
    dropped = max(0, min(round(before.offset - moved.offset), moved.start - before.start))
    found = gain(y, b, Span(moved.start, moved.end, before.offset), moved.offset, sign, dropped)
    if found.heard < MIN_GAIN_DB:
        return False
    if found.total >= CLEAR_DB:
        return True
    by_chance = chance(moved.end - moved.start)
    return by_chance is None or found.total > by_chance

"""Fast clock-drift alignment: the speed and lag that line a file up with a reference, found in seconds by estimating
and checking rather than by drift.find_speed_and_offset's exhaustive search (see find_speed_and_offset_fast)."""

import math
from collections.abc import Callable

import numpy as np

from alignment.drift.geometry import MAX_DRIFT, drift_geometry, warped_length
from alignment.fast_drift.envelopes import COARSE, HOP, envelope_search
from alignment.fast_drift.joint import REACH_C, maximise
from alignment.fast_drift.lags import BETAS_B, CONTENDER, LEAST_INLIERS, LEAST_SHARE, REACH_B, same, windowed_lags_twice
from dsp.audio import Cancelled
from dsp.parallel import parallel
from dsp.resampler import fast_length

DOUBT = 0.3           # radians of 3-σ uncertainty at the content's RMS frequency above which the drift isn't trusted
WIDEST = 1.5          # a speed further from 1 than this many times MAX_DRIFT isn't trusted
MARGIN = 0.1          # a contender whose correlation is within this share of the best's makes it ambiguous


def find_speed_and_offset_fast(x: np.ndarray, reference: np.ndarray, phat: bool,
                               cancelled: Callable[[], bool] | None = None) -> tuple[float, float, int, bool]:
    """(speed, lag, sign, confident), as drift.find_speed_and_offset's (speed, lag, sign) about the same pivot, so
    that drift.warp applies them; `confident` is False if the drift couldn't be measured, and then the speed is 1
    and the lag is the best one at speed 1.

    Rather than proving the best speed, this estimates it in stages, each narrowing what the next searches, and
    then maximises the correlation near the estimate, after the multi-stage estimate-and-resample scheme of
    Schmalenstroeer et al. and the correlation maximisation of Wang & Doclo:

    A. Band envelopes of both files, which hardly change within a few milliseconds of drift, are correlated over
       a grid of speeds and every lag, coarsely (partly whitened, so that timing counts more than loudness) and
       then finely. This looks at the song as a whole; its best few peaks, which include repeated sections, go on
       to B and C, which decide between them.
    B. x, played at a candidate's speed by soxr, is cut into windows whose lags against the reference are
       measured near the predicted ones, with partial whitening (Donohue et al.'s PHAT-β). A line through the lags
       that agree, by random sample consensus (RANSAC) over every pair, gives a better speed, measured again at
       that speed if the first was far enough off to smear a window. The line most windows agree on wins; too few
       agreeing windows means the drift can't be measured.
    C. x, played at that speed, is tiled with windows, and the sum of their correlations at lags along a line,
       interpolated between whole lags, is maximised over the line's offset and slope: a scan of a few frames
       around B's line, which steps past the correlation's nearby side peaks, then Newton's method. With
       `phat` each window's cross-spectrum is divided by the sum of all their magnitudes, which where the windows
       line up is find_offset's GCC-PHAT of the whole file; otherwise this is the plain correlation of the warped
       x with the reference that the exhaustive search maximises, taken piecewise. Other lines that many windows
       agree on (repeated sections) are maximised too, and the highest sum wins; one within MARGIN of it means
       it can't be told.
    D. If the uncertainty, as a phase at the content's RMS frequency, is above DOUBT, the drift isn't trusted.
       Otherwise C's speed and lag are the answer as found, even where the drift is tiny: neither is rounded to
       speed 1 or a whole lag.

    Where the drift can't be measured, the speed is 1 and the lag the best at speed 1, from the correlation of x as
    a whole.

    Raises Cancelled if `cancelled` returns True while it runs.
    """
    return estimate(x, reference, phat, cancelled)[:4]


def longest_aligned(frames: int, reference_frames: int) -> int:
    """The longest drift.warp's output can be at a speed and lag find_speed_and_offset_fast finds for x of `frames`
    frames against a reference of `reference_frames`.

    Unlike the exhaustive search's, this isn't guaranteed by construction: it follows from how far each stage can
    move x's first frame from where the last one put it. Stage A's candidates have x overlapping the reference, to
    within the fine search's reach and an envelope frame either side, at a speed within MAX_DRIFT. Stage B, run
    twice, moves each window's lag at most REACH_B, and its line, carried from the windows to x's start at a speed
    within WIDEST·MAX_DRIFT of 1, up to (1 + WIDEST)·MAX_DRIFT·frames more each time. Stage C moves it at most
    REACH_C. The pivot moves x's first frame at most MAX_DRIFT·frames either way. At speed 1, _lag_only's lag
    overlaps the reference and C moves it at most REACH_C."""
    envelope = (COARSE + math.ceil(1.5 * COARSE) + 4) * HOP
    lines = 2 * (REACH_B + (1 + WIDEST) * MAX_DRIFT * frames)
    start = reference_frames + envelope + lines + REACH_C + 2 * MAX_DRIFT * frames
    return warped_length(frames, start, WIDEST * MAX_DRIFT)


def estimate(x, reference, phat, cancelled) -> tuple[float, float, int, bool, str]:
    """find_speed_and_offset_fast's result, and why: which test decided it."""
    if not x.any() or not reference.any():
        return 1.0, 0.0, 0, True, "silent"
    pivot, _, _ = drift_geometry(len(x))
    starts = envelope_search(x, reference, pivot, cancelled)
    if starts is None:  # too short for envelopes: start from speed 1
        lag, value = _lag_only(x, reference, BETAS_B[0], cancelled)
        if value == 0:
            return 1.0, 0.0, 0, True, "nothing in common"
        starts = [(1.0, float(lag))]
    # Repeated sections make other places agree too, but the right one always has the most windows agreeing.
    lines = [line for speed, lag in starts if (line := windowed_lags_twice(x, reference, pivot, speed, lag,
                                                                             cancelled)) is not None]
    if not lines:
        return *_at_speed_one(x, reference, phat, pivot, cancelled), "no windows"
    line = max(lines, key=lambda line: line.inliers)
    if line.inliers < LEAST_INLIERS or line.share < LEAST_SHARE:
        why = f"windows disagree ({line.inliers}, {line.share:.2f})"
        return *_at_speed_one(x, reference, phat, pivot, cancelled), why
    # Lines that many windows agree on, other than the best, come from repeats (a loop, a copied chorus), and the
    # correlation over the whole file, which counts what isn't repeated too, decides between them, as the
    # exhaustive search's would.
    contenders = [line]
    for other in lines + [found.rival for found in lines if found.rival is not None]:
        if other.inliers >= max(LEAST_INLIERS, CONTENDER * line.inliers) and not any(
                same(other, kept) for kept in contenders):
            contenders.append(other)
    joints = [joint for other in contenders
              if (joint := maximise(x, reference, phat, pivot, other.speed, other.lag, True, cancelled)) is not None
              and joint.converged]
    if not joints:
        return *_at_speed_one(x, reference, phat, pivot, cancelled), "no maximum"
    joints.sort(key=lambda joint: joint.score, reverse=True)
    joint = joints[0]
    if len(joints) > 1 and joints[1].score >= (1 - MARGIN) * joint.score and not same(joint, joints[1]):
        why = f"ambiguous ({joints[1].score / joint.score:.3f})"
        return *_at_speed_one(x, reference, phat, pivot, cancelled), why
    if abs(joint.speed - 1) > WIDEST * MAX_DRIFT:
        return *_at_speed_one(x, reference, phat, pivot, cancelled), "out of range"
    doubt = joint.spread * rms_frequency(x)
    if doubt > DOUBT:
        return *_at_speed_one(x, reference, phat, pivot, cancelled), f"uncertain ({doubt:.3f} rad)"
    others = f", next {joints[1].score / joint.score:.3f}" if len(joints) > 1 else ""
    why = f"drift ({doubt:.4f} rad, {line.inliers}, {line.share:.2f}{others})"
    return joint.speed, joint.lag, joint.sign, True, why


def _at_speed_one(x, reference, phat, pivot, cancelled) -> tuple[float, float, int, bool]:
    """(1, the best lag at speed 1 near _lag_only's whole lag, sign, False): the answer when the drift can't be
    measured."""
    lag, value = _lag_only(x, reference, 1.0 if phat else 0.0, cancelled)
    if value == 0:
        return 1.0, 0.0, 0, False
    found = maximise(x, reference, phat, pivot, 1.0, float(lag), False, cancelled)
    if found is None or not found.converged:
        return 1.0, float(lag), 1, False
    return 1.0, found.lag, found.sign, False


def _lag_only(x: np.ndarray, reference: np.ndarray, beta: float, cancelled) -> tuple[int, float]:
    """(lag, correlation there): the whole lag at speed 1 with the largest |correlation| over every lag with any
    overlap, with the summed cross-spectrum G divided by |G|^β, as find_offset's whole-sample search but at a
    fast transform length."""
    frames, reference_frames = len(x), len(reference)
    size = fast_length(frames + reference_frames - 1)
    spectrum = np.zeros(size // 2 + 1, dtype=np.complex128)
    for channel in range(x.shape[1]):
        if cancelled and cancelled():
            raise Cancelled
        b_k, a_k = parallel(lambda column: np.fft.rfft(column, size), (reference[:, channel], x[:, channel]))
        spectrum += b_k * np.conj(a_k)
        del b_k, a_k
    if beta:
        magnitude = np.abs(spectrum)
        scale = np.zeros_like(magnitude)
        np.power(magnitude, -beta, out=scale, where=magnitude > 0)
        spectrum *= scale
    r = np.fft.irfft(spectrum, size)
    values = np.concatenate((r[size - frames + 1:], r[:reference_frames]))
    i = int(np.argmax(np.abs(values)))
    return i - (frames - 1), float(values[i])


def rms_frequency(x: np.ndarray) -> float:
    """x's RMS frequency in radians per frame, from its first differences (|2·sin(ω/2)| ≈ ω)."""
    energy = float(np.einsum("nc,nc->", x, x))
    steps = np.diff(x, axis=0)
    return math.sqrt(float(np.einsum("nc,nc->", steps, steps)) / energy) if energy > 0 else 0.0

"""The aligned stem made from its pieces (see stitch)."""

import numpy as np

from alignment.alignments import Cut


def piece_starts(lag: float, cuts: tuple[Cut, ...]) -> list[int]:
    """The output frame at which each piece's audio starts: 0 for the first; a cut's position for a piece moved
    earlier than the one before (stem audio removed); that many frames later, rounded, for one moved later (silence
    added)."""
    starts, before = [0], lag
    for cut in cuts:
        starts.append(cut.position + max(0, round(cut.lag - before)))
        before = cut.lag
    return starts


def stitch(placed: list[np.ndarray], lag: float, cuts: tuple[Cut, ...], length: int) -> np.ndarray:
    """The stem, `length` frames long, made of `placed[k]`, the whole stem moved by piece k's lag (`lag` for the
    first, then each cut's), from where piece k starts to where the next cut is; silence between a piece and one
    moved later. The pieces meet with a hard switch."""
    channels = placed[0].shape[1]
    out = np.zeros((length, channels))
    starts = piece_starts(lag, cuts)
    ends = [cut.position for cut in cuts] + [length]
    for moved, start, end in zip(placed, starts, ends, strict=True):
        end = min(end, length, len(moved))
        if start < end:
            out[start:end] = moved[start:end]
    return out

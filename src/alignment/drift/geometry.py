"""How far clock drift can go, and the range of frames a warp covers."""

import math

MAX_DRIFT = 1e-3     # the largest speed difference searched: |speed − 1| ≤ 0.1%, 1000 ppm
DRIFT_RATIO = (1000, 1001)  # 1 + MAX_DRIFT = 1001/1000, so that cutoffs like π/(1 + MAX_DRIFT) are worked out exactly
DRIFT_PAD = 256      # frames past the file that a warp's range always covers, at any speed in range
DRIFT_LEVELS = (256, 64, 16, 4)  # decimation factors of the coarse searches, coarsest first
DRIFT_SHORTEST = 4096  # a coarse search needs both files to be at least this many of its frames long
RHO = MAX_DRIFT


def warped_length(frames: int, latest_start: float, drift: float) -> int:
    """The longest `warp`'s output can be for x of `frames` frames whose first frame lands no later than
    `latest_start`, played at a speed within `drift` of 1: x's last frame then lands at most (frames − 1)/(1 − drift)
    frames after its first, and the output runs to there. Two frames more cover rounding."""
    return max(frames, math.ceil(latest_start + (frames - 1) / (1 - drift)) + 2)


def longest_aligned(frames: int, reference_frames: int) -> int:
    """The longest `warp`'s output can be at a speed and lag find_speed_and_offset finds for x of `frames` frames
    against a reference of `reference_frames`.

    The search only takes lags at which the warp's range, which starts −first ≤ (DRIFT_PAD + MAX_DRIFT·pivot)/
    (1 − MAX_DRIFT) + 1 frames before x's (see drift_geometry), overlaps the reference: lag ≤ reference_frames − 1 −
    first. Playing x about its pivot moves its first frame at most MAX_DRIFT·pivot later. With pivot ≤ frames, x's
    first frame lands no later than reference_frames + (DRIFT_PAD + 2·MAX_DRIFT·frames)/(1 − MAX_DRIFT)."""
    start = reference_frames + (DRIFT_PAD + 2 * MAX_DRIFT * frames) / (1 - MAX_DRIFT)
    return warped_length(frames, start, MAX_DRIFT)


def drift_geometry(frames: int) -> tuple[int, int, int]:
    """(pivot, first, count) of the warps of a file of `frames` frames (see Warper): m runs from first to
    first + count − 1, so that t_m covers −DRIFT_PAD … frames − 1 + DRIFT_PAD at every speed within MAX_DRIFT of 1,
    and the pivot is the frame nearest the middle that's a multiple of the decimation factor of every coarse search
    a file this long can take (at most frames/(2·DRIFT_SHORTEST) from the middle)."""
    block = max([factor for factor in DRIFT_LEVELS if frames >= DRIFT_SHORTEST * factor], default=1)
    pivot = block * round((frames - 1) / (2 * block))
    first = math.floor(-(DRIFT_PAD + MAX_DRIFT * pivot) / (1 - MAX_DRIFT))  # t_first ≤ −DRIFT_PAD when slowest
    last = math.ceil((frames - 1 + DRIFT_PAD - MAX_DRIFT * pivot) / (1 - MAX_DRIFT))  # t_last ≥ frames − 1 + DRIFT_PAD
    return pivot, first, last - first + 1

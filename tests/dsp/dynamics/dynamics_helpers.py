"""Helpers the dynamics tests share: audio with drum-like peaks, and its levels as Match Dynamics measures them."""

import numpy as np

from dsp import audio
from dsp.dynamics import limiter, stats

RATE = audio.RATE
HIT = 0.125  # in seconds, between hits


def drums(seconds: float, seed: int = 1, intro: float = 0.0) -> np.ndarray:
    """Seeded stereo noise at RATE, with a decaying hit every HIT seconds over a quieter bed, after `intro` seconds
    of the bed alone at a tenth of its level."""
    rng = np.random.default_rng(seed)
    frames = int(seconds * RATE)
    t = np.arange(frames) / RATE
    envelope = 0.3 + rng.uniform(0.5, 1.0, int(seconds / HIT) + 1)[(t // HIT).astype(int)] * np.exp(-(t % HIT) / 0.03)
    envelope[t < intro] = 0.015
    return rng.normal(0, 0.1, (frames, 2)) * envelope[:, None]


def drive_to(x: np.ndarray, db: float) -> float:
    """The drive that puts x's peak level (see stats.ceiling_db) `db` above 0 dBFS."""
    return db - stats.ceiling_db(limiter.levels_db(x), RATE)

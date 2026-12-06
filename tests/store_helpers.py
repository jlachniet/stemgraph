"""Helpers the tests of the result store share: results, and their stems as MVSEP sends them."""

import os

import numpy as np
import soundfile

from mvsep.store.records import Result
from mvsep.store.store import ResultStore

KEY_A, KEY_B, KEY_C = "a" * 64, "b" * 64, "c" * 64


RATE = 44100


def network_like(peak: float, channels: int = 2, frames: int = 20000, seed: int = 0) -> np.ndarray:
    """Float32 audio with a full mantissa, as an MVSEP model returns, peaking at `peak`."""
    rng = np.random.default_rng(seed)
    x = np.cumsum(rng.standard_normal((frames, channels)), axis=0)
    x = np.sin(x / 7) + rng.standard_normal((frames, channels)) * 1e-4
    return (x / np.max(np.abs(x)) * peak).astype(np.float32)


def float_wav(path, samples: np.ndarray) -> str:
    soundfile.write(str(path), samples, RATE, subtype="FLOAT")
    return str(path)


def make_result(key: str, outputs: dict[str, str], job: str = "job-1") -> Result:
    return Result(key, "40", "BS Roformer", {"add_opt1": "81"}, job, "2026-12-04 12:00:00", outputs)


def download(store: ResultStore, key: str, outputs: dict[str, str], peak: float = 0.5,
             frames: int = 1000) -> Result:
    """A result downloaded into the store, as Downloads._download does (see mvsep/remote/download.py)."""
    folder = store.begin(key)
    for n, output in enumerate(outputs):
        float_wav(os.path.join(folder, f"{output}.wav"), network_like(peak, frames=frames, seed=n))
    made, bad = store.finish_download(folder, make_result(key, outputs))
    assert not bad
    return made

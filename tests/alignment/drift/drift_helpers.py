"""Helpers the drift alignment tests share: a direct warp to check against, and test audio."""

import numpy as np


def direct_warp(x: np.ndarray, epsilon: float, pivot: int, first: int, count: int) -> np.ndarray:
    """w[m] = Σ_k x[k]·sinc(t_m − k), t_m = m + ε(m − p), summed term by term: the definition Warper must match.

    sinc(t − k) is written as (−1)^j·sin(πφ)/(π(j + φ)) with t − k = j + φ, |φ| ≤ ½, which (unlike np.sinc of a large
    argument) keeps full precision."""
    m = np.arange(first, first + count)
    s = epsilon * (m - pivot)
    whole = np.round(s)
    phi = s - whole
    j = (m + whole.astype(int))[:, None] - np.arange(len(x))[None, :]
    with np.errstate(divide="ignore", invalid="ignore"):
        kernel = np.where(j % 2, -1.0, 1.0) * np.sin(np.pi * phi)[:, None] / (np.pi * (j + phi[:, None]))
    kernel[j + phi[:, None] == 0] = 1.0
    return kernel @ x


def smooth_noise(rng, frames: int) -> np.ndarray:
    x = rng.standard_normal((frames + 3, 2))
    return (x[:-3] + x[1:-2] + x[2:-1] + x[3:]) / 4

"""Splitting stereo audio into its center (mid) and sides."""

import math
from collections.abc import Callable

import numpy as np

from dsp.audio import RATE, Cancelled

# Center extraction, with the settings of Paulus & Torcoli (EUSIPCO 2022): 1024-sample sine windows at 48 kHz (see
# split_frame for other rates) at 50% overlap, zero-padded 2×; covariances averaged over 5 frames and the resulting
# gains over 3.
FRAME = 1024
SPLIT_RATE = 48000  # the rate FRAME is for
COVARIANCE_FRAMES = 5
GAIN_FRAMES = 3
SPLIT_BLOCK = 512  # STFT frames of FRAME samples per block, which bounds the memory the spectra take


def split_mid_side(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The classic split: mid (M, M) and side (S, −S), where M = (L + R)/2 and S = (L − R)/2.

    Side is mono, inverted on the right. Mid + side gives back L and R to float64 rounding.
    """
    left, right = x[:, 0], x[:, 1]
    mid = (left + right) / 2
    side = (left - right) / 2
    return np.column_stack((mid, mid)), np.column_stack((side, -side))


def _centered_mean(values: np.ndarray, first: int, total: int, radius: int, start: int, stop: int) -> np.ndarray:
    """Mean over frames f − radius … f + radius, for each frame f in [start, stop), of (…, frames, bins) values.

    `values` holds frames first, first + 1, … of `total`; frames outside 0 … total − 1 don't exist and are left out
    of the mean. The terms are always added in the same order, so a frame's mean doesn't depend on the block.
    """
    wanted = np.arange(start, stop)
    total_values = np.zeros(values.shape[:-2] + (len(wanted), values.shape[-1]))
    counts = np.zeros(len(wanted))
    for offset in range(-radius, radius + 1):
        frame = wanted + offset
        valid = (frame >= 0) & (frame < total)
        total_values[..., valid, :] += values[..., frame[valid] - first, :]
        counts += valid
    return total_values / counts[:, None]


def split_frame(rate: int) -> int:
    """The window length of the center extraction at `rate`: FRAME scaled by the power of two nearest
    rate/SPLIT_RATE, so that a window lasts about as long as the paper's. That's FRAME at 44.1 and 48 kHz, twice it
    at 88.2 and 96 kHz, and four times it at 176.4 and 192 kHz."""
    return FRAME * 2 ** max(0, round(math.log2(rate / SPLIT_RATE)))


def split_paulus_torcoli(x: np.ndarray, cancelled: Callable[[], bool] | None = None,
                         rate: int = RATE) -> tuple[np.ndarray, np.ndarray]:
    """Split stereo audio into mid, the center-panned part (C, C), and side, the stereo rest (L − C, R − C).

    Each STFT bin is modelled as L = l + c and R = r + c with l, r and c uncorrelated, and c is given its
    minimum-mean-square-error (Wiener / least-squares) estimate from the observation covariances cLL = E|L|²,
    cRR = E|R|², cLR = E Re(L·R̄):

        ĉ = gL·L + gR·R,    gL = (cRR·cLR − cLR²)/det,    gR = (cLL·cLR − cLR²)/det,    det = cLL·cRR − cLR²

    This is the least-squares estimator of C. Faller, "Multiple-Loudspeaker Playback of Stereo Signals" (JAES
    2006), with the source fixed in the center and the two side powers allowed to differ; it is derived explicitly
    as eq. 15 of J. Paulus and M. Torcoli, "Geometrically-Motivated Primary-Ambient Decomposition With
    Center-Channel Extraction", EUSIPCO 2022 (arXiv:2206.02125), section III.

    Settings are the paper's, which it used at 48 kHz: 1024-sample sine windows, hop 512, 2× zero padding,
    covariances averaged over 5 frames. At `rate`, the audio's sample rate, the windows are scaled to last about as
    long (see split_frame). The paper smooths its primary/ambient matrices over 3 frames; here the
    center gains are smoothed over 3 instead. Averages are centered, since the whole file is available.
    Additions the paper doesn't specify, which keep the estimate exact and defined:

    - cLR is clipped to [0, min(cLL, cRR)], so no component gets a negative power. Without this, eq. 15 is
      singular for fully coherent bins.
    - Where det = 0 the bin is all center (cLL = cRR = cLR, gains ½) or has none (cLR = 0, gains 0).
    - The STFT carries only the residual Δ = (L + R)/2 − ĉ, and mid = (L + R)/2 − Δ. For mono material every gain
      is exactly ½, so Δ is exactly zero: mid is the input and side is silence, bit for bit.
    - Side is the input minus mid, so mid + side gives back the input to float64 rounding.

    Raises Cancelled if `cancelled` returns True while it runs.
    """
    frames = len(x)
    if frames == 0:
        return x.copy(), x.copy()
    frame = split_frame(rate)
    hop, fft_size = frame // 2, 2 * frame
    block_frames = max(1, SPLIT_BLOCK * FRAME // frame)  # the same memory per block at any rate
    count = -(-frames // hop) + 1  # STFT frames: with a hop of padding in front, every sample is in two of them
    padded = np.zeros((2, (count + 1) * hop))
    padded[:, hop:hop + frames] = x.T
    slices = np.lib.stride_tricks.sliding_window_view(padded, frame, axis=1)[:, ::hop]  # (2, count, frame)
    window = np.sin(np.pi * (np.arange(frame) + 0.5) / frame)
    covariance_radius, gain_radius = COVARIANCE_FRAMES // 2, GAIN_FRAMES // 2
    context = covariance_radius + gain_radius
    residual = np.zeros((count + 1, hop))  # the overlap-added residual, in hops

    for start in range(0, count, block_frames):
        if cancelled and cancelled():
            raise Cancelled
        stop = min(start + block_frames, count)
        first, last = max(start - context, 0), min(stop + context, count)
        left, right = np.fft.rfft(slices[:, first:last] * window, fft_size)
        powers = np.stack((left.real ** 2 + left.imag ** 2,
                           right.real ** 2 + right.imag ** 2,
                           left.real * right.real + left.imag * right.imag))
        gains_start, gains_stop = max(start - gain_radius, 0), min(stop + gain_radius, count)
        cll, crr, clr = _centered_mean(powers, first, count, covariance_radius, gains_start, gains_stop)
        clr = np.clip(clr, 0, np.minimum(cll, crr))
        det = cll * crr - clr ** 2  # ≥ 0 once clr is clipped
        gl = np.where(clr > 0, 0.5, 0.0)
        gr = gl.copy()
        some = det > 0
        gl[some] = (crr * clr - clr ** 2)[some] / det[some]
        gr[some] = (cll * clr - clr ** 2)[some] / det[some]
        gl, gr = _centered_mean(np.stack((gl, gr)), gains_start, count, gain_radius, start, stop)

        block = slice(start - first, stop - first)
        delta = (0.5 - gl) * left[block] + (0.5 - gr) * right[block]
        y = np.fft.irfft(delta, fft_size)[:, :frame] * window
        residual[start:stop] += y[:, :hop]
        residual[start + 1:stop + 1] += y[:, hop:]

    residual /= window[:hop] ** 2 + window[hop:] ** 2  # every sample of the input is covered by two frames
    center = (x[:, 0] + x[:, 1]) / 2 - residual.reshape(-1)[hop:hop + frames]
    mid = np.column_stack((center, center))
    return mid, x - mid

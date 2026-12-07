"""The filter that gives audio the spectrum of a reference: its magnitude per bin, and its impulse response."""

import math
from dataclasses import dataclass

import numpy as np

from dsp.eq.smoothing import bulk_delay, delayed, octave_smooth
from dsp.eq.spectra import Spectra

# How the filter treats phase: matching the reference's per band, as an analog EQ would (minimum phase), or not at
# all (linear phase).
BANDS = "bands"
MINIMUM = "minimum"
LINEAR = "linear"
FLOOR = 10 ** (-60 / 20)  # the deepest cut, relative to the overall gain
SILENT = 1e-12  # a band with less power than this part of the total is silence, below the precision of its mean
OVERSAMPLE = 4  # the minimum-phase filter is worked out on a grid this much finer, so its cepstrum doesn't alias
TAPER = 8  # the impulse response fades in and out over this part of its length at each end


@dataclass(frozen=True)
class Curve:
    gain: float  # overall, as an amplitude ratio: √(reference power / target power)
    magnitude: np.ndarray  # the filter's gain at each bin
    limited: bool  # whether the boost limit held any bin back


def magnitude_curve(spectra: Spectra, fraction: float | None, max_boost: float | None) -> Curve:
    """The gain at each bin that gives the target the reference's smoothed spectrum, boosted at most `max_boost` dB
    (None: any amount) above the overall gain and cut at most 60 dB below it. Where both are silent, the overall
    gain. Neither spectrum may be silent throughout."""
    total_target, total_reference = float(spectra.target.sum()), float(spectra.reference.sum())
    gain = math.sqrt(total_reference / total_target)
    target = np.maximum(octave_smooth(spectra.target, fraction), SILENT * total_target)
    reference = np.maximum(octave_smooth(spectra.reference, fraction), 0)
    ratio = np.sqrt(reference / target)
    ratio[(target <= SILENT * total_target) & (reference <= SILENT * total_reference)] = gain
    ceiling = math.inf if max_boost is None else gain * 10 ** (max_boost / 20)
    return Curve(gain, np.clip(ratio, gain * FLOOR, ceiling), bool(np.any(ratio > ceiling)))


def band_phase(spectra: Spectra, fraction: float | None) -> tuple[np.ndarray, np.ndarray]:
    """The phase at each bin that lines the target up with the reference: that of their cross spectrum, smoothed
    like the magnitude. Returns it, and the smoothed cross spectrum with the delay between them taken out.

    The delay between them, where their correlation peaks, is taken out before smoothing and put back after, so that
    the phase of a band doesn't turn across it and cancel out in the mean."""
    lag = bulk_delay(spectra.cross, spectra.frame)
    aligned = octave_smooth(delayed(spectra.cross, spectra.frame, -lag), fraction)
    bins = np.arange(len(aligned))
    return np.angle(aligned) - 2 * np.pi * bins * lag / spectra.frame, aligned


def impulse(magnitude: np.ndarray, phase: np.ndarray | None, kind: str, frame: int) -> tuple[np.ndarray, int]:
    """The filter's impulse response, `frame` samples long, and its delay: how many samples late it puts the audio.

    BANDS takes `phase` and LINEAR none; both centre the response, so their delay is half of it. MINIMUM works out
    its own phase and starts at once."""
    samples = np.arange(frame)
    if kind == MINIMUM:
        return _minimum_phase(magnitude, frame) * _fade(frame - samples, frame), 0
    if kind not in (BANDS, LINEAR):
        raise ValueError(f"unknown phase {kind!r}")
    spectrum = magnitude if phase is None else magnitude * np.exp(1j * phase)
    h = np.roll(np.fft.irfft(spectrum, frame), frame // 2)
    return h * _fade(frame // 2 - np.abs(samples - frame // 2), frame), frame // 2


def _fade(distance: np.ndarray, frame: int) -> np.ndarray:
    """A raised-cosine fade over the last part (1/TAPER) of a response `frame` long, by each sample's distance
    from where it ends."""
    edge = frame // TAPER
    return 0.5 - 0.5 * np.cos(np.pi * np.minimum(distance, edge) / edge)


def _minimum_phase(magnitude: np.ndarray, frame: int) -> np.ndarray:
    """The causal response with this magnitude (rfft bins of `frame`) whose energy comes soonest, by folding the
    real cepstrum, cut to `frame` samples."""
    size = frame * OVERSAMPLE
    grid = np.arange(size // 2 + 1) / OVERSAMPLE
    cepstrum = np.fft.irfft(np.interp(grid, np.arange(len(magnitude)), np.log(magnitude)), size)
    folded = np.zeros(size)
    folded[0], folded[size // 2] = cepstrum[0], cepstrum[size // 2]
    folded[1:size // 2] = 2 * cepstrum[1:size // 2]
    return np.fft.irfft(np.exp(np.fft.rfft(folded)), size)[:frame]

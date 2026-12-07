"""Matching the EQ of audio to a reference: one filter, for both channels, that gives the audio the reference's
long-term spectrum."""

import math
from collections.abc import Callable
from dataclasses import dataclass

import numpy as np

from dsp.convolve import convolve_same
from dsp.eq import response
from dsp.eq.response import BANDS
from dsp.eq.smoothing import octave_smooth
from dsp.eq.spectra import Spectra, analysis_frame, cross_spectra

# The report describes the curve smoothed to a third of an octave, between these frequencies in Hz: below and above
# them it's mostly the rumble and air songs barely have.
REPORT_FRACTION = 1 / 3
REPORT_LOW = 40.0
REPORT_HIGH = 16000.0


@dataclass(frozen=True)
class EqSettings:
    phase: str  # response.BANDS, MINIMUM or LINEAR
    fraction: float | None  # the smoothing, in octaves; None for none, every bin matched on its own
    max_boost: float | None  # in dB above the overall gain; None for no limit


@dataclass(frozen=True)
class EqReport:
    gain_db: float  # the overall change of level
    boost_db: float  # the most the curve rises above the overall gain (0 if nowhere), and where, in Hz
    boost_hz: float
    cut_db: float  # the most it falls below it (0 if nowhere), and where
    cut_hz: float
    limited: bool  # whether the boost limit held any frequency back
    coherence: float | None  # for BANDS: how alike the two are, 0 (nothing in common) to 1 (one filter apart)


def match_eq(x: np.ndarray, reference: np.ndarray, settings: EqSettings, rate: int,
             cancelled: Callable[[], bool] | None = None) -> tuple[np.ndarray, EqReport | None]:
    """(frames, 2) audio `x` filtered to have the long-term spectrum of `reference`, and what was done. If either is
    silent where they overlap, `x` itself and None. The result is as long as `x`.

    The magnitude is the ratio of their smoothed power spectra (see response.magnitude_curve). The phase is either
    that of their cross spectrum per band, which also lines x up with the reference where they share sound, or
    worked out from the magnitude (see response.impulse). Raises Cancelled if `cancelled` returns True while it
    runs."""
    frame = analysis_frame(rate)
    spectra = cross_spectra(x, reference, frame, settings.phase == BANDS, cancelled)
    if not spectra.target.any() or not spectra.reference.any():
        return x, None
    curve = response.magnitude_curve(spectra, settings.fraction, settings.max_boost)
    phase = aligned = None
    if settings.phase == BANDS:
        phase, aligned = response.band_phase(spectra, settings.fraction)
    h, delay = response.impulse(curve.magnitude, phase, settings.phase, frame)
    y = convolve_same(x, h, delay, cancelled)
    return y, _report(curve, spectra, settings.fraction, aligned, rate)


def _report(curve: response.Curve, spectra: Spectra, fraction: float | None, aligned: np.ndarray | None,
            rate: int) -> EqReport:
    frequencies = np.arange(len(curve.magnitude)) * rate / spectra.frame
    shown = (frequencies >= REPORT_LOW) & (frequencies <= REPORT_HIGH)
    smoothed = np.sqrt(octave_smooth(curve.magnitude ** 2, REPORT_FRACTION))[shown] / curve.gain
    db = 20 * np.log10(smoothed)
    peak, dip = int(np.argmax(db)), int(np.argmin(db))
    coherence = None
    if aligned is not None:
        target = octave_smooth(spectra.target, fraction)[shown]
        reference = octave_smooth(spectra.reference, fraction)[shown]
        power = float(np.sqrt(np.maximum(target * reference, 0)).sum())
        coherence = float(np.abs(aligned[shown]).sum()) / power if power else 0.0
    return EqReport(20 * math.log10(curve.gain), max(float(db[peak]), 0.0), float(frequencies[shown][peak]),
                    min(float(db[dip]), 0.0), float(frequencies[shown][dip]), curve.limited, coherence)

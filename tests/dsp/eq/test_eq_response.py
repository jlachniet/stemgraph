import numpy as np
import pytest

from dsp.eq.response import BANDS, LINEAR, MINIMUM, band_phase, impulse, magnitude_curve
from dsp.eq.spectra import Spectra


def spectra(target, reference, cross=None) -> Spectra:
    return Spectra(np.asarray(target, dtype=float), np.asarray(reference, dtype=float), cross, 2 * (len(target) - 1))


def test_a_louder_reference_gives_its_gain_everywhere():
    curve = magnitude_curve(spectra(np.ones(100), np.full(100, 4.0)), 1 / 3, 12.0)
    assert curve.gain == pytest.approx(2) and np.allclose(curve.magnitude, 2) and not curve.limited


def test_boosts_stop_at_the_limit_above_the_overall_gain():
    target = np.ones(1000)
    target[500:] = 1e-4  # 40 dB down where the reference isn't
    reference = np.ones(1000)
    for limit in (12.0, 24.0, None):
        curve = magnitude_curve(spectra(target, reference), None, limit)
        top = 100.0 if limit is None else curve.gain * 10 ** (limit / 20)  # (unlimited, the 40 dB it needs)
        assert curve.magnitude[999] == pytest.approx(top) and curve.limited == (limit is not None)


def test_cuts_stop_60_db_below_the_overall_gain():
    reference = np.ones(1000)
    reference[500:] = 0
    curve = magnitude_curve(spectra(np.ones(1000), reference), None, 12.0)
    assert curve.magnitude[999] / curve.gain == pytest.approx(1e-3) and not curve.limited


def test_where_both_are_silent_the_overall_gain_holds():
    target, reference = np.ones(1000), np.full(1000, 9.0)
    target[800:] = reference[800:] = 0
    curve = magnitude_curve(spectra(target, reference), None, 12.0)
    assert np.allclose(curve.magnitude, 3)


def test_band_phase_puts_back_the_delay_it_takes_out():
    frame, lag = 2048, 100
    x = np.fft.rfft(np.random.default_rng(1).normal(0, 1, frame))
    cross = np.abs(x) ** 2 * np.exp(-2j * np.pi * np.arange(len(x)) * lag / frame)
    phase, aligned = band_phase(spectra(np.abs(x) ** 2, np.abs(x) ** 2, cross), 1 / 3)
    assert np.allclose(np.exp(1j * phase), cross / np.abs(cross)) and np.all(aligned.real > 0)


def test_linear_phase_is_symmetric_about_its_delay():
    magnitude = np.linspace(0.5, 2, 513)
    h, delay = impulse(magnitude, None, LINEAR, 1024)
    assert delay == 512 and np.allclose(h[delay + 1:], h[delay - 1:0:-1])


def test_band_phase_moves_the_peak_by_its_delay():
    phase = -2 * np.pi * np.arange(513) * 30 / 1024
    h, delay = impulse(np.ones(513), phase, BANDS, 1024)
    assert np.argmax(h) == delay + 30


def test_minimum_phase_starts_at_once_with_the_magnitude_asked_for():
    frequencies = np.linspace(0, 1, 2049)
    magnitude = 1 + 2 * np.exp(-((frequencies - 0.3) / 0.05) ** 2)  # a 9.5 dB bell
    h, delay = impulse(magnitude, None, MINIMUM, 4096)
    assert delay == 0 and np.argmax(np.abs(h)) == 0
    assert np.sum(h[:200] ** 2) > 0.999 * np.sum(h ** 2)
    assert np.allclose(np.abs(np.fft.rfft(h)), magnitude, rtol=1e-3)


def test_an_unknown_phase_is_refused():
    with pytest.raises(ValueError):
        impulse(np.ones(513), None, "sideways", 1024)

import numpy as np
import pytest

from dsp.audio import Cancelled
from dsp.eq.match import EqSettings, match_eq
from dsp.eq.response import BANDS, LINEAR, MINIMUM
from eq_helpers import band_db, filtered, lowpass, residual_db, white

RATE = 44100
EQ = [1.0, 0.5, 0.0, -0.2]  # a broad tilt with a dip, about ±4 dB


@pytest.mark.parametrize("phase", [BANDS, MINIMUM, LINEAR])
@pytest.mark.parametrize("fraction", [1 / 3, 1 / 12, None])
def test_the_audio_gets_the_spectrum_of_the_reference(phase, fraction):
    x = white(10)
    reference = filtered(x, EQ, lag=5)
    y, report = match_eq(x, reference, EqSettings(phase, fraction, 12.0), RATE)
    assert all(abs(db) < 0.1 for db in band_db(y, reference, np.geomspace(50, 18000, 13)))
    assert report.boost_db > 2 and report.cut_db < -3 and not report.limited


@pytest.mark.parametrize("fraction, depth", [(1 / 12, -50), (None, -60)])
def test_matching_per_band_lines_the_audio_up_with_the_reference(fraction, depth):
    x = white(10)
    reference = filtered(x, EQ, lag=7)
    y, report = match_eq(x, reference, EqSettings(BANDS, fraction, 12.0), RATE)
    assert residual_db(y, reference) < depth and report.coherence > 0.99


def test_minimum_phase_matches_an_eq_that_is_minimum_phase():
    x = white(10)
    reference = filtered(x, [1.0, 0.5])  # its zero is inside the unit circle
    y, _ = match_eq(x, reference, EqSettings(MINIMUM, 1 / 12, 12.0), RATE)
    assert residual_db(y, reference) < -30


def test_linear_phase_leaves_the_timing_alone():
    x = white(10)
    y, _ = match_eq(x, filtered(x, EQ, lag=300), EqSettings(LINEAR, 1 / 12, 12.0), RATE)
    correlation = np.fft.irfft(np.conj(np.fft.rfft(x[:, 0])) * np.fft.rfft(y[:, 0]))
    assert np.argmax(np.abs(correlation)) == 0


def test_a_level_change_alone_is_reported_as_flat():
    x = white(5)
    _, report = match_eq(x, -2 * x, EqSettings(BANDS, 1 / 12, 12.0), RATE)
    assert report.gain_db == pytest.approx(6.02, abs=0.01)
    assert abs(report.boost_db) < 0.05 and abs(report.cut_db) < 0.05 and report.coherence > 0.99


def test_boosting_what_the_audio_lacks_stops_at_the_limit():
    x = white(5)
    dull = filtered(x, lowpass(8000))
    y, report = match_eq(dull, x, EqSettings(LINEAR, 1 / 12, 12.0), RATE)
    assert report.limited
    assert band_db(y, x, (14000, 18000))[0] < -20  # not brought back up to the reference's level


def test_unrelated_audio_has_little_in_common():
    _, report = match_eq(white(5, seed=1), white(5, seed=2), EqSettings(BANDS, 1 / 12, 12.0), RATE)
    assert report.coherence < 0.2
    _, report = match_eq(white(5, seed=1), white(5, seed=2), EqSettings(LINEAR, 1 / 12, 12.0), RATE)
    assert report.coherence is None


@pytest.mark.parametrize("silent", ["audio", "reference"])
def test_silence_leaves_the_audio_alone(silent):
    x = white(1)
    audio, reference = (np.zeros_like(x), x) if silent == "audio" else (x, np.zeros_like(x))
    y, report = match_eq(audio, reference, EqSettings(BANDS, 1 / 12, 12.0), RATE)
    assert y is audio and report is None


def test_the_result_is_as_long_as_the_audio_which_is_left_alone():
    x = white(3)
    before = x.copy()
    y, _ = match_eq(x, white(1, seed=3), EqSettings(MINIMUM, 1 / 3, 12.0), RATE)
    assert y.shape == x.shape and np.array_equal(x, before)


def test_cancelling_stops_it():
    with pytest.raises(Cancelled):
        match_eq(white(1), white(1), EqSettings(BANDS, 1 / 12, 12.0), RATE, lambda: True)

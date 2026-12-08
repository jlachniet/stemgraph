import numpy as np
import pytest

from dsp.matching_gain import matching_gain

RATE = 44100


def _noise(seed: int, seconds: float = 10) -> np.ndarray:
    return np.random.default_rng(seed).standard_normal((round(seconds * RATE), 2))


def _db(gain: float) -> float:
    return 20 * np.log10(gain)


def _smeared(x: np.ndarray) -> np.ndarray:
    """x through a phase shift that delays its lows by up to 5 ms and inverts 150–600 Hz, its level left alone: as
    mastering's filters might, more or less."""
    spectrum = np.fft.rfft(x, axis=0)
    f = np.fft.rfftfreq(len(x), 1 / RATE)
    phase = -2 * np.pi * f * 0.005 / (1 + (f / 300) ** 2) + np.pi * ((f > 150) & (f < 600))
    return np.fft.irfft(spectrum * np.exp(1j * phase)[:, None], len(x), axis=0)


def test_a_scaled_copy_gets_the_scale_and_its_polarity():
    reference = _noise(1)
    assert matching_gain(reference / 2, reference, RATE) == pytest.approx((2.0, 1))
    assert matching_gain(-reference / 2, reference, RATE) == pytest.approx((2.0, -1))  # the gain as if matched


def test_the_gain_holds_through_a_phase_shift_that_varies_with_frequency():
    stems = [_noise(seed) for seed in (2, 3, 4)]
    gains = (1.0, 0.5, 2.0)
    mix = _smeared(sum(g * s for g, s in zip(gains, stems, strict=True)))
    for gain, stem in zip(gains, stems, strict=True):
        found, _ = matching_gain(stem, mix, RATE)
        assert abs(_db(found) - _db(gain)) < 0.2


def test_a_quiet_stem_under_louder_ones_gets_about_its_gain():
    loud, quiet = _noise(5, 60), _noise(6, 60)
    found, sign = matching_gain(quiet, loud + quiet * 0.05, RATE)
    assert sign == 1 and abs(_db(found) - _db(0.05)) < 1


def test_one_gain_for_both_channels():
    reference = _noise(7)
    g, _ = matching_gain(reference * [0.5, 1.0], reference, RATE)
    assert 1 < g < 2


def test_the_shorter_input_is_padded_with_silence():
    reference = _noise(8)
    x = np.vstack((reference / 2, reference))  # past the reference's end, x's energy still counts
    assert matching_gain(x[:len(reference)], np.vstack((reference, reference * 0)), RATE)[0] == pytest.approx(2.0)
    assert matching_gain(x, reference, RATE)[0] == pytest.approx(2.0 / 5, rel=0.01)  # power 1/4 + 1 for 1/2


def test_silence_has_nothing_in_common():
    x = _noise(9, 1)
    assert matching_gain(np.zeros_like(x), x, RATE) == (0.0, 0)
    assert matching_gain(x, np.zeros_like(x), RATE) == (0.0, 0)

import numpy as np
import pytest

from dsp.audio import Cancelled
from dsp.eq.spectra import analysis_frame, cross_spectra
from eq_helpers import white


@pytest.mark.parametrize("rate, frame", [(44100, 32768), (48000, 32768), (96000, 65536), (192000, 131072)])
def test_frames_last_about_as_long_at_every_rate(rate, frame):
    assert analysis_frame(rate) == frame


def test_spectra_of_a_scaled_copy_scale_with_it():
    x = white(3)
    spectra = cross_spectra(x, -2 * x, 4096, True)
    assert spectra.frame == 4096 and spectra.target.shape == spectra.reference.shape == (2049,)
    assert np.allclose(spectra.reference, 4 * spectra.target)
    assert np.allclose(spectra.cross, -2 * spectra.target)


def test_the_power_of_every_sample_is_counted_once():
    x = white(2)
    spectra = cross_spectra(x, x, 1024, False)
    # The squares of Hann windows at 50% overlap add up to 3/4 on average, and Parseval spreads each frame's power
    # over its bins, those between 0 and Nyquist counted twice.
    weights = np.full(513, 2.0)
    weights[[0, -1]] = 1
    assert np.sum(weights * spectra.target) / 1024 == pytest.approx(0.75 * np.sum(x ** 2), rel=5e-3)
    assert spectra.cross is None


def test_only_the_part_both_have_counts():
    x = white(2)
    longer = np.concatenate((x, white(1, seed=5) * 100))
    assert np.array_equal(cross_spectra(x, longer, 2048, True).reference, cross_spectra(x, x, 2048, True).reference)


def test_audio_shorter_than_a_frame_still_has_a_spectrum():
    x = white(0.01)
    assert cross_spectra(x, x, 4096, False).target.sum() > 0


def test_cancelling_stops_it():
    with pytest.raises(Cancelled):
        cross_spectra(white(1), white(1), 4096, False, lambda: True)

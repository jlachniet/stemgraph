import math

import numpy as np
import pytest

from dsp import audio, resampler


def direct_resample(x: np.ndarray, rate_in: int, rate_out: int) -> np.ndarray:
    """The Whittaker–Shannon sum evaluated term by term: the definition resample() must match."""
    g = math.gcd(rate_in, rate_out)
    up, down = rate_out // g, rate_in // g
    fc = min(1.0, up / down)
    k = np.arange(len(x))
    out = np.empty((resampler.resampled_length(len(x), rate_in, rate_out), x.shape[1]))
    for n in range(len(out)):
        out[n] = fc * np.sinc(fc * (n * down / up - k)) @ x
    return out


@pytest.mark.parametrize("rate_in", [8000, 22050, 32000, 48000, 88200, 96000])
def test_resample_matches_the_direct_sinc_sum(rate_in):
    x = np.random.default_rng(rate_in).uniform(-1, 1, (1500, 2))  # white noise: energy right up to Nyquist
    y = resampler.resample(x, rate_in, audio.RATE)
    assert y.shape == (resampler.resampled_length(1500, rate_in, audio.RATE), 2)
    assert np.max(np.abs(y - direct_resample(x, rate_in, audio.RATE))) < 1e-11


def test_resample_handles_files_shorter_than_the_near_window():
    x = np.random.default_rng(0).uniform(-1, 1, (5, 2))
    assert np.allclose(resampler.resample(x, 48000, audio.RATE), direct_resample(x, 48000, audio.RATE), atol=1e-12)


def test_upsampling_by_two_keeps_the_original_samples_exactly():
    x = np.random.default_rng(1).uniform(-1, 1, (1000, 2))
    y = resampler.resample(x, 22050, 44100)
    assert np.array_equal(y[0::2], x)


def test_resampling_to_the_same_rate_copies():
    x = np.ones((10, 2))
    y = resampler.resample(x, audio.RATE, audio.RATE)
    assert np.array_equal(y, x) and y is not x


def test_resampled_length_covers_the_same_duration():
    assert resampler.resampled_length(48000, 48000, 44100) == 44100
    assert resampler.resampled_length(1, 48000, 44100) == 1
    assert resampler.resampled_length(161, 48000, 44100) == 148  # 160 input samples = 147 output samples


def test_resample_can_be_cancelled():
    with pytest.raises(audio.Cancelled):
        resampler.resample(np.zeros((1000, 2)), 48000, audio.RATE, cancelled=lambda: True)


@pytest.mark.parametrize("rate_in", [22050, 48000, 88200, 96000])
@pytest.mark.parametrize("frames", [1, 2, 147, 1000, 4801])
def test_resample_soxr_gives_as_many_frames_as_resample(rate_in, frames):
    x = np.random.default_rng(frames).standard_normal((frames, 2))
    y = resampler.resample_soxr(x, rate_in, audio.RATE, "VHQ")
    assert y.shape == (resampler.resampled_length(frames, rate_in, audio.RATE), 2)
    assert y.dtype == np.float64 and y.flags.c_contiguous


# The most each preset may differ from the exact resampler on a smooth tone, well below its top end.
SOXR_TOLERANCE = {"VHQ": 1e-8, "HQ": 2e-6, "MQ": 5e-5, "LQ": 5e-5, "QQ": 0.1}


@pytest.mark.parametrize("quality", resampler.SOXR_QUALITIES)
@pytest.mark.parametrize("rate_in", [22050, 48000, 96000])
def test_resample_soxr_presets_stay_close_to_exact(quality, rate_in):
    frames = rate_in // 5
    t = np.arange(frames) / rate_in
    fade = np.sin(np.pi * np.arange(frames) / (frames - 1)) ** 2  # no sudden start or end, which isn't smooth
    x = fade[:, None] * np.stack([np.sin(2 * np.pi * 1000 * t), 0.5 * np.sin(2 * np.pi * 5000 * t + 1)], axis=1)
    soxr = resampler.resample_soxr(x, rate_in, audio.RATE, quality)
    error = np.abs(soxr - resampler.resample(x, rate_in, audio.RATE))
    assert error.max() < SOXR_TOLERANCE[quality]


def test_resample_soxr_at_the_same_rate_copies():
    x = np.ones((10, 2))
    y = resampler.resample_soxr(x, audio.RATE, audio.RATE, "VHQ")
    assert np.array_equal(y, x) and y is not x


def test_resample_soxr_rejects_unknown_quality_and_can_be_cancelled():
    with pytest.raises(ValueError):
        resampler.resample_soxr(np.zeros((10, 2)), 48000, audio.RATE, "best")
    with pytest.raises(audio.Cancelled):
        resampler.resample_soxr(np.zeros((1000, 2)), 48000, audio.RATE, "VHQ", cancelled=lambda: True)

import numpy as np
import pytest

from alignment.drift import drift, geometry
from alignment.fast_drift import fast_drift
from alignment.lag import search
from dsp import audio

RATE = 44100


def music(rng, seconds: float, notes: int = 60) -> np.ndarray:
    """Something like a song: band-limited noise bursts ("notes") with sharp onsets and decays at random times, so
    that its envelopes have a shape, and a little noise between them."""
    frames = int(seconds * RATE)
    spectrum = np.fft.rfft(rng.standard_normal((frames, 2)), axis=0)
    f = np.linspace(0, 1, len(spectrum))[:, None]
    spectrum *= 1 / (1 + (f / 0.05) ** 2)  # mostly low, as music is
    tone = np.fft.irfft(spectrum, frames, axis=0)
    envelope = np.full(frames, 0.02)
    for start in rng.integers(0, frames, notes):
        length = int(rng.integers(RATE // 20, RATE // 2))
        stop = min(start + length, frames)
        envelope[start:stop] += np.exp(-np.arange(stop - start) / (length / 4))
    return tone * envelope[:, None] / np.abs(tone).max()


def mapping_error(x_frames: int, speed: float, lag: float, true_speed: float, true_lag: float) -> float:
    """The largest distance, in frames, between where the two (speed, lag) land x's first and last frames."""
    pivot, _, _ = geometry.drift_geometry(x_frames)
    return max(abs((k - pivot) / speed + lag - (k - pivot) / true_speed - true_lag) for k in (0, x_frames - 1))


@pytest.mark.parametrize("ppm", [1000, -300, 20])
@pytest.mark.parametrize("phat", [True, False])
def test_finds_the_speed_and_lag_of_a_drifted_copy(ppm, phat):
    rng = np.random.default_rng(ppm % 7)
    x = music(rng, 20)
    speed, lag = 1 + ppm * 1e-6, 1234.3
    reference = drift.warp_soxr(x, speed, lag, "VHQ")
    found_speed, found_lag, sign, confident = fast_drift.find_speed_and_offset_fast(x, reference, phat)
    assert confident and sign == 1
    assert mapping_error(len(x), found_speed, found_lag, speed, lag) < 0.01


def test_finds_a_drifted_part_of_a_longer_mix():
    """A stem that starts late, against a mix holding it and more."""
    rng = np.random.default_rng(1)
    stem, rest = music(rng, 12), music(rng, 20, notes=100)
    speed, lag = 1 - 4e-4, 3 * RATE + 0.25
    mix = rest.copy()
    placed = drift.warp_soxr(stem, speed, lag, "VHQ")
    mix[:len(placed)] += placed[:len(mix)]
    found_speed, found_lag, sign, confident = fast_drift.find_speed_and_offset_fast(stem, mix, True)
    assert confident and sign == 1
    assert mapping_error(len(stem), found_speed, found_lag, speed, lag) < 0.02


def test_a_stem_aligned_past_the_mixs_end_is_no_longer_than_longest_aligned():
    """A stem that starts in the mix's last few seconds, so that aligned it runs on past the mix's end."""
    rng = np.random.default_rng(2)
    stem = music(rng, 6)
    speed, lag = 1 + 6e-4, 3 * RATE + 0.5
    mix = music(rng, 6, notes=15)
    placed = drift.warp_soxr(stem, speed, lag, "VHQ")
    mix += placed[:len(mix)]
    found_speed, found_lag, sign, confident = fast_drift.find_speed_and_offset_fast(stem, mix, False)
    assert sign == 1
    y = drift.warp(stem, found_speed, found_lag)
    assert len(stem) + 2 * RATE < len(y) <= fast_drift.longest_aligned(len(stem), len(mix))


def test_a_copy_without_drift_lines_up_as_found_without_rounding():
    """Neither the speed nor the lag is rounded to 1 or a whole lag: they're what the maximisation found, which for
    a copy without drift is a hair from them."""
    x = music(np.random.default_rng(2), 10)
    for lag in (700, -300, 123.4):
        for phat in (True, False):
            speed, found_lag, sign, confident = fast_drift.find_speed_and_offset_fast(x, search.shift(x, lag), phat)
            assert confident and sign == 1 and mapping_error(len(x), speed, found_lag, 1.0, lag) < 0.01


def test_an_inverted_copy_has_sign_minus_1():
    x = music(np.random.default_rng(3), 10)
    speed, lag, sign, confident = fast_drift.find_speed_and_offset_fast(x, -drift.warp_soxr(x, 1 + 2e-4, 50, "VHQ"),
                                                                        True)
    assert confident and sign == -1 and mapping_error(len(x), speed, lag, 1 + 2e-4, 50) < 0.01


def test_silence_has_nothing_in_common():
    x = music(np.random.default_rng(4), 2)
    silence = np.zeros_like(x)
    assert fast_drift.find_speed_and_offset_fast(silence, x, True) == (1.0, 0.0, 0, True)
    assert fast_drift.find_speed_and_offset_fast(x, silence, True) == (1.0, 0.0, 0, True)


def test_unrelated_audio_isnt_given_a_speed():
    rng = np.random.default_rng(5)
    speed, _, _, confident = fast_drift.find_speed_and_offset_fast(music(rng, 10), music(rng, 10), True)
    assert speed == 1 and not confident


@pytest.mark.parametrize("frames", [3000, 20000])
def test_short_files_are_aligned_without_the_envelope_search(frames):
    x = np.random.default_rng(frames).standard_normal((frames, 2))
    speed, lag, sign, _ = fast_drift.find_speed_and_offset_fast(x, search.shift(x, 40), True)
    assert sign == 1 and mapping_error(frames, speed, lag, 1.0, 40.0) < 0.01


def test_agrees_with_the_exhaustive_search():
    rng = np.random.default_rng(6)
    x = rng.standard_normal((20000, 2))
    reference = drift.warp(x, 1 - 3e-4, 50.0)
    exhaustive = drift.find_speed_and_offset(x, reference, False)
    fast = fast_drift.find_speed_and_offset_fast(x, reference, False)
    assert fast[2] == exhaustive[2] == 1 and fast[3]
    assert mapping_error(len(x), fast[0], fast[1], exhaustive[0], exhaustive[1]) < 0.01


def test_can_be_cancelled():
    x = music(np.random.default_rng(7), 5)
    with pytest.raises(audio.Cancelled):
        fast_drift.find_speed_and_offset_fast(x, x, True, lambda: True)


@pytest.mark.parametrize("speed, lag", [(1 + 7e-4, 300.25), (1 - 1e-3, -1000.5), (1.0, 12.5)])
def test_warp_soxr_lands_frames_where_warp_does(speed, lag):
    x = music(np.random.default_rng(8), 2)
    spectrum = np.fft.rfft(x, axis=0)
    spectrum[int(0.8 * len(spectrum)):] = 0  # soxr leaves out the top of the band
    x = np.fft.irfft(spectrum, len(x), axis=0)
    exact, fast = drift.warp(x, speed, lag), drift.warp_soxr(x, speed, lag, "VHQ")
    assert fast.shape == exact.shape
    inner = slice(1000, len(exact) - 1000)  # (soxr and warp end the file differently)
    residual = np.sum((fast[inner] - exact[inner]) ** 2) / np.sum(exact[inner] ** 2)
    assert residual < 1e-8  # −80 dB: the same mapping, not just a similar signal

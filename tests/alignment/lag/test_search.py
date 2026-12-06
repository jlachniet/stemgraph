import math

import numpy as np
import pytest

from alignment.lag import search
from dsp import audio


def placed(x: np.ndarray, lag: int, frames: int) -> np.ndarray:
    """`x` moved `lag` frames later in a track of `frames` frames, cut to fit."""
    y = np.zeros((frames, x.shape[1]))
    for n in range(max(lag, 0), min(frames, len(x) + lag)):
        y[n] = x[n - lag]
    return y


def brute_force_correlation(x: np.ndarray, reference: np.ndarray) -> dict[int, float]:
    """r[D] = Σ_c Σ_n reference_c[n]·x_c[n − D] for every lag with overlap, summed directly."""
    return {
        lag: sum(reference[n] @ x[n - lag] for n in range(len(reference)) if 0 <= n - lag < len(x))
        for lag in range(-(len(x) - 1), len(reference))
    }


def sinc_correlation(x: np.ndarray, reference: np.ndarray, taus) -> np.ndarray:
    """Plain cross-correlation at real lags, r(τ) = Σ_D r[D]·sinc(τ − D), summed directly."""
    r = brute_force_correlation(x, reference)
    lags, values = np.array(list(r)), np.array(list(r.values()))
    return np.array([values @ np.sinc(tau - lags) for tau in taus])


def phat_correlation(x: np.ndarray, reference: np.ndarray, taus) -> np.ndarray:
    """GCC-PHAT at real lags, from the DFT written out: (1/N)·Σ_k W[k]·e^(2πikτ/N) over k = −⌈N/2⌉ + 1 … ⌊N/2⌋."""
    size = len(x) + len(reference) - 1
    k = np.arange(size)
    dft = np.exp(-2j * np.pi * np.outer(k, k) / size)
    padded_x, padded_reference = placed(x, 0, size), placed(reference, 0, size)
    spectrum = sum((dft @ padded_reference[:, c]) * np.conj(dft @ padded_x[:, c]) for c in range(2))
    weighted = spectrum / np.abs(spectrum)
    frequencies = np.where(k <= size // 2, k, k - size)
    return np.array([(weighted @ np.exp(2j * np.pi * frequencies * tau / size)).real / size for tau in taus])


@pytest.mark.parametrize("phat", [True, False])
@pytest.mark.parametrize("lag", [0, 1234, -987])
def test_find_offset_recovers_a_whole_lag_exactly(phat, lag):
    # x starts with silence, so moving it earlier loses nothing, and the reference has room for it later: the
    # reference is exactly x moved, and the best lag is exactly whole.
    x = np.concatenate((np.zeros((1000, 2)), np.random.default_rng(20).uniform(-1, 1, (8000, 2))))
    reference = placed(x, lag, len(x) + max(lag, 0))
    assert search.find_offset(x, reference, phat) == (lag, 1)
    assert search.find_offset(x, -reference, phat) == (lag, -1)


@pytest.mark.parametrize("phat", [True, False])
@pytest.mark.parametrize("lag", [1234, -987])
def test_a_copy_cut_to_fit_lands_close_to_the_lag(phat, lag):
    # Cutting the copy short moves the best fit slightly off the whole lag.
    x = np.random.default_rng(20).uniform(-1, 1, (8000, 2))
    found, sign = search.find_offset(x, placed(x, lag, 9000), phat)
    assert sign == 1 and abs(found - lag) < 1e-3


def test_cross_correlation_recovers_a_fractional_lag():
    # Smoothing makes the noise fade towards the top of the band, so its sinc tails die out fast and the silent
    # margins hold them: the reference is then x delayed by exactly 300.3 samples, for practical purposes.
    rng = np.random.default_rng(25)
    core = np.column_stack([np.convolve(rng.normal(size=1000), [1, 3, 3, 1]) / 8 for _ in range(2)])
    x = np.concatenate((np.zeros((200, 2)), core, np.zeros((200, 2))))
    n = np.arange(len(x) + 500)
    reference = np.sinc(n[:, None] - 300.3 - np.arange(len(x))[None, :]) @ x
    lag, sign = search.find_offset(x, reference, phat=False)
    assert sign == 1 and abs(lag - 300.3) < 1e-6


def test_gcc_phat_recovers_a_fractional_lag():
    # An impulse against an impulse moved 123.4 samples by the size-N DFT itself: every W[k] is e^(−2πik·123.4/N),
    # so r(τ) peaks exactly at 123.4.
    size = 301
    x = np.ones((1, 2))
    t = np.arange(size) - 123.4
    reference = np.repeat((np.sin(np.pi * t) / (size * np.sin(np.pi * t / size)))[:, None], 2, axis=1)
    lag, sign = search.find_offset(x, reference, phat=True)
    assert sign == 1 and abs(lag - 123.4) < 1e-8


def test_the_search_is_global_not_local():
    # With an impulse for x, r is the reference itself. The best whole lag is 150 (r = 1), but between 400 and 401
    # sits an apex of 1.2 whose samples are only 0.76: refining around 150 would miss it.
    r = np.zeros(600)
    r[150] = 1
    r += 1.2 * np.sinc(np.arange(600) - 400.5)
    assert np.argmax(np.abs(r)) == 150
    lag, sign = search.find_offset(np.ones((1, 2)), np.repeat(r[:, None] / 2, 2, axis=1), phat=False)
    assert sign == 1 and abs(lag - 400.5) < 1e-2


@pytest.mark.parametrize("phat", [True, False])
@pytest.mark.parametrize("frames, reference_frames", [(5, 9), (9, 5), (1, 7), (7, 1), (1, 1)])
def test_find_offset_reaches_both_extreme_lags(phat, frames, reference_frames):
    x, reference = np.zeros((frames, 2)), np.zeros((reference_frames, 2))
    x[0], reference[-1] = 1, 1  # they overlap only at the latest lag
    assert search.find_offset(x, reference, phat) == (reference_frames - 1, 1)
    x[:], reference[:] = 0, 0
    x[-1], reference[0] = 1, 1  # and only at the earliest
    assert search.find_offset(x, reference, phat) == (-(frames - 1), 1)


@pytest.mark.parametrize("frames, reference_frames", [(5, 9), (9, 5), (1, 7), (7, 1), (1, 1)])
def test_longest_aligned_is_how_long_the_latest_lag_makes_a_file(frames, reference_frames):
    x, reference = np.zeros((frames, 2)), np.zeros((reference_frames, 2))
    x[0], reference[-1] = 1, 1
    lag, _ = search.find_offset(x, reference, False)
    assert len(search.shift(x, lag)) == audio.longest_aligned(frames, reference_frames)
    assert len(search.shift(x, lag - 0.5)) <= audio.longest_aligned(frames, reference_frames)


@pytest.mark.parametrize("phat", [True, False])
@pytest.mark.parametrize("frames, reference_frames", [(13, 29), (29, 13), (16, 16), (13, 30)])
def test_find_offset_beats_a_brute_force_search(phat, frames, reference_frames):
    # Every lag in the range, 1/64 of a sample apart, from the definitions summed directly: none may do better.
    correlation = phat_correlation if phat else sinc_correlation
    rng = np.random.default_rng(frames * reference_frames)
    for _ in range(10):
        x, reference = rng.normal(size=(frames, 2)), rng.normal(size=(reference_frames, 2))
        taus = np.linspace(-(frames - 1), reference_frames - 1, 64 * (frames + reference_frames - 2) + 1)
        best = np.abs(correlation(x, reference, taus)).max()
        lag, sign = search.find_offset(x, reference, phat)
        value = correlation(x, reference, [lag])[0]
        assert -(frames - 1) <= lag <= reference_frames - 1
        assert abs(value) >= best - 1e-12 and sign == np.sign(value)


@pytest.mark.parametrize("frames, reference_frames", [(13, 29), (29, 13), (16, 16)])
def test_whole_sample_cross_correlation_finds_the_brute_force_peak(frames, reference_frames):
    rng = np.random.default_rng(frames * reference_frames)
    for _ in range(20):
        x, reference = rng.normal(size=(frames, 2)), rng.normal(size=(reference_frames, 2))
        r = brute_force_correlation(x, reference)
        lag = max(r, key=lambda d: abs(r[d]))
        assert search.find_offset(x, reference, phat=False, subsample=False) == (lag, 1 if r[lag] > 0 else -1)


@pytest.mark.parametrize("phat", [True, False])
def test_whole_sample_search_ignores_peaks_between_samples(phat):
    # A copy cut to fit, whose best fit is a little off the whole lag, still gives exactly the whole lag.
    x = np.random.default_rng(20).uniform(-1, 1, (8000, 2))
    assert search.find_offset(x, placed(x, 1234, 9000), phat, subsample=False) == (1234, 1)


def test_whole_sample_ties_go_to_the_smallest_then_the_positive_lag():
    one = np.ones((1, 2))
    assert search.find_offset(one, np.ones((2, 2)), phat=False, subsample=False) == (0, 1)  # lags 0 and 1 tie
    x = np.array([[1.0, 1.0], [0.0, 0.0], [1.0, 1.0]])
    reference = np.array([[0.0, 0.0], [1.0, 1.0]])
    assert search.find_offset(x, reference, phat=False, subsample=False) == (1, 1)  # lags −1 and 1 tie


def test_gcc_phat_matches_the_definition(monkeypatch):
    rng = np.random.default_rng(21)
    x, reference = rng.normal(size=(13, 2)), rng.normal(size=(29, 2))
    size = len(x) + len(reference) - 1
    k = np.arange(size)
    dft = np.exp(-2j * np.pi * np.outer(k, k) / size)  # the DFT matrix, written out
    padded_x, padded_reference = placed(x, 0, size), placed(reference, 0, size)
    spectrum = sum((dft @ padded_reference[:, c]) * np.conj(dft @ padded_x[:, c]) for c in range(2))
    expected = (np.conj(dft) @ (spectrum / np.abs(spectrum))).real / size

    seen = []
    irfft = np.fft.irfft
    monkeypatch.setattr(np.fft, "irfft", lambda *args: seen.append(irfft(*args)) or seen[-1])
    search.find_offset(x, reference, phat=True)
    assert np.allclose(seen[0], expected, rtol=0, atol=1e-12)


@pytest.mark.parametrize("phat", [True, False])
def test_shared_lag_uses_both_channels(phat):
    rng = np.random.default_rng(22)
    x = np.column_stack((rng.uniform(-1, 1, 8000), np.zeros(8000)))
    reference = placed(x[:, ::-1], 300, 9000)  # left of x in the right of the reference: nothing in common
    assert search.find_offset(x, reference, phat) == (0, 0)
    side = np.column_stack((x[:, 0], -x[:, 0]))  # out of phase, which a mono downmix couldn't see
    assert search.find_offset(side, placed(side, 300, 9000), phat) == (300, 1)


def test_equal_neighbours_meet_half_way_and_ties_go_to_the_positive_lag():
    # r is 2 at lags 0 and 1 and nothing else: the maximum, 8/π, is half-way between them.
    lag, sign = search.find_offset(np.ones((1, 2)), np.ones((2, 2)), phat=False)
    assert sign == 1 and abs(lag - 0.5) < 1e-9
    # r is 1 at lags −1 and 1: the sum of the two sincs peaks at about ±1.126, an exact tie.
    x = np.array([[1.0, 1.0], [0.0, 0.0], [1.0, 1.0]])
    lag, sign = search.find_offset(x, np.array([[0.0, 0.0], [1.0, 1.0], [0.0, 0.0]]), phat=False)
    taus = np.linspace(1, 1.25, 25001)
    peak = taus[np.argmax(sinc_correlation(x, np.array([[0.0, 0.0], [1.0, 1.0], [0.0, 0.0]]), taus))]
    assert sign == 1 and abs(lag - peak) < 1e-5


@pytest.mark.parametrize("phat", [True, False])
def test_nothing_in_common_gives_no_lag(phat):
    noise = np.random.default_rng(23).uniform(-1, 1, (1000, 2))
    assert search.find_offset(noise, np.zeros((500, 2)), phat) == (0, 0)
    assert search.find_offset(np.zeros((500, 2)), noise, phat) == (0, 0)
    side = np.column_stack((noise[:, 0], -noise[:, 0]))
    mono = np.repeat(noise[:, 1:], 2, axis=1)  # a mono file, read onto both channels
    assert search.find_offset(side, mono, phat) == (0, 0)


@pytest.mark.parametrize("phat", [True, False])
def test_find_offset_can_be_cancelled(phat):
    with pytest.raises(audio.Cancelled):
        search.find_offset(np.ones((100, 2)), np.ones((100, 2)), phat, cancelled=lambda: True)


def test_shift_moves_audio_without_changing_it():
    x = np.random.default_rng(24).uniform(-1, 1, (100, 2))
    later = search.shift(x, 30)
    assert len(later) == 130 and not later[:30].any() and np.array_equal(later[30:], x)
    earlier = search.shift(x, -30)
    assert np.array_equal(earlier, x[30:])
    assert np.array_equal(search.shift(x, -99), x[99:])
    unchanged = search.shift(x, 0)
    assert np.array_equal(unchanged, x) and unchanged is not x
    assert np.array_equal(search.shift(x, 30.0), later)  # a whole lag given as a float


@pytest.mark.parametrize("lag", [7.3, -4.6, 0.5, -0.5, 2.999, -99.25])
def test_shift_by_a_fraction_is_band_limited_interpolation(lag):
    x = np.random.default_rng(26).uniform(-1, 1, (100, 2))
    y = search.shift(x, lag)
    n = np.arange(math.ceil(len(x) + lag))
    expected = np.sinc(n[:, None] - lag - np.arange(len(x))[None, :]) @ x
    assert y.shape == expected.shape and np.allclose(y, expected, rtol=0, atol=1e-12)


def test_shift_can_be_cancelled():
    with pytest.raises(audio.Cancelled):
        search.shift(np.ones((100, 2)), 0.5, cancelled=lambda: True)

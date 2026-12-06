import numpy as np
import pytest

from alignment.drift import drift, geometry, warper
from alignment.lag import search
from drift_helpers import direct_warp, smooth_noise
from dsp import audio


def objective(x: np.ndarray, reference: np.ndarray, epsilon: float, taus) -> np.ndarray:
    """J(ε, τ) = |Σ_D r[D]·sinc(τ + first − D)|/‖w‖ from the definitions summed directly (see find_speed_and_offset),
    with r the correlation of the reference with the warp at every whole array lag."""
    pivot, first, count = geometry.drift_geometry(len(x))
    w = direct_warp(x, epsilon, pivot, first, count)
    r = sum(np.correlate(reference[:, c], w[:, c], "full") for c in range(2))  # array lags −(count − 1) … len − 1
    lags = np.arange(-(count - 1), len(reference))
    taus = np.asarray(taus, dtype=np.float64)
    return np.abs(np.sinc(taus[:, None] + first - lags[None, :]) @ r) / np.sqrt(np.sum(w * w))


@pytest.mark.parametrize("frames, reference_frames", [(13, 29), (29, 13)])
def test_find_speed_and_offset_beats_a_brute_force_search(frames, reference_frames):
    # Speeds 1/40 of the range apart and lags 1/32 of a sample apart, from the definitions summed directly.
    rng = np.random.default_rng(frames * reference_frames)
    for _ in range(2):
        x, reference = rng.normal(size=(frames, 2)), rng.normal(size=(reference_frames, 2))
        taus = np.linspace(-(frames + 2), reference_frames + 2, 32 * (frames + reference_frames + 4) + 1)
        best = max(objective(x, reference, e, taus).max() for e in np.linspace(-1e-3, 1e-3, 41))
        speed, lag, sign = drift.find_speed_and_offset(x, reference, False)
        assert abs(speed - 1) <= geometry.MAX_DRIFT * (1 + 1e-12)
        assert objective(x, reference, speed - 1, [lag])[0] >= best - 1e-9 and sign != 0


def test_find_speed_and_offset_recovers_a_known_speed_and_lag():
    rng = np.random.default_rng(50)
    x = smooth_noise(rng, 20000)
    epsilon, lag = 3.3e-4, 57.25
    pivot, first, count = geometry.drift_geometry(20000)
    reference = search.shift(warper.Warper(x, pivot, first, count).warp(epsilon), lag + first)
    speed, found, sign = drift.find_speed_and_offset(x, reference, False)
    assert abs(speed - 1 - epsilon) < 1e-10 and abs(found - lag) < 1e-7 and sign == 1


def test_inverted_reference_gives_a_negative_sign():
    rng = np.random.default_rng(51)
    x = smooth_noise(rng, 3000)
    reference = -drift.warp(x, 1 - 4e-4, 20.5)
    speed, lag, sign = drift.find_speed_and_offset(x, reference, False)
    assert abs(speed - (1 - 4e-4)) < 1e-6 and abs(lag - 20.5) < 1e-3 and sign == -1


def test_a_delayed_copy_gives_speed_one_and_find_offset_s_lag():
    # (A fractional delay cuts off sinc tails, so the copy isn't exact and a speed a hair from 1 may fit it better.)
    rng = np.random.default_rng(52)
    x = smooth_noise(rng, 2000)
    reference = search.shift(x, 17.0)
    speed, lag, sign = drift.find_speed_and_offset(x, reference, False)
    assert (speed, lag, sign) == (1.0, *search.find_offset(x, reference, False))


def test_phat_at_speed_one_is_find_offset_s():
    rng = np.random.default_rng(54)
    x = smooth_noise(rng, 2000)
    reference = search.shift(x, 9.0)
    speed, lag, sign = drift.find_speed_and_offset(x, reference, True)
    assert (speed, lag, sign) == (1.0, *search.find_offset(x, reference, True))


def test_phat_takes_its_lag_at_the_least_squares_speed():
    rng = np.random.default_rng(55)
    x = smooth_noise(rng, 3000)
    reference = drift.warp(x, 1 + 5e-4, 12.0)
    speed, lag, sign = drift.find_speed_and_offset(x, reference, True)
    assert abs(speed - (1 + 5e-4)) < 1e-6 and abs(lag - 12.0) < 1e-2 and sign == 1


def test_silence_has_nothing_in_common():
    x = np.random.default_rng(56).standard_normal((100, 2))
    assert drift.find_speed_and_offset(x, np.zeros((50, 2)), False) == (1.0, 0.0, 0)
    assert drift.find_speed_and_offset(np.zeros((50, 2)), x, True) == (1.0, 0.0, 0)


def test_find_speed_and_offset_can_be_cancelled():
    x = np.random.default_rng(57).standard_normal((1000, 2))
    with pytest.raises(audio.Cancelled):
        drift.find_speed_and_offset(x, x, False, cancelled=lambda: True)

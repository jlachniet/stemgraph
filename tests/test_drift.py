import math

import numpy as np
import pytest

import audio
import drift


def direct_warp(x: np.ndarray, epsilon: float, pivot: int, first: int, count: int) -> np.ndarray:
    """w[m] = Σ_k x[k]·sinc(t_m − k), t_m = m + ε(m − p), summed term by term: the definition _Warper must match.

    sinc(t − k) is written as (−1)^j·sin(πφ)/(π(j + φ)) with t − k = j + φ, |φ| ≤ ½, which (unlike np.sinc of a large
    argument) keeps full precision."""
    m = np.arange(first, first + count)
    s = epsilon * (m - pivot)
    whole = np.round(s)
    phi = s - whole
    j = (m + whole.astype(int))[:, None] - np.arange(len(x))[None, :]
    with np.errstate(divide="ignore", invalid="ignore"):
        kernel = np.where(j % 2, -1.0, 1.0) * np.sin(np.pi * phi)[:, None] / (np.pi * (j + phi[:, None]))
    kernel[j + phi[:, None] == 0] = 1.0
    return kernel @ x


def objective(x: np.ndarray, reference: np.ndarray, epsilon: float, taus) -> np.ndarray:
    """J(ε, τ) = |Σ_D r[D]·sinc(τ + first − D)|/‖w‖ from the definitions summed directly (see find_speed_and_offset),
    with r the correlation of the reference with the warp at every whole array lag."""
    pivot, first, count = drift.drift_geometry(len(x))
    w = direct_warp(x, epsilon, pivot, first, count)
    r = sum(np.correlate(reference[:, c], w[:, c], "full") for c in range(2))  # array lags −(count − 1) … len − 1
    lags = np.arange(-(count - 1), len(reference))
    taus = np.asarray(taus, dtype=np.float64)
    return np.abs(np.sinc(taus[:, None] + first - lags[None, :]) @ r) / np.sqrt(np.sum(w * w))


def smooth_noise(rng, frames: int) -> np.ndarray:
    x = rng.standard_normal((frames + 3, 2))
    return (x[:-3] + x[1:-2] + x[2:-1] + x[3:]) / 4


# --- Warping ---


@pytest.mark.parametrize("frames", [1, 5, 40, 3000])
@pytest.mark.parametrize("epsilon", [1e-3, -1e-3, 3.7e-4, -2.2e-5])
def test_warp_matches_the_direct_sinc_sum(frames, epsilon):
    x = np.random.default_rng(frames).uniform(-1, 1, (frames, 2))
    pivot, first, count = drift.drift_geometry(frames)
    w = drift._Warper(x, pivot, first, count).warp(epsilon)
    assert w.shape == (count, 2)
    assert np.max(np.abs(w - direct_warp(x, epsilon, pivot, first, count))) < 1e-13


def test_warp_at_speed_one_is_the_file_with_silent_margins():
    x = np.random.default_rng(30).uniform(-1, 1, (5000, 2))
    pivot, first, count = drift.drift_geometry(5000)
    w = drift._Warper(x, pivot, first, count).warp(0.0)
    margin = -first
    assert np.array_equal(w[margin:margin + 5000], x) and not w[:margin].any() and not w[margin + 5000:].any()


@pytest.mark.parametrize("frames", [1, 2, 101, 100000, 3_000_000])
def test_warp_covers_the_file_and_its_padding_at_every_speed_in_range(frames):
    pivot, first, count = drift.drift_geometry(frames)
    last = first + count - 1
    assert abs(pivot - (frames - 1) / 2) <= max(1, frames / (2 * drift.DRIFT_SHORTEST))
    for epsilon in [-drift.MAX_DRIFT, drift.MAX_DRIFT]:
        assert first + epsilon * (first - pivot) <= -drift.DRIFT_PAD
        assert last + epsilon * (last - pivot) >= frames - 1 + drift.DRIFT_PAD


def test_the_pivot_is_a_multiple_of_every_coarse_factor_the_file_can_take():
    for frames in [4095 * 4, 4096 * 4, 4096 * 64 + 5, 4096 * 256 + 77]:
        pivot, _, _ = drift.drift_geometry(frames)
        for factor in drift.DRIFT_LEVELS:
            if frames >= drift.DRIFT_SHORTEST * factor:
                assert pivot % factor == 0


def test_warp_output_at_speed_one_is_shift():
    x = np.random.default_rng(31).uniform(-1, 1, (100, 2))
    assert np.array_equal(drift.warp(x, 1.0, 7.25), audio.shift(x, 7.25))


@pytest.mark.parametrize("speed, lag", [(1 + 5e-4, 12.3), (1 - 7e-4, -3.6), (1 + 1e-3, 0.0)])
def test_warp_output_is_the_warp_shifted_and_ends_with_the_file(speed, lag):
    x = np.random.default_rng(32).uniform(-1, 1, (3000, 2))
    pivot, first, count = drift.drift_geometry(3000)
    w = direct_warp(x, speed - 1, pivot, first, count)
    n = np.arange(math.ceil(pivot + (2999 - pivot) / speed + lag + 1))
    expected = np.sinc(n[:, None] - lag - np.arange(first, first + count)[None, :]) @ w
    y = drift.warp(x, speed, lag)
    assert y.shape == expected.shape and np.allclose(y, expected, rtol=0, atol=1e-11)


@pytest.mark.parametrize("frames, reference_frames", [(1, 1), (3000, 500), (500, 3000), (100000, 70000)])
def test_longest_aligned_bounds_the_latest_slowest_warp_the_search_can_choose(frames, reference_frames):
    x = np.random.default_rng(33).uniform(-1, 1, (frames, 2))
    _, first, _ = drift.drift_geometry(frames)
    lag = reference_frames - 1 - first  # the latest the search goes: the warp's first frame meets the reference's last
    longest = drift.longest_aligned(frames, reference_frames)
    for speed in [1 - drift.MAX_DRIFT, 1.0, 1 + drift.MAX_DRIFT]:
        assert len(drift.warp(x, speed, lag)) <= longest
        assert len(drift.warp_soxr(x, speed, lag, "HQ")) <= longest
    assert longest - len(drift.warp(x, 1 - drift.MAX_DRIFT, lag)) <= drift.DRIFT_PAD + 3e-3 * frames + 8


def test_audio_aligned_past_the_references_end_is_no_longer_than_longest_aligned():
    rng = np.random.default_rng(34)
    reference = smooth_noise(rng, 20000)
    x = np.concatenate((reference[-3000:], smooth_noise(rng, 17000)))  # starts with the reference's end
    y, _, lag, sign = drift.align(x, reference, False)
    assert sign == 1 and abs(lag - 17000) < 1
    assert 37000 <= len(y) <= drift.longest_aligned(20000, 20000)


# --- Bounds ---


def test_energy_above_a_cutoff_bounds_the_spectrum_integral():
    rng = np.random.default_rng(40)
    x = smooth_noise(rng, 300)
    spectrum = drift._Spectrum(x, None, audio._fast_length(2 * 300 - 1), None)
    omega = np.linspace(0, np.pi, 200001)
    power = np.abs(np.exp(-1j * np.outer(omega, np.arange(300))) @ x) ** 2  # |X(ω)|², per channel
    for cutoff in [0.0, 0.3, 1.0, np.pi * 1000 / 1001, np.pi]:
        inside = omega > cutoff
        integral = np.trapezoid(power[inside], omega[inside], axis=0) / np.pi if inside.sum() > 1 else 0
        bound = spectrum.above(cutoff)
        assert np.all(bound >= integral - 1e-6) and np.all(bound <= integral + 1e-3 * spectrum.energy)
    assert np.allclose(spectrum.slope, audio._slope_norms(x, None), rtol=1e-9)
    curve = np.sqrt(np.trapezoid(power * omega[:, None] ** 4, omega, axis=0) / np.pi)
    assert np.all(spectrum.curve >= curve * (1 - 1e-6)) and np.allclose(spectrum.curve, curve, rtol=1e-4)


@pytest.mark.parametrize("numerator, denominator", [(1, 1), (3, 40)])
def test_abel_amplitudes_bound_the_signal_outside_its_file(numerator, denominator):
    rng = np.random.default_rng(41)
    x = rng.standard_normal((200, 2))
    first, last = drift._abel(x, numerator, denominator)
    omega = np.pi * numerator / denominator
    k = np.arange(200)
    for t in [-0.5, -3.25, -40.0, 199.5, 230.75]:
        value = np.sin(omega * (t - k)) / (np.pi * (t - k)) @ x
        distance = -t if t < 0 else t - 199
        amplitude = first if t < 0 else last
        assert np.all(np.abs(value) <= amplitude / (np.pi * distance) + 1e-12)


def test_lag_model_matches_the_direct_sinc_sum():
    rng = np.random.default_rng(42)
    values = rng.standard_normal(5000)
    lags = np.arange(-2000, 3000)
    for centre, reach in [(17, 0.5), (-1990, 3.0), (2500, 16.0)]:
        model = drift._lag_model(values, -2000, centre, reach, None)
        phi = np.linspace(-reach, reach, 37)
        r, slope = model(phi)
        direct = np.array([values @ np.sinc(centre + p - lags) for p in phi])
        assert np.allclose(r, direct, rtol=0, atol=1e-11)
        h = 1e-6
        numeric = np.array([values @ (np.sinc(centre + p + h - lags) - np.sinc(centre + p - h - lags)) / (2 * h)
                            for p in phi])
        assert np.allclose(slope, numeric, rtol=0, atol=1e-6)


def test_a_coarse_level_bounds_the_full_rate_correlation():
    # |C(ε, τ)| ≤ K·|C_K(ε, τ/K)| + E_K at every whole coarse lag, for audio with plenty above the coarse band.
    rng = np.random.default_rng(43)
    frames = drift.DRIFT_SHORTEST * 4 + 100
    x = smooth_noise(rng, frames)
    warped = drift.warp(x, 1 + 2e-4, 31.0)
    reference = smooth_noise(rng, len(warped)) + 0.5 * warped
    search = drift._Search(x, reference, None)
    search.best = math.inf  # so that the level isn't skipped
    level = search._coarse(4)
    assert level is not None and level.scale == 4
    for epsilon in [-1e-3, 0.0, 2e-4, 7.5e-4]:
        coarse = level.slice(epsilon)
        full = search.full.slice(epsilon)
        s = np.arange(len(coarse.values))
        tau = level.scale * (level.lag_first + s + level.offset)
        index = tau + search.first - search.full.lag_first
        inside = (index >= 0) & (index < len(full.values))
        bound = level.scale * np.abs(coarse.values[inside]) + level.error
        assert np.all(np.abs(full.values[index[inside]]) <= bound)


# --- The search ---


@pytest.mark.parametrize("frames, reference_frames", [(13, 29), (29, 13)])
def test_find_speed_and_offset_beats_a_brute_force_search(frames, reference_frames):
    # Speeds 1/40 of the range apart and lags 1/32 of a sample apart, from the definitions summed directly.
    rng = np.random.default_rng(frames * reference_frames)
    for _ in range(2):
        x, reference = rng.normal(size=(frames, 2)), rng.normal(size=(reference_frames, 2))
        taus = np.linspace(-(frames + 2), reference_frames + 2, 32 * (frames + reference_frames + 4) + 1)
        best = max(objective(x, reference, e, taus).max() for e in np.linspace(-1e-3, 1e-3, 41))
        speed, lag, sign = drift.find_speed_and_offset(x, reference, False)
        assert abs(speed - 1) <= drift.MAX_DRIFT * (1 + 1e-12)
        assert objective(x, reference, speed - 1, [lag])[0] >= best - 1e-9 and sign != 0


def test_find_speed_and_offset_recovers_a_known_speed_and_lag():
    rng = np.random.default_rng(50)
    x = smooth_noise(rng, 20000)
    epsilon, lag = 3.3e-4, 57.25
    pivot, first, count = drift.drift_geometry(20000)
    reference = audio.shift(drift._Warper(x, pivot, first, count).warp(epsilon), lag + first)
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
    reference = audio.shift(x, 17.0)
    speed, lag, sign = drift.find_speed_and_offset(x, reference, False)
    assert (speed, lag, sign) == (1.0, *audio.find_offset(x, reference, False))


def test_phat_at_speed_one_is_find_offset_s():
    rng = np.random.default_rng(54)
    x = smooth_noise(rng, 2000)
    reference = audio.shift(x, 9.0)
    speed, lag, sign = drift.find_speed_and_offset(x, reference, True)
    assert (speed, lag, sign) == (1.0, *audio.find_offset(x, reference, True))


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

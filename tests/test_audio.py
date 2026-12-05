import math
import re
import struct

import numpy as np
import pytest
import soundfile

import audio
from editor import AUDIO_FILTER


def direct_resample(x: np.ndarray, rate_in: int, rate_out: int) -> np.ndarray:
    """The Whittaker–Shannon sum evaluated term by term: the definition resample() must match."""
    g = math.gcd(rate_in, rate_out)
    up, down = rate_out // g, rate_in // g
    fc = min(1.0, up / down)
    k = np.arange(len(x))
    out = np.empty((audio.resampled_length(len(x), rate_in, rate_out), x.shape[1]))
    for n in range(len(out)):
        out[n] = fc * np.sinc(fc * (n * down / up - k)) @ x
    return out


# --- Resampling ---


@pytest.mark.parametrize("rate_in", [8000, 22050, 32000, 48000, 88200, 96000])
def test_resample_matches_the_direct_sinc_sum(rate_in):
    x = np.random.default_rng(rate_in).uniform(-1, 1, (1500, 2))  # white noise: energy right up to Nyquist
    y = audio.resample(x, rate_in, audio.RATE)
    assert y.shape == (audio.resampled_length(1500, rate_in, audio.RATE), 2)
    assert np.max(np.abs(y - direct_resample(x, rate_in, audio.RATE))) < 1e-11


def test_resample_handles_files_shorter_than_the_near_window():
    x = np.random.default_rng(0).uniform(-1, 1, (5, 2))
    assert np.allclose(audio.resample(x, 48000, audio.RATE), direct_resample(x, 48000, audio.RATE), atol=1e-12)


def test_upsampling_by_two_keeps_the_original_samples_exactly():
    x = np.random.default_rng(1).uniform(-1, 1, (1000, 2))
    y = audio.resample(x, 22050, 44100)
    assert np.array_equal(y[0::2], x)


def test_resampling_to_the_same_rate_copies():
    x = np.ones((10, 2))
    y = audio.resample(x, audio.RATE, audio.RATE)
    assert np.array_equal(y, x) and y is not x


def test_resampled_length_covers_the_same_duration():
    assert audio.resampled_length(48000, 48000, 44100) == 44100
    assert audio.resampled_length(1, 48000, 44100) == 1
    assert audio.resampled_length(161, 48000, 44100) == 148  # 160 input samples = 147 output samples


def test_resample_can_be_cancelled():
    with pytest.raises(audio.Cancelled):
        audio.resample(np.zeros((1000, 2)), 48000, audio.RATE, cancelled=lambda: True)


@pytest.mark.parametrize("rate_in", [22050, 48000, 88200, 96000])
@pytest.mark.parametrize("frames", [1, 2, 147, 1000, 4801])
def test_resample_soxr_gives_as_many_frames_as_resample(rate_in, frames):
    x = np.random.default_rng(frames).standard_normal((frames, 2))
    y = audio.resample_soxr(x, rate_in, audio.RATE, "VHQ")
    assert y.shape == (audio.resampled_length(frames, rate_in, audio.RATE), 2)
    assert y.dtype == np.float64 and y.flags.c_contiguous


# The most each preset may differ from the exact resampler on a smooth tone, well below its top end.
SOXR_TOLERANCE = {"VHQ": 1e-8, "HQ": 2e-6, "MQ": 5e-5, "LQ": 5e-5, "QQ": 0.1}


@pytest.mark.parametrize("quality", audio.SOXR_QUALITIES)
@pytest.mark.parametrize("rate_in", [22050, 48000, 96000])
def test_resample_soxr_presets_stay_close_to_exact(quality, rate_in):
    frames = rate_in // 5
    t = np.arange(frames) / rate_in
    fade = np.sin(np.pi * np.arange(frames) / (frames - 1)) ** 2  # no sudden start or end, which isn't smooth
    x = fade[:, None] * np.stack([np.sin(2 * np.pi * 1000 * t), 0.5 * np.sin(2 * np.pi * 5000 * t + 1)], axis=1)
    error = np.abs(audio.resample_soxr(x, rate_in, audio.RATE, quality) - audio.resample(x, rate_in, audio.RATE))
    assert error.max() < SOXR_TOLERANCE[quality]


def test_resample_soxr_at_the_same_rate_copies():
    x = np.ones((10, 2))
    y = audio.resample_soxr(x, audio.RATE, audio.RATE, "VHQ")
    assert np.array_equal(y, x) and y is not x


def test_resample_soxr_rejects_unknown_quality_and_can_be_cancelled():
    with pytest.raises(ValueError):
        audio.resample_soxr(np.zeros((10, 2)), 48000, audio.RATE, "best")
    with pytest.raises(audio.Cancelled):
        audio.resample_soxr(np.zeros((1000, 2)), 48000, audio.RATE, "VHQ", cancelled=lambda: True)


# --- Center/side splits ---


def energy(x: np.ndarray) -> float:
    return float(np.sum(x ** 2))


def test_mid_plus_side_gives_back_the_input():
    x = np.random.default_rng(2).uniform(-1, 1, (10000, 2))
    mid, side = audio.split_paulus_torcoli(x)
    assert mid.shape == side.shape == x.shape
    assert np.allclose(mid + side, x, rtol=0, atol=1e-15)
    assert np.array_equal(mid[:, 0], mid[:, 1])  # mid is mono


def test_mono_material_is_all_mid_exactly():
    noise = np.random.default_rng(3).normal(0, 0.3, 20000)
    x = np.column_stack((noise, noise))
    mid, side = audio.split_paulus_torcoli(x)
    assert np.array_equal(mid, x) and not side.any()


def test_center_is_separated_from_sides_at_other_frequencies():
    t = np.arange(2 * audio.RATE) / audio.RATE
    center = 0.3 * np.sin(2 * np.pi * 440 * t) + 0.2 * np.sin(2 * np.pi * 1320 * t)
    left_only, right_only = 0.25 * np.sin(2 * np.pi * 3000 * t), 0.2 * np.sin(2 * np.pi * 5000 * t)
    x = np.column_stack((left_only + center, right_only + center))
    mid, side = audio.split_paulus_torcoli(x)
    inner = slice(audio.FRAME, -audio.FRAME)  # away from the ends, where tones start and stop abruptly
    assert energy(mid[inner, 0] - center[inner]) < 1e-4 * energy(center[inner])
    assert energy(side[inner, 0] - left_only[inner]) < 1e-4 * energy(left_only[inner])
    assert energy(side[inner, 1] - right_only[inner]) < 1e-4 * energy(right_only[inner])


def test_center_estimate_of_overlapping_noise_approaches_the_wiener_bound():
    rng = np.random.default_rng(4)
    n = 4 * audio.RATE
    pc, pa, pb = 0.09, 0.04, 0.01  # powers of center, left-only and right-only
    center, left_only, right_only = (rng.normal(0, np.sqrt(p), n) for p in (pc, pa, pb))
    x = np.column_stack((left_only + center, right_only + center))
    mid, _ = audio.split_paulus_torcoli(x)
    error = energy(mid[:, 0] - center) / n
    best = pc * pa * pb / (pa * pb + pc * (pa + pb))  # the error of the Wiener estimate with known powers
    plain = (pa + pb) / 4                            # the error of (L + R)/2
    assert best < error < plain
    assert error < 1.6 * best  # the covariances are estimated from only 5 frames, so some error remains


def test_one_sided_and_out_of_phase_material_is_all_side():
    signal = np.random.default_rng(5).normal(0, 0.3, 20000)
    for x in (np.column_stack((signal, np.zeros_like(signal))), np.column_stack((signal, -signal))):
        mid, side = audio.split_paulus_torcoli(x)
        assert energy(mid) < 1e-6 * energy(x)
        assert np.allclose(side, x, rtol=0, atol=1e-12)


def test_split_handles_input_shorter_than_a_frame():
    x = np.random.default_rng(6).uniform(-1, 1, (10, 2))
    mid, side = audio.split_paulus_torcoli(x)
    assert mid.shape == (10, 2) and np.allclose(mid + side, x, rtol=0, atol=1e-15)


@pytest.mark.parametrize("rate", [44100, 96000])
def test_split_blocks_join_seamlessly(monkeypatch, rate):
    x = np.random.default_rng(7).uniform(-1, 1, (20000, 2))
    whole, _ = audio.split_paulus_torcoli(x, rate=rate)
    monkeypatch.setattr(audio, "SPLIT_BLOCK", 6)
    blocked, _ = audio.split_paulus_torcoli(x, rate=rate)
    assert np.array_equal(blocked, whole)


@pytest.mark.parametrize("rate, frame", [(44100, 1024), (48000, 1024), (88200, 2048), (96000, 2048),
                                         (176400, 4096), (192000, 4096)])
def test_split_windows_last_about_as_long_at_any_rate(rate, frame):
    assert audio._split_frame(rate) == frame


def test_split_separates_the_center_at_a_high_rate():
    rate = 192000
    t = np.arange(rate) / rate
    center = 0.3 * np.sin(2 * np.pi * 440 * t)
    left_only = 0.25 * np.sin(2 * np.pi * 3000 * t)
    x = np.column_stack((left_only + center, center))
    mid, side = audio.split_paulus_torcoli(x, rate=rate)
    inner = slice(4 * audio.FRAME, -4 * audio.FRAME)
    assert energy(mid[inner, 0] - center[inner]) < 1e-4 * energy(center[inner])
    assert energy(side[inner, 0] - left_only[inner]) < 1e-4 * energy(left_only[inner])


def test_mid_side_split_has_mono_side_inverted_on_the_right():
    x = np.random.default_rng(8).uniform(-1, 1, (10000, 2))
    mid, side = audio.split_mid_side(x)
    assert np.allclose(mid + side, x, rtol=0, atol=1e-15)
    assert np.array_equal(mid[:, 0], (x[:, 0] + x[:, 1]) / 2) and np.array_equal(mid[:, 0], mid[:, 1])
    assert np.array_equal(side[:, 0], -side[:, 1])


@pytest.mark.parametrize("channels", [(0, 1), (0,), (1,)])
def test_invert_flips_only_the_given_channels(channels):
    x = np.random.default_rng(9).uniform(-1, 1, (1000, 2))
    original = x.copy()
    y = audio.invert(x, channels)
    assert np.array_equal(x, original)  # the input is left alone
    for channel in range(2):
        expected = -x[:, channel] if channel in channels else x[:, channel]
        assert np.array_equal(y[:, channel], expected)


@pytest.mark.parametrize("left", [0, 1, None])
@pytest.mark.parametrize("right", [0, 1, None])
def test_route_channels_takes_each_side_from_a_channel_or_their_average(left, right):
    x = np.random.default_rng(10).uniform(-1, 1, (1000, 2))
    original = x.copy()
    y = audio.route_channels(x, left, right)
    assert np.array_equal(x, original)  # the input is left alone
    mono = (x[:, 0] + x[:, 1]) / 2
    for channel, taken in enumerate((left, right)):
        assert np.array_equal(y[:, channel], mono if taken is None else x[:, taken])


def test_gain_scales_by_decibels():
    x = np.random.default_rng(11).uniform(-1, 1, (1000, 2))
    original = x.copy()
    assert np.allclose(audio.gain(x, -6.0206), x / 2, atol=1e-6)
    assert np.allclose(audio.gain(x, 20), x * 10)
    assert np.array_equal(audio.gain(x, 0), x)
    assert np.array_equal(x, original)  # the input is left alone


def test_matching_gain_is_the_least_squares_gain_with_polarity_left_alone():
    rng = np.random.default_rng(13)
    reference, other = rng.uniform(-1, 1, (1000, 2)), rng.uniform(-1, 1, (1000, 2))
    assert audio.matching_gain(reference / 2, reference) == pytest.approx((2.0, 1))
    assert audio.matching_gain(-reference / 2, reference) == pytest.approx((2.0, -1))  # the gain as if matched
    x = reference / 2 + other / 10
    g, sign = audio.matching_gain(x, reference)

    def residual(gain):
        return np.sum((reference - gain * x) ** 2)

    assert sign == 1 and residual(g) < residual(g * 1.001) and residual(g) < residual(g * 0.999)
    # One gain for both channels: the left at half, the right as it is, meet in between.
    g, _ = audio.matching_gain(reference * [0.5, 1.0], reference)
    assert 1 < g < 2


def test_matching_gain_pads_the_shorter_input_with_silence():
    reference = np.random.default_rng(14).uniform(-1, 1, (1000, 2))
    x = np.vstack((reference[:600] / 2, reference[:400]))  # past the reference's end, x's energy still counts
    expected = np.vdot(reference[:600], x[:600]) / np.vdot(x, x)
    assert audio.matching_gain(x[:600], reference) == pytest.approx((2.0, 1))
    assert audio.matching_gain(x, reference[:600]) == pytest.approx((expected, 1))


def test_matching_gain_of_silence_is_zero():
    x = np.random.default_rng(15).uniform(-1, 1, (1000, 2))
    assert audio.matching_gain(np.zeros((1000, 2)), x) == (0.0, 0)
    assert audio.matching_gain(x, np.zeros((1000, 2))) == (0.0, 0)


def test_pan_turns_down_the_other_channel():
    x = np.random.default_rng(12).uniform(-1, 1, (1000, 2))
    original = x.copy()
    assert np.array_equal(audio.pan(x, 0), x)
    left = audio.pan(x, -1)
    assert np.array_equal(left[:, 0], x[:, 0]) and not left[:, 1].any()
    right = audio.pan(x, 0.5)
    assert np.allclose(right[:, 0], x[:, 0] * np.tan(np.pi / 8)) and np.array_equal(right[:, 1], x[:, 1])
    assert np.array_equal(x, original)  # the input is left alone


@pytest.mark.parametrize("position", [-0.8, -0.3, 0.25, 0.9])
def test_pan_places_a_mono_sound_as_the_constant_power_law_does(position):
    gains = audio.pan(np.ones((1, 2)), position)[0]
    angle = (position + 1) * np.pi / 4  # the constant-power law's left and right gains are cos and sin of this
    assert gains.max() == 1
    assert np.isclose(gains[1] / gains[0], np.tan(angle))


def test_mix_adds_and_subtracts():
    rng = np.random.default_rng(10)
    a, b, c = (rng.uniform(-1, 1, (1000, 2)) for _ in range(3))
    originals = a.copy(), b.copy(), c.copy()
    assert np.allclose(audio.mix([a, b, c], [False, True, False]), a - b + c, rtol=0, atol=1e-15)
    assert all(np.array_equal(x, o) for x, o in zip((a, b, c), originals, strict=True))  # the inputs are left alone
    assert np.array_equal(audio.mix([a], [True]), -a)


@pytest.mark.parametrize("a_frames, b_frames", [(1000, 600), (600, 1000)])
def test_mix_pads_shorter_tracks_with_silence(a_frames, b_frames):
    rng = np.random.default_rng(11)
    a, b = rng.uniform(-1, 1, (a_frames, 2)), rng.uniform(-1, 1, (b_frames, 2))
    y = audio.mix([a, b], [False, True])
    assert len(y) == 1000
    padded_a, padded_b = np.zeros((1000, 2)), np.zeros((1000, 2))
    padded_a[:a_frames], padded_b[:b_frames] = a, b
    assert np.array_equal(y, padded_a - padded_b)


def test_split_can_be_cancelled():
    with pytest.raises(audio.Cancelled):
        audio.split_paulus_torcoli(np.zeros((1000, 2)), cancelled=lambda: True)


# --- Alignment ---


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
    assert audio.find_offset(x, reference, phat) == (lag, 1)
    assert audio.find_offset(x, -reference, phat) == (lag, -1)


@pytest.mark.parametrize("phat", [True, False])
@pytest.mark.parametrize("lag", [1234, -987])
def test_a_copy_cut_to_fit_lands_close_to_the_lag(phat, lag):
    # Cutting the copy short moves the best fit slightly off the whole lag.
    x = np.random.default_rng(20).uniform(-1, 1, (8000, 2))
    found, sign = audio.find_offset(x, placed(x, lag, 9000), phat)
    assert sign == 1 and abs(found - lag) < 1e-3


def test_cross_correlation_recovers_a_fractional_lag():
    # Smoothing makes the noise fade towards the top of the band, so its sinc tails die out fast and the silent
    # margins hold them: the reference is then x delayed by exactly 300.3 samples, for practical purposes.
    rng = np.random.default_rng(25)
    core = np.column_stack([np.convolve(rng.normal(size=1000), [1, 3, 3, 1]) / 8 for _ in range(2)])
    x = np.concatenate((np.zeros((200, 2)), core, np.zeros((200, 2))))
    n = np.arange(len(x) + 500)
    reference = np.sinc(n[:, None] - 300.3 - np.arange(len(x))[None, :]) @ x
    lag, sign = audio.find_offset(x, reference, phat=False)
    assert sign == 1 and abs(lag - 300.3) < 1e-6


def test_gcc_phat_recovers_a_fractional_lag():
    # An impulse against an impulse moved 123.4 samples by the size-N DFT itself: every W[k] is e^(−2πik·123.4/N),
    # so r(τ) peaks exactly at 123.4.
    size = 301
    x = np.ones((1, 2))
    t = np.arange(size) - 123.4
    reference = np.repeat((np.sin(np.pi * t) / (size * np.sin(np.pi * t / size)))[:, None], 2, axis=1)
    lag, sign = audio.find_offset(x, reference, phat=True)
    assert sign == 1 and abs(lag - 123.4) < 1e-8


def test_the_search_is_global_not_local():
    # With an impulse for x, r is the reference itself. The best whole lag is 150 (r = 1), but between 400 and 401
    # sits an apex of 1.2 whose samples are only 0.76: refining around 150 would miss it.
    r = np.zeros(600)
    r[150] = 1
    r += 1.2 * np.sinc(np.arange(600) - 400.5)
    assert np.argmax(np.abs(r)) == 150
    lag, sign = audio.find_offset(np.ones((1, 2)), np.repeat(r[:, None] / 2, 2, axis=1), phat=False)
    assert sign == 1 and abs(lag - 400.5) < 1e-2


@pytest.mark.parametrize("phat", [True, False])
@pytest.mark.parametrize("frames, reference_frames", [(5, 9), (9, 5), (1, 7), (7, 1), (1, 1)])
def test_find_offset_reaches_both_extreme_lags(phat, frames, reference_frames):
    x, reference = np.zeros((frames, 2)), np.zeros((reference_frames, 2))
    x[0], reference[-1] = 1, 1  # they overlap only at the latest lag
    assert audio.find_offset(x, reference, phat) == (reference_frames - 1, 1)
    x[:], reference[:] = 0, 0
    x[-1], reference[0] = 1, 1  # and only at the earliest
    assert audio.find_offset(x, reference, phat) == (-(frames - 1), 1)


@pytest.mark.parametrize("frames, reference_frames", [(5, 9), (9, 5), (1, 7), (7, 1), (1, 1)])
def test_longest_aligned_is_how_long_the_latest_lag_makes_a_file(frames, reference_frames):
    x, reference = np.zeros((frames, 2)), np.zeros((reference_frames, 2))
    x[0], reference[-1] = 1, 1
    lag, _ = audio.find_offset(x, reference, False)
    assert len(audio.shift(x, lag)) == audio.longest_aligned(frames, reference_frames)
    assert len(audio.shift(x, lag - 0.5)) <= audio.longest_aligned(frames, reference_frames)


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
        lag, sign = audio.find_offset(x, reference, phat)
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
        assert audio.find_offset(x, reference, phat=False, subsample=False) == (lag, 1 if r[lag] > 0 else -1)


@pytest.mark.parametrize("phat", [True, False])
def test_whole_sample_search_ignores_peaks_between_samples(phat):
    # A copy cut to fit, whose best fit is a little off the whole lag, still gives exactly the whole lag.
    x = np.random.default_rng(20).uniform(-1, 1, (8000, 2))
    assert audio.find_offset(x, placed(x, 1234, 9000), phat, subsample=False) == (1234, 1)


def test_whole_sample_ties_go_to_the_smallest_then_the_positive_lag():
    one = np.ones((1, 2))
    assert audio.find_offset(one, np.ones((2, 2)), phat=False, subsample=False) == (0, 1)  # lags 0 and 1 tie
    x = np.array([[1.0, 1.0], [0.0, 0.0], [1.0, 1.0]])
    reference = np.array([[0.0, 0.0], [1.0, 1.0]])
    assert audio.find_offset(x, reference, phat=False, subsample=False) == (1, 1)  # lags −1 and 1 tie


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
    audio.find_offset(x, reference, phat=True)
    assert np.allclose(seen[0], expected, rtol=0, atol=1e-12)


@pytest.mark.parametrize("phat", [True, False])
def test_shared_lag_uses_both_channels(phat):
    rng = np.random.default_rng(22)
    x = np.column_stack((rng.uniform(-1, 1, 8000), np.zeros(8000)))
    reference = placed(x[:, ::-1], 300, 9000)  # left of x in the right of the reference: nothing in common
    assert audio.find_offset(x, reference, phat) == (0, 0)
    side = np.column_stack((x[:, 0], -x[:, 0]))  # out of phase, which a mono downmix couldn't see
    assert audio.find_offset(side, placed(side, 300, 9000), phat) == (300, 1)


def test_equal_neighbours_meet_half_way_and_ties_go_to_the_positive_lag():
    # r is 2 at lags 0 and 1 and nothing else: the maximum, 8/π, is half-way between them.
    lag, sign = audio.find_offset(np.ones((1, 2)), np.ones((2, 2)), phat=False)
    assert sign == 1 and abs(lag - 0.5) < 1e-9
    # r is 1 at lags −1 and 1: the sum of the two sincs peaks at about ±1.126, an exact tie.
    x = np.array([[1.0, 1.0], [0.0, 0.0], [1.0, 1.0]])
    lag, sign = audio.find_offset(x, np.array([[0.0, 0.0], [1.0, 1.0], [0.0, 0.0]]), phat=False)
    taus = np.linspace(1, 1.25, 25001)
    peak = taus[np.argmax(sinc_correlation(x, np.array([[0.0, 0.0], [1.0, 1.0], [0.0, 0.0]]), taus))]
    assert sign == 1 and abs(lag - peak) < 1e-5


@pytest.mark.parametrize("phat", [True, False])
def test_nothing_in_common_gives_no_lag(phat):
    noise = np.random.default_rng(23).uniform(-1, 1, (1000, 2))
    assert audio.find_offset(noise, np.zeros((500, 2)), phat) == (0, 0)
    assert audio.find_offset(np.zeros((500, 2)), noise, phat) == (0, 0)
    side = np.column_stack((noise[:, 0], -noise[:, 0]))
    mono = np.repeat(noise[:, 1:], 2, axis=1)  # a mono file, read onto both channels
    assert audio.find_offset(side, mono, phat) == (0, 0)


@pytest.mark.parametrize("phat", [True, False])
def test_find_offset_can_be_cancelled(phat):
    with pytest.raises(audio.Cancelled):
        audio.find_offset(np.ones((100, 2)), np.ones((100, 2)), phat, cancelled=lambda: True)


def test_shift_moves_audio_without_changing_it():
    x = np.random.default_rng(24).uniform(-1, 1, (100, 2))
    later = audio.shift(x, 30)
    assert len(later) == 130 and not later[:30].any() and np.array_equal(later[30:], x)
    earlier = audio.shift(x, -30)
    assert np.array_equal(earlier, x[30:])
    assert np.array_equal(audio.shift(x, -99), x[99:])
    unchanged = audio.shift(x, 0)
    assert np.array_equal(unchanged, x) and unchanged is not x
    assert np.array_equal(audio.shift(x, 30.0), later)  # a whole lag given as a float


@pytest.mark.parametrize("lag", [7.3, -4.6, 0.5, -0.5, 2.999, -99.25])
def test_shift_by_a_fraction_is_band_limited_interpolation(lag):
    x = np.random.default_rng(26).uniform(-1, 1, (100, 2))
    y = audio.shift(x, lag)
    n = np.arange(math.ceil(len(x) + lag))
    expected = np.sinc(n[:, None] - lag - np.arange(len(x))[None, :]) @ x
    assert y.shape == expected.shape and np.allclose(y, expected, rtol=0, atol=1e-12)


def test_shift_can_be_cancelled():
    with pytest.raises(audio.Cancelled):
        audio.shift(np.ones((100, 2)), 0.5, cancelled=lambda: True)


# --- Workers and exact pieces ---


@pytest.mark.parametrize("count", [1, 7, 128, 129, 1000, (1 << 16) + 1, 3 * (1 << 16) - 5, 1 << 20])
def test_pairwise_pieces_add_up_to_numpys_sum_exactly(count):
    rng = np.random.default_rng(count)
    values = rng.standard_normal(count) * np.exp(rng.uniform(-20, 20, count))  # magnitudes far apart, so order shows
    sums = [values[low:high].sum() for low, high in audio._pairwise_leaves(count)]
    assert audio._pairwise_join(sums, count) == values.sum()


def test_far_sums_match_a_sum_over_each_block(monkeypatch):
    monkeypatch.setattr(audio, "FAR_BLOCK", 3 * (1 << 16) + 11)  # two blocks, the second short
    values = np.random.default_rng(0).standard_normal(5 * (1 << 16))
    offset, nearest, terms = 70_000, 40, 6
    expected = np.zeros(terms)
    for start in range(0, len(values), audio.FAR_BLOCK):
        j = offset - np.arange(start, min(start + audio.FAR_BLOCK, len(values)))
        inverse = np.where(np.abs(j) >= nearest, 1 / np.where(j == 0, 1, j), 0.0)
        term = np.where(j % 2, -1.0, 1.0) * values[start:start + len(j)] * inverse
        for s in range(terms):
            expected[s] += term.sum()
            term *= inverse
    assert audio._far_sums(values, offset, nearest, terms, None).tobytes() == expected.tobytes()


def test_power_sums_match_summing_each_power_of_the_whole():
    rng = np.random.default_rng(0)
    term, ratio = rng.standard_normal(700_001), rng.uniform(0.5, 1.5, 700_001)
    original = term.copy()
    expected, power = [], term.copy()
    for _ in range(5):
        expected.append(power.sum())
        power *= ratio
    assert np.array(audio._power_sums(term, ratio, 5)).tobytes() == np.array(expected).tobytes()
    assert np.array_equal(term, original)


def test_elementwise_matches_the_whole_array_exactly():
    angles = np.random.default_rng(0).uniform(-1e3, 1e3, 1_000_003)
    assert audio._elementwise(np.sin, angles).tobytes() == np.sin(angles).tobytes()


def test_parallel_called_from_a_worker_runs_there():
    assert audio._parallel(lambda i: audio._parallel(lambda j: i * j, range(3)), range(4)) == [
        [i * j for j in range(3)] for i in range(4)]


# --- Reading ---


def audio_extensions() -> list[str]:
    """The extensions the file picker offers."""
    return re.findall(r"\*\.(\w+)", AUDIO_FILTER.split(";;")[0])


WRITE_FORMATS = {  # how to make a test file for each extension
    "aif": ("AIFF", "PCM_16", 44100),
    "aiff": ("AIFF", "PCM_24", 44100),
    "flac": ("FLAC", "PCM_16", 44100),
    "mp3": ("MP3", "MPEG_LAYER_III", 44100),
    "ogg": ("OGG", "VORBIS", 44100),
    "opus": ("OGG", "OPUS", 48000),
    "wav": ("WAV", "FLOAT", 44100),
}


def test_every_offered_format_has_a_read_test():
    assert sorted(audio_extensions()) == sorted(WRITE_FORMATS)


@pytest.mark.parametrize("extension", sorted(WRITE_FORMATS))
def test_every_offered_format_can_be_read(tmp_path, extension):
    file_format, subtype, rate = WRITE_FORMATS[extension]
    path = tmp_path / f"tone.{extension}"
    t = np.arange(rate) / rate
    tone = 0.5 * np.column_stack((np.sin(2 * np.pi * 440 * t), np.sin(2 * np.pi * 660 * t)))
    soundfile.write(path, tone, rate, format=file_format, subtype=subtype)

    assert audio.info(str(path))[:2] == (rate, 2)
    data, read_rate, channels = audio.read(str(path))
    assert read_rate == rate and channels == 2 and data.dtype == np.float64 and data.shape[1] == 2
    assert 0.3 < np.max(np.abs(data)) < 0.7  # the tone, not silence or garbage


def test_mono_files_are_copied_to_both_channels(tmp_path):
    path = tmp_path / "mono.wav"
    soundfile.write(path, np.linspace(-0.5, 0.5, 100), 44100, subtype="FLOAT")
    data, _, channels = audio.read(str(path))
    assert channels == 1 and np.array_equal(data[:, 0], data[:, 1])


def test_rf64_wavs_can_be_read(tmp_path):
    path = tmp_path / "long.wav"  # RF64 files keep the .wav extension
    samples = np.random.default_rng(5).uniform(-1, 1, (1000, 2))
    soundfile.write(path, samples, 48000, format="RF64", subtype="FLOAT")
    assert audio.info(str(path))[:2] == (48000, 2)
    data, rate, channels = audio.read(str(path))
    assert rate == 48000 and channels == 2
    assert np.array_equal(data, samples.astype(np.float32))


def test_more_than_two_channels_is_an_error(tmp_path):
    path = tmp_path / "surround.wav"
    soundfile.write(path, np.zeros((100, 6)), 44100)
    with pytest.raises(audio.AudioError, match=re.escape("too many channels: (has 6, expected 1 or 2)")):
        audio.read(str(path))


@pytest.mark.parametrize("extension", ["wav", "aiff", "ogg"])  # the formats libsndfile opens when empty
def test_files_with_no_samples_are_an_error(tmp_path, extension):
    file_format, subtype, rate = WRITE_FORMATS[extension]
    path = tmp_path / f"empty.{extension}"
    soundfile.write(path, np.zeros((0, 2)), rate, format=file_format, subtype=subtype)
    with pytest.raises(audio.AudioError, match="couldn't be read as audio"):
        audio.info(str(path))
    with pytest.raises(audio.AudioError, match="couldn't be read as audio"):
        audio.read(str(path))


def test_non_audio_files_are_an_error(tmp_path):
    path = tmp_path / "notes.wav"
    path.write_text("not audio")
    with pytest.raises(audio.AudioError):
        audio.info(str(path))
    with pytest.raises(audio.AudioError):
        audio.read(str(path))


# --- Writing ---


def chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    assert data[:4] == b"RIFF" and data[8:12] == b"WAVE"
    assert struct.unpack("<I", data[4:8])[0] == len(data) - 8
    found, pos = [], 12
    while pos < len(data):
        chunk_id, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        found.append((chunk_id, data[pos + 8:pos + 8 + size]))
        pos += 8 + size + size % 2
    return found


def test_wav_is_32_bit_float_with_no_metadata(tmp_path):
    samples = np.random.default_rng(3).uniform(-2, 2, (1000, 2))
    path = tmp_path / "out.wav"
    audio.write_wav(str(path), samples)

    found = chunks(path.read_bytes())
    assert [c for c, _ in found] == [b"fmt ", b"fact", b"data"]
    fmt = struct.unpack("<HHIIHHH", found[0][1])
    assert fmt == (audio.WAVE_FORMAT_IEEE_FLOAT, 2, 44100, 44100 * 8, 8, 32, 0)
    assert struct.unpack("<I", found[1][1]) == (1000,)

    data, rate = soundfile.read(path, dtype="float32")
    assert rate == 44100
    assert np.array_equal(data, samples.astype(np.float32))  # rounded once, and nothing clipped


def rf64_chunks(data: bytes) -> list[tuple[bytes, bytes]]:
    """Chunks of an RF64 file, with the "data" chunk's real size taken from ds64."""
    assert data[:4] == b"RF64" and data[4:8] == b"\xff\xff\xff\xff" and data[8:12] == b"WAVE"
    found, pos, data_size = [], 12, None
    while pos < len(data):
        chunk_id, size = data[pos:pos + 4], struct.unpack("<I", data[pos + 4:pos + 8])[0]
        if chunk_id == b"data":
            assert size == 0xFFFFFFFF
            size = data_size
        found.append((chunk_id, data[pos + 8:pos + 8 + size]))
        if chunk_id == b"ds64":
            riff_size, data_size, frames, table = struct.unpack("<QQQI", found[-1][1])
            assert riff_size == len(data) - 8 and table == 0
        pos += 8 + size + size % 2
    return found


def test_wavs_too_big_for_32_bit_sizes_are_written_as_rf64(tmp_path, monkeypatch):
    samples = np.random.default_rng(4).uniform(-1, 1, (1000, 2))
    monkeypatch.setattr(audio, "MAX_WAV_DATA", 1000 * 8 - 1)  # as if 1000 frames were over 4 GB
    path = tmp_path / "big.wav"
    audio.write_wav(str(path), samples)

    found = rf64_chunks(path.read_bytes())
    assert [c for c, _ in found] == [b"ds64", b"fmt ", b"fact", b"data"]
    assert struct.unpack("<QQQI", found[0][1])[1:3] == (8000, 1000)
    assert struct.unpack("<HHIIHHH", found[1][1])[0] == audio.WAVE_FORMAT_IEEE_FLOAT
    assert struct.unpack("<I", found[2][1]) == (1000,)

    data, rate = soundfile.read(path, dtype="float32")
    assert rate == 44100 and soundfile.info(path).format == "RF64"
    assert np.array_equal(data, samples.astype(np.float32))


def test_wavs_that_fit_stay_plain_wav(tmp_path, monkeypatch):
    monkeypatch.setattr(audio, "MAX_WAV_DATA", 1000 * 8)  # exactly at the limit
    path = tmp_path / "out.wav"
    audio.write_wav(str(path), np.zeros((1000, 2)))
    assert path.read_bytes()[:4] == b"RIFF"


def test_peak_dbfs():
    assert audio.peak_dbfs(np.array([[0.5, -1.0]])) == 0
    assert audio.peak_dbfs(np.array([[2.0, 0.0]])) == pytest.approx(6.0206, abs=1e-4)
    assert audio.peak_dbfs(np.zeros((4, 2))) == -math.inf

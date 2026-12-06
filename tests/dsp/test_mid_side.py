import numpy as np
import pytest

from dsp import audio, mid_side


def energy(x: np.ndarray) -> float:
    return float(np.sum(x ** 2))


def test_mid_plus_side_gives_back_the_input():
    x = np.random.default_rng(2).uniform(-1, 1, (10000, 2))
    mid, side = mid_side.split_paulus_torcoli(x)
    assert mid.shape == side.shape == x.shape
    assert np.allclose(mid + side, x, rtol=0, atol=1e-15)
    assert np.array_equal(mid[:, 0], mid[:, 1])  # mid is mono


def test_mono_material_is_all_mid_exactly():
    noise = np.random.default_rng(3).normal(0, 0.3, 20000)
    x = np.column_stack((noise, noise))
    mid, side = mid_side.split_paulus_torcoli(x)
    assert np.array_equal(mid, x) and not side.any()


def test_center_is_separated_from_sides_at_other_frequencies():
    t = np.arange(2 * audio.RATE) / audio.RATE
    center = 0.3 * np.sin(2 * np.pi * 440 * t) + 0.2 * np.sin(2 * np.pi * 1320 * t)
    left_only, right_only = 0.25 * np.sin(2 * np.pi * 3000 * t), 0.2 * np.sin(2 * np.pi * 5000 * t)
    x = np.column_stack((left_only + center, right_only + center))
    mid, side = mid_side.split_paulus_torcoli(x)
    inner = slice(mid_side.FRAME, -mid_side.FRAME)  # away from the ends, where tones start and stop abruptly
    assert energy(mid[inner, 0] - center[inner]) < 1e-4 * energy(center[inner])
    assert energy(side[inner, 0] - left_only[inner]) < 1e-4 * energy(left_only[inner])
    assert energy(side[inner, 1] - right_only[inner]) < 1e-4 * energy(right_only[inner])


def test_center_estimate_of_overlapping_noise_approaches_the_wiener_bound():
    rng = np.random.default_rng(4)
    n = 4 * audio.RATE
    pc, pa, pb = 0.09, 0.04, 0.01  # powers of center, left-only and right-only
    center, left_only, right_only = (rng.normal(0, np.sqrt(p), n) for p in (pc, pa, pb))
    x = np.column_stack((left_only + center, right_only + center))
    mid, _ = mid_side.split_paulus_torcoli(x)
    error = energy(mid[:, 0] - center) / n
    best = pc * pa * pb / (pa * pb + pc * (pa + pb))  # the error of the Wiener estimate with known powers
    plain = (pa + pb) / 4                            # the error of (L + R)/2
    assert best < error < plain
    assert error < 1.6 * best  # the covariances are estimated from only 5 frames, so some error remains


def test_one_sided_and_out_of_phase_material_is_all_side():
    signal = np.random.default_rng(5).normal(0, 0.3, 20000)
    for x in (np.column_stack((signal, np.zeros_like(signal))), np.column_stack((signal, -signal))):
        mid, side = mid_side.split_paulus_torcoli(x)
        assert energy(mid) < 1e-6 * energy(x)
        assert np.allclose(side, x, rtol=0, atol=1e-12)


def test_split_handles_input_shorter_than_a_frame():
    x = np.random.default_rng(6).uniform(-1, 1, (10, 2))
    mid, side = mid_side.split_paulus_torcoli(x)
    assert mid.shape == (10, 2) and np.allclose(mid + side, x, rtol=0, atol=1e-15)


@pytest.mark.parametrize("rate", [44100, 96000])
def test_split_blocks_join_seamlessly(monkeypatch, rate):
    x = np.random.default_rng(7).uniform(-1, 1, (20000, 2))
    whole, _ = mid_side.split_paulus_torcoli(x, rate=rate)
    monkeypatch.setattr(mid_side, "SPLIT_BLOCK", 6)
    blocked, _ = mid_side.split_paulus_torcoli(x, rate=rate)
    assert np.array_equal(blocked, whole)


@pytest.mark.parametrize("rate, frame", [(44100, 1024), (48000, 1024), (88200, 2048), (96000, 2048),
                                         (176400, 4096), (192000, 4096)])
def test_split_windows_last_about_as_long_at_any_rate(rate, frame):
    assert mid_side.split_frame(rate) == frame


def test_split_separates_the_center_at_a_high_rate():
    rate = 192000
    t = np.arange(rate) / rate
    center = 0.3 * np.sin(2 * np.pi * 440 * t)
    left_only = 0.25 * np.sin(2 * np.pi * 3000 * t)
    x = np.column_stack((left_only + center, center))
    mid, side = mid_side.split_paulus_torcoli(x, rate=rate)
    inner = slice(4 * mid_side.FRAME, -4 * mid_side.FRAME)
    assert energy(mid[inner, 0] - center[inner]) < 1e-4 * energy(center[inner])
    assert energy(side[inner, 0] - left_only[inner]) < 1e-4 * energy(left_only[inner])


def test_mid_side_split_has_mono_side_inverted_on_the_right():
    x = np.random.default_rng(8).uniform(-1, 1, (10000, 2))
    mid, side = mid_side.split_mid_side(x)
    assert np.allclose(mid + side, x, rtol=0, atol=1e-15)
    assert np.array_equal(mid[:, 0], (x[:, 0] + x[:, 1]) / 2) and np.array_equal(mid[:, 0], mid[:, 1])
    assert np.array_equal(side[:, 0], -side[:, 1])


def test_split_can_be_cancelled():
    with pytest.raises(audio.Cancelled):
        mid_side.split_paulus_torcoli(np.zeros((1000, 2)), cancelled=lambda: True)

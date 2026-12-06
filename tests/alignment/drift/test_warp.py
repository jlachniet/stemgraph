import math

import numpy as np
import pytest

from alignment.drift import drift, geometry, warper
from alignment.lag import search
from drift_helpers import direct_warp, smooth_noise


@pytest.mark.parametrize("frames", [1, 5, 40, 3000])
@pytest.mark.parametrize("epsilon", [1e-3, -1e-3, 3.7e-4, -2.2e-5])
def test_warp_matches_the_direct_sinc_sum(frames, epsilon):
    x = np.random.default_rng(frames).uniform(-1, 1, (frames, 2))
    pivot, first, count = geometry.drift_geometry(frames)
    w = warper.Warper(x, pivot, first, count).warp(epsilon)
    assert w.shape == (count, 2)
    assert np.max(np.abs(w - direct_warp(x, epsilon, pivot, first, count))) < 1e-13


def test_warp_at_speed_one_is_the_file_with_silent_margins():
    x = np.random.default_rng(30).uniform(-1, 1, (5000, 2))
    pivot, first, count = geometry.drift_geometry(5000)
    w = warper.Warper(x, pivot, first, count).warp(0.0)
    margin = -first
    assert np.array_equal(w[margin:margin + 5000], x) and not w[:margin].any() and not w[margin + 5000:].any()


@pytest.mark.parametrize("frames", [1, 2, 101, 100000, 3_000_000])
def test_warp_covers_the_file_and_its_padding_at_every_speed_in_range(frames):
    pivot, first, count = geometry.drift_geometry(frames)
    last = first + count - 1
    assert abs(pivot - (frames - 1) / 2) <= max(1, frames / (2 * geometry.DRIFT_SHORTEST))
    for epsilon in [-geometry.MAX_DRIFT, geometry.MAX_DRIFT]:
        assert first + epsilon * (first - pivot) <= -geometry.DRIFT_PAD
        assert last + epsilon * (last - pivot) >= frames - 1 + geometry.DRIFT_PAD


def test_the_pivot_is_a_multiple_of_every_coarse_factor_the_file_can_take():
    for frames in [4095 * 4, 4096 * 4, 4096 * 64 + 5, 4096 * 256 + 77]:
        pivot, _, _ = geometry.drift_geometry(frames)
        for factor in geometry.DRIFT_LEVELS:
            if frames >= geometry.DRIFT_SHORTEST * factor:
                assert pivot % factor == 0


def test_warp_output_at_speed_one_is_shift():
    x = np.random.default_rng(31).uniform(-1, 1, (100, 2))
    assert np.array_equal(drift.warp(x, 1.0, 7.25), search.shift(x, 7.25))


@pytest.mark.parametrize("speed, lag", [(1 + 5e-4, 12.3), (1 - 7e-4, -3.6), (1 + 1e-3, 0.0)])
def test_warp_output_is_the_warp_shifted_and_ends_with_the_file(speed, lag):
    x = np.random.default_rng(32).uniform(-1, 1, (3000, 2))
    pivot, first, count = geometry.drift_geometry(3000)
    w = direct_warp(x, speed - 1, pivot, first, count)
    n = np.arange(math.ceil(pivot + (2999 - pivot) / speed + lag + 1))
    expected = np.sinc(n[:, None] - lag - np.arange(first, first + count)[None, :]) @ w
    y = drift.warp(x, speed, lag)
    assert y.shape == expected.shape and np.allclose(y, expected, rtol=0, atol=1e-11)


@pytest.mark.parametrize("frames, reference_frames", [(1, 1), (3000, 500), (500, 3000), (100000, 70000)])
def test_longest_aligned_bounds_the_latest_slowest_warp_the_search_can_choose(frames, reference_frames):
    x = np.random.default_rng(33).uniform(-1, 1, (frames, 2))
    _, first, _ = geometry.drift_geometry(frames)
    lag = reference_frames - 1 - first  # the latest the search goes: the warp's first frame meets the reference's last
    longest = geometry.longest_aligned(frames, reference_frames)
    for speed in [1 - geometry.MAX_DRIFT, 1.0, 1 + geometry.MAX_DRIFT]:
        assert len(drift.warp(x, speed, lag)) <= longest
        assert len(drift.warp_soxr(x, speed, lag, "HQ")) <= longest
    shortest = len(drift.warp(x, 1 - geometry.MAX_DRIFT, lag))
    assert longest - shortest <= geometry.DRIFT_PAD + 3e-3 * frames + 8


def test_audio_aligned_past_the_references_end_is_no_longer_than_longest_aligned():
    rng = np.random.default_rng(34)
    reference = smooth_noise(rng, 8000)
    x = np.concatenate((reference[-3000:], smooth_noise(rng, 5000)))  # starts with the reference's end
    y, _, lag, sign = drift.align(x, reference, False)
    assert sign == 1 and abs(lag - 5000) < 1
    assert 13000 <= len(y) <= geometry.longest_aligned(8000, 8000)

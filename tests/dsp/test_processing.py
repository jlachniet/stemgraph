import numpy as np
import pytest

from dsp import audio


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

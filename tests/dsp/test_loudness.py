import numpy as np
import pytest

from dsp.loudness import integrated_loudness


def sine(rate: int, seconds: float, amplitude: float = 1.0, hz: float = 997.0) -> np.ndarray:
    return amplitude * np.sin(2 * np.pi * hz * np.arange(round(rate * seconds)) / rate)


@pytest.mark.parametrize("rate", [44100, 48000])
def test_a_full_scale_sine_reads_as_bs_1770_says(rate):
    """A 997 Hz sine at full scale reads −3.01 LUFS in one channel, and 0 in both."""
    s = sine(rate, 5)
    assert integrated_loudness(np.stack([s, 0 * s], axis=1), rate) == pytest.approx(-3.01, abs=0.02)
    assert integrated_loudness(np.stack([s, s], axis=1), rate) == pytest.approx(0.0, abs=0.02)


def test_quiet_parts_are_gated_out():
    rate = 48000
    loud = sine(rate, 20, 0.5)
    quiet = sine(rate, 20, 0.5 * 10 ** (-40 / 20))
    alone = integrated_loudness(np.stack([loud, loud], axis=1), rate)
    with_quiet = np.concatenate([loud, quiet, np.zeros(rate * 20)])
    assert integrated_loudness(np.stack([with_quiet, with_quiet], axis=1), rate) == pytest.approx(alone, abs=0.05)


def test_low_frequencies_count_for_less():
    rate = 48000
    low, mid = sine(rate, 5, hz=40), sine(rate, 5)
    assert integrated_loudness(np.stack([low, low], axis=1), rate) < integrated_loudness(np.stack([mid, mid], axis=1),
                                                                                         rate) - 1


def test_audio_shorter_than_a_block_is_measured_whole():
    rate = 48000
    s = sine(rate, 0.1, 0.5)
    assert integrated_loudness(np.stack([s, s], axis=1), rate) == pytest.approx(-6.02, abs=0.1)


@pytest.mark.parametrize("frames", [0, 1000, 48000])
def test_silence_has_no_loudness(frames):
    assert integrated_loudness(np.zeros((frames, 2)), 48000) is None

import numpy as np
import pytest

from dsp.audio import Cancelled
from dsp.dynamics import stats
from dsp.dynamics.limiter import Chain, levels_db, run
from dsp.dynamics.match import match_dynamics
from dynamics_helpers import RATE, drive_to, drums


@pytest.mark.parametrize("past, headroom", [(2.0, 0.0), (4.0, 0.0), (9.0, 0.0), (9.0, 4.0)])
def test_the_chain_that_made_the_reference_is_found_without_the_two_being_aligned(past, headroom):
    x = drums(30)
    other = drums(25, seed=2)  # the same kind of audio, but not the same
    reference = run(other, Chain(drive_to(other, past), -0.5, headroom), RATE)
    y, report = match_dynamics(x, reference, RATE)
    truth = run(x, Chain(drive_to(x, past), -0.5, headroom), RATE)
    sections = stats.loud_sections(x, RATE)
    assert stats.rms_db(y, sections) == pytest.approx(stats.rms_db(truth, sections), abs=0.5)
    assert report.limited and report.ceiling_db == pytest.approx(-0.5, abs=0.02)
    assert report.clip_db == pytest.approx(headroom, abs=0.5)
    assert np.abs(y).max() <= 10 ** (-0.5 / 20) and len(y) == len(x)


def test_audio_already_limited_as_much_as_the_reference_is_only_brought_to_its_peak_level():
    x = drums(20)
    x = run(x, Chain(drive_to(x, 6.0), -3.0, 0.0), RATE)
    reference = 0.5 * drums(20, seed=2)
    y, report = match_dynamics(x, reference, RATE)
    assert not report.limited and report.limit_db == report.clip_db == 0
    assert np.allclose(y, x * 10 ** (report.drive_db / 20))
    assert stats.ceiling_db(levels_db(y), RATE) == pytest.approx(stats.ceiling_db(levels_db(reference), RATE))


@pytest.mark.parametrize("silent", ["reference", "audio"])
def test_audio_is_left_alone_when_either_is_silent(silent):
    x = drums(5)
    zeros = np.zeros_like(x)
    audio = zeros if silent == "audio" else x
    y, report = match_dynamics(audio, zeros if silent == "reference" else x, RATE)
    assert report is None and y is audio


def test_matching_can_be_cancelled():
    x = drums(10)
    with pytest.raises(Cancelled):
        match_dynamics(x, run(x, Chain(drive_to(x, 6.0), -0.5, 0.0), RATE), RATE, lambda: True)

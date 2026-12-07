import numpy as np
import pytest

from dsp.dynamics import stats
from dsp.dynamics.limiter import Chain, levels_db, run
from dynamics_helpers import HIT, RATE, drive_to, drums


def measured(chain_db: float, headroom_db: float) -> tuple[float, float]:
    """The activity and peak width of drums limited to −1 dB, driven `chain_db` past it."""
    x = drums(15)
    levels = levels_db(run(x, Chain(drive_to(x, chain_db), -1.0, headroom_db), RATE))
    sections = stats.loud_sections(x, RATE)
    return stats.activity(levels, -1.0, sections, RATE), stats.peak_width(levels, -1.0, sections, RATE)


def test_the_ceiling_is_where_limited_peaks_pile_up_whatever_a_few_strays_do():
    x = drums(15)
    y = run(x, Chain(drive_to(x, 6.0), -0.7, 0.0), RATE)
    strays = np.random.default_rng(2).choice(len(y), 20, replace=False)
    y[strays] *= 1.4  # as lossy encoding overshoots
    assert stats.ceiling_db(levels_db(y), RATE) == pytest.approx(-0.7, abs=0.02)


def test_silence_has_no_ceiling():
    assert stats.ceiling_db(levels_db(np.zeros((RATE, 2))), RATE) is None


def test_loud_sections_leave_out_a_quiet_intro():
    sections = stats.loud_sections(drums(30, intro=9.0), RATE)
    assert sections and all(start >= 9 * RATE for start, _ in sections)


def test_a_song_shorter_than_a_section_is_one_section():
    assert stats.loud_sections(drums(1), RATE) == [(0, RATE)]


def test_more_drive_makes_the_limiter_work_more_often():
    activities = [measured(db, 0.0)[0] for db in (1.0, 3.0, 6.0)]
    assert activities[0] < activities[1] < activities[2]
    assert activities[2] > 0.9 * stats.WINDOW / HIT  # (all but a few of the hits reach it, one window each)


def test_clipping_flattens_peaks():
    widths = [measured(8.0, headroom)[1] for headroom in (0.0, 3.0, 6.0)]
    assert widths == sorted(widths) and widths[-1] > 2 * widths[0]

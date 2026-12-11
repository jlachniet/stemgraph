"""The parts of finding cuts that work on their own: stitching pieces, the grid and the limits."""

import numpy as np
import pytest

from alignment.alignments import Cut
from alignment.cuts import limits
from alignment.cuts.stitch import piece_starts, stitch


def test_a_piece_moved_earlier_starts_at_its_cut_and_one_moved_later_after_silence():
    assert piece_starts(10.0, (Cut(100, 4.0), Cut(200, 9.6))) == [0, 100, 206]


def test_stitching_switches_pieces_at_their_cuts():
    x = np.arange(1, 31, dtype=np.float64)[:, None].repeat(2, axis=1)
    placed = [np.concatenate((np.zeros((lag, 2)), x)) for lag in (5, 2, 6)]
    y = stitch(placed, 5.0, (Cut(12, 2.0), Cut(20, 6.0)), 36)
    # Frames 0–11 are x moved 5 later, then x moved 2 later (3 frames of x dropped), then 4 frames of silence and
    # x moved 6 later.
    expected = [0] * 5 + list(range(1, 8)) + list(range(11, 19)) + [0] * 4 + list(range(19, 31))
    assert y[:, 0].tolist() == expected[:36] and len(y) == 36


def test_the_grid_rounds_windows_to_powers_of_2_and_the_limits_to_whole_windows():
    grid = limits.grid(44100 * 30, 44100)
    assert grid.window == 8192 and grid.count == 44100 * 30 // 8192
    assert grid.edge * grid.window >= limits.EDGE * 44100 and grid.gap * grid.window >= limits.MIN_GAP * 44100


def test_the_shortest_cut_is_1_192000th_of_a_second_or_a_whole_sample():
    assert limits.shortest(192000, True, measured=False) == 0.5 and limits.shortest(44100, False) == 1.0
    assert limits.shortest(44100, True) == pytest.approx(0.75 * 44100 / 192000)

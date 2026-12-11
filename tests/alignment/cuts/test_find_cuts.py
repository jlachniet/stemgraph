"""Finding cuts in a stem lined up with its mix: where audio was added or removed, and that there are none where it
wasn't, even where one offset doesn't fit perfectly."""

import numpy as np
import pytest

from alignment.alignments import Cut
from alignment.cuts import limits
from alignment.cuts.cuts import find_cuts
from alignment.cuts.stitch import stitch
from alignment.drift import drift
from alignment.lag.search import find_offset, shift
from music_helpers import RATE, music

SECONDS = 20
AT = 8 * RATE  # where the cuts in a song are


@pytest.fixture(scope="module")
def song() -> np.ndarray:
    return music(np.random.default_rng(1), SECONDS)


def cuts_in(in_mix: np.ndarray, stem: np.ndarray, subsample=True, phat=False, other=0.3,
            rate=RATE) -> tuple[float, list[tuple[int, float]]]:
    """(lag, cuts): the stem aligned to a mix of `in_mix` and other music `other` as loud, with each cut's lag
    counted from the stem as it is, as Alignment has them."""
    mix = in_mix + music(np.random.default_rng(5), len(in_mix) / RATE + 1)[:len(in_mix)] * other
    lag, sign = find_offset(stem, mix, phat, None, subsample)
    first, cuts = find_cuts(shift(stem, lag), mix, rate, phat, subsample, sign)
    return lag + first, [(position, lag + offset) for position, offset in cuts]


@pytest.mark.parametrize("removed, subsample", [(1, False), (7, False), (1, True), (RATE // 2, True)])
def test_finds_where_audio_was_removed_and_how_much(song, removed, subsample):
    lag, cuts = cuts_in(np.concatenate((song[:AT], song[AT + removed:])), song, subsample)
    assert abs(lag) < 0.01 and len(cuts) == 1
    position, after = cuts[0]
    assert abs(after + removed) < 0.01 and abs(position - AT) <= (600 if removed == 1 else 3)
    if not subsample:
        assert lag == 0 and after == -removed  # whole samples, exactly


def test_audio_the_stem_lacks_is_silence_where_it_was(song):
    missing = RATE // 2
    stem = np.concatenate((song[:AT], song[AT + missing:]))
    lag, cuts = cuts_in(song, stem)
    assert abs(lag) < 0.01 and len(cuts) == 1 and abs(cuts[0][0] - AT) <= 3 and abs(cuts[0][1] - missing) < 0.01
    lags = [lag, cuts[0][1]]
    aligned = stitch([shift(stem, value) for value in lags], lag, (Cut(*cuts[0]),), len(song))
    start = cuts[0][0]
    assert not aligned[start:start + missing - 1].any()
    assert np.abs(aligned[start + missing + 100:] - song[start + missing + 100:]).max() < 0.01


def test_finds_a_cut_of_one_192000th_of_a_second_where_it_can_be_heard(song):
    moved = np.concatenate((song[:AT], shift(song, RATE / 192000)[AT:len(song)]))
    lag, cuts = cuts_in(moved, song, other=0.01)
    assert abs(lag) < 0.01 and len(cuts) == 1
    assert abs(cuts[0][0] - AT) <= 3 and abs(cuts[0][1] - RATE / 192000) < 0.005


def test_leaves_a_cut_too_small_to_change_the_residual(song):
    moved = np.concatenate((song[:AT], shift(song, RATE / 192000)[AT:len(song)]))
    assert cuts_in(moved, song, other=3.0)[1] == []


def test_finds_a_cut_in_a_quiet_stem_where_it_is_heard(song):
    removed = RATE // 2
    in_mix = np.concatenate((song[:AT], song[AT + removed:]))
    spectrum = np.fft.rfft(music(np.random.default_rng(5), SECONDS), axis=0)
    spectrum[len(spectrum) // 40:] = 0  # below about 550 Hz, where the stem is quiet beside it
    low = np.fft.irfft(spectrum, len(in_mix), axis=0)
    mix = in_mix + low * np.sqrt(50 * np.sum(song ** 2) / np.sum(low ** 2))
    lag, sign = find_offset(song, mix, False, None, True)
    first, cuts = find_cuts(shift(song, lag), mix, RATE, False, True, sign)
    assert len(cuts) == 1 and abs(cuts[0][0] - AT) <= 3 and abs(lag + cuts[0][1] + removed) < 0.05


def test_a_cut_longer_than_the_longest_is_not_looked_for():
    song = music(np.random.default_rng(2), 30)
    assert cuts_in(np.concatenate((song[:12 * RATE], song[14 * RATE:])), song)[1] == []


def test_finds_a_cut_of_the_longest_length(song):
    removed = round(limits.MAX_CUT * RATE)
    lag, cuts = cuts_in(np.concatenate((song[:AT], song[AT + removed:])), song)
    assert abs(lag) < 0.01 and len(cuts) == 1 and abs(cuts[0][0] - AT) <= 3 and abs(cuts[0][1] + removed) < 0.01


def test_finds_a_short_piece_moved_a_sample_in_a_long_song():
    rate = 8000  # 15 minutes at a low rate, to be quick
    song = music(np.random.default_rng(3), 15 * 60 * rate / RATE)[:15 * 60 * rate]
    start, end = 400 * rate, 405 * rate
    in_mix = np.concatenate((song[:start], np.zeros((1, 2)), song[start:end], song[end + 1:]))
    lag, cuts = cuts_in(in_mix, song, subsample=False, other=0.1, rate=rate)
    assert lag == 0 and [after for _, after in cuts] == [1, 0]
    assert [position for position, _ in cuts] == pytest.approx([start, end], abs=3)


def test_finds_cuts_a_little_over_a_second_apart(song):
    second = AT + int(1.2 * RATE)
    lag, cuts = cuts_in(np.concatenate((song[:AT], song[AT + 50:second], song[second + 80:])), song)
    assert [position for position, _ in cuts] == pytest.approx([AT, second - 50], abs=3)
    assert [after for _, after in cuts] == pytest.approx([-50, -130], abs=0.01)


def test_a_piece_shorter_than_a_second_is_no_piece(song):
    second = AT + int(0.8 * RATE)
    lag, cuts = cuts_in(np.concatenate((song[:AT], song[AT + 50:second], song[second + 80:])), song)
    assert len(cuts) == 1 and AT - 3 <= cuts[0][0] <= second - 50 + 3 and abs(cuts[0][1] + 130) < 0.01


def test_no_cuts_near_either_end(song):
    assert cuts_in(np.concatenate((song[:RATE], song[RATE + 100:])), song)[1] == []
    assert cuts_in(np.concatenate((song[:-RATE], song[-RATE + 100:])), song)[1] == []


@pytest.mark.parametrize("case", ["clean", "loud", "chorus", "drift", "phat"])
def test_no_cuts_where_there_are_none(song, case):
    in_mix, other, phat = song, 0.3, case == "phat"
    if case == "loud":
        other = 1.0
    elif case == "chorus":  # a section heard twice, which a piece could be matched to instead
        in_mix = song.copy()
        in_mix[14 * RATE:17 * RATE] = song[3 * RATE:6 * RATE]
        song = in_mix
    elif case == "drift":  # drift correction lines this up; correlation mustn't fake it with steps
        in_mix = drift.warp_soxr(song, 1 + 50e-6, 0.0, "VHQ")
    assert cuts_in(in_mix, song, other=other, phat=phat)[1] == []


def test_nothing_in_common_or_too_short_has_no_cuts(song):
    assert find_cuts(song, song, RATE, False, True, 0) == (0.0, [])
    assert find_cuts(song[:3 * RATE], song[:3 * RATE], RATE, False, True, 1) == (0.0, [])

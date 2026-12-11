"""Builds that find cuts: a stem with audio added or removed compared with its mix, lined up piece by piece."""

import numpy as np
import pytest

from alignment.alignments import AlignmentStore
from alignment.drift import drift
from build_helpers import add_input, add_match_stems, add_output, noise, read, run
from building.build import make_plan
from document.graph import Graph
from strings import progress_text

RATE = 44100
AT = 6 * RATE  # where the cut is
GONE = RATE // 2  # how much the mix lacks there


class Recording(AlignmentStore):
    """An alignment cache that remembers the last alignment a build used."""

    def use(self, key, alignment):
        self.last = alignment
        super().use(key, alignment)


def song(seconds: float = 14) -> np.ndarray:
    """Noise in bursts, something to line up anywhere."""
    rng = np.random.default_rng(7)
    frames = int(seconds * RATE)
    envelope = np.repeat(rng.uniform(0.2, 1.0, frames // 2205 + 1), 2205)[:frames, None]
    return rng.uniform(-0.25, 0.25, (frames, 2)) * envelope


def cut_graph(tmp_path, alignment="subsample", mode="", cuts="", speed=1.0):
    """Mix and Stem Inputs, where the mix lacks GONE frames of the stem at AT (and is played at `speed`), into a
    Match Stems to Mix node whose aligned stem goes to the Output "Aligned" and residual to "Residual"."""
    stem = song()
    in_mix = np.concatenate((stem[:AT], stem[AT + GONE:]))
    if speed != 1:
        in_mix = drift.warp_soxr(in_mix, speed, 0.0, "VHQ")
    g = Graph()
    mix = add_input(g, "Mix", noise(tmp_path / "mix.wav", 0, data=in_mix))
    node = add_match_stems(g, mix, add_input(g, "Stem", noise(tmp_path / "stem.wav", 0, data=stem)), alignment,
                           mode, match="off")
    g.set_value(node, "cuts", cuts)
    add_output(g, "Aligned", node, src_output=1)
    add_output(g, "Residual", node, y=100)
    return g, in_mix


def test_a_build_cuts_out_what_the_mix_lacks(tmp_path):
    g, in_mix = cut_graph(tmp_path)
    out = tmp_path / "out"
    out.mkdir()
    ok, _, lines = run(make_plan(g), out)
    assert ok
    cut = progress_text.LOG_CUT_REMOVED.format(samples="22050 samples", ms=500, source="Stem", time="0:06.000")
    assert cut in [text for _, text in lines]
    aligned, residual = read(out / "Aligned.wav"), read(out / "Residual.wav")
    assert np.abs(aligned[:len(in_mix)] - in_mix).max() < 1e-3 and np.abs(residual).max() < 1e-3


def test_unchecked_it_finds_no_cuts_and_says_nothing_of_them(tmp_path):
    g, in_mix = cut_graph(tmp_path, cuts="off")
    out = tmp_path / "out"
    out.mkdir()
    ok, _, lines = run(make_plan(g), out)
    cut_lines = ("Cut ", "Added ", progress_text.LOG_NO_CUTS.format(source="Stem"))
    assert ok and not any(text.startswith(cut_lines) for _, text in lines)
    assert np.abs(read(out / "Residual.wav")).max() > 0.1  # one offset can't line it all up


def test_a_build_with_nothing_to_cut_says_so(tmp_path):
    stem = song()
    g = Graph()
    mix = add_input(g, "Mix", noise(tmp_path / "mix.wav", 0, data=stem))
    node = add_match_stems(g, mix, add_input(g, "Stem", noise(tmp_path / "stem.wav", 0, data=stem)), match="off")
    add_output(g, "Aligned", node, src_output=1)
    out = tmp_path / "out"
    out.mkdir()
    ok, _, lines = run(make_plan(g), out)
    assert ok and progress_text.LOG_NO_CUTS.format(source="Stem") in [text for _, text in lines]


def test_saved_cuts_are_applied_without_searching_again(tmp_path, monkeypatch):
    g, _ = cut_graph(tmp_path, "whole_sample")
    cache = Recording()
    out = tmp_path / "out"
    out.mkdir()
    assert run(make_plan(g, alignments=cache), out)[0]
    first = read(out / "Aligned.wav")
    monkeypatch.setattr("alignment.cuts.cuts.find_cuts", lambda *args: pytest.fail("searched again"))
    monkeypatch.setattr("building.actions.align_cuts.find_cuts", lambda *args: pytest.fail("searched again"))
    ok, _, lines = run(make_plan(g, alignments=cache), out)
    assert ok and np.array_equal(read(out / "Aligned.wav"), first)
    assert progress_text.LOG_ALIGN_SAVED.format(source="Stem", reference="Mix") in [text for _, text in lines]
    assert [cut.lag for cut in cache.last.cuts] == [-GONE]


def test_with_drift_correction_every_piece_shares_one_speed(tmp_path):
    g, in_mix = cut_graph(tmp_path, "drift", speed=1 + 1e-4)  # Fast: the exhaustive search takes minutes on this
    cache = Recording()
    out = tmp_path / "out"
    out.mkdir()
    ok, _, lines = run(make_plan(g, alignments=cache), out)
    found = cache.last
    assert ok and abs(found.speed - (1 + 1e-4)) < 2e-6 and len(found.cuts) == 1
    assert abs(found.cuts[0].lag - found.lag + GONE / found.speed) < 0.5
    # The mix's change of speed spreads its cut over a few frames, which a switch between pieces can't.
    residual = read(out / "Residual.wav")
    near = range(found.cuts[0].position - RATE // 20, found.cuts[0].position + RATE // 20)
    assert np.abs(np.delete(residual, near, axis=0)[RATE:-RATE]).max() < 0.02

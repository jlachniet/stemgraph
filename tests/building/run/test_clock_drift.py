import numpy as np
import pytest
import soundfile

from alignment.drift import drift
from build_helpers import add_input, add_match_stems, add_output, add_split, drifted_copy, noise, read, run, tone
from building.build import make_plan
from building.plan import INFO, WARNING, Plan, Step
from building.run import run as run_build
from document.graph import Graph
from dsp import mid_side
from strings import progress_text


@pytest.mark.parametrize("algorithm, mode, whiten, slow", [
    ("drift", "exhaustive", "", True),
    ("drift", "exhaustive", "off", True),
    ("drift", "", "", False),  # Fast
    ("", "", "", False),  # Auto: drift correction, Fast
    ("subsample", "", "", True),  # GCC-PHAT's sub-sample search
    ("subsample", "", "off", False),
    ("whole_sample", "", "", False),
])
def test_slow_alignments_warn_that_they_may_take_minutes_as_the_step_starts(tmp_path, algorithm, mode, whiten, slow):
    g = Graph()
    song = add_input(g, "Song", tone(tmp_path / "song.wav"))
    node = add_match_stems(g, song, add_input(g, "Stem", tone(tmp_path / "stem.wav"), y=100), algorithm, mode)
    g.set_value(node, "whiten", whiten)
    add_output(g, "Out", node, src_output=1)
    notes = [step.notes for step in make_plan(g).steps if step.label.startswith("Aligning")]
    assert notes == [((WARNING, progress_text.LOG_SLOW),) if slow else ()]


def test_a_steps_notes_are_logged_as_it_starts(tmp_path):
    logged = []
    plan = Plan([Step("Aligning", lambda ctx: [(INFO, "after")],
                                  notes=((WARNING, "before"),))], [], 44100)
    run_build(plan, str(tmp_path), lambda index, label: None, lambda kind, text: logged.append(text), lambda: False)
    assert logged[:3] == ["Aligning", "before", "after"]


@pytest.mark.parametrize("algorithm, mode, ppm", [("drift", "exhaustive", 0.01), ("", "", 0.1)])  # ("": Auto, Fast)
def test_alignment_corrects_clock_drift_by_default(tmp_path, algorithm, mode, ppm):
    """Fast (the default) and Exhaustive find the speed and lag; with Exact resampling either is warped exactly."""
    out = tmp_path / "out"
    out.mkdir()
    stem = noise(tmp_path / "stem.wav", 3, frames=20000)
    g = Graph()
    g.set_setting("resampling", "exact")
    mix = add_input(g, "Mix", drifted_copy(tmp_path / "mix.wav", stem, 1 + 2.5e-4, 300.0))
    add_output(g, "Aligned", add_match_stems(g, mix, add_input(g, "Stem", stem), algorithm, mode), src_output=1)
    ok, _, lines = run(make_plan(g), out)
    assert ok
    # (warp cuts off the sinc tails past the file's end, so the copy isn't exact and the fit lands a hair away)
    sped = [text for kind, text in lines if text.startswith("Sped Stem up by ")]
    assert len(sped) == 1 and sped[0].endswith(" ppm to match the clock of Mix.")
    assert abs(float(sped[0].split()[4]) - 250) < ppm
    moved = [text for kind, text in lines if text.startswith("Moved the middle of Stem later by ")]
    assert len(moved) == 1 and abs(float(moved[0].split()[7]) - 300) < 1e-3
    x = soundfile.read(stem, dtype="float64")[0]
    expected = drift.warp(x, 1 + 2.5e-4, 300.0).astype(np.float32)
    result = read(out / "Aligned.wav")
    assert result.shape == expected.shape and np.allclose(result, expected, atol=1e-3)


def test_clock_drift_is_rendered_by_soxr_unless_resampling_is_exact(tmp_path, monkeypatch):
    stem = noise(tmp_path / "stem.wav", 3, frames=20000)
    mix = drifted_copy(tmp_path / "mix.wav", stem, 1 + 2.5e-4, 300.0)
    calls = []
    for name in ("warp", "warp_soxr"):
        real = getattr(drift, name)
        monkeypatch.setattr(drift, name, lambda *args, name=name, real=real: calls.append(name) or real(*args))
    for resampling, used in [("", "warp_soxr"), ("low", "warp_soxr"), ("exact", "warp")]:
        calls.clear()
        out = tmp_path / f"out-{resampling}"
        out.mkdir()
        g = Graph()
        g.set_setting("resampling", resampling)
        mix_input = add_input(g, "Mix", mix)
        add_output(g, "Aligned", add_match_stems(g, mix_input, add_input(g, "Stem", stem), ""), src_output=1)
        ok, _, lines = run(make_plan(g), out)
        assert ok and calls == [used] and any(text.startswith("Sped Stem up by ") for _, text in lines)


@pytest.mark.parametrize("algorithm, split", [
    ("", mid_side.split_paulus_torcoli),
    ("paulus_torcoli", mid_side.split_paulus_torcoli),
    ("mid_side", mid_side.split_mid_side),
])
def test_build_uses_the_chosen_algorithm(tmp_path, algorithm, split):
    out = tmp_path / "out"
    out.mkdir()
    path = tone(tmp_path / "song.wav")
    g = Graph()
    node = add_split(g, add_input(g, "Song", path))
    g.set_value(node, "algorithm", algorithm)
    add_output(g, "Side", node, 1)
    assert run(make_plan(g), out)[0]
    expected = split(soundfile.read(path, dtype="float64")[0])[1]
    assert np.array_equal(read(out / "Side.wav"), expected.astype(np.float32))

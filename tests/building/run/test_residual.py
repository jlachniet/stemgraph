import numpy as np
import pytest
import soundfile

from build_helpers import (
    add_input,
    add_match_stems,
    add_output,
    drifted_copy,
    finish,
    noise,
    offset_copy,
    problems,
    read,
    run,
    set_alignment,
    tone,
)
from building import names
from building.build import make_plan
from building.plan import INFO
from document.graph import Graph


def test_residual_corrects_clock_drift_by_default(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    # (High resampling leaves out the top of the band, which white noise fills, so this nulls with Exact)
    vocals = soundfile.read(noise(tmp_path / "vocals.wav", 1, frames=20000), dtype="float64")[0]
    instrumental = noise(tmp_path / "instrumental.wav", 2, frames=20000)
    master = noise(tmp_path / "master.wav", 0, data=vocals + soundfile.read(instrumental, dtype="float64")[0])
    late = drifted_copy(tmp_path / "late.wav", instrumental, 1 - 3e-4, 50.0)
    g = Graph()
    g.set_setting("resampling", "exact")
    node = add_match_stems(g, add_input(g, "Master", master), add_input(g, "Instrumental", late), algorithm="")
    add_output(g, "Vocals", node)
    ok, _, lines = run(make_plan(g), out)
    assert ok and any(text.startswith("Sped Instrumental up by ") for _, text in lines)
    result = read(out / "Vocals.wav")
    assert np.allclose(result[1000:len(vocals) - 1000], vocals[1000:-1000], atol=0.01)


@pytest.mark.parametrize("whiten", ["", "off"])
def test_residual_aligns_a_stem_and_matches_its_polarity_first(tmp_path, whiten):
    out = tmp_path / "out"
    out.mkdir()
    vocals = soundfile.read(noise(tmp_path / "vocals.wav", 1), dtype="float64")[0]
    instrumental = noise(tmp_path / "instrumental.wav", 2)
    inst = soundfile.read(instrumental, dtype="float64")[0]
    master = noise(tmp_path / "master.wav", 0, data=vocals + inst)
    late = offset_copy(tmp_path / "late.wav", instrumental, 700, invert=True)
    g = Graph()
    node = add_match_stems(g, add_input(g, "Master", master), add_input(g, "Instrumental", late))
    g.set_value(node, "whiten", whiten)
    add_output(g, "Vocals", node)
    ok, labels, lines = run(make_plan(g), out)
    assert ok and [label for _, label in labels] == [
        "Loading master.wav", "Loading late.wav", "Aligning Instrumental to Master",
        "Matching the level of Instrumental to Master", "Subtracting Instrumental from Master", "Preparing Vocals.wav",
        *finish("Vocals.wav")]
    # The vocals in the master pull the best fit a few thousandths of a sample off 700 in a clip this short, so
    # a little of the instrumental is left, and its band-limited shift rings a little past the end.
    moved = [text for kind, text in lines if text.startswith("Moved Instrumental earlier by ")]
    assert len(moved) == 1 and abs(float(moved[0].split()[4]) - 700) < 0.05
    assert (INFO, "Inverted Instrumental to match the polarity of Master.") in lines
    result = read(out / "Vocals.wav")
    assert np.allclose(result[:len(vocals)], vocals, atol=0.01) and np.abs(result[len(vocals):]).max() < 0.01


@pytest.mark.parametrize("whiten", ["", "off"])
def test_whole_sample_alignment_cancels_a_whole_sample_offset_exactly(tmp_path, whiten):
    out = tmp_path / "out"
    out.mkdir()
    vocals = soundfile.read(noise(tmp_path / "vocals.wav", 1), dtype="float64")[0]
    instrumental = noise(tmp_path / "instrumental.wav", 2)
    inst = soundfile.read(instrumental, dtype="float64")[0]
    master = noise(tmp_path / "master.wav", 0, data=vocals + inst)
    late = offset_copy(tmp_path / "late.wav", instrumental, 700, invert=True)
    g = Graph()
    node = add_match_stems(g, add_input(g, "Master", master), add_input(g, "Instrumental", late),
                           algorithm="whole_sample", match="off")
    g.set_value(node, "whiten", whiten)
    add_output(g, "Vocals", node)
    ok, _, lines = run(make_plan(g), out)
    assert ok and (INFO, "Moved Instrumental earlier by 700 samples (15.873 ms).") in lines
    result = read(out / "Vocals.wav")
    assert np.allclose(result[:len(vocals)], vocals, atol=1e-6) and not result[len(vocals):].any()


def test_already_aligned_stems_are_subtracted_as_they_are_padded_to_the_mix(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    song, vocals = tone(tmp_path / "song.wav"), tone(tmp_path / "vocals.wav", frames=2205)
    g = Graph()
    node = add_match_stems(g, add_input(g, "Song", song), add_input(g, "Vocals", vocals), "aligned", match="off")
    add_output(g, "Out", node)
    plan = make_plan(g)
    assert [s.label for s in plan.steps] == [
        "Loading song.wav", "Loading vocals.wav", "Subtracting Vocals from Song", "Preparing Out.wav",
        *finish("Out.wav")]
    assert run(plan, out)[0]
    expected = read(song).astype(np.float64)
    expected[:2205] -= read(vocals)
    assert np.array_equal(read(out / "Out.wav"), expected.astype(np.float32))


def test_residuals_are_named_like_a_mix_of_what_was_taken_away(tmp_path):
    g = Graph()
    song = add_input(g, "Song", tone(tmp_path / "song.wav"))
    add_output(g, "", add_match_stems(g, song, add_input(g, "Instrumental", tone(tmp_path / "inst.wav"))))
    assert list(names.output_names(g).values()) == ["Song − Instrumental"]


def test_stem_outputs_are_named_after_their_input_and_what_was_done_to_it(tmp_path):
    g = Graph()
    song, inst = add_input(g, "Song", tone(tmp_path / "song.wav")), add_input(g, "Inst", tone(tmp_path / "i.wav"))
    add_output(g, "", add_match_stems(g, song, inst), src_output=1, y=0)
    add_output(g, "", add_match_stems(g, song, inst, algorithm="aligned"), src_output=1, y=100)
    add_output(g, "", add_match_stems(g, song, inst, algorithm="aligned", match="off"), src_output=1, y=200)
    add_output(g, "", add_match_stems(g, song, inst, match="off"), src_output=1, y=300)
    assert list(names.output_names(g).values()) == ["Inst aligned", "Inst level matched", "Inst", "Inst aligned 2"]


@pytest.mark.parametrize("algorithm, match", [("subsample", ""), ("aligned", ""), ("aligned", "off")])
def test_the_residual_and_the_stem_add_up_to_the_mix(tmp_path, algorithm, match):
    """The stem output is the stem as it was subtracted: aligned and its polarity matched first, unless it's taken
    as Already aligned, and its level matched, unless Match level is unchecked."""
    align = "" if algorithm == "subsample" else "off"
    out = tmp_path / "out"
    out.mkdir()
    vocals = soundfile.read(noise(tmp_path / "vocals.wav", 1), dtype="float64")[0]
    instrumental = noise(tmp_path / "instrumental.wav", 2)
    inst = soundfile.read(instrumental, dtype="float64")[0]
    master = noise(tmp_path / "master.wav", 0, data=vocals + inst)
    late = offset_copy(tmp_path / "late.wav", instrumental, 700, invert=True)
    g = Graph()
    node = add_match_stems(g, add_input(g, "Master", master), add_input(g, "Instrumental", late),
                           algorithm=algorithm, match=match)
    add_output(g, "Vocals", node, y=0)
    add_output(g, "Taken", node, src_output=1, y=100)
    ok, labels, _ = run(make_plan(g), out)
    assert ok and sum(label.startswith("Aligning") for _, label in labels) == (align == "")  # aligned once
    assert sum(label.startswith("Matching") for _, label in labels) == (match == "")
    vocals_out, taken = read(out / "Vocals.wav").astype(np.float64), read(out / "Taken.wav").astype(np.float64)
    n = max(len(vocals_out), len(taken))
    total = np.zeros((n, 2))
    total[:len(vocals_out)] += vocals_out
    total[:len(taken)] += taken
    master_audio = soundfile.read(master, dtype="float64")[0]
    assert np.allclose(total[:len(master_audio)], master_audio, atol=1e-6)  # (to float32 rounding)
    assert not total[len(master_audio):].any() or align == ""  # (an aligned copy may ring past the end)
    if align == "":  # the instrumental, back in place and the right way up
        assert np.allclose(taken[:len(inst)], inst, atol=0.01)
    elif match == "off":
        assert np.array_equal(taken, read(late))


@pytest.mark.parametrize("match", ["", "off"])
def test_residual_matches_the_level_of_what_it_takes_away(tmp_path, match):
    out = tmp_path / "out"
    out.mkdir()
    vocals = soundfile.read(noise(tmp_path / "vocals.wav", 1), dtype="float64")[0]
    inst = soundfile.read(noise(tmp_path / "instrumental.wav", 2), dtype="float64")[0]
    master = noise(tmp_path / "master.wav", 0, data=vocals + inst)
    quiet = noise(tmp_path / "quiet.wav", 3, data=inst * 0.7)
    g = Graph()
    node = add_match_stems(g, add_input(g, "Master", master), add_input(g, "Instrumental", quiet),
                           algorithm="aligned", match=match)
    add_output(g, "Vocals", node)
    ok, _, lines = run(make_plan(g), out)
    assert ok
    result = read(out / "Vocals.wav")
    changed = [text for _, text in lines if text.startswith("Changed the level of Instrumental by +")]
    if match == "":
        # The vocals in the master pull the fit off a little in a clip this short.
        assert len(changed) == 1 and changed[0].endswith(" dB to match Master.")
        assert abs(float(changed[0].split()[6][1:]) - 20 * np.log10(1 / 0.7)) < 0.1
        assert np.allclose(result, vocals, atol=0.01)
    else:
        assert not changed and np.allclose(result, vocals + inst * 0.3, atol=1e-6)


def test_unconnected_match_stems_inputs_are_named(tmp_path):
    g = Graph()
    add_output(g, "Out", add_match_stems(g, add_input(g, "Song", tone(tmp_path / "song.wav")), None))
    assert problems(g) == ["The stem input of Match Stems to Mix has nothing connected to it."]


def test_the_residual_takes_away_every_stem_each_aligned_on_its_own(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    vocals = soundfile.read(noise(tmp_path / "vocals.wav", 1), dtype="float64")[0]
    drums, bass = noise(tmp_path / "drums.wav", 2), noise(tmp_path / "bass.wav", 3)
    master = noise(tmp_path / "master.wav", 0, data=vocals + read(drums) + read(bass))
    g = Graph()
    node = add_match_stems(g, add_input(g, "Master", master),
                           add_input(g, "Drums", offset_copy(tmp_path / "late_drums.wav", drums, 700, invert=True)),
                           match="off")
    g.add_source(add_input(g, "Bass", offset_copy(tmp_path / "late_bass.wav", bass, 300)), 0, node)
    set_alignment(g, node, "whole_sample")
    for output in range(3):
        add_output(g, "", node, src_output=output, y=100 * output)
    assert list(names.output_names(g).values()) == ["Master − Drums − Bass", "Drums aligned", "Bass aligned"]
    ok, labels, lines = run(make_plan(g), out)
    assert ok and sum(label.startswith("Aligning") for _, label in labels) == 2  # once each
    assert "Subtracting Drums + Bass from Master" in [label for _, label in labels]
    assert (INFO, "Moved Drums earlier by 700 samples (15.873 ms).") in lines
    assert (INFO, "Moved Bass earlier by 300 samples (6.803 ms).") in lines
    result = read(out / "Master − Drums − Bass.wav")
    assert np.allclose(result[:len(vocals)], vocals, atol=1e-6)
    assert np.allclose(read(out / "Drums aligned.wav")[:len(vocals)], read(drums), atol=1e-6)
    assert np.allclose(read(out / "Bass aligned.wav")[:len(vocals)], read(bass), atol=1e-6)


def test_a_residual_of_many_stems_is_named_after_the_first_two(tmp_path):
    g = Graph()
    node = add_match_stems(g, add_input(g, "Song", tone(tmp_path / "song.wav")), None)
    for name in ("A", "B", "C", "D"):
        g.add_source(add_input(g, name, tone(tmp_path / f"{name}.wav")), 0, node)
    add_output(g, "", node)
    assert list(names.output_names(g).values()) == ["Song − A − B − 2 more"]


def test_subtracting_a_source_from_itself_is_silent(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    g = Graph()
    song = add_input(g, "Song", tone(tmp_path / "song.wav"))
    add_output(g, "Out", add_match_stems(g, song, song, algorithm="aligned"))
    assert run(make_plan(g), out)[0]
    data = read(out / "Out.wav")
    assert len(data) == 4410 and not data.any()

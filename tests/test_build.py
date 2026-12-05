import os

import numpy as np
import pytest
import soundfile

import audio
import build
import drift
import formats
import strings
from build import BuildProblems, export_name, make_plan
from graph import Graph


@pytest.fixture(autouse=True)
def float_output(monkeypatch):
    """Builds write 32-bit float WAV unless a test chooses otherwise, so the build's audio reads back exactly."""
    monkeypatch.setattr(formats, "DEFAULT", formats.Export(formats.WAV, {"wav_depth": formats.DEPTH_FLOAT}))

# --- Helpers ---


def tone(path, rate=44100, channels=2, frames=4410, silent_start=0) -> str:
    rng = np.random.default_rng(len(str(path)))
    data = rng.uniform(-0.5, 0.5, (frames, channels)).astype(np.float32)
    data[:silent_start] = 0
    soundfile.write(path, data, rate, subtype="FLOAT")
    return str(path)


def add_input(g: Graph, name: str = "", file: str | None = None, x=0, y=0) -> int:
    node = g.add_node("input", x, y)
    if name:
        g.set_value(node.id, "name", name)
    if file:
        g.set_value(node.id, "file", file)
    return node.id


def add_output(g: Graph, name: str, source: int | None = None, src_output=0, y=0) -> int:
    node = g.add_node("output", 500, y)
    g.set_value(node.id, "name", name)
    if source is not None:
        g.connect(source, src_output, node.id, 0)
    return node.id


def add_split(g: Graph, source: int | None) -> int:
    node = g.add_node("split_mid_side", 250, 0)
    if source is not None:
        g.connect(source, 0, node.id, 0)
    return node.id


def finish(*files: str) -> list[str]:
    """The steps that end a build, once every file is prepared."""
    return ["Checking levels", *(f"Writing {file}" for file in files)]


def problems(g: Graph) -> list[str]:
    with pytest.raises(BuildProblems) as raised:
        make_plan(g)
    return raised.value.problems


def run(plan, folder, cancel_at: int | None = None):
    labels, lines = [], []

    def started(index, label):
        labels.append((index, label))

    ok = build.run(plan, str(folder), started, lambda kind, text: lines.append((kind, text)),
                   lambda: cancel_at is not None and len(labels) > cancel_at)
    return ok, labels, lines


# --- File names ---


@pytest.mark.parametrize("name, file_name", [
    ("Vocals", "Vocals.wav"),
    ("  Lead vox ", "  Lead vox-.wav"),
    ("a/b\\c:d*e?f\"g<h>i|j", "a-b-c-d-e-f-g-h-i-j.wav"),
    ("tab\there", "tab-here.wav"),
    ("Vocals.", "Vocals-.wav"),
    ("Mix. .", "Mix---.wav"),
    ("CON", "CON-.wav"),
    ("con", "con-.wav"),
    ("nul.mix", "nul-.mix.wav"),
    ("COM1", "COM1-.wav"),
    ("CONSOLE", "CONSOLE.wav"),
    ("", None),
    ("   ", None),
])
def test_export_name(name, file_name):
    assert export_name(name, ".wav") == file_name


def test_blank_outputs_are_named_after_their_source(tmp_path):
    g = Graph()
    song = add_input(g, "Song", tone(tmp_path / "song.wav"))
    split = add_split(g, song)
    add_output(g, "", split, 0, y=0)
    add_output(g, "  ", split, 1, y=100)
    add_output(g, "", song, y=200)
    add_output(g, "", add_input(g, "", tone(tmp_path / "drums.wav")), y=300)  # unnamed Input: its file's name
    assert make_plan(g).files == ["Song center.wav", "Song side.wav", "Song.wav", "drums.wav"]


def test_default_names_are_numbered_instead_of_clashing(tmp_path):
    g = Graph()
    song = add_input(g, "Song", tone(tmp_path / "song.wav"))
    add_output(g, "", song, y=0)
    add_output(g, "", song, y=100)
    add_output(g, "song", song, y=200)  # a typed name keeps it, even below the blank ones
    assert make_plan(g).files == ["Song 2.wav", "Song 3.wav", "song.wav"]


def test_unconnected_blank_outputs_are_called_output():
    g = Graph()
    add_output(g, "", y=0)
    add_output(g, "", y=100)
    assert build.output_names(g) == {1: "Output", 2: "Output 2"}
    assert problems(g) == ['Output "Output" has nothing connected to it.',
                           'Output "Output 2" has nothing connected to it.']


# --- Checks ---


def test_nothing_to_build_without_outputs():
    g = Graph()
    add_input(g, "Song")
    assert problems(g) == [strings.NOTHING_TO_BUILD]


def test_all_problems_are_listed_together(tmp_path):
    g = Graph()
    add_output(g, "Vocals")
    split = add_split(g, None)
    add_output(g, "Mid", split)
    add_output(g, "Drums", add_input(g, "Drums"))
    add_output(g, "Bass", add_input(g, "Bass", str(tmp_path / "missing.wav")))
    assert problems(g) == [
        'Output "Vocals" has nothing connected to it.',
        "A Split Center/Side node has nothing connected to its input.",
        'Input "Drums" has no file chosen.',
        'Input "Bass": missing.wav couldn\'t be found.',
    ]


def test_unreadable_and_surround_files_are_problems(tmp_path):
    g = Graph()
    text = tmp_path / "notes.wav"
    text.write_text("hello")
    add_output(g, "A", add_input(g, "", str(text)))
    add_output(g, "B", add_input(g, "Surround", tone(tmp_path / "surround.wav", channels=6)))
    assert problems(g) == [
        'Input "notes": notes.wav couldn\'t be read as audio.',  # a blank name shows as on the canvas
        'Input "Surround": surround.wav has too many channels: (has 6, expected 1 or 2)',
    ]


def test_names_that_end_up_as_the_same_file_clash(tmp_path):
    g = Graph()
    source = add_input(g, "Song", tone(tmp_path / "song.wav"))
    add_output(g, "Vocals?", source, y=0)
    add_output(g, "Vocals*", source, y=100)
    add_output(g, "drums", source, y=200)
    add_output(g, "Drums", source, y=300)
    assert problems(g) == [
        'Outputs "Vocals?" and "Vocals*" would both be saved as Vocals-.wav.',
        'Outputs "drums" and "Drums" would both be saved as drums.wav.',
    ]


def test_nodes_that_feed_no_output_are_not_checked(tmp_path):
    g = Graph()
    add_output(g, "Out", add_input(g, "Song", tone(tmp_path / "song.wav")))
    add_input(g, "Unused, no file")
    add_split(g, None)
    add_split(g, add_input(g, "Unused, missing", str(tmp_path / "missing.wav")))
    assert make_plan(g).files == ["Out.wav"]


# --- Steps ---


def test_steps_compute_only_what_reaches_an_output(tmp_path):
    g = Graph()
    song = add_input(g, "Song", tone(tmp_path / "song.wav", rate=48000))
    split = add_split(g, song)
    add_output(g, "Side", split, 1, y=0)
    add_output(g, "Mid", split, 0, y=100)
    add_output(g, "Song", song, y=200)
    unused = add_input(g, "Other", tone(tmp_path / "other.wav"))
    add_split(g, unused)

    plan = make_plan(g)
    assert [s.label for s in plan.steps] == [
        "Loading song.wav",
        "Resampling song.wav from 48000 Hz to 44100 Hz (soxr, high quality)",
        "Splitting Song into center and side",
        "Preparing Side.wav",
        "Preparing Mid.wav",
        "Preparing Song.wav",
        *finish("Side.wav", "Mid.wav", "Song.wav"),
    ]
    assert plan.files == ["Side.wav", "Mid.wav", "Song.wav"]


def test_a_file_used_by_two_inputs_is_loaded_once(tmp_path):
    g = Graph()
    path = tone(tmp_path / "song.wav")
    add_output(g, "A", add_input(g, "One", path), y=0)
    add_output(g, "B", add_input(g, "Two", path), y=100)
    assert [s.label for s in make_plan(g).steps] == ["Loading song.wav", "Preparing A.wav", "Preparing B.wav",
                                                 *finish("A.wav", "B.wav")]


def test_chained_splits_are_described_by_their_source(tmp_path):
    g = Graph()
    first = add_split(g, add_input(g, "Song", tone(tmp_path / "song.wav")))
    second = g.add_node("split_mid_side", 0, 0).id
    g.connect(first, 1, second, 0)
    add_output(g, "Out", second, 0)
    assert "Splitting Song side into center and side" in [s.label for s in make_plan(g).steps]


def add_invert(g: Graph, source: int | None, src_output=0, channels="") -> int:
    node = g.add_node("invert", 250, 0)
    g.set_value(node.id, "channels", channels)
    if source is not None:
        g.connect(source, src_output, node.id, 0)
    return node.id


def test_inverted_outputs_are_named_after_their_source(tmp_path):
    g = Graph()
    song = add_input(g, "Song", tone(tmp_path / "song.wav"))
    add_output(g, "", add_invert(g, song), y=0)
    add_output(g, "", add_invert(g, add_split(g, song), 0), y=100)
    add_output(g, "", add_invert(g, None), y=200)
    assert list(build.output_names(g).values()) == ["Song inverted", "Song center inverted", "Invert inverted"]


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
    node = add_align(g, add_input(g, "Stem", tone(tmp_path / "stem.wav"), y=100), song, algorithm, mode)
    g.set_value(node, "whiten", whiten)
    add_output(g, "Out", node)
    notes = [step.notes for step in make_plan(g).steps if step.label.startswith("Aligning")]
    assert notes == [((build.WARNING, strings.LOG_SLOW),) if slow else ()]


def test_a_steps_notes_are_logged_as_it_starts(tmp_path):
    logged = []
    plan = build.Plan([build.Step("Aligning", lambda ctx: [(build.INFO, "after")],
                                  notes=((build.WARNING, "before"),))], [], 44100)
    build.run(plan, str(tmp_path), lambda index, label: None, lambda kind, text: logged.append(text), lambda: False)
    assert logged[:3] == ["Aligning", "before", "after"]


def set_alignment(g: Graph, node: int, algorithm: str, mode: str = "") -> None:
    """Set an Align's or Subtract's alignment: "whole_sample" or "subsample" (Correlation at that Precision),
    "drift" (Drift correction in Drift mode `mode`), or "" (Auto)."""
    if algorithm in ("whole_sample", "subsample"):
        g.set_value(node, "alignment", "correlation")
        g.set_value(node, "precision", "whole_sample" if algorithm == "whole_sample" else "")
    else:
        g.set_value(node, "alignment", algorithm)
        if algorithm == "drift":
            g.set_value(node, "drift", mode)


def add_align(g: Graph, source: int | None, reference: int | None, algorithm="subsample", mode="") -> int:
    """An Align node aligning `source` to `reference` (its second and first inputs, as a Subtract's); it finds a
    sub-sample lag without correcting clock drift unless asked to, so the lag-only tests stay exact."""
    node = g.add_node("align", 250, 0)
    set_alignment(g, node.id, algorithm, mode)
    if reference is not None:
        g.connect(reference, 0, node.id, 0)
    if source is not None:
        g.connect(source, 0, node.id, 1)
    return node.id


def offset_copy(path, source, lag, frames=6000, invert=False) -> str:
    """A file holding `source` moved `lag` frames later (cut to fit), maybe inverted."""
    x = soundfile.read(source, dtype="float32")[0]
    y = np.zeros((frames, 2), dtype=np.float32)
    start, stop = max(lag, 0), min(frames, len(x) + lag)
    y[start:stop] = x[start - lag:stop - lag]
    soundfile.write(path, -y if invert else y, 44100, subtype="FLOAT")
    return str(path)


@pytest.mark.parametrize("algorithm, whiten", [("", ""), ("subsample", ""), ("subsample", "off")])
@pytest.mark.parametrize("lag", [700, -300])
def test_build_aligns_audio_to_the_reference(tmp_path, algorithm, whiten, lag):
    out = tmp_path / "out"
    out.mkdir()
    # Silence at the start, and room at the end, so the mix holds an exact copy and the best lag is exactly whole.
    stem = tone(tmp_path / "stem.wav", silent_start=500)
    g = Graph()
    node = add_align(g, add_input(g, "Stem", stem), add_input(g, "Mix", offset_copy(tmp_path / "mix.wav", stem, lag)))
    set_alignment(g, node, algorithm)
    g.set_value(node, "whiten", whiten)
    add_output(g, "Aligned", node)
    if algorithm == "":  # Auto corrects drift (Fast), which reports the speed and lag as found, unrounded
        g.set_setting("resampling", "exact")  # (High leaves out the top of the band, which this noise fills)
    ok, labels, lines = run(make_plan(g), out)
    assert ok and [label for _, label in labels] == [
        "Loading mix.wav", "Loading stem.wav", "Aligning Stem to Mix", "Preparing Aligned.wav",  # inputs in order
        *finish("Aligned.wav")]
    x = soundfile.read(stem, dtype="float64")[0]
    if algorithm == "":
        result, expected = read(out / "Aligned.wav"), audio.shift(x, lag)
        n = min(len(result), len(expected))
        residual = np.sum((result[:n] - expected[:n]) ** 2) / np.sum(expected[:n] ** 2)
        assert abs(len(result) - len(expected)) <= 1 and residual < 1e-4  # nulls to −40 dB
        moved = [text for _, text in lines if text.startswith("Moved the middle of Stem ")]
        assert len(moved) == 1 and abs(float(moved[0].split()[7]) - abs(lag)) < 0.01
        return
    assert np.array_equal(read(out / "Aligned.wav"), audio.shift(x, lag).astype(np.float32))
    moved = "later" if lag > 0 else "earlier"
    ms = abs(lag) * 1000 / 44100
    assert (build.INFO, f"Moved Stem {moved} by {abs(lag)} samples ({ms:.3f} ms).") in lines


@pytest.mark.parametrize("polarity, inverted", [("", True), ("keep", False)])
def test_align_matches_polarity_unless_told_to_keep_it(tmp_path, polarity, inverted):
    out = tmp_path / "out"
    out.mkdir()
    stem = tone(tmp_path / "stem.wav")
    g = Graph()
    mix = add_input(g, "Mix", offset_copy(tmp_path / "mix.wav", stem, 1, invert=True))
    node = add_align(g, add_input(g, "Stem", stem), mix)
    g.set_value(node, "polarity", polarity)
    add_output(g, "Aligned", node)
    ok, _, lines = run(make_plan(g), out)
    assert ok
    expected = audio.shift(soundfile.read(stem, dtype="float64")[0], 1)
    assert np.array_equal(read(out / "Aligned.wav"), (-expected if inverted else expected).astype(np.float32))
    assert (build.INFO, "Moved Stem later by 1 sample (0.023 ms).") in lines
    if inverted:
        assert (build.INFO, "Inverted Stem to match the polarity of Mix.") in lines
    else:
        assert (build.INFO, "Stem has the opposite polarity to Mix; left as it is.") in lines


def test_align_with_nothing_in_common_leaves_the_audio_alone(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    stem = tone(tmp_path / "stem.wav")
    silence = tmp_path / "silence.wav"
    soundfile.write(silence, np.zeros((1000, 2), dtype=np.float32), 44100, subtype="FLOAT")
    g = Graph()
    add_output(g, "Aligned", add_align(g, add_input(g, "Stem", stem), add_input(g, "Silence", str(silence))))
    ok, _, lines = run(make_plan(g), out)
    assert ok and np.array_equal(read(out / "Aligned.wav"), soundfile.read(stem, dtype="float32")[0])
    assert (build.WARNING, "Stem has nothing in common with Silence, so it was left as it is.") in lines


def drifted_copy(path, source, speed, lag) -> str:
    """A file holding `source` played at `speed` about its pivot, then moved `lag` frames later."""
    x = soundfile.read(source, dtype="float64")[0]
    soundfile.write(path, drift.warp(x, speed, lag), 44100, subtype="DOUBLE")
    return str(path)


@pytest.mark.parametrize("algorithm, mode, ppm", [("drift", "exhaustive", 0.01), ("", "", 0.1)])  # ("": Auto, Fast)
def test_align_corrects_clock_drift_by_default(tmp_path, algorithm, mode, ppm):
    """Fast (the default) and Exhaustive find the speed and lag; with Exact resampling either is warped exactly."""
    out = tmp_path / "out"
    out.mkdir()
    stem = noise(tmp_path / "stem.wav", 3, frames=20000)
    g = Graph()
    g.set_setting("resampling", "exact")
    mix = add_input(g, "Mix", drifted_copy(tmp_path / "mix.wav", stem, 1 + 2.5e-4, 300.0))
    add_output(g, "Aligned", add_align(g, add_input(g, "Stem", stem), mix, algorithm, mode))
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
        monkeypatch.setattr(build.drift, name, lambda *args, name=name, real=real: calls.append(name) or real(*args))
    for resampling, used in [("", "warp_soxr"), ("low", "warp_soxr"), ("exact", "warp")]:
        calls.clear()
        out = tmp_path / f"out-{resampling}"
        out.mkdir()
        g = Graph()
        g.set_setting("resampling", resampling)
        add_output(g, "Aligned", add_align(g, add_input(g, "Stem", stem), add_input(g, "Mix", mix), algorithm=""))
        ok, _, lines = run(make_plan(g), out)
        assert ok and calls == [used] and any(text.startswith("Sped Stem up by ") for _, text in lines)


def test_subtract_corrects_clock_drift_by_default(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    # (High resampling leaves out the top of the band, which white noise fills, so this nulls with Exact)
    vocals = soundfile.read(noise(tmp_path / "vocals.wav", 1, frames=20000), dtype="float64")[0]
    instrumental = noise(tmp_path / "instrumental.wav", 2, frames=20000)
    master = noise(tmp_path / "master.wav", 0, data=vocals + soundfile.read(instrumental, dtype="float64")[0])
    late = drifted_copy(tmp_path / "late.wav", instrumental, 1 - 3e-4, 50.0)
    g = Graph()
    g.set_setting("resampling", "exact")
    add_output(g, "Vocals", add_subtract(g, add_input(g, "Master", master), add_input(g, "Instrumental", late),
                                         algorithm=""))
    ok, _, lines = run(make_plan(g), out)
    assert ok and any(text.startswith("Sped Instrumental up by ") for _, text in lines)
    result = read(out / "Vocals.wav")
    assert np.allclose(result[1000:len(vocals) - 1000], vocals[1000:-1000], atol=0.01)


def test_aligned_outputs_are_named_after_their_audio(tmp_path):
    g = Graph()
    stem = add_input(g, "Vocals", tone(tmp_path / "vocals.wav"))
    add_output(g, "", add_align(g, stem, add_input(g, "Song", tone(tmp_path / "song.wav"))))
    assert list(build.output_names(g).values()) == ["Vocals aligned"]


def test_unconnected_align_inputs_are_named(tmp_path):
    g = Graph()
    add_output(g, "Out", add_align(g, add_input(g, "Stem", tone(tmp_path / "stem.wav")), None))
    assert problems(g) == ["The reference input of Align has nothing connected to it."]
    g = Graph()  # an Align without audio has no output to connect
    add_output(g, "Out", add_align(g, None, None))
    assert problems(g) == ['Output "Out" has nothing connected to it.']


def add_subtract(g: Graph, source: int | None, minus: int | None, align="", algorithm="subsample", match="") -> int:
    node = g.add_node("subtract", 250, 0)
    set_alignment(g, node.id, algorithm)
    if source is not None:
        g.connect(source, 0, node.id, 0)
    if minus is not None:
        g.connect(minus, 0, node.id, 1)
    g.set_value(node.id, "align", align)
    g.set_value(node.id, "match", match)
    return node.id


def noise(path, seed, frames=4410, data=None) -> str:
    data = np.random.default_rng(seed).uniform(-0.25, 0.25, (frames, 2)) if data is None else data
    soundfile.write(path, data.astype(np.float32), 44100, subtype="FLOAT")
    return str(path)


@pytest.mark.parametrize("whiten", ["", "off"])
def test_subtract_aligns_minus_and_matches_its_polarity_first(tmp_path, whiten):
    out = tmp_path / "out"
    out.mkdir()
    vocals = soundfile.read(noise(tmp_path / "vocals.wav", 1), dtype="float64")[0]
    instrumental = noise(tmp_path / "instrumental.wav", 2)
    inst = soundfile.read(instrumental, dtype="float64")[0]
    master = noise(tmp_path / "master.wav", 0, data=vocals + inst)
    late = offset_copy(tmp_path / "late.wav", instrumental, 700, invert=True)
    g = Graph()
    node = add_subtract(g, add_input(g, "Master", master), add_input(g, "Instrumental", late))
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
    assert (build.INFO, "Inverted Instrumental to match the polarity of Master.") in lines
    result = read(out / "Vocals.wav")
    assert np.allclose(result[:len(vocals)], vocals, atol=0.01) and np.abs(result[len(vocals):]).max() < 0.01


@pytest.mark.parametrize("whiten", ["", "off"])
def test_whole_sample_subtract_cancels_a_whole_sample_offset_exactly(tmp_path, whiten):
    out = tmp_path / "out"
    out.mkdir()
    vocals = soundfile.read(noise(tmp_path / "vocals.wav", 1), dtype="float64")[0]
    instrumental = noise(tmp_path / "instrumental.wav", 2)
    inst = soundfile.read(instrumental, dtype="float64")[0]
    master = noise(tmp_path / "master.wav", 0, data=vocals + inst)
    late = offset_copy(tmp_path / "late.wav", instrumental, 700, invert=True)
    g = Graph()
    node = add_subtract(g, add_input(g, "Master", master), add_input(g, "Instrumental", late),
                        algorithm="whole_sample", match="off")
    g.set_value(node, "whiten", whiten)
    add_output(g, "Vocals", node)
    ok, _, lines = run(make_plan(g), out)
    assert ok and (build.INFO, "Moved Instrumental earlier by 700 samples (15.873 ms).") in lines
    result = read(out / "Vocals.wav")
    assert np.allclose(result[:len(vocals)], vocals, atol=1e-6) and not result[len(vocals):].any()


def test_subtract_without_aligning_pads_the_shorter_input(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    song, vocals = tone(tmp_path / "song.wav"), tone(tmp_path / "vocals.wav", frames=2205)
    g = Graph()
    add_output(g, "Out", add_subtract(g, add_input(g, "Song", song), add_input(g, "Vocals", vocals), align="off",
                                       match="off"))
    plan = make_plan(g)
    assert [s.label for s in plan.steps] == [
        "Loading song.wav", "Loading vocals.wav", "Subtracting Vocals from Song", "Preparing Out.wav",
        *finish("Out.wav")]
    assert run(plan, out)[0]
    expected = read(song).astype(np.float64)
    expected[:2205] -= read(vocals)
    assert np.array_equal(read(out / "Out.wav"), expected.astype(np.float32))


def test_subtracted_outputs_are_named_like_a_mix(tmp_path):
    g = Graph()
    song = add_input(g, "Song", tone(tmp_path / "song.wav"))
    add_output(g, "", add_subtract(g, song, add_input(g, "Instrumental", tone(tmp_path / "inst.wav"))))
    assert list(build.output_names(g).values()) == ["Song − Instrumental"]


def test_what_a_subtract_took_away_is_named_after_its_minus_input(tmp_path):
    g = Graph()
    song, inst = add_input(g, "Song", tone(tmp_path / "song.wav")), add_input(g, "Inst", tone(tmp_path / "i.wav"))
    add_output(g, "", add_subtract(g, song, inst), src_output=1, y=0)
    add_output(g, "", add_subtract(g, song, inst, align="off"), src_output=1, y=100)
    add_output(g, "", add_subtract(g, song, inst, align="off", match="off"), src_output=1, y=200)
    add_output(g, "", add_subtract(g, song, inst, match="off"), src_output=1, y=300)
    assert list(build.output_names(g).values()) == ["Inst aligned", "Inst matched", "Inst", "Inst aligned 2"]


@pytest.mark.parametrize("align, match", [("", ""), ("off", ""), ("off", "off")])
def test_a_subtracts_two_outputs_add_up_to_its_audio(tmp_path, align, match):
    """The subtracted output is the minus input as it was subtracted: aligned and its polarity matched first,
    unless Align first is unchecked, and its level matched, unless Match level is unchecked."""
    out = tmp_path / "out"
    out.mkdir()
    vocals = soundfile.read(noise(tmp_path / "vocals.wav", 1), dtype="float64")[0]
    instrumental = noise(tmp_path / "instrumental.wav", 2)
    inst = soundfile.read(instrumental, dtype="float64")[0]
    master = noise(tmp_path / "master.wav", 0, data=vocals + inst)
    late = offset_copy(tmp_path / "late.wav", instrumental, 700, invert=True)
    g = Graph()
    node = add_subtract(g, add_input(g, "Master", master), add_input(g, "Instrumental", late), align=align,
                        match=match)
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
def test_subtract_matches_the_level_of_what_it_takes_away(tmp_path, match):
    out = tmp_path / "out"
    out.mkdir()
    vocals = soundfile.read(noise(tmp_path / "vocals.wav", 1), dtype="float64")[0]
    inst = soundfile.read(noise(tmp_path / "instrumental.wav", 2), dtype="float64")[0]
    master = noise(tmp_path / "master.wav", 0, data=vocals + inst)
    quiet = noise(tmp_path / "quiet.wav", 3, data=inst * 0.7)
    g = Graph()
    node = add_subtract(g, add_input(g, "Master", master), add_input(g, "Instrumental", quiet), align="off",
                        match=match)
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


def add_match(g: Graph, reference: int | None, source: int | None) -> int:
    node = g.add_node("match", 250, 0)
    if reference is not None:
        g.connect(reference, 0, node.id, 0)
    if source is not None:
        g.connect(source, 0, node.id, 1)
    return node.id


@pytest.mark.parametrize("sign", [1, -1])
def test_match_level_scales_the_audio_to_the_reference_keeping_its_polarity(tmp_path, sign):
    out = tmp_path / "out"
    out.mkdir()
    loud = read(tone(tmp_path / "loud.wav")).astype(np.float64)
    quiet = noise(tmp_path / "quiet.wav", 0, data=loud * 0.5 * sign)
    g = Graph()
    add_output(g, "Out", add_match(g, add_input(g, "Loud", str(tmp_path / "loud.wav")), add_input(g, "Quiet", quiet)))
    plan = make_plan(g)
    assert [s.label for s in plan.steps] == [
        "Loading loud.wav", "Loading quiet.wav", "Matching the level of Quiet to Loud", "Preparing Out.wav",
        *finish("Out.wav")]
    ok, _, lines = run(plan, out)
    assert ok and (build.INFO, "Changed the level of Quiet by +6.02 dB to match Loud.") in lines
    assert ((build.INFO, "Quiet has the opposite polarity to Loud; left as it is.") in lines) == (sign < 0)
    assert np.allclose(read(out / "Out.wav"), loud * sign, atol=1e-6)


def test_match_level_leaves_audio_with_nothing_in_common_alone(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    song = tone(tmp_path / "song.wav")
    silence = noise(tmp_path / "silence.wav", 0, data=np.zeros((4410, 2)))
    g = Graph()
    add_output(g, "Out", add_match(g, add_input(g, "Silence", silence), add_input(g, "Song", song)))
    ok, _, lines = run(make_plan(g), out)
    assert ok and (build.WARNING, "Song is silent or has nothing in common with Silence, so its level was left as "
                                  "it is.") in lines
    assert np.array_equal(read(out / "Out.wav"), read(song))


def test_matched_outputs_are_named_after_their_audio(tmp_path):
    g = Graph()
    stem = add_input(g, "Vocals", tone(tmp_path / "vocals.wav"))
    add_output(g, "", add_match(g, add_input(g, "Song", tone(tmp_path / "song.wav")), stem))
    assert list(build.output_names(g).values()) == ["Vocals matched"]


def test_unconnected_match_level_inputs_are_named(tmp_path):
    g = Graph()
    add_output(g, "Out", add_match(g, add_input(g, "Song", tone(tmp_path / "song.wav")), None))
    assert problems(g) == ["The audio input of Match Level has nothing connected to it."]


def test_unconnected_subtract_inputs_are_named(tmp_path):
    g = Graph()
    add_output(g, "Out", add_subtract(g, add_input(g, "Song", tone(tmp_path / "song.wav")), None))
    assert problems(g) == ["The minus input of Subtract has nothing connected to it."]


def test_align_aligns_each_audio_input_to_the_reference_on_its_own_output(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    stem = tone(tmp_path / "stem.wav", silent_start=500)
    g = Graph()
    node = add_align(g, add_input(g, "Stem", stem), add_input(g, "Mix", offset_copy(tmp_path / "mix.wav", stem, 700)))
    early = offset_copy(tmp_path / "early.wav", stem, 200)
    assert g.add_source(add_input(g, "Early", early), 0, node) is not None
    add_output(g, "", node, src_output=0, y=0)
    add_output(g, "", node, src_output=1, y=100)
    assert list(build.output_names(g).values()) == ["Stem aligned", "Early aligned"]
    ok, labels, _ = run(make_plan(g), out)
    assert ok and [label for _, label in labels] == [
        "Loading mix.wav", "Loading stem.wav", "Aligning Stem to Mix", "Preparing Stem aligned.wav",
        "Loading early.wav", "Aligning Early to Mix", "Preparing Early aligned.wav",
        *finish("Stem aligned.wav", "Early aligned.wav")]
    assert np.array_equal(read(out / "Stem aligned.wav"), audio.shift(read(stem).astype(np.float64), 700)
                          .astype(np.float32))
    assert np.array_equal(read(out / "Early aligned.wav"), audio.shift(read(early).astype(np.float64), 500)
                          .astype(np.float32))


def test_only_the_align_outputs_an_output_needs_are_aligned(tmp_path):
    g = Graph()
    node = add_align(g, add_input(g, "A", tone(tmp_path / "a.wav")), add_input(g, "Mix", tone(tmp_path / "mix.wav")))
    g.add_source(add_input(g, "B", tone(tmp_path / "b.wav")), 0, node)
    add_output(g, "Out", node, src_output=1)
    assert [s.label for s in make_plan(g).steps] == [
        "Loading mix.wav", "Loading b.wav", "Aligning B to Mix", "Preparing Out.wav", *finish("Out.wav")]


def test_an_align_outputs_separation_key_does_not_depend_on_its_other_inputs(tmp_path):
    files = {name: noise(tmp_path / f"{name}.wav", seed) for seed, name in enumerate(("mix", "a", "b"))}

    def key(with_a: bool) -> str:
        g = Graph()
        node = add_align(g, add_input(g, "A", files["a"]) if with_a else None, add_input(g, "Mix", files["mix"]))
        g.add_source(add_input(g, "B", files["b"]), 0, node)
        separate = g.add_node("mvsep", 500, 0)
        g.connect(node, 1 if with_a else 0, separate.id, 0)
        return build.separation_key(g, separate.id)

    assert key(True) == key(False) is not None


def test_subtract_takes_away_every_minus_each_aligned_on_its_own(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    vocals = soundfile.read(noise(tmp_path / "vocals.wav", 1), dtype="float64")[0]
    drums, bass = noise(tmp_path / "drums.wav", 2), noise(tmp_path / "bass.wav", 3)
    master = noise(tmp_path / "master.wav", 0, data=vocals + read(drums) + read(bass))
    g = Graph()
    node = add_subtract(g, add_input(g, "Master", master),
                        add_input(g, "Drums", offset_copy(tmp_path / "late_drums.wav", drums, 700, invert=True)),
                        match="off")
    g.add_source(add_input(g, "Bass", offset_copy(tmp_path / "late_bass.wav", bass, 300)), 0, node)
    set_alignment(g, node, "whole_sample")
    for output in range(3):
        add_output(g, "", node, src_output=output, y=100 * output)
    assert list(build.output_names(g).values()) == ["Master − Drums − Bass", "Drums aligned", "Bass aligned"]
    ok, labels, lines = run(make_plan(g), out)
    assert ok and sum(label.startswith("Aligning") for _, label in labels) == 2  # once each
    assert "Subtracting Drums + Bass from Master" in [label for _, label in labels]
    assert (build.INFO, "Moved Drums earlier by 700 samples (15.873 ms).") in lines
    assert (build.INFO, "Moved Bass earlier by 300 samples (6.803 ms).") in lines
    result = read(out / "Master − Drums − Bass.wav")
    assert np.allclose(result[:len(vocals)], vocals, atol=1e-6)
    assert np.allclose(read(out / "Drums aligned.wav")[:len(vocals)], read(drums), atol=1e-6)
    assert np.allclose(read(out / "Bass aligned.wav")[:len(vocals)], read(bass), atol=1e-6)


def test_a_subtract_of_many_minuses_is_named_after_the_first_two(tmp_path):
    g = Graph()
    node = add_subtract(g, add_input(g, "Song", tone(tmp_path / "song.wav")), None)
    for name in ("A", "B", "C", "D"):
        g.add_source(add_input(g, name, tone(tmp_path / f"{name}.wav")), 0, node)
    add_output(g, "", node)
    assert list(build.output_names(g).values()) == ["Song − A − B − 2 more"]


def test_unconnected_invert_is_a_problem(tmp_path):
    g = Graph()
    add_output(g, "Out", add_invert(g, None))
    assert "Invert" in " ".join(problems(g))


def add_mix(g: Graph, *sources) -> int:
    """A Mix of the given (node, output) sources."""
    node = g.add_node("mix", 250, 0)
    for index, (source, output) in enumerate(sources):
        g.connect(source, output, node.id, index)
    return node.id


def test_mixed_outputs_are_named_after_their_sources(tmp_path):
    g = Graph()
    song, vocals, drums, bass, keys, pads = (add_input(g, name) for name in
                                             ("Song", "Vocals", "Drums", "Bass", "Keys", "Pads"))
    split = add_split(g, song)
    add_output(g, "", add_mix(g, (drums, 0), (bass, 0), (vocals, 0)), y=100)
    add_output(g, "", add_mix(g, (vocals, 0)), y=200)
    add_output(g, "", add_mix(g, (split, 0), (split, 1)), y=300)
    add_output(g, "", add_mix(g, *((n, 0) for n in (drums, bass, vocals, keys, pads, song))), y=400)
    add_output(g, "", add_mix(g), y=500)
    assert list(build.output_names(g).values()) == [
        "Drums + Bass + Vocals", "Vocals", "Song center + Song side",
        "Drums + Bass + 4 more", "Mix"]


def test_mix_with_nothing_connected_is_a_problem():
    g = Graph()
    add_output(g, "Out", add_mix(g))
    assert problems(g) == ["A Mix node has nothing connected to it."]


# --- Running ---


def read(path) -> np.ndarray:
    data, rate = soundfile.read(path, dtype="float32")
    assert rate == audio.RATE
    return data


def test_build_writes_the_split(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    path = tone(tmp_path / "song.wav")
    g = Graph()
    split = add_split(g, add_input(g, "Song", path))
    add_output(g, "Mid", split, 0, y=0)
    add_output(g, "Side", split, 1, y=100)

    ok, labels, lines = run(make_plan(g), out)
    assert ok
    assert [i for i, _ in labels] == [0, 1, 2, 3, 4, 5, 6]
    assert lines[-1] == (build.DONE, f"Done. Wrote 2 files to {out}.")
    assert sorted(os.listdir(out)) == ["Mid.wav", "Side.wav"]  # and no temporary files left

    source = soundfile.read(path, dtype="float64")[0]
    mid, side = read(out / "Mid.wav"), read(out / "Side.wav")
    expected_mid, expected_side = audio.split_paulus_torcoli(source)
    assert np.array_equal(mid, expected_mid.astype(np.float32))
    assert np.array_equal(side, expected_side.astype(np.float32))


@pytest.mark.parametrize("channels, signs", [("", (-1, -1)), ("left", (-1, 1)), ("right", (1, -1))])
def test_build_writes_the_inverted_audio(tmp_path, channels, signs):
    out = tmp_path / "out"
    out.mkdir()
    path = tone(tmp_path / "song.wav")
    g = Graph()
    add_output(g, "Out", add_invert(g, add_input(g, "Song", path), channels=channels))
    plan = make_plan(g)
    assert "Inverting Song" in [s.label for s in plan.steps]
    assert run(plan, out)[0]
    source = read(path)
    assert np.array_equal(read(out / "Out.wav"), source * np.array(signs, dtype=np.float32))


def add_map_channels(g: Graph, source: int | None, left: str = "", right: str = "") -> int:
    node = g.add_node("map_channels", 250, 0)
    if source is not None:
        g.connect(source, 0, node.id, 0)
    g.set_value(node.id, "left", left)
    g.set_value(node.id, "right", right)
    return node.id


def test_map_channels_outputs_are_named_after_their_source_and_routing(tmp_path):
    g = Graph()
    song = add_input(g, "Song")
    for y, (left, right) in enumerate([("right", "left"), ("", "left"), ("right", ""), ("mono", "mono"),
                                       ("mono", ""), ("", "")]):
        add_output(g, "", add_map_channels(g, song, left, right), y=100 * y)
    assert list(build.output_names(g).values()) == [
        "Song channels swapped", "Song left channel", "Song right channel", "Song mono", "Song channels rerouted",
        "Song"]


def test_unconnected_map_channels_is_a_problem(tmp_path):
    g = Graph()
    add_output(g, "Out", add_map_channels(g, None, "mono", "mono"))
    assert "Map Channels" in " ".join(problems(g))


@pytest.mark.parametrize("left, right, label, expected", [
    ("right", "left", "Swapping the channels of Song", lambda x: x[:, [1, 0]]),
    ("", "left", "Copying the left channel of Song to both channels", lambda x: x[:, [0, 0]]),
    ("right", "", "Copying the right channel of Song to both channels", lambda x: x[:, [1, 1]]),
    ("mono", "mono", "Mixing Song down to mono", lambda x: np.column_stack([(x[:, 0] + x[:, 1]) / 2] * 2)),
    ("", "mono", "Rerouting the channels of Song", lambda x: np.column_stack([x[:, 0], (x[:, 0] + x[:, 1]) / 2])),
])
def test_build_writes_the_rerouted_channels(tmp_path, left, right, label, expected):
    out = tmp_path / "out"
    out.mkdir()
    path = tone(tmp_path / "song.wav")
    g = Graph()
    song = add_input(g, "Song", path)
    add_output(g, "Out", add_map_channels(g, song, left, right), y=0)
    add_output(g, "Same", add_map_channels(g, song), y=100)
    plan = make_plan(g)
    labels = [s.label for s in plan.steps]
    assert [step for step in labels if "Song" in step] == [label]  # left as it is needs no step of its own
    assert run(plan, out)[0]
    source = read(path).astype(np.float64)
    assert np.allclose(read(out / "Out.wav"), expected(source), atol=1e-7)
    assert np.array_equal(read(out / "Same.wav"), read(path))


def add_gain(g: Graph, source: int | None, value: str = "") -> int:
    node = g.add_node("gain", 250, 0)
    if source is not None:
        g.connect(source, 0, node.id, 0)
    g.set_value(node.id, "gain", value)
    return node.id


def test_gain_outputs_are_named_after_their_source_and_level(tmp_path):
    g = Graph()
    song = add_input(g, "Song")
    add_output(g, "", add_gain(g, song, "-6"), y=0)
    add_output(g, "", add_gain(g, song, "2.5"), y=100)
    add_output(g, "", add_gain(g, song), y=200)
    assert list(build.output_names(g).values()) == ["Song −6 dB", "Song +2.5 dB", "Song 0 dB"]


def test_unconnected_gain_is_a_problem(tmp_path):
    g = Graph()
    add_output(g, "Out", add_gain(g, None, "-6"))
    assert "Gain" in " ".join(problems(g))


def test_build_writes_the_audio_at_the_gain(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    path = tone(tmp_path / "song.wav")
    g = Graph()
    song = add_input(g, "Song", path)
    add_output(g, "Quieter", add_gain(g, song, "-6"), y=0)
    add_output(g, "Same", add_gain(g, song), y=100)
    plan = make_plan(g)
    labels = [s.label for s in plan.steps]
    assert "Changing the level of Song by −6 dB" in labels
    assert len([label for label in labels if label.startswith("Changing")]) == 1  # 0 dB needs no step
    assert run(plan, out)[0]
    source = read(path).astype(np.float64)
    assert np.allclose(read(out / "Quieter.wav"), source * 10 ** (-6 / 20), atol=1e-7)
    assert np.array_equal(read(out / "Same.wav"), read(path))


def add_pan(g: Graph, source: int | None, value: str = "") -> int:
    node = g.add_node("pan", 250, 0)
    if source is not None:
        g.connect(source, 0, node.id, 0)
    g.set_value(node.id, "pan", value)
    return node.id


def test_pan_outputs_are_named_after_their_source_and_position(tmp_path):
    g = Graph()
    song = add_input(g, "Song")
    add_output(g, "", add_pan(g, song, "-30"), y=0)
    add_output(g, "", add_pan(g, song, "100"), y=100)
    add_output(g, "", add_pan(g, song), y=200)
    assert list(build.output_names(g).values()) == [
        "Song panned 30% left", "Song panned 100% right", "Song panned center"]


def test_unconnected_pan_is_a_problem(tmp_path):
    g = Graph()
    add_output(g, "Out", add_pan(g, None, "-30"))
    assert "Pan" in " ".join(problems(g))


def test_build_writes_the_panned_audio(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    path = tone(tmp_path / "song.wav")
    g = Graph()
    song = add_input(g, "Song", path)
    add_output(g, "Left", add_pan(g, song, "-50"), y=0)
    add_output(g, "Center", add_pan(g, song), y=100)
    plan = make_plan(g)
    labels = [s.label for s in plan.steps]
    assert "Panning Song 50% left" in labels
    assert len([label for label in labels if label.startswith("Panning")]) == 1  # center needs no step
    assert run(plan, out)[0]
    source = read(path).astype(np.float64)
    assert np.array_equal(read(out / "Left.wav")[:, 0], read(path)[:, 0])
    assert np.allclose(read(out / "Left.wav")[:, 1], source[:, 1] * np.tan(np.pi / 8), atol=1e-7)
    assert np.array_equal(read(out / "Center.wav"), read(path))


def test_build_writes_the_mix_padding_shorter_tracks(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    paths = [tone(tmp_path / f"{name}.wav", frames=frames)
             for name, frames in [("song", 4410), ("vocals", 2205), ("drums", 3000)]]
    g = Graph()
    names = ("Song", "Vocals", "Drums")
    song, vocals, drums = (add_input(g, name, path) for name, path in zip(names, paths, strict=True))
    add_output(g, "Out", add_mix(g, (song, 0), (vocals, 0), (drums, 0)))
    plan = make_plan(g)
    assert "Mixing Song + Vocals + Drums" in [s.label for s in plan.steps]
    assert run(plan, out)[0]
    song_data, vocals_data, drums_data = (read(path).astype(np.float64) for path in paths)
    expected = song_data.copy()
    expected[:len(vocals_data)] += vocals_data
    expected[:len(drums_data)] += drums_data
    assert np.array_equal(read(out / "Out.wav"), expected.astype(np.float32))


def test_subtracting_a_source_from_itself_is_silent(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    g = Graph()
    song = add_input(g, "Song", tone(tmp_path / "song.wav"))
    add_output(g, "Out", add_subtract(g, song, song, align="off"))
    assert run(make_plan(g), out)[0]
    data = read(out / "Out.wav")
    assert len(data) == 4410 and not data.any()


def test_mono_input_is_logged_and_copied(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    g = Graph()
    add_output(g, "Out", add_input(g, "Mono", tone(tmp_path / "mono.wav", channels=1)))
    ok, _, lines = run(make_plan(g), out)
    assert ok and (build.INFO, "mono.wav is mono; using it on both channels.") in lines
    data = read(out / "Out.wav")
    assert np.array_equal(data[:, 0], data[:, 1])


def test_resampled_input_is_written_at_44_1_khz(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    g = Graph()
    add_output(g, "Out", add_input(g, "Song", tone(tmp_path / "song.wav", rate=48000, frames=4800)))
    assert run(make_plan(g), out)[0]
    assert len(read(out / "Out.wav")) == 4410


@pytest.mark.parametrize("resampling, quality, method", [
    ("", "VHQ", "soxr, high quality"),
    ("medium", "HQ", "soxr, medium quality"),
    ("low", "MQ", "soxr, low quality"),
    ("exact", None, "exact"),
])
def test_resampling_follows_the_project_setting(tmp_path, resampling, quality, method):
    out = tmp_path / "out"
    out.mkdir()
    path = tone(tmp_path / "song.wav", rate=48000, frames=4800)
    g = Graph()
    g.set_setting("resampling", resampling)
    add_output(g, "Out", add_input(g, "Song", path))
    plan = make_plan(g)
    assert plan.steps[1].label == f"Resampling song.wav from 48000 Hz to 44100 Hz ({method})"
    assert run(plan, out)[0]
    x = soundfile.read(path, dtype="float64")[0]
    if quality is None:
        expected = audio.resample(x, 48000, audio.RATE)
    else:
        expected = audio.resample_soxr(x, 48000, audio.RATE, quality)
    assert np.array_equal(read(out / "Out.wav"), audio.to_float32(expected))


def test_outputs_are_written_at_the_project_sample_rate(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    g = Graph()
    g.set_setting("rate", "48000")
    same = add_input(g, "Same", tone(tmp_path / "same.wav", rate=48000, frames=4800))
    other = add_input(g, "Other", tone(tmp_path / "other.wav", rate=44100, frames=4410), y=100)
    add_output(g, "Same", same, y=0)
    add_output(g, "Other", other, y=100)
    plan = make_plan(g)
    assert [s.label for s in plan.steps] == [
        "Loading same.wav",
        "Preparing Same.wav",
        "Loading other.wav",
        "Resampling other.wav from 44100 Hz to 48000 Hz (soxr, high quality)",
        "Preparing Other.wav",
        *finish("Same.wav", "Other.wav"),
    ]
    assert run(plan, out)[0]
    for name in ("Same.wav", "Other.wav"):
        data, rate = soundfile.read(out / name, dtype="float32")
        assert rate == 48000 and len(data) == 4800
    assert np.array_equal(soundfile.read(out / "Same.wav", dtype="float32")[0],
                          soundfile.read(tmp_path / "same.wav", dtype="float32")[0])


def test_alignment_log_gives_milliseconds_at_the_project_rate(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    g = Graph()
    g.set_setting("rate", "48000")
    stem = tone(tmp_path / "stem.wav", rate=48000, frames=48000)
    x = soundfile.read(stem, dtype="float64")[0]
    later = tmp_path / "later.wav"
    soundfile.write(later, np.concatenate((np.zeros((48, 2)), x)), 48000, subtype="DOUBLE")
    align = g.add_node("align", 240, 0).id
    set_alignment(g, align, "whole_sample")
    g.connect(add_input(g, "Later", str(later), y=100), 0, align, 0)
    g.connect(add_input(g, "Stem", stem), 0, align, 1)
    add_output(g, "Out", align)
    ok, _, lines = run(make_plan(g), out)
    assert ok and (build.INFO, "Moved Stem later by 48 samples (1.000 ms).") in lines


def test_loud_float_outputs_are_kept_when_the_user_lets_them_clip(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    path = tmp_path / "loud.wav"
    soundfile.write(path, np.full((100, 2), 2.0, dtype=np.float32), 44100, subtype="FLOAT")
    g = Graph()
    add_output(g, "Loud", add_input(g, "Loud", str(path)))
    ok, _, lines = run(make_plan(g), out)  # run's choose_gain lets them clip
    assert ok and (build.WARNING, "Left Loud.wav peaking above 0 dBFS.") in lines
    assert np.all(read(out / "Loud.wav") == 2.0)


def test_cancelling_writes_nothing_and_keeps_old_files(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "A.wav").write_bytes(b"old")
    g = Graph()
    source = add_input(g, "Song", tone(tmp_path / "song.wav"))
    add_output(g, "A", source, y=0)
    add_output(g, "B", source, y=100)

    ok, labels, lines = run(make_plan(g), out, cancel_at=1)  # after writing A, before B
    assert not ok and len(labels) == 2
    assert lines[-1] == (build.INFO, "Cancelled. No files were written.")
    assert os.listdir(out) == ["A.wav"] and (out / "A.wav").read_bytes() == b"old"


def test_a_failed_build_writes_nothing(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    g = Graph()
    good = add_input(g, "Good", tone(tmp_path / "good.wav"))
    bad = tmp_path / "bad.wav"
    tone(bad)
    add_output(g, "A", good, y=0)
    add_output(g, "B", add_input(g, "Bad", str(bad)), y=100)
    plan = make_plan(g)
    bad.write_text("damaged after the check")

    ok, _, lines = run(plan, out)
    assert not ok and lines[-1] == (build.ERROR, "bad.wav couldn't be read as audio.")
    assert os.listdir(out) == []


def test_existing_files(tmp_path):
    g = Graph()
    source = add_input(g, "Song", tone(tmp_path / "song.wav"))
    add_output(g, "A", source, y=0)
    add_output(g, "B", source, y=100)
    (tmp_path / "B.wav").write_bytes(b"")
    assert build.existing_files(make_plan(g), str(tmp_path)) == ["B.wav"]


@pytest.mark.parametrize("algorithm, split", [
    ("", audio.split_paulus_torcoli),
    ("paulus_torcoli", audio.split_paulus_torcoli),
    ("mid_side", audio.split_mid_side),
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


# --- Choosing Outputs ---


def test_outputs_left_out_are_not_computed_or_written(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    g = Graph()
    song = add_input(g, "Song", tone(tmp_path / "song.wav"))
    add_output(g, "", add_split(g, song), 1, y=0)  # "Song side"
    skipped = add_output(g, "", song, y=100)  # "Song"
    other = add_input(g, "Other", tone(tmp_path / "other.wav"))
    left_out = add_output(g, "Other out", other, y=200)
    names = build.output_names(g)
    for node_id in (skipped, left_out):
        g.set_value(node_id, "build", "off")
    assert build.output_names(g) == names  # default names don't depend on what's built
    plan = make_plan(g)
    assert [s.label for s in plan.steps] == [
        "Loading song.wav", "Splitting Song into center and side", "Preparing Song side.wav", *finish("Song side.wav")]
    assert run(plan, out)[0] and os.listdir(out) == ["Song side.wav"]


def test_choosing_no_outputs_is_a_problem(tmp_path):
    g = Graph()
    g.set_value(add_output(g, "Out", add_input(g, "Song", tone(tmp_path / "song.wav"))), "build", "off")
    assert problems(g) == [strings.NOTHING_CHOSEN]


def test_problems_of_outputs_left_out_are_not_reported(tmp_path):
    g = Graph()
    song = add_input(g, "Song", tone(tmp_path / "song.wav"))
    add_output(g, "Same", song, y=0)
    g.set_value(add_output(g, "same", song, y=100), "build", "off")  # would clash
    g.set_value(add_output(g, "Nothing", y=200), "build", "off")  # unconnected
    assert make_plan(g).files == ["Same.wav"]


# --- Formats ---


def test_files_are_written_in_the_chosen_format(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    g = Graph()
    add_output(g, "Out", add_input(g, "Song", tone(tmp_path / "song.wav")))
    export = formats.Export(formats.FLAC, {"flac_depth": formats.DEPTH_16})
    plan = make_plan(g, export=export)
    assert plan.files == ["Out.flac"]
    assert run(plan, out)[0] and os.listdir(out) == ["Out.flac"]  # and no temporary files left
    info = soundfile.info(out / "Out.flac")
    assert (info.format, info.subtype, info.samplerate) == ("FLAC", "PCM_16", 44100)
    expected = soundfile.read(tmp_path / "song.wav")[0]
    assert np.abs(soundfile.read(out / "Out.flac")[0] - expected).max() <= 2 ** -15


def test_formats_that_cant_hold_the_project_rate_are_resampled_as_they_are_prepared(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    g = Graph()
    g.set_setting("rate", "96000")
    add_output(g, "Out", add_input(g, "Song", tone(tmp_path / "song.wav", rate=96000, frames=9600)))
    plan = make_plan(g, export=formats.Export(formats.MP3))
    assert strings.STEP_PREPARE_RESAMPLE.format(file="Out.mp3", rate=96000, target=48000,
                                                method="soxr, high quality") in [s.label for s in plan.steps]
    assert run(plan, out)[0]
    assert soundfile.info(out / "Out.mp3").samplerate == 48000


# --- Clipping ---


def loud_graph(tmp_path, peaks: dict[str, float]) -> Graph:
    """An Output for each name in `peaks`, of a constant signal at that peak (as a sample value)."""
    g = Graph()
    for y, (name, peak) in enumerate(peaks.items()):
        path = tmp_path / f"{name}.wav"
        soundfile.write(path, np.full((100, 2), peak, dtype=np.float32), 44100, subtype="FLOAT")
        add_output(g, name, add_input(g, name, str(path), y=y * 100), y=y * 100)
    return g


def run_choosing(plan, folder, answer):
    asked, lines = [], []

    def choose(peaks):
        asked.append(peaks)
        return answer

    ok = build.run(plan, str(folder), lambda index, label: None, lambda kind, text: lines.append((kind, text)),
                   lambda: False, choose_gain=choose)
    return ok, asked, lines


def test_files_that_would_clip_are_turned_down_by_the_amount_chosen(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    loud = 10 ** (2.96 / 20)
    g = loud_graph(tmp_path, {"Loud": loud, "Quiet": 0.5})
    export = formats.Export(formats.WAV, {"wav_depth": formats.DEPTH_24})
    ok, asked, lines = run_choosing(make_plan(g, export=export), out, 3.0)
    assert ok and [[(name, round(peak, 2)) for name, peak in peaks] for peaks in asked] == [[("Loud.wav", 2.96)]]
    assert (build.INFO, "Turned every file down by 3 dB.") in lines
    assert audio.peak_dbfs(soundfile.read(out / "Loud.wav")[0]) == pytest.approx(-0.04, abs=1e-3)
    assert np.allclose(soundfile.read(out / "Quiet.wav")[0], 0.5 * 10 ** (-3 / 20), atol=1e-6)  # every file


def test_files_left_to_clip_are_clipped_and_logged(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    g = loud_graph(tmp_path, {"A": 2.0, "B": 1.5, "C": 1.2})
    export = formats.Export(formats.WAV, {"wav_depth": formats.DEPTH_16})
    ok, _, lines = run_choosing(make_plan(g, export=export), out, 0.0)
    assert ok and (build.WARNING, "Left 3 files to clip.") in lines
    assert np.all(soundfile.read(out / "A.wav", dtype="int16")[0] == 32767)


def test_quiet_files_are_not_asked_about(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    ok, asked, _ = run_choosing(make_plan(loud_graph(tmp_path, {"Quiet": 1.0})), out, None)
    assert ok and asked == []


def test_cancelling_the_clipping_prompt_writes_nothing(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "Loud.wav").write_bytes(b"old")
    ok, asked, lines = run_choosing(make_plan(loud_graph(tmp_path, {"Loud": 2.0})), out, None)
    assert not ok and len(asked) == 1 and lines[-1] == (build.INFO, strings.LOG_CANCELLED)
    assert os.listdir(out) == ["Loud.wav"] and (out / "Loud.wav").read_bytes() == b"old"

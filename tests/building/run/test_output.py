import os

import numpy as np
import pytest
import soundfile

from build_helpers import add_input, add_output, finish, read, run, tone
from building.build import make_plan
from building.plan import ERROR, INFO, WARNING
from building.run import run as run_build
from document.graph import Graph
from dsp import audio, formats
from dsp.resampler import resample, resample_soxr
from strings import progress_text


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
        expected = resample(x, 48000, audio.RATE)
    else:
        expected = resample_soxr(x, 48000, audio.RATE, quality)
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


def test_loud_float_outputs_are_kept_when_the_user_lets_them_clip(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    path = tmp_path / "loud.wav"
    soundfile.write(path, np.full((100, 2), 2.0, dtype=np.float32), 44100, subtype="FLOAT")
    g = Graph()
    add_output(g, "Loud", add_input(g, "Loud", str(path)))
    ok, _, lines = run(make_plan(g), out)  # run's choose_gain lets them clip
    assert ok and (WARNING, "Left Loud.wav peaking above 0 dBFS.") in lines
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
    assert lines[-1] == (INFO, "Cancelled. No files were written.")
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
    assert not ok and lines[-1] == (ERROR, "bad.wav couldn't be read as audio.")
    assert os.listdir(out) == []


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
    assert progress_text.STEP_PREPARE_RESAMPLE.format(file="Out.mp3", rate=96000, target=48000,
                                                method="soxr, high quality") in [s.label for s in plan.steps]
    assert run(plan, out)[0]
    assert soundfile.info(out / "Out.mp3").samplerate == 48000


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

    ok = run_build(plan, str(folder), lambda index, label: None, lambda kind, text: lines.append((kind, text)),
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
    assert (INFO, "Turned every file down by 3 dB.") in lines
    assert audio.peak_dbfs(soundfile.read(out / "Loud.wav")[0]) == pytest.approx(-0.04, abs=1e-3)
    assert np.allclose(soundfile.read(out / "Quiet.wav")[0], 0.5 * 10 ** (-3 / 20), atol=1e-6)  # every file


def test_files_left_to_clip_are_clipped_and_logged(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    g = loud_graph(tmp_path, {"A": 2.0, "B": 1.5, "C": 1.2})
    export = formats.Export(formats.WAV, {"wav_depth": formats.DEPTH_16})
    ok, _, lines = run_choosing(make_plan(g, export=export), out, 0.0)
    assert ok and (WARNING, "Left 3 files to clip.") in lines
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
    assert not ok and len(asked) == 1 and lines[-1] == (INFO, progress_text.LOG_CANCELLED)
    assert os.listdir(out) == ["Loud.wav"] and (out / "Loud.wav").read_bytes() == b"old"

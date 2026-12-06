import os

import pytest

from build_helpers import add_input, add_output, add_split, finish, problems, run, tone
from building import build
from building.build import make_plan
from building.names import export_name, output_names
from document.graph import Graph
from strings import build_text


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
    assert output_names(g) == {1: "Output", 2: "Output 2"}
    assert problems(g) == ['Output "Output" has nothing connected to it.',
                           'Output "Output 2" has nothing connected to it.']


def test_nothing_to_build_without_outputs():
    g = Graph()
    add_input(g, "Song")
    assert problems(g) == [build_text.NOTHING_TO_BUILD]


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


def test_existing_files(tmp_path):
    g = Graph()
    source = add_input(g, "Song", tone(tmp_path / "song.wav"))
    add_output(g, "A", source, y=0)
    add_output(g, "B", source, y=100)
    (tmp_path / "B.wav").write_bytes(b"")
    assert build.existing_files(make_plan(g), str(tmp_path)) == ["B.wav"]


def test_outputs_left_out_are_not_computed_or_written(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    g = Graph()
    song = add_input(g, "Song", tone(tmp_path / "song.wav"))
    add_output(g, "", add_split(g, song), 1, y=0)  # "Song side"
    skipped = add_output(g, "", song, y=100)  # "Song"
    other = add_input(g, "Other", tone(tmp_path / "other.wav"))
    left_out = add_output(g, "Other out", other, y=200)
    names = output_names(g)
    for node_id in (skipped, left_out):
        g.set_value(node_id, "build", "off")
    assert output_names(g) == names  # default names don't depend on what's built
    plan = make_plan(g)
    assert [s.label for s in plan.steps] == [
        "Loading song.wav", "Splitting Song into center and side", "Preparing Song side.wav", *finish("Song side.wav")]
    assert run(plan, out)[0] and os.listdir(out) == ["Song side.wav"]


def test_choosing_no_outputs_is_a_problem(tmp_path):
    g = Graph()
    g.set_value(add_output(g, "Out", add_input(g, "Song", tone(tmp_path / "song.wav"))), "build", "off")
    assert problems(g) == [build_text.NOTHING_CHOSEN]


def test_problems_of_outputs_left_out_are_not_reported(tmp_path):
    g = Graph()
    song = add_input(g, "Song", tone(tmp_path / "song.wav"))
    add_output(g, "Same", song, y=0)
    g.set_value(add_output(g, "same", song, y=100), "build", "off")  # would clash
    g.set_value(add_output(g, "Nothing", y=200), "build", "off")  # unconnected
    assert make_plan(g).files == ["Same.wav"]

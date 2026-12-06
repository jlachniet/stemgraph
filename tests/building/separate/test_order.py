import os

from building import recipes
from building.build import make_plan
from building.plan import COLLECT, SUBMIT
from document.graph import Graph
from separate_helpers import add_input, add_output, add_separate, song_graph, tone
from strings import progress_text


def test_keys_follow_what_decides_the_result_and_nothing_else(tmp_path, models):
    g, song, separate = song_graph(tmp_path, models)
    key = recipes.separation_key(g, separate)
    assert key and len(key) == 64

    g.set_value(song, "name", "Renamed")
    g.move_node(separate, 999, 999) if hasattr(g, "move_node") else None
    tone(tmp_path / "copy.wav")  # the same audio in another file
    g.set_value(song, "file", str(tmp_path / "copy.wav"))
    assert recipes.separation_key(g, separate) == key

    g.set_value(separate, "add_opt3", "1")
    assert recipes.separation_key(g, separate) != key
    g.set_value(separate, "add_opt3", "0")
    g.set_setting("rate", "48000")
    assert recipes.separation_key(g, separate) != key
    g.set_setting("rate", "")
    edited = tmp_path / "copy.wav"
    modified = os.stat(edited).st_mtime_ns
    tone(edited, seed=2)
    # Hashes are remembered by size and modification time, and this file keeps its size: date the edit a second
    # later, so that it doesn't land in the same tick of the file system's clock.
    os.utime(edited, ns=(modified + 1_000_000_000, modified + 1_000_000_000))
    assert recipes.separation_key(g, separate) != key


def test_keys_cover_the_processing_before_the_separation(tmp_path, models):
    g = Graph()
    song = add_input(g, tone(tmp_path / "song.wav"))
    invert = g.add_node("invert", 100, 0)
    g.connect(song, 0, invert.id, 0)
    separate = add_separate(g, models, invert.id)
    key = recipes.separation_key(g, separate)
    g.set_value(invert.id, "channels", "left")
    assert recipes.separation_key(g, separate) != key


def test_separations_start_first_and_local_work_runs_while_mvsep_separates(tmp_path, models, cache):
    g, _, separate = song_graph(tmp_path, models)
    other = add_input(g, tone(tmp_path / "other.wav", seed=3), "Drums")
    invert = g.add_node("invert", 100, 300)
    g.connect(other, 0, invert.id, 0)
    add_output(g, "A Drums inverted", invert.id, y=-100)  # first in build order, before the separation's outputs
    plan = make_plan(g, models, cache, True)
    assert [step.label for step in plan.steps] == [
        progress_text.STEP_LOAD.format(file="song.wav"),
        progress_text.STEP_SEND.format(source="Song", model=models.model("40").name),
        progress_text.STEP_LOAD.format(file="other.wav"),
        progress_text.STEP_INVERT.format(source="Drums"),
        progress_text.STEP_PREPARE.format(file="A Drums inverted.wav"),
        progress_text.STEP_COLLECT.format(source="Song"),
        progress_text.STEP_PREPARE.format(file="Vocals.wav"),
        progress_text.STEP_PREPARE.format(file="Other.wav"),
        progress_text.STEP_LEVELS,
        progress_text.STEP_WRITE.format(file="A Drums inverted.wav"),
        progress_text.STEP_WRITE.format(file="Vocals.wav"),
        progress_text.STEP_WRITE.format(file="Other.wav"),
    ]


def test_a_separation_of_a_separation_waits_for_the_first(tmp_path, models, cache):
    g, _, first = song_graph(tmp_path, models)
    second = add_separate(g, models, None, "20")
    g.connect(first, 0, second, 0)
    add_output(g, "Drums", second, 1, y=300)
    plan = make_plan(g, models, cache, True)
    kinds = [(step.kind, step.label) for step in plan.steps]
    first_collect = kinds.index((COLLECT, progress_text.STEP_COLLECT.format(source="Song")))
    second_send = [i for i, (kind, _) in enumerate(kinds) if kind == SUBMIT][1]
    assert first_collect < second_send
    assert [kind for kind, _ in kinds][-1] == ""  # a write
    assert len(plan.paid) == 2


def test_waiting_for_a_separation_doesnt_hold_up_sending_others(tmp_path, models, cache):
    # Song → A → B, a separation of A's result, and Drums → C: C is sent before waiting for A, which B needs.
    g, _, first = song_graph(tmp_path, models)
    second = add_separate(g, models, None, "20")
    g.connect(first, 0, second, 0)
    add_output(g, "B Drums", second, 1, y=300)
    third = add_separate(g, models, add_input(g, tone(tmp_path / "drums.wav", seed=3), "Drums"))
    add_output(g, "Z Drums vocals", third, 0, y=400)  # last in build order
    plan = make_plan(g, models, cache, True)
    labels = [step.label for step in plan.steps]
    sent_third = labels.index(progress_text.STEP_SEND.format(source="Drums", model=models.model("40").name))
    assert sent_third < labels.index(progress_text.STEP_COLLECT.format(source="Song"))


def test_a_separation_only_a_skipped_output_needs_is_not_planned_or_paid_for(tmp_path, models, cache):
    g, song, _ = song_graph(tmp_path, models)
    add_output(g, "Song", song, y=200)
    for node in g.nodes.values():
        if node.values.get("name") in ("Vocals", "Other"):
            g.set_value(node.id, "build", "off")
    plan = make_plan(g, models, cache, has_key=False)  # nothing to pay for, so no key needed
    assert plan.paid == [] and plan.separations == {} and plan.files == ["Song.wav"]
    assert not any(step.kind for step in plan.steps)


def test_a_separation_feeding_only_an_unused_row_of_an_align_is_not_planned(tmp_path, models, cache):
    g = Graph()
    song = add_input(g, tone(tmp_path / "song.wav"), "Song")
    stem = add_input(g, tone(tmp_path / "stem.wav", seed=2), "Stem")
    separate = add_separate(g, models, song)
    unfinished = g.add_node("mvsep", 200, 200).id  # no model: a problem only if it's needed
    g.connect(song, 0, unfinished, 0)
    g.set_outputs(unfinished, [("vocals", "Vocals")])
    align = g.add_node("align", 300, 0).id
    g.connect(song, 0, align, 0)
    g.connect(stem, 0, align, 1)
    g.add_source(separate, 0, align)
    g.add_source(unfinished, 0, align)
    add_output(g, "Stem aligned", align, 0)
    plan = make_plan(g, models, cache, has_key=False)
    assert plan.paid == [] and plan.separations == {}

    add_output(g, "Vocals aligned", align, 1, y=100)  # the separation's row, but not the unfinished node's
    assert [job.source for job in make_plan(g, models, cache, has_key=True).paid] == ["Song"]

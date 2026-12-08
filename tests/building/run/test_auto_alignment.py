"""Auto alignment, which aligns only the stems not known to be aligned with the mix (see document/timelines.py)."""

import numpy as np

from build_helpers import add_input, add_match_stems, add_output, add_split, offset_copy, read, run, tone
from building import names
from building.build import make_plan
from document.graph import Graph


def song_and_stems(tmp_path) -> tuple[Graph, int]:
    """A Match Stems to Mix node on Auto of a song, its center, and another file holding the song 300 frames late."""
    song_file = tone(tmp_path / "song.wav", silent_start=500)
    g = Graph()
    song = add_input(g, "Song", song_file)
    node = add_match_stems(g, song, add_split(g, song), algorithm="", match="off")
    g.add_source(add_input(g, "Late", offset_copy(tmp_path / "late.wav", song_file, 300)), 0, node)
    return g, node


def test_auto_skips_a_stem_known_to_be_aligned_and_aligns_the_others(tmp_path):
    g, node = song_and_stems(tmp_path)
    for output in range(3):
        add_output(g, "", node, src_output=output, y=100 * output)
    assert list(names.output_names(g).values()) == ["Song − Song center − Late", "Song center", "Late aligned"]
    labels = [step.label for step in make_plan(g).steps]
    assert "Aligning Late to Song" in labels and not any(label.startswith("Aligning Song") for label in labels)


def test_a_skipped_stem_is_subtracted_as_it_is(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    g, node = song_and_stems(tmp_path)
    g.disconnect(g.sources(node)[-1])  # just the center
    add_output(g, "Residual", node)
    add_output(g, "Center", node, src_output=1, y=100)
    assert run(make_plan(g), out)[0]
    residual, center = read(out / "Residual.wav"), read(out / "Center.wav")
    assert np.allclose(residual + center, read(tmp_path / "song.wav"), atol=1e-6)


def test_choosing_a_method_by_name_aligns_every_stem(tmp_path):
    g, node = song_and_stems(tmp_path)
    g.set_value(node, "alignment", "correlation")
    add_output(g, "Out", node)
    labels = [step.label for step in make_plan(g).steps]
    assert "Aligning Song center to Song" in labels and "Aligning Late to Song" in labels

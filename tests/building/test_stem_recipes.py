"""Match Stems to Mix nodes' recipes: those of 0.1.0's Subtract, Align and Match Level where the audio is the same,
so that MVSEP results saved then are still found (see building/stem_recipes.py)."""

import pytest

from build_helpers import add_input, add_match_stems, tone
from building.plan import file_key
from building.recipes import Recipes
from document.graph import Graph


def recipes_of(g: Graph, files: list[str]) -> Recipes:
    feeds = {(c.dst, c.dst_input): (c.src, c.src_output) for c in g.connections}
    return Recipes(g, feeds, {file_key(path): (path, 44100, 2, 4410) for path in files})


@pytest.fixture
def stems(tmp_path):
    """A Match Stems to Mix node of Song and Vocals, with Drums as a second stem, and the recipes of its inputs."""
    files = [tone(tmp_path / f"{name}.wav") for name in ("song", "vocals", "drums")]
    g = Graph()
    song, vocals, drums = (add_input(g, name, path) for name, path in zip(("Song", "Vocals", "Drums"), files,
                                                                          strict=True))
    node = add_match_stems(g, song, vocals, algorithm="")
    g.add_source(drums, 0, node)
    recipes = recipes_of(g, files)
    return g, node, recipes, [recipes.recipe(source, 0) for source in (song, vocals, drums)]


ALIGN_DEFAULTS = {"alignment": "drift", "precision": "", "drift": "", "whiten": ""}  # Auto, as 0.1.0 saw it


@pytest.mark.parametrize("values, old", [
    ({"alignment": "drift", "cuts": "off"}, {"align": "", **ALIGN_DEFAULTS, "match": ""}),
    ({}, {"align": "", **ALIGN_DEFAULTS, "match": "", "cuts": "on"}),  # 0.1.0 never looked for cuts
    ({"alignment": "aligned", "match": "off"}, {"align": "off", **ALIGN_DEFAULTS, "match": "off"}),
    ({"alignment": "correlation", "precision": "whole_sample", "whiten": "off", "cuts": "off"},
     {"align": "", "alignment": "correlation", "precision": "whole_sample", "drift": "", "whiten": "off",
      "match": ""}),
])
def test_a_residual_has_a_subtracts_recipe(stems, values, old):
    g, node, recipes, (song, vocals, drums) = stems
    for name, value in values.items():
        g.set_value(node, name, value)
    assert recipes.recipe(node, 0) == {"type": "subtract", "output": 0, "values": old,
                                       "sources": [song, vocals, drums]}


def test_a_residual_no_old_node_made_has_a_recipe_of_its_own(stems):
    g, node, recipes, _ = stems
    g.set_value(node, "alignment", "drift")
    g.set_value(node, "polarity", "preserve")  # Subtract always matched polarity
    assert recipes.recipe(node, 0)["type"] == "match_stems"


@pytest.mark.parametrize("match, match_level", [("", "on"), ("off", "")])
@pytest.mark.parametrize("cuts", ["", "off"])
def test_an_aligned_stem_has_an_aligns_recipe(stems, match, match_level, cuts):
    g, node, recipes, (song, _, drums) = stems
    g.set_value(node, "alignment", "drift")  # Auto hides Find cuts, and stands for it checked
    g.set_value(node, "match", match)
    g.set_value(node, "cuts", cuts)
    values = {**ALIGN_DEFAULTS, "polarity": "", "match_level": match_level} | ({} if cuts else {"cuts": "on"})
    assert recipes.recipe(node, 2) == {"type": "align", "output": 0, "values": values, "sources": [song, drums]}


def test_a_stem_taken_as_aligned_has_a_match_levels_recipe_or_its_own(stems):
    g, node, recipes, (song, vocals, _) = stems
    g.set_value(node, "alignment", "aligned")
    assert recipes.recipe(node, 1) == {"type": "match", "output": 0, "values": {}, "sources": [song, vocals]}
    g.set_value(node, "match", "off")
    assert recipes.recipe(node, 1) == vocals  # the same audio as what feeds it


def test_auto_skipping_a_stem_gives_the_residual_a_recipe_saying_so(tmp_path):
    files = [tone(tmp_path / f"{name}.wav") for name in ("song", "other")]
    g = Graph()
    song, other = add_input(g, "Song", files[0]), add_input(g, "Other", files[1])
    gain = g.add_node("gain", 100, 0).id  # the song, so already aligned
    g.connect(song, 0, gain, 0)
    node = add_match_stems(g, song, gain, algorithm="")
    g.add_source(other, 0, node)
    recipe = recipes_of(g, files).recipe(node, 0)
    assert recipe["type"] == "match_stems" and recipe["aligns"] == [False, True]

import pytest

from document.field_values import level_value, pan_value
from document.graph import Graph


def test_algorithm_is_a_choice():
    graph = Graph()
    split = graph.add_node("split_mid_side", 0, 0)
    graph.set_value(split.id, "algorithm", "mid_side")
    assert split.values["algorithm"] == "mid_side"
    graph.set_value(split.id, "algorithm", "")  # Auto
    with pytest.raises(ValueError):
        graph.set_value(split.id, "algorithm", "fancy")


def test_invert_channels_is_a_choice_defaulting_to_both():
    graph = Graph()
    invert = graph.add_node("invert", 0, 0)
    assert invert.choice("channels") == ""  # Both: a plain choice, not Auto
    graph.set_value(invert.id, "channels", "left")
    assert invert.choice("channels") == "left"
    graph.set_value(invert.id, "channels", "right")
    with pytest.raises(ValueError):
        graph.set_value(invert.id, "channels", "middle")


def test_map_channels_defaults_to_left_and_right_as_they_are():
    graph = Graph()
    channels = graph.add_node("map_channels", 0, 0)
    assert (channels.choice("left"), channels.choice("right")) == ("", "")
    graph.set_value(channels.id, "left", "right")
    graph.set_value(channels.id, "right", "mono")
    assert (channels.choice("left"), channels.choice("right")) == ("right", "mono")
    with pytest.raises(ValueError):
        graph.set_value(channels.id, "left", "left")  # the default is stored as ""
    with pytest.raises(ValueError):
        graph.set_value(channels.id, "right", "middle")


def test_gain_is_a_level_in_db_defaulting_to_0():
    graph = Graph()
    gain = graph.add_node("gain", 0, 0)
    assert gain.level("gain") == 0
    for value, db in [("-6", -6), ("2.5", 2.5), ("-60", -60), ("24", 24), ("", 0)]:
        graph.set_value(gain.id, "gain", value)
        assert gain.level("gain") == db
    for value in ["-60.5", "24.1", "loud", "nan", "inf", "1e3", "+3", " 3", "3."]:
        with pytest.raises(ValueError):
            graph.set_value(gain.id, "gain", value)


@pytest.mark.parametrize("db, value", [(0, ""), (-0.04, ""), (-6, "-6"), (2.5, "2.5"), (2.46, "2.5"), (-60, "-60")])
def test_level_value_rounds_and_drops_trailing_zeros(db, value):
    assert level_value(db) == value


def test_pan_is_a_whole_percent_defaulting_to_center():
    graph = Graph()
    pan = graph.add_node("pan", 0, 0)
    assert pan.pan("pan") == 0
    for value, percent in [("-30", -30), ("100", 100), ("-100", -100), ("0", 0), ("", 0)]:
        graph.set_value(pan.id, "pan", value)
        assert pan.pan("pan") == percent
    for value in ["101", "-101", "2.5", "left", "L30", "+3", " 3", "1e2"]:
        with pytest.raises(ValueError):
            graph.set_value(pan.id, "pan", value)
    assert [pan_value(p) for p in (0, -30, 100)] == ["", "-30", "100"]


def test_auto_resolves_to_its_current_choice():
    graph = Graph()
    split = graph.add_node("split_mid_side", 0, 0)
    assert split.choice("algorithm") == "paulus_torcoli"
    graph.set_value(split.id, "algorithm", "mid_side")
    assert split.choice("algorithm") == "mid_side"


def test_match_stems_has_mix_and_stem_inputs_and_its_choices():
    graph = Graph()
    node = graph.add_node("match_stems", 0, 0)
    assert node.type.inputs == ("mix", "stem") and node.type.outputs == ("residual",)
    assert node.type.per_input_output == "stem"
    assert node.choice("alignment") == "drift"  # Auto: drift correction, where a stem isn't known to be aligned
    assert node.choice("drift") == ""  # Drift mode: Fast
    assert node.choice("precision") == ""  # Sub-sample
    assert node.is_on("whiten")  # GCC-PHAT
    assert node.is_on("cuts")  # Find cuts
    assert node.choice("polarity") == ""  # Match: a plain choice, not Auto
    assert node.is_on("match")
    assert node.shown_fields() == ("alignment", "match")  # Auto stands for the default settings too
    graph.set_value(node.id, "alignment", "correlation")  # shows the Precision
    assert node.shown_fields() == ("alignment", "precision", "whiten", "cuts", "polarity", "match")
    graph.set_value(node.id, "precision", "whole_sample")
    assert node.choice("precision") == "whole_sample"
    graph.set_value(node.id, "alignment", "drift")  # shows the Drift mode instead
    assert node.shown_fields() == ("alignment", "drift", "whiten", "cuts", "polarity", "match")
    assert node.choice("precision") == ""  # hidden, so Sub-sample: a change of speed interpolates every sample
    graph.set_value(node.id, "drift", "exhaustive")
    assert node.choice("drift") == "exhaustive"
    graph.set_value(node.id, "alignment", "correlation")
    assert node.choice("drift") == "" and node.choice("precision") == "whole_sample"
    for name, value in [("alignment", "exhaustive"), ("drift", "off"), ("precision", "half_sample"),
                        ("whiten", "yes"), ("alignment", "mid_side"), ("polarity", "flip"), ("match", "yes"),
                        ("cuts", "no")]:
        with pytest.raises(ValueError):
            graph.set_value(node.id, name, value)
    graph.set_value(node.id, "whiten", "off")
    assert not node.is_on("whiten")
    assert node.shown_fields() == ("alignment", "precision", "whiten", "cuts", "polarity", "match")
    graph.set_value(node.id, "polarity", "preserve")
    assert node.choice("polarity") == "preserve"


def test_already_aligned_hides_how_to_align_but_keeps_the_settings():
    graph = Graph()
    node = graph.add_node("match_stems", 0, 0)
    graph.set_value(node.id, "alignment", "correlation")
    graph.set_value(node.id, "whiten", "off")
    graph.set_value(node.id, "polarity", "preserve")
    graph.set_value(node.id, "alignment", "aligned")
    assert node.choice("alignment") == "aligned" and node.shown_fields() == ("alignment", "match")
    assert node.is_on("whiten") and node.choice("polarity") == ""  # hidden: not in effect
    graph.set_value(node.id, "alignment", "correlation")
    assert not node.is_on("whiten") and node.choice("polarity") == "preserve"


def test_choosing_auto_resets_and_hides_the_alignment_settings():
    graph = Graph()
    node = graph.add_node("match_stems", 0, 0)
    graph.set_value(node.id, "alignment", "correlation")
    graph.set_value(node.id, "precision", "whole_sample")
    graph.set_value(node.id, "alignment", "drift")
    graph.set_value(node.id, "drift", "exhaustive")
    graph.set_value(node.id, "whiten", "off")
    graph.set_value(node.id, "cuts", "off")
    graph.set_value(node.id, "polarity", "preserve")
    graph.set_value(node.id, "alignment", "")
    assert node.values == {"alignment": ""} and node.shown_fields() == ("alignment", "match")
    graph.set_value(node.id, "alignment", "drift")  # shows the settings Auto was using
    assert node.shown_fields() == ("alignment", "drift", "whiten", "cuts", "polarity", "match")
    assert node.choice("drift") == "" and node.is_on("whiten") and node.is_on("cuts")
    node.values.update(alignment="", drift="exhaustive", whiten="off", cuts="off", polarity="preserve")  # hidden
    assert node.choice("drift") == "" and node.is_on("whiten") and node.is_on("cuts") and node.choice("polarity") == ""
    assert node.shown_fields() == ("alignment", "match")


def test_match_level_is_checked_unless_unchecked_and_hides_nothing():
    graph = Graph()
    node = graph.add_node("match_stems", 0, 0)
    graph.set_value(node.id, "match", "off")
    assert not node.is_on("match") and node.shown_fields() == ("alignment", "match")
    graph.set_value(node.id, "match", "")
    assert node.is_on("match")


def test_match_level_has_reference_and_audio_inputs_and_no_fields():
    match = Graph().add_node("level_match", 0, 0)
    assert match.type.title == "Match Level" and match.type.fields == ()
    assert match.type.inputs == ("reference", "audio") and match.type.outputs == ("audio",)


def test_match_eq_has_reference_and_audio_inputs_and_its_settings_show_once_a_phase_is_chosen():
    graph = Graph()
    eq = graph.add_node("eq_match", 0, 0)
    assert eq.type.title == "Match EQ" and eq.type.main_input == 1
    assert eq.type.inputs == ("reference", "audio") and eq.type.outputs == ("audio",)
    assert eq.shown_fields() == ("phase",) and eq.choice("phase") == "minimum"  # Auto: needs no alignment
    graph.set_value(eq.id, "phase", "linear")
    assert eq.shown_fields() == ("phase", "resolution", "max_boost")
    assert eq.choice("resolution") == "" and eq.choice("max_boost") == ""  # 1/12 octave, 12 dB
    graph.set_value(eq.id, "resolution", "finest")
    graph.set_value(eq.id, "max_boost", "none")
    graph.set_value(eq.id, "phase", "")
    assert eq.values == {"phase": ""}  # Auto stands for the default settings too
    for name, value in (("phase", "maximum"), ("resolution", "12"), ("max_boost", "12")):
        with pytest.raises(ValueError):
            graph.set_value(eq.id, name, value)


def test_match_mastering_matches_eq_and_dynamics_and_shows_the_eq_settings_only_while_matching_eq():
    graph = Graph()
    mastering = graph.add_node("mastering_match", 0, 0)
    assert mastering.type.title == "Match Mastering" and mastering.type.main_input == 1
    assert mastering.type.inputs == ("reference", "audio") and mastering.type.outputs == ("audio",)
    assert mastering.shown_fields() == ("eq", "phase", "dynamics")
    assert mastering.is_on("eq") and mastering.is_on("dynamics")
    graph.set_value(mastering.id, "phase", "bands")
    assert mastering.shown_fields() == ("eq", "phase", "resolution", "max_boost", "dynamics")
    graph.set_value(mastering.id, "eq", "off")
    assert mastering.shown_fields() == ("eq", "dynamics") and mastering.choice("phase") == "minimum"
    graph.set_value(mastering.id, "dynamics", "off")
    assert not mastering.is_on("eq") and not mastering.is_on("dynamics")

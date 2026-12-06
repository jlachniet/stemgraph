import dataclasses
import json
from decimal import Decimal
from pathlib import Path

import pytest

from separation.mvsep.models import (
    CREDIT_PRICE,
    Model,
    credits,
    invalid_options,
    merge_outputs,
    output_label,
    request_options,
    resolve_outputs,
    values,
    visible_fields,
)
from separation.mvsep.parse import parse_catalog

FIXTURES = Path(__file__).parents[2] / "fixtures"


@pytest.fixture(scope="module")
def models() -> dict[str, Model]:
    data = json.loads((FIXTURES / "mvsep_algorithms.json").read_text(encoding="utf-8"))
    return {model.id: model for model in parse_catalog(data)}


def test_models_that_are_not_audio_to_audio_are_left_out(models):
    assert "127" not in models  # ADTOF: drums to MIDI, though its outputs are called "Kick", "Snare"…
    assert "39" not in models   # Whisper: text
    assert "103" not in models  # VibeVoice: needs a typed prompt
    assert "35" not in models   # inactive
    assert {"12", "20", "22", "26", "40", "49", "123"} <= set(models)


def test_groups_come_in_mvsep_coms_order(models):
    groups = list(dict.fromkeys(model.group for model in models.values()))
    # By position, then newest first: the main groups at the top, as on mvsep.com, not the oldest.
    assert groups == ["Ensembles", "Multistem", "Vocals / Instrumental", "Upscale and Restoration"]


def test_a_models_help_page_is_named_after_its_english_description(models):
    assert models["40"].help_url == "https://mvsep.com/algorithms/34?lang=en"
    assert models["26"].help_url == ""  # no description


@pytest.mark.parametrize("descriptions, url", [
    ([{"id": 9, "lang": "ru", "long_description": "<p>…</p>"}], ""),  # Russian only
    ([{"id": 10, "lang": "en", "long_description": ""}], ""),  # no long text
    # as for Ensemble All-In, whose second "English" text is Russian
    ([{"id": 47, "lang": "en", "long_description": "<p>…</p>"},
      {"id": 129, "lang": "en", "long_description": "<p>…</p>"}],
     "https://mvsep.com/algorithms/47?lang=en"),
    ([{"id": "x", "lang": "en", "long_description": "<p>…</p>"}], ""),
    ("not a list", ""),
])
def test_a_help_page_needs_an_english_long_description(descriptions, url):
    entry = json.loads((FIXTURES / "mvsep_algorithms.json").read_text(encoding="utf-8"))[0]
    entry["algorithm_descriptions"] = descriptions
    (model,) = parse_catalog([entry])  # still usable, page or not
    assert model.help_url == url


def test_a_model_that_cant_be_understood_is_left_out():
    entry = json.loads((FIXTURES / "mvsep_algorithms.json").read_text(encoding="utf-8"))[0]
    entry = {**entry, "algorithm_fields": [{**entry["algorithm_fields"][0],
                                            "price_rules": [{"option_key": "1", "mode": "per_second", "value": 1}]}]}
    assert parse_catalog([entry]) == []
    with pytest.raises(ValueError):
        parse_catalog({"not": "a list"})


def test_outputs_follow_the_variant_the_options_match(models):
    karaoke = models["12"]
    # MVSEP's own list says two outputs, but this model type makes five.
    assert [key for key, _ in resolve_outputs(karaoke, {})] == ["instrum", "vocalslead"]
    assert [key for key, _ in resolve_outputs(karaoke, {"add_opt1": "1"})] == [
        "instrum", "instrumonly", "vocalsback", "vocalsfull", "vocalslead"]
    assert len(resolve_outputs(models["49"], {"add_opt1": "6", "add_opt2": "1"})) == 5


def test_options_can_add_or_set_outputs(models):
    roformer = models["40"]
    assert dict(resolve_outputs(roformer, {"add_opt1": "171"})) == {"vocals": "Vocals", "instrum": "Instrumental"}
    added = dict(resolve_outputs(roformer, {"add_opt1": "171", "add_opt3": "1"}))
    assert "vocals-fullness-level-1" in added and "instrum" in added
    # Without model 171 the "set of stems" option doesn't apply, so neither does what it adds.
    assert "vocals-fullness-level-1" not in dict(resolve_outputs(roformer, {"add_opt1": "81", "add_opt3": "1"}))


def test_options_shown_and_sent_follow_the_conditions(models):
    roformer, polar = models["40"], models["123"]
    assert [f.name for f in visible_fields(roformer, {})] == ["add_opt1", "add_opt2"]
    assert [f.name for f in visible_fields(roformer, {"add_opt1": "171"})] == ["add_opt1", "add_opt2", "add_opt3"]
    assert request_options(roformer, {"add_opt1": "171"}) == {"add_opt1": "171", "add_opt2": "2", "add_opt3": "0"}
    assert [f.name for f in visible_fields(polar, {"add_opt1": "163"})] == ["add_opt1"]
    assert [f.name for f in visible_fields(polar, {"add_opt1": "158"})] == ["add_opt1", "add_opt2"]


def test_options_no_longer_offered(models):
    roformer = models["40"]
    assert invalid_options(roformer, {"add_opt1": "81"}) == []
    assert invalid_options(roformer, {"add_opt1": "999"}) == ["Vocal model type"]
    assert values(roformer, {"add_opt1": "999"})["add_opt1"] == "81"  # the default stands in


def test_outputs_mvsep_returned_win_over_its_description():
    described = [("vocals", "Vocals"), ("accompaniment", "Accompaniment")]
    returned = [("drums", "drums"), ("vocals", "vocals"), ("bass", "bass")]
    assert merge_outputs(described, returned) == [("vocals", "Vocals"), ("drums", "drums"), ("bass", "bass")]


@pytest.mark.parametrize("file, key, label", [
    ({"type": "Vocals max fft"}, "vocals-max-fft", "Vocals max fft"),
    ({}, "vocals-max-fft", "Vocals max fft"),
    ({"type": "drums"}, "drums", "Drums"),
])
def test_an_undescribed_output_is_labelled_from_the_file(file, key, label):
    assert output_label(file, key) == label


def test_credits_follow_mvseps_rule(models):
    ensemble, roformer, polar = models["26"], models["40"], models["123"]
    assert credits(roformer, {}, 10) == 1                 # at least 1
    assert credits(roformer, {}, 119) == 1                # ⌊seconds / 60⌋
    assert credits(roformer, {}, 120) == 2
    assert credits(roformer, {}, 380) == 6                # mvsep.com/en/credits: "6:20 minutes → 6 credits"
    assert credits(ensemble, {}, 380) == 12               # times the model's coefficient: ⌊12.67⌋
    assert credits(roformer, {"add_opt2": "8"}, 380) == 12  # times an option's multiplier
    assert credits(polar, {"add_opt1": "158", "add_opt2": "8"}, 180) == 4  # ⌊3 × 1.5⌋
    # An option that doesn't apply is sent as nothing, which MVSEP takes as its (unmultiplied) default.
    assert credits(polar, {"add_opt1": "163", "add_opt2": "8"}, 180) == 3


def test_credits_round_down_only_once_at_the_end(models):
    four_times = dataclasses.replace(models["26"], coefficient=4, fields=[])
    assert credits(four_times, {}, 380) == 25  # mvsep.com/en/credits: "6:20 minutes × 4 = 25 credits"


def test_a_credit_is_priced_as_in_the_10_dollar_pack():
    assert CREDIT_PRICE == Decimal(10) / 600

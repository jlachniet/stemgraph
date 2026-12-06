"""MVSEP's models: read from its list of algorithms, with their options, outputs and prices. No Qt."""

import math
from dataclasses import dataclass, field
from decimal import Decimal

HOST = "mvsep.com"
API = f"https://{HOST}"


# Groups of models whose output isn't audio (MIDI, text) or that need a text prompt. Their outputs' labels can't
# be trusted to tell: ADTOF's MIDI outputs are called "Kick", "Snare" and so on.
NOT_AUDIO_GROUPS = {"MIDI", "ASR and TTS"}


# About what a credit costs, for showing a build's cost in money: as in MVSEP's $10 pack of 600 credits, the one most
# bought (mvsep.com/en/plans, December 2026). Approximate: a credit costs more in smaller packs and less in larger
# ones, and MVSEP may change its prices.
CREDIT_PACK_PRICE = Decimal(10)  # US dollars
CREDIT_PACK_CREDITS = 600
CREDIT_PRICE = CREDIT_PACK_PRICE / CREDIT_PACK_CREDITS


@dataclass(frozen=True)
class Condition:
    """A field shown only while another field is (`show`), or isn't (not `show`), on one of `values`."""

    depends_on: int  # the other field's id
    values: frozenset[str]
    show: bool


@dataclass
class OptionField:
    id: int
    name: str                                   # add_opt1…add_opt4, as sent
    label: str                                  # "Vocal model type"
    server_key: str                             # MVSEP's own name for it, which output variants match on
    options: list[tuple[str, str]]              # (key, label), in MVSEP's order
    default: str
    multipliers: dict[str, Decimal] = field(default_factory=dict)  # option key -> credit multiplier
    overrides: dict[str, tuple[str, dict[str, str]]] = field(default_factory=dict)  # key -> (set|add, outputs)
    conditions: list[Condition] = field(default_factory=list)


@dataclass
class Model:
    id: str                                     # MVSEP's render_id, sent as sep_type
    name: str
    group: str
    description: str
    coefficient: int                            # credits per minute, before option multipliers
    fields: list[OptionField]
    outputs: dict[str, str]                     # output key -> label, before variants and overrides
    variants: list[tuple[dict[str, str], dict[str, str]]] = field(default_factory=list)  # (match, outputs)
    help_url: str = ""                          # MVSEP's page about the model, if it has one (see mvsep_parse.help_url)

    def field(self, name: str) -> OptionField | None:
        return next((f for f in self.fields if f.name == name), None)














def values(model: Model, chosen: dict[str, str]) -> dict[str, str]:
    """Every option of the model's, as chosen, or its default where nothing (or something no longer offered) is."""
    result = {}
    for option_field in model.fields:
        value = chosen.get(option_field.name, "")
        keys = {key for key, _ in option_field.options}
        result[option_field.name] = value if value in keys else option_field.default
    return result


def visible_fields(model: Model, chosen: dict[str, str]) -> list[OptionField]:
    """The model's options that apply with these choices: some only apply while another is on certain choices."""
    current = values(model, chosen)
    by_id = {f.id: f for f in model.fields}
    shown = []
    for option_field in model.fields:
        visible = True
        for condition in option_field.conditions:
            other = by_id.get(condition.depends_on)
            matched = other is not None and current[other.name] in condition.values
            visible = visible and (matched if condition.show else not matched)
        if visible:
            shown.append(option_field)
    return shown


def request_options(model: Model, chosen: dict[str, str]) -> dict[str, str]:
    """The options to send: those that apply, as chosen or defaulted."""
    current = values(model, chosen)
    return {f.name: current[f.name] for f in visible_fields(model, chosen)}


def invalid_options(model: Model, chosen: dict[str, str]) -> list[str]:
    """The labels of options set to a choice MVSEP no longer offers."""
    labels = []
    for option_field in visible_fields(model, chosen):
        value = chosen.get(option_field.name, "")
        if value and value not in {key for key, _ in option_field.options}:
            labels.append(option_field.label)
    return labels


def resolve_outputs(model: Model, chosen: dict[str, str]) -> list[tuple[str, str]]:
    """The outputs a separation makes with these choices, as (key, label): the model's own, then those of the
    variant its options match (MVSEP's list of outputs alone is wrong for some options), then any its chosen
    options add or set."""
    current = values(model, chosen)
    by_server_key = {f.server_key: current[f.name] for f in model.fields if f.server_key}
    outputs = dict(model.outputs)
    matches = [(match, found) for match, found in model.variants
               if all(by_server_key.get(k) == v for k, v in match.items())]
    if matches:
        outputs = dict(max(matches, key=lambda m: len(m[0]))[1])
    for option_field in visible_fields(model, chosen):
        override = option_field.overrides.get(current[option_field.name])
        if override:
            mode, found = override
            outputs = dict(found) if mode == "set" else {**outputs, **found}
    return list(outputs.items())


def merge_outputs(described: list[tuple[str, str]], returned: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """The outputs a separation really makes, as (key, label): those MVSEP `returned`, which is the truth, labelled
    and ordered as `described` where it describes them, and any it didn't describe after them. MVSEP's description
    misses some options' outputs ("Include intermediate results", Spleeter's 4 stems)."""
    labels = dict(described)
    found = dict(returned)
    keys = [key for key in labels if key in found] + [key for key in found if key not in labels]
    return [(key, labels.get(key) or found[key]) for key in keys]


def output_label(file: dict, key: str) -> str:
    """A label for an output MVSEP didn't describe: the file's type, or else its key: "vocals-max-fft" is "Vocals
    max fft", as MVSEP labels such outputs."""
    kind = str(file.get("type") or "").strip()
    if kind and kind != key:
        return kind
    return key.replace("-", " ").replace("_", " ").capitalize()


def credits(model: Model, chosen: dict[str, str], seconds: float) -> int:
    """The credits a separation of `seconds` of audio costs a premium account, by MVSEP's rule (mvsep.com/en/full_api
    and mvsep.com/en/credits): ⌊seconds × the model's price coefficient × its options' multipliers / 60⌋, and at
    least 1. "6:20 × 4 = 25 credits"."""
    current = values(model, chosen)
    visible = {f.name for f in visible_fields(model, chosen)}
    minutes = Decimal(seconds) * model.coefficient / 60
    for option_field in model.fields:  # a hidden option is sent as nothing, which MVSEP takes as its default
        key = current[option_field.name] if option_field.name in visible else option_field.default
        minutes *= option_field.multipliers.get(key, Decimal(1))
    return max(1, math.floor(minutes))

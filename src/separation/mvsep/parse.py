"""Reading MVSEP's list of algorithms into Models. No Qt."""

import json
from decimal import Decimal, InvalidOperation

from separation.mvsep.models import API, NOT_AUDIO_GROUPS, Condition, Model, OptionField


def _json_value(text, default):
    """A JSON value that MVSEP sends as a JSON string, or `default` for null."""
    if text is None:
        return default
    return json.loads(text) if isinstance(text, str) else text


def _str_map(value) -> dict[str, str]:
    if not isinstance(value, dict):
        raise ValueError("not an object")
    return {str(k): str(v) for k, v in value.items()}


def _parse_model(entry: dict) -> Model | None:
    """A model from MVSEP's list, or None if stemgraph can't use it: inactive, not audio in and audio out, or
    needing typed text."""
    group = (entry.get("algorithm_group") or {}).get("name", "")
    if not entry.get("is_active") or group in NOT_AUDIO_GROUPS or entry.get("audio_widget") != "single_upload":
        return None
    outputs = _json_value(entry.get("outputs"), None)
    if not outputs:
        return None
    fields = []
    for raw in entry.get("algorithm_fields") or []:
        if raw.get("input_type") != "select":
            return None
        options = list(_str_map(_json_value(raw.get("options"), {})).items())
        if not options:
            continue
        multipliers = {}
        for rule in raw.get("price_rules") or []:
            if rule.get("mode") != "multiplier":
                raise ValueError(f"unknown price rule {rule.get('mode')!r}")  # can't be priced: refuse the model
            multipliers[str(rule["option_key"])] = Decimal(str(rule["value"]))
        overrides = {}
        for key, override in _json_value(raw.get("output_overrides"), {}).items():
            if override.get("mode") not in ("set", "add"):
                raise ValueError("unknown output override")
            overrides[str(key)] = (override["mode"], _str_map(override["outputs"]))
        conditions = []
        for condition in raw.get("conditions") or []:
            if condition.get("operator") != "in" or condition.get("action") not in ("show", "hide"):
                raise ValueError("unknown condition")
            conditions.append(Condition(int(condition["depends_on_field_id"]),
                                        frozenset(str(v) for v in condition["value_json"]),
                                        condition["action"] == "show"))
        keys = [key for key, _ in options]
        default = str(raw.get("default_key")) if str(raw.get("default_key")) in keys else keys[0]
        fields.append(OptionField(int(raw["id"]), str(raw["name"]), str(raw.get("text") or raw["name"]),
                                  str(raw.get("server_key") or ""), options, default, multipliers, overrides,
                                  conditions))
    variants = []
    variant_data = _json_value(entry.get("output_variants"), None)
    if variant_data:
        for variant in variant_data.get("variants", []):
            variants.append((_str_map(variant["match"]), _str_map(variant["outputs"])))
    fields.sort(key=lambda f: f.name)
    return Model(str(entry["render_id"]), str(entry["name"]), str(group), str(entry.get("description") or ""),
                 int(entry["price_coefficient"]), fields, _str_map(outputs), variants, help_url(entry))


def help_url(entry: dict) -> str:
    """MVSEP's page about a model, as the "?" beside its model list on mvsep.com opens it: named after the id of the
    model's English description, and only for a description with a long text. "" if there's none, or if the
    description can't be understood: a model is still usable without its page."""
    descriptions = entry.get("algorithm_descriptions")
    for description in descriptions if isinstance(descriptions, list) else []:
        if isinstance(description, dict) and description.get("lang") == "en" and description.get("long_description"):
            try:
                return f"{API}/algorithms/{int(description['id'])}?lang=en"
            except (KeyError, TypeError, ValueError):
                return ""
    return ""


def _site_order(entry) -> tuple:
    """Where mvsep.com lists a model: its groups by position, newest first where positions tie (Ensembles,
    Multistem, Vocals / Instrumental … Old Models), and the models in each by their order."""
    group = entry.get("algorithm_group") if isinstance(entry, dict) else None
    group = group if isinstance(group, dict) else {}
    try:
        position = int(group.get("position") or 0)
        group_id = int(entry.get("algorithm_group_id") or group.get("id") or 0)
        order = int(entry.get("order_id") or 0)
    except (TypeError, ValueError, AttributeError):
        return (0, 0, 0)  # left out by parse_catalog anyway, if it can't be understood
    return (position, -group_id, order)


def parse_catalog(data) -> list[Model]:
    """The models stemgraph can use from MVSEP's list of algorithms, in MVSEP's order. A model whose description
    can't be understood is left out rather than guessed at. Raises ValueError if `data` isn't such a list."""
    if not isinstance(data, list):
        raise ValueError("not a list of algorithms")
    models = []
    for entry in sorted(data, key=_site_order):
        try:
            model = _parse_model(entry)
        except (KeyError, TypeError, ValueError, AttributeError, InvalidOperation):
            continue
        if model:
            models.append(model)
    return models

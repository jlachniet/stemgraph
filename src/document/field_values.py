"""What node fields and project settings can hold, and how levels and pan positions are written."""

import re

from strings import node_text, settings_text

# Dropdown fields: the values each may hold, in menu order, with their labels and hover text. The default is stored
# as "", so that a node left on it saves the same as one never touched; it's listed first, unless the dropdown marks
# it "(default)" (see DEFAULT_NOT_FIRST). For a field in AUTO_CHOICE that first choice is AUTO: whichever choice
# AUTO_CHOICE names, which may change between versions.
AUTO = ""
PAULUS_TORCOLI = "paulus_torcoli"
MID_SIDE = "mid_side"
BOTH = ""
LEFT = "left"
RIGHT = "right"
MONO = "mono"
ALIGNED = "aligned"
CORRELATION = "correlation"
DRIFT = "drift"
SUBSAMPLE = ""
WHOLE_SAMPLE = "whole_sample"
FAST = ""
EXHAUSTIVE = "exhaustive"
MATCH = ""
PRESERVE = "preserve"
# A Match EQ's phase, as dsp.eq takes it
BANDS = "bands"
MINIMUM = "minimum"
LINEAR = "linear"
NO_LIMIT = "none"
CHOICES = {
    "algorithm": (
        (AUTO, node_text.ALGORITHM_AUTO, ""),
        (PAULUS_TORCOLI, node_text.ALGORITHM_PAULUS_TORCOLI, node_text.ALGORITHM_PAULUS_TORCOLI_TIP),
        (MID_SIDE, node_text.ALGORITHM_MID_SIDE, node_text.ALGORITHM_MID_SIDE_TIP),
    ),
    "channels": (
        (BOTH, node_text.CHANNELS_BOTH, node_text.CHANNELS_BOTH_TIP),
        (LEFT, node_text.CHANNELS_LEFT, node_text.CHANNELS_LEFT_TIP),
        (RIGHT, node_text.CHANNELS_RIGHT, node_text.CHANNELS_RIGHT_TIP),
    ),
    # A Map Channels node's: what each of its output's channels is taken from. Both list Left, Right, Mono.
    "left": (
        ("", node_text.CHANNELS_LEFT, node_text.TAKES_LEFT_TIP),
        (RIGHT, node_text.CHANNELS_RIGHT, node_text.TAKES_RIGHT_TIP),
        (MONO, node_text.CHANNELS_MONO, node_text.TAKES_MONO_TIP),
    ),
    "right": (
        (LEFT, node_text.CHANNELS_LEFT, node_text.TAKES_LEFT_TIP),
        ("", node_text.CHANNELS_RIGHT, node_text.TAKES_RIGHT_TIP),
        (MONO, node_text.CHANNELS_MONO, node_text.TAKES_MONO_TIP),
    ),
    "alignment": (  # a Match Stems to Mix node's: how each stem is lined up with the mix
        (AUTO, node_text.ALGORITHM_AUTO, node_text.ALIGNMENT_AUTO_TIP),
        (ALIGNED, node_text.ALIGNMENT_ALIGNED, node_text.ALIGNMENT_ALIGNED_TIP),
        (CORRELATION, node_text.ALIGNMENT_CORRELATION, node_text.ALIGNMENT_CORRELATION_TIP),
        (DRIFT, node_text.ALIGNMENT_DRIFT, node_text.ALIGNMENT_DRIFT_TIP),
    ),
    "precision": (  # how finely correlation finds the lag
        (WHOLE_SAMPLE, node_text.PRECISION_WHOLE_SAMPLE, node_text.PRECISION_WHOLE_SAMPLE_TIP),
        (SUBSAMPLE, node_text.PRECISION_SUBSAMPLE, node_text.PRECISION_SUBSAMPLE_TIP),
    ),
    "drift": (  # how drift correction searches
        (FAST, node_text.DRIFT_FAST, node_text.DRIFT_FAST_TIP),
        (EXHAUSTIVE, node_text.DRIFT_EXHAUSTIVE, node_text.DRIFT_EXHAUSTIVE_TIP),
    ),
    "polarity": (
        (MATCH, node_text.POLARITY_MATCH, node_text.POLARITY_MATCH_TIP),
        (PRESERVE, node_text.POLARITY_PRESERVE, node_text.POLARITY_PRESERVE_TIP),
    ),
    "phase": (
        (AUTO, node_text.ALGORITHM_AUTO, ""),
        (LINEAR, node_text.PHASE_LINEAR, node_text.PHASE_LINEAR_TIP),
        (MINIMUM, node_text.PHASE_MINIMUM, node_text.PHASE_MINIMUM_TIP),
        (BANDS, node_text.PHASE_BANDS, node_text.PHASE_BANDS_TIP),
    ),
    "resolution": (  # the width a Match EQ smooths the curve over
        ("3", node_text.RESOLUTION_THIRD, ""),
        ("6", node_text.RESOLUTION_SIXTH, ""),
        ("", node_text.RESOLUTION_TWELFTH, ""),
        ("24", node_text.RESOLUTION_TWENTY_FOURTH, ""),
        ("finest", node_text.RESOLUTION_FINEST, node_text.RESOLUTION_FINEST_TIP),
    ),
    "max_boost": (
        ("6", "6" + node_text.DB_SUFFIX, ""),
        ("", "12" + node_text.DB_SUFFIX, ""),
        ("24", "24" + node_text.DB_SUFFIX, ""),
        (NO_LIMIT, node_text.MAX_BOOST_NONE, ""),
    ),
}
AUTO_CHOICE = {"algorithm": PAULUS_TORCOLI, "alignment": DRIFT, "phase": MINIMUM}
DEFAULT_NOT_FIRST = {name for name, choices in CHOICES.items() if choices[0][0] != ""}

# Dropdowns whose Auto also stands for the default settings: the fields each hides while on Auto, and resets to
# their defaults when Auto is chosen, so that choosing a named choice shows the settings Auto was using.
AUTO_HIDES = {"alignment": ("precision", "drift", "whiten", "cuts", "polarity"), "phase": ("resolution", "max_boost")}

# Dropdowns that show some fields below them only while on certain choices: by choice, the fields it shows; a field
# listed under any of them is hidden on the others. A change of speed interpolates every sample, so with drift
# correction the lag is always found to a fraction of a sample. Already aligned searches for nothing, so it neither
# whitens, looks for cuts nor flips the polarity.
SHOWN_ON = {"alignment": {CORRELATION: ("precision", "whiten", "cuts", "polarity"),
                          DRIFT: ("drift", "whiten", "cuts", "polarity")}}

# What a Match EQ's choices stand for: each resolution's smoothing width in octaves (None: none), and each max boost
# in dB (None: no limit).
OCTAVE_FRACTIONS = {"3": 1 / 3, "6": 1 / 6, "": 1 / 12, "24": 1 / 24, "finest": None}
MAX_BOOSTS = {"6": 6.0, "": 12.0, "24": 24.0, NO_LIMIT: None}

# Project-wide settings: dropdowns like CHOICES, kept in Graph.settings rather than on a node. The default is stored
# as "", so that a project left on it saves the same as one never touched. Unlike a node's, it needn't be listed
# first: the dropdown marks it "(default)" wherever it is.
HIGH = ""
EXACT = "exact"
SETTINGS = {
    "rate": (
        ("", settings_text.RATE_44100, ""),
        ("48000", settings_text.RATE_48000, ""),
        ("88200", settings_text.RATE_88200, ""),
        ("96000", settings_text.RATE_96000, ""),
        ("176400", settings_text.RATE_176400, ""),
        ("192000", settings_text.RATE_192000, ""),
    ),
    "resampling": (
        ("low", settings_text.RESAMPLING_LOW, ""),
        ("medium", settings_text.RESAMPLING_MEDIUM, ""),
        (HIGH, settings_text.RESAMPLING_HIGH, ""),
        (EXACT, settings_text.RESAMPLING_EXACT, ""),
    ),
}
# The sample rate of each rate choice, in Hz: every output is written at it, and inputs at others are resampled.
RATES = {"": 44100, "48000": 48000, "88200": 88200, "96000": 96000, "176400": 176400, "192000": 192000}
# The soxr preset (see resampler.SOXR_QUALITIES) of each resampling choice; Exact uses resampler.resample instead.
# soxr's own LQ and QQ are left out: they're no faster than MQ, and less accurate.
SOXR_QUALITY = {"low": "MQ", "medium": "HQ", HIGH: "VHQ"}

# Checkbox fields, each with the fields of its node shown only while it's checked. They're checked by default, stored
# as "", so that a node left on it saves the same as one never touched; unchecked is OFF.
OFF = "off"
# Whiten is GCC-PHAT, the correlation with the phase transform weighting; unchecked, the plain correlation. "match" is
# a Match Stems to Mix node's Match level, and "cuts" its Find cuts (see alignment/cuts). "eq" and "dynamics" are a
# Match Mastering's two parts.
TOGGLES = {"whiten": (), "cuts": (), "match": (), "eq": ("phase", "resolution", "max_boost"), "dynamics": ()}
# Fields kept on a node but never shown in it, each a checkbox value like TOGGLES ("" checked, OFF unchecked). An
# Output's "build" is whether a build writes it, chosen in the Build dialog.
HIDDEN_FIELDS = {"build"}


def is_checked(value: str) -> bool:
    """Whether a checkbox field (see TOGGLES) holding `value` is checked."""
    return value != OFF


def checkbox_value(checked: bool) -> str:
    """What a checkbox field (see TOGGLES) holds when checked or not."""
    return "" if checked else OFF


def _shows_or_hides(name: str) -> set[str]:
    """The fields that `name` shows or hides (see TOGGLES, AUTO_HIDES and SHOWN_ON)."""
    fields = set(TOGGLES.get(name, ())) | set(AUTO_HIDES.get(name, ()))
    for shown in SHOWN_ON.get(name, {}).values():
        fields.update(shown)
    return fields


def is_suboption(fields: tuple[str, ...], name: str) -> bool:
    """Whether another of a node's `fields` shows or hides this one. The editor indents a suboption by a grid cell,
    however deeply it's nested."""
    return any(name in _shows_or_hides(other) for other in fields)


# Fields holding a level in dB, each with its slider's range and the number box's wider one: (low, high). The default,
# 0 dB, is stored as "", so that a node left on it saves the same as one never touched; others as the number rounded
# to LEVEL_DECIMALS places, without trailing zeros ("-6", "2.5").
LEVELS = {"gain": ((-24.0, 24.0), (-60.0, 24.0))}
LEVEL_DECIMALS = 1


def level_value(db: float) -> str:
    """A level as stored: rounded to LEVEL_DECIMALS places, "" for 0 dB."""
    db = round(db, LEVEL_DECIMALS)
    return "" if db == 0 else f"{db:.{LEVEL_DECIMALS}f}".rstrip("0").rstrip(".")


def parse_level(name: str, value: str) -> float:
    """A stored level in dB. Raises ValueError if `value` isn't a number in the number box's range."""
    if value == "":
        return 0.0
    if not re.fullmatch(r"-?\d{1,3}(\.\d+)?", value):
        raise ValueError(f"{value!r} is not a level")
    db = float(value)
    low, high = LEVELS[name][1]
    if not low <= db <= high:
        raise ValueError(f"{value!r} is outside {name!r}'s range")
    return db


# Fields holding a pan position, in percent from hard left (-PAN_RANGE) to hard right (PAN_RANGE). Center, the
# default, is stored as "", so that a node left on it saves the same as one never touched; others as a whole number
# ("-30", "100").
PANS = {"pan"}
PAN_RANGE = 100


def pan_value(percent: int) -> str:
    """A pan position as stored: "" for center."""
    return "" if percent == 0 else str(percent)


def parse_pan(value: str) -> int:
    """A stored pan position in percent. Raises ValueError if `value` isn't a whole number in range."""
    if value == "":
        return 0
    if not re.fullmatch(r"-?\d{1,3}", value):
        raise ValueError(f"{value!r} is not a pan position")
    percent = int(value)
    if abs(percent) > PAN_RANGE:
        raise ValueError(f"{value!r} is outside the pan range")
    return percent


# An MVSEP node's fields, set from MVSEP's list of models rather than checked against fixed choices: the model
# (MVSEP's render_id), its name (kept so the node still reads sensibly when the model can't be looked up), and the
# model's options, by MVSEP's names for them.
MVSEP_OPTIONS = ("add_opt1", "add_opt2", "add_opt3", "add_opt4")
FREE_FIELDS = {"model", "model_name", *MVSEP_OPTIONS}
# A dynamic output's key, as MVSEP names it ("vocals", "back-instrum"); it also names the output's file.
OUTPUT_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")

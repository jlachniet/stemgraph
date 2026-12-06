"""What the separation store records about each separation: its manifest. No Qt."""

import json
import os
import re
import time
from dataclasses import dataclass, field

KEY = re.compile(r"[0-9a-f]{64}")
# An output's key, which names its file: MVSEP's own keys ("vocals", "back-instrum", "vocals-fullness-level-1").
OUTPUT_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())


@dataclass
class Separation:
    key: str
    model: str                  # MVSEP's render_id, as a string
    model_name: str
    options: dict[str, str]     # add_opt1… -> option key
    job: str                    # MVSEP's job hash
    date: str                   # when it was made, "YYYY-MM-DD HH:MM:SS" UTC
    outputs: dict[str, str] = field(default_factory=dict)  # output key -> label, one stem each
    gains: dict[str, float] = field(default_factory=dict)  # output key -> its stem's gain (see `encode`)
    credits: int | None = None  # what MVSEP charged for it, if known

    def to_json(self) -> dict:
        data = {"model": self.model, "model_name": self.model_name, "options": self.options, "job": self.job,
                "date": self.date, "outputs": self.outputs, "gains": self.gains}
        if self.credits is not None:
            data["credits"] = self.credits
        return data

    @classmethod
    def from_json(cls, key: str, data) -> "Separation":
        """Raises ValueError if `data` isn't a valid separation, whatever it holds."""
        if not KEY.fullmatch(key) or not isinstance(data, dict):
            raise ValueError("invalid separation")
        model, model_name, job, date = (data.get(name) for name in ("model", "model_name", "job", "date"))
        options, outputs = data.get("options"), data.get("outputs")
        gains, credits = data.get("gains"), data.get("credits")
        if not all(isinstance(s, str) for s in (model, model_name, job, date)):
            raise ValueError("invalid separation")
        if not is_str_dict(options) or not is_str_dict(outputs) or not outputs:
            raise ValueError("invalid separation")
        if not all(OUTPUT_KEY.fullmatch(k) for k in outputs):
            raise ValueError("invalid separation")
        if not isinstance(gains, dict) or set(gains) != set(outputs):
            raise ValueError("invalid separation")
        if not all(is_positive(gain) for gain in gains.values()):
            raise ValueError("invalid separation")
        if credits is not None and (isinstance(credits, bool) or not isinstance(credits, int) or credits < 0):
            raise ValueError("invalid separation")
        return cls(key, model, model_name, dict(options), job, date, dict(outputs),
                   {k: float(v) for k, v in gains.items()}, credits)


def is_str_dict(value) -> bool:
    return isinstance(value, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in value.items())


def is_positive(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value < float("inf")


def write_json(path: str, data) -> None:
    """Write a JSON file whole or not at all."""
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=1)
    os.replace(temp, path)

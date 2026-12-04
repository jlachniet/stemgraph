"""MVSEP (https://mvsep.com), the paid stem separation service: its list of models, what each costs and outputs, and
its API. No Qt; the standard library only.

Nothing about MVSEP's offer is built in. The models, their options, outputs and credit multipliers come from its
public list of algorithms, and the price of a credit from its plans page, read when needed. If any of that can't
be read, whatever needs it fails, rather than guess: a guess could undersell what a build costs.

The API token is sent in the body of POST requests, or the query of GET requests, always over HTTPS. It never
appears in an exception's message, so it can't end up in a log.
"""

import http.client
import json
import math
import os
import secrets
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

import strings
from audio import Cancelled

HOST = "mvsep.com"
API = f"https://{HOST}"
KEY_URL = f"{API}/user-api"  # where an account's API key is shown
ALGORITHMS_PATH = "/api/app/algorithms"
USER_AGENT = f"stemgraph/{strings.VERSION}"
TIMEOUT = 60  # seconds for a connection or a read to stall before it counts as failed
OUTPUT_FORMAT = "4"  # WAV, uncompressed 32-bit float: separations never clip
# Groups of models whose output isn't audio (MIDI, text) or that need a text prompt. Their outputs' labels can't
# be trusted to tell: ADTOF's MIDI outputs are called "Kick", "Snare" and so on.
NOT_AUDIO_GROUPS = {"MIDI", "ASR and TTS"}
RETRY_FOR = 120  # seconds of failures in a row before a request that can safely be repeated gives up
# About what a credit costs, for showing a build's cost in money: as in MVSEP's $10 pack of 600 credits, the one most
# bought (mvsep.com/en/plans, December 2026). Approximate: a credit costs more in smaller packs and less in larger
# ones, and MVSEP may change its prices.
CREDIT_PACK_PRICE = Decimal(10)  # US dollars
CREDIT_PACK_CREDITS = 600
CREDIT_PRICE = CREDIT_PACK_PRICE / CREDIT_PACK_CREDITS
POLL_INTERVAL = 5  # seconds between checks on a job MVSEP is working on
CHUNK = 1 << 20


# --- Errors ---

class MvsepError(Exception):
    """Something went wrong talking to MVSEP. The message is shown to the user."""


class AuthError(MvsepError):
    """MVSEP didn't accept the API key."""


class ServiceError(MvsepError):
    """MVSEP refused a request, with its reason."""


class NetworkError(MvsepError):
    """MVSEP couldn't be reached, or had a passing problem: trying again later may work."""


class MaybeCharged(MvsepError):
    """A separation was sent, but whether MVSEP started it (and so charged for it) is unknown."""


# --- Models ---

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
    help_url: str = ""                          # MVSEP's page about the model, if it has one (see _help_url)

    def field(self, name: str) -> OptionField | None:
        return next((f for f in self.fields if f.name == name), None)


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
                 int(entry["price_coefficient"]), fields, _str_map(outputs), variants, _help_url(entry))


def _help_url(entry: dict) -> str:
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


# --- HTTP ---

def _context() -> ssl.SSLContext:
    return ssl.create_default_context()  # verifies certificates


def _connection() -> http.client.HTTPConnection:
    return http.client.HTTPSConnection(HOST, timeout=TIMEOUT, context=_context())


def _trusted(url: str) -> bool:
    """Whether a URL is MVSEP's own, over HTTPS: the only place results are downloaded from."""
    parts = urllib.parse.urlsplit(url)
    return parts.scheme == "https" and (parts.hostname == HOST or (parts.hostname or "").endswith("." + HOST))


def _is_transient(status: int) -> bool:
    return status == 429 or status >= 500


def _get(url: str, query: dict | None = None, accept: str = "application/json") -> bytes:
    """GET a URL on MVSEP, once. Raises NetworkError, or ServiceError for a refusal."""
    if query:
        url += "?" + urllib.parse.urlencode(query)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT, context=_context()) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        body = error.read()
        if _is_transient(error.code):
            raise NetworkError(strings.MVSEP_UNAVAILABLE.format(status=error.code)) from None
        raise _refusal(error.code, body) from None
    except (urllib.error.URLError, OSError, http.client.HTTPException):
        raise NetworkError(strings.MVSEP_UNREACHABLE) from None


def _message(data) -> str:
    """MVSEP's reason for a refusal, from wherever in its reply it put it."""
    if isinstance(data, dict):
        for found in (data.get("data", {}).get("message") if isinstance(data.get("data"), dict) else None,
                      data.get("message"), data.get("errors")):
            if isinstance(found, str) and found:
                return found
            if isinstance(found, list) and found:
                return " ".join(str(item) for item in found)
            if isinstance(found, dict) and found:
                return " ".join(str(v[0] if isinstance(v, list) and v else v) for v in found.values())
    return ""


def _refusal(status: int, body: bytes) -> MvsepError:
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    message = _message(data)
    lowered = message.lower()
    if status in (401, 403) or "invalid token" in lowered or "incorrect credentials" in lowered:
        return AuthError(strings.MVSEP_BAD_KEY.format(url=KEY_URL))
    return ServiceError(strings.MVSEP_REFUSED.format(reason=message or status))


def _get_json(path: str, query: dict | None = None) -> dict | list:
    body = _get(API + path, query)
    try:
        data = json.loads(body)
    except ValueError:
        raise NetworkError(strings.MVSEP_BAD_REPLY) from None
    if isinstance(data, dict) and data.get("success") is False:
        raise _refusal(200, body)
    return data


def retrying(function: Callable, cancelled: Callable[[], bool] | None = None, retry_for: float | None = None,
             waited: Callable[[], None] | None = None):
    """Call `function()` until it doesn't raise NetworkError, waiting 1, 2, 4 … 30 s between tries, for up to
    `retry_for` seconds (RETRY_FOR by default) of failures; then raise the last. Only for requests that can safely
    be repeated. `waited()` is called before each wait."""
    retry_for = RETRY_FOR if retry_for is None else retry_for
    started, delay = time.monotonic(), 1.0
    while True:
        try:
            return function()
        except NetworkError:
            if time.monotonic() - started + delay > retry_for:
                raise
        if waited:
            waited()
        sleep(delay, cancelled)
        delay = min(delay * 2, 30.0)


def sleep(seconds: float, cancelled: Callable[[], bool] | None = None) -> None:
    """Wait, checking `cancelled` (raising Cancelled) every tenth of a second."""
    end = time.monotonic() + seconds
    while (left := end - time.monotonic()) > 0:
        if cancelled and cancelled():
            raise Cancelled
        time.sleep(min(0.1, left))


# --- The API ---

def fetch_catalog() -> list:
    """MVSEP's list of algorithms, as it sends it (see parse_catalog). Retries passing problems."""
    data = retrying(lambda: _get_json(ALGORITHMS_PATH))
    if not isinstance(data, list):
        raise NetworkError(strings.MVSEP_BAD_REPLY)
    return data


@dataclass
class Account:
    name: str
    credits: int        # the balance
    premium: bool       # whether separations are paid for with credits (premium) or free (and 16-bit)


def account(token: str, cancelled: Callable[[], bool] | None = None) -> Account:
    """The account an API key belongs to. Raises AuthError if MVSEP doesn't accept the key."""
    data = retrying(lambda: _get_json("/api/app/user", {"api_token": token}), cancelled)
    user = data.get("data", data) if isinstance(data, dict) else None
    try:
        credits = user["premium_minutes"]
        premium = user["premium_enabled"]
        if isinstance(credits, bool) or not isinstance(credits, (int, float, str)):
            raise ValueError
        return Account(str(user.get("name") or ""), int(float(credits)), bool(int(premium)))
    except (KeyError, TypeError, ValueError):
        raise ServiceError(strings.MVSEP_BAD_REPLY) from None


def history(token: str, limit: int = 20, cancelled: Callable[[], bool] | None = None) -> list[dict]:
    """The account's latest separations, newest first: each with "id", "hash", "credits" and "algorithm"."""
    data = retrying(lambda: _get_json("/api/app/separation_history",
                                      {"api_token": token, "start": 0, "limit": limit}), cancelled)
    items = data.get("data") if isinstance(data, dict) else None
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def charged_credits(token: str, job: str, cancelled: Callable[[], bool] | None = None) -> int | None:
    """What MVSEP charged for a job, if it can be found in the account's history."""
    try:
        for item in history(token, cancelled=cancelled):
            if item.get("hash") == job and isinstance(item.get("credits"), int):
                return item["credits"]
    except MvsepError:
        pass
    return None


def latest_job_id(token: str, cancelled: Callable[[], bool] | None = None) -> int:
    """The id of the account's newest separation (0 if none), noted before sending one, so that `recover` can
    tell a job that started anyway from older ones."""
    ids = [item.get("id") for item in history(token, 1, cancelled)]
    return max([i for i in ids if isinstance(i, int)], default=0)


def recover(token: str, model: str, after: int) -> str | None:
    """The hash of a job for `model` newer than job id `after`, if MVSEP has one: a separation sent whose reply
    was lost."""
    try:
        for item in history(token):
            algorithm = item.get("algorithm") or {}
            if isinstance(item.get("id"), int) and item["id"] > after and str(algorithm.get("render_id")) == model:
                return item.get("hash") or None
    except MvsepError:
        pass
    return None


def create(token: str, wav_path: str, model: str, options: dict[str, str],
           cancelled: Callable[[], bool] | None = None,
           progress: Callable[[int, int], None] | None = None) -> str:
    """Send a WAV file to be separated by `model` with `options`, and return the job's hash. This is the paid
    request.

    A failure before the file has been sent in full can't have started a job, so that is retried (see
    `retrying`); cancelling then aborts the upload without charge. Once the whole request has been sent, a
    failure is never retried, since MVSEP may have started the job anyway: it raises MaybeCharged, for the caller
    to look for the job (see `recover`). `progress(sent, total)` follows the upload, in bytes.
    """
    fields = {"api_token": token, "sep_type": model, "output_format": OUTPUT_FORMAT, "is_demo": "0", **options}
    boundary = "stemgraph-" + secrets.token_hex(16)
    head = b"".join(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        for name, value in fields.items()
    ) + (f'--{boundary}\r\nContent-Disposition: form-data; name="audiofile"; filename="audio.wav"\r\n'
         f"Content-Type: audio/wav\r\n\r\n").encode()
    tail = f"\r\n--{boundary}--\r\n".encode()
    size = os.path.getsize(wav_path)
    total = len(head) + size + len(tail)

    def attempt() -> str:
        connection = _connection()
        try:
            try:
                connection.putrequest("POST", "/api/separation/create")
                for name, value in (("User-Agent", USER_AGENT), ("Accept", "application/json"),
                                    ("Content-Type", f"multipart/form-data; boundary={boundary}"),
                                    ("Content-Length", str(total))):
                    connection.putheader(name, value)
                connection.endheaders()
                connection.send(head)
                sent = len(head)
                with open(wav_path, "rb") as file:
                    while chunk := file.read(CHUNK):
                        if cancelled and cancelled():
                            raise Cancelled  # the request is incomplete, so no job was started
                        connection.send(chunk)
                        sent += len(chunk)
                        if progress:
                            progress(sent, total)
                connection.send(tail)
            except (OSError, http.client.HTTPException):
                raise NetworkError(strings.MVSEP_UNREACHABLE) from None
            try:  # the request is complete: from here on, MVSEP may have started the job
                response = connection.getresponse()
                status, body = response.status, response.read()
            except (OSError, http.client.HTTPException):
                raise MaybeCharged(strings.MVSEP_MAYBE_CHARGED) from None
        finally:
            connection.close()
        if status == 429:  # turned away before being looked at
            raise NetworkError(strings.MVSEP_UNAVAILABLE.format(status=status))
        if status >= 500:
            raise MaybeCharged(strings.MVSEP_MAYBE_CHARGED)
        try:
            data = json.loads(body)
        except ValueError:
            raise MaybeCharged(strings.MVSEP_MAYBE_CHARGED) from None
        if status >= 400 or not isinstance(data, dict) or not data.get("success"):
            raise _refusal(status, body)
        job = (data.get("data") or {}).get("hash") if isinstance(data.get("data"), dict) else None
        if not isinstance(job, str) or not job:
            raise MaybeCharged(strings.MVSEP_MAYBE_CHARGED)
        return job

    return retrying(attempt, cancelled)


# Job states, as MVSEP reports them
WAITING = {"waiting", "distributing"}
WORKING = {"processing", "merging"}
DONE = "done"
FAILED = "failed"
NOT_FOUND = "not_found"


@dataclass
class Status:
    state: str                          # see above
    queue: int | None = None            # place in the queue, while waiting
    files: list[dict] = field(default_factory=list)  # when done: each with "url" and "download" (its file name)
    message: str = ""                   # why it failed


def status(job: str, cancelled: Callable[[], bool] | None = None) -> Status:
    """How a job is getting on. Retries passing problems."""
    def attempt() -> Status:
        body = _get(API + "/api/separation/get", {"hash": job})
        try:
            data = json.loads(body)
        except ValueError:
            raise NetworkError(strings.MVSEP_BAD_REPLY) from None
        if not isinstance(data, dict):
            raise NetworkError(strings.MVSEP_BAD_REPLY)
        details = data.get("data") if isinstance(data.get("data"), dict) else {}
        state = str(data.get("status") or (NOT_FOUND if data.get("success") is False else ""))
        queue = details.get("current_order")
        files = [f for f in details.get("files") or [] if isinstance(f, dict)]
        return Status(state, queue if isinstance(queue, int) else None, files, _message(data))
    return retrying(attempt, cancelled)


def output_key(file: dict) -> str | None:
    """The output a result file holds, from its name: "song_mt_1_vocals.wav" holds "vocals". None for a file that
    isn't a WAV."""
    name = str(file.get("download") or urllib.parse.urlsplit(str(file.get("url") or "")).path.rsplit("/", 1)[-1])
    stem, dot, extension = name.rpartition(".")
    if not dot or extension.lower() != "wav":
        return None
    return stem.rsplit("_", 1)[-1] or None


def download(url: str, path: str, cancelled: Callable[[], bool] | None = None) -> None:
    """Download a result file to `path`. Retries passing problems, starting over each time."""
    if not _trusted(url):
        raise ServiceError(strings.MVSEP_BAD_REPLY)

    def attempt() -> None:
        request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT, context=_context()) as response, \
                    open(path, "wb") as file:
                total = int(response.headers.get("Content-Length") or 0)
                done = 0
                while chunk := response.read(CHUNK):
                    if cancelled and cancelled():
                        raise Cancelled
                    file.write(chunk)
                    done += len(chunk)
                if total and done != total:
                    raise NetworkError(strings.MVSEP_UNREACHABLE)
        except urllib.error.HTTPError as error:
            if _is_transient(error.code):
                raise NetworkError(strings.MVSEP_UNAVAILABLE.format(status=error.code)) from None
            raise ServiceError(strings.MVSEP_DOWNLOAD_GONE) from None
        except (TimeoutError, urllib.error.URLError, http.client.HTTPException, ConnectionError):
            raise NetworkError(strings.MVSEP_UNREACHABLE) from None

    retrying(attempt, cancelled)


# --- The list of models, kept between runs ---

def load_catalog_file(path: str) -> list | None:
    """MVSEP's list of algorithms as last saved by `save_catalog_file`, or None."""
    try:
        with open(path, encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, list) else None


def save_catalog_file(path: str, data: list) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False)
    os.replace(path + ".tmp", path)

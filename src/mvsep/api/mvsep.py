"""MVSEP (https://mvsep.com), the paid audio processing service: its list of models, what each costs and outputs, and
its API. No Qt; the standard library only.

The models, their options, outputs and credit multipliers come from MVSEP's public list of algorithms, never built
in: a model whose price can't be read is left out rather than guessed at, as a guess could undersell what a build
costs. Only the approximate dollar price of a credit is built in (see models.CREDIT_PRICE).

The API token is sent in the body of POST requests, or the query of GET requests, always over HTTPS. It never
appears in an exception's message, so it can't end up in a log.
"""

import http.client
import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field

from dsp.audio import Cancelled
from mvsep.api import web
from mvsep.api.models import API
from strings import mvsep_text

ALGORITHMS_PATH = "/api/app/algorithms"
OUTPUT_FORMAT = "4"  # WAV, uncompressed 32-bit float: results never clip
POLL_INTERVAL = 5  # seconds between checks on a job MVSEP is working on


def _get_json(path: str, query: dict | None = None) -> dict | list:
    body = web.get(API + path, query)
    try:
        data = json.loads(body)
    except ValueError:
        raise web.NetworkError(mvsep_text.MVSEP_UNREACHABLE) from None
    if isinstance(data, dict) and data.get("success") is False:
        raise web.refusal(200, body)
    return data


def fetch_catalog() -> list:
    """MVSEP's list of algorithms, as it sends it (see parse_catalog). Retries passing problems."""
    data = web.retrying(lambda: _get_json(ALGORITHMS_PATH))
    if not isinstance(data, list):
        raise web.NetworkError(mvsep_text.MVSEP_UNREACHABLE)
    return data


@dataclass
class Account:
    name: str
    credits: int        # the balance
    premium: bool       # whether jobs are paid for with credits (premium) or free (and 16-bit)


def account(token: str, cancelled: Callable[[], bool] | None = None) -> Account:
    """The account an API key belongs to. Raises AuthError if MVSEP doesn't accept the key."""
    data = web.retrying(lambda: _get_json("/api/app/user", {"api_token": token}), cancelled)
    user = data.get("data", data) if isinstance(data, dict) else None
    try:
        credits = user["premium_minutes"]
        premium = user["premium_enabled"]
        if isinstance(credits, bool) or not isinstance(credits, (int, float, str)):
            raise ValueError
        return Account(str(user.get("name") or ""), int(float(credits)), bool(int(premium)))
    except (KeyError, TypeError, ValueError):
        raise web.ServiceError(mvsep_text.MVSEP_UNREACHABLE) from None


def history(token: str, limit: int = 20, cancelled: Callable[[], bool] | None = None) -> list[dict]:
    """The account's latest jobs, newest first: each with "id", "hash", "credits" and "algorithm"."""
    data = web.retrying(lambda: _get_json("/api/app/separation_history",
                                      {"api_token": token, "start": 0, "limit": limit}), cancelled)
    items = data.get("data") if isinstance(data, dict) else None
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def charged_credits(token: str, job: str, cancelled: Callable[[], bool] | None = None) -> int | None:
    """What MVSEP charged for a job, if it can be found in the account's history."""
    try:
        for item in history(token, cancelled=cancelled):
            if item.get("hash") == job and isinstance(item.get("credits"), int):
                return item["credits"]
    except web.MvsepError:
        pass
    return None


def latest_job_id(token: str, cancelled: Callable[[], bool] | None = None) -> int:
    """The id of the account's newest job (0 if none), noted before sending one, so that `recover` can
    tell a job that started anyway from older ones."""
    ids = [item.get("id") for item in history(token, 1, cancelled)]
    return max([i for i in ids if isinstance(i, int)], default=0)


def recover(token: str, model: str, after: int) -> str | None:
    """The hash of a job for `model` newer than job id `after`, if MVSEP has one: a job sent whose reply
    was lost."""
    try:
        for item in history(token):
            algorithm = item.get("algorithm") or {}
            if isinstance(item.get("id"), int) and item["id"] > after and str(algorithm.get("render_id")) == model:
                return item.get("hash") or None
    except web.MvsepError:
        pass
    return None


def create(token: str, wav_path: str, model: str, options: dict[str, str],
           cancelled: Callable[[], bool] | None = None,
           progress: Callable[[int, int], None] | None = None) -> str:
    """Send a WAV file to be processed by `model` with `options`, and return the job's hash. This is the paid
    request.

    A failure before the file has been sent in full can't have started a job, so that is retried (see
    `web.retrying`); cancelling then aborts the upload without charge. Once the whole request has been sent, a
    failure is never retried, since MVSEP may have started the job anyway: it raises MaybeCharged, for the caller to
    look for the job (see `recover`). `progress(sent, total)` follows the upload, in bytes.
    """
    fields = {"api_token": token, "sep_type": model, "output_format": OUTPUT_FORMAT, "is_demo": "0", **options}

    def attempt() -> str:
        status, body = web.post_file("/api/separation/create", fields, wav_path, cancelled, progress)
        return _job_hash(status, body)

    return web.retrying(attempt, cancelled)


def _job_hash(status: int, body: bytes) -> str:
    """The job's hash in MVSEP's reply to a new result. Raises NetworkError if MVSEP turned the request away
    unseen, MaybeCharged if it can't tell whether a job started, and ServiceError if MVSEP refused it."""
    if status == 429:  # turned away before being looked at
        raise web.NetworkError(mvsep_text.MVSEP_UNREACHABLE)
    if status >= 500:
        raise web.MaybeCharged(mvsep_text.MVSEP_MAYBE_CHARGED)
    try:
        data = json.loads(body)
    except ValueError:
        raise web.MaybeCharged(mvsep_text.MVSEP_MAYBE_CHARGED) from None
    if status >= 400 or not isinstance(data, dict) or not data.get("success"):
        raise web.refusal(status, body)
    job = (data.get("data") or {}).get("hash") if isinstance(data.get("data"), dict) else None
    if not isinstance(job, str) or not job:
        raise web.MaybeCharged(mvsep_text.MVSEP_MAYBE_CHARGED)
    return job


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
        body = web.get(API + "/api/separation/get", {"hash": job})
        try:
            data = json.loads(body)
        except ValueError:
            raise web.NetworkError(mvsep_text.MVSEP_UNREACHABLE) from None
        if not isinstance(data, dict):
            raise web.NetworkError(mvsep_text.MVSEP_UNREACHABLE)
        details = data.get("data") if isinstance(data.get("data"), dict) else {}
        state = str(data.get("status") or (NOT_FOUND if data.get("success") is False else ""))
        queue = details.get("current_order")
        files = [f for f in details.get("files") or [] if isinstance(f, dict)]
        return Status(state, queue if isinstance(queue, int) else None, files, web.refusal_reason(data))
    return web.retrying(attempt, cancelled)


def output_key(file: dict) -> str | None:
    """The output a result file holds, from its name: "song_mt_1_vocals.wav" holds "vocals". None for a file that
    isn't a WAV."""
    name = str(file.get("download") or urllib.parse.urlsplit(str(file.get("url") or "")).path.rsplit("/", 1)[-1])
    stem, dot, extension = name.rpartition(".")
    if not dot or extension.lower() != "wav":
        return None
    return stem.rsplit("_", 1)[-1] or None


def download(url: str, path: str, cancelled: Callable[[], bool] | None = None,
             progress: Callable[[int, int], None] | None = None) -> None:
    """Download a result file to `path`. Retries passing problems, starting over each time. `progress(received,
    total)` follows it, in bytes, if MVSEP gives its size."""
    if not web.trusted(url):
        raise web.ServiceError(mvsep_text.MVSEP_UNREACHABLE)

    def attempt() -> None:
        request = urllib.request.Request(url, headers={"User-Agent": web.USER_AGENT})
        try:
            context = web.context()
            with urllib.request.urlopen(request, timeout=web.TIMEOUT, context=context) as response, \
                    open(path, "wb") as file:
                total = int(response.headers.get("Content-Length") or 0)
                done = 0
                while chunk := response.read(web.CHUNK):
                    if cancelled and cancelled():
                        raise Cancelled
                    file.write(chunk)
                    done += len(chunk)
                    if progress and total:
                        progress(done, total)
                if total and done != total:
                    raise web.NetworkError(mvsep_text.MVSEP_UNREACHABLE)
        except urllib.error.HTTPError as error:
            if web.is_transient(error.code):
                raise web.NetworkError(mvsep_text.MVSEP_UNREACHABLE) from None
            raise web.ServiceError(mvsep_text.MVSEP_DOWNLOAD_GONE) from None
        except (TimeoutError, urllib.error.URLError, http.client.HTTPException, ConnectionError):
            raise web.NetworkError(mvsep_text.MVSEP_UNREACHABLE) from None

    web.retrying(attempt, cancelled)

"""Talking to MVSEP over HTTPS: requests, retries, and the errors MVSEP's replies become. No Qt."""

import http.client
import json
import os
import secrets
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable

import truststore

from dsp.audio import Cancelled
from mvsep.api.models import API, HOST
from strings import app_text, mvsep_text

KEY_URL = f"{API}/user-api"  # where an account's API key is shown


USER_AGENT = f"stemgraph/{app_text.VERSION}"
TIMEOUT = 60  # seconds for a connection or a read to stall before it counts as failed
CHUNK = 1 << 20  # bytes sent or read at a time


RETRY_FOR = 120  # seconds of failures in a row before a request that can safely be repeated gives up


class MvsepError(Exception):
    """Something went wrong talking to MVSEP. The message is shown to the user."""


class AuthError(MvsepError):
    """MVSEP didn't accept the API key."""


class ServiceError(MvsepError):
    """MVSEP refused a request, with its reason."""


class NetworkError(MvsepError):
    """MVSEP couldn't be reached, or had a passing problem: trying again later may work."""


class MaybeCharged(MvsepError):
    """A job was sent, but whether MVSEP started it (and so charged for it) is unknown."""


def context() -> ssl.SSLContext:
    """Verifies certificates with the operating system, not Python's ssl: a fresh Windows lacks root certificates,
    among them the one mvsep.com's chains to, until Windows fetches them, which it does only for its own checks."""
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


def connection() -> http.client.HTTPConnection:
    return http.client.HTTPSConnection(HOST, timeout=TIMEOUT, context=context())


def trusted(url: str) -> bool:
    """Whether a URL is MVSEP's own, over HTTPS: the only place results are downloaded from."""
    parts = urllib.parse.urlsplit(url)
    return parts.scheme == "https" and (parts.hostname == HOST or (parts.hostname or "").endswith("." + HOST))


def is_transient(status: int) -> bool:
    return status == 429 or status >= 500


def get(url: str, query: dict | None = None, accept: str = "application/json") -> bytes:
    """GET a URL on MVSEP, once. Raises NetworkError, or ServiceError for a refusal."""
    if query:
        url += "?" + urllib.parse.urlencode(query)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT, context=context()) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        body = error.read()
        if is_transient(error.code):
            raise NetworkError(mvsep_text.MVSEP_UNAVAILABLE.format(status=error.code)) from None
        raise refusal(error.code, body) from None
    except (urllib.error.URLError, OSError, http.client.HTTPException):
        raise NetworkError(mvsep_text.MVSEP_UNREACHABLE) from None


def refusal_reason(data) -> str:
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


def refusal(status: int, body: bytes) -> MvsepError:
    try:
        data = json.loads(body)
    except ValueError:
        data = None
    message = refusal_reason(data)
    lowered = message.lower()
    if status in (401, 403) or "invalid token" in lowered or "incorrect credentials" in lowered:
        return AuthError(mvsep_text.MVSEP_BAD_KEY.format(url=KEY_URL))
    return ServiceError(mvsep_text.MVSEP_REFUSED.format(reason=message or status))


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


def post_file(path: str, fields: dict[str, str], wav_path: str, cancelled: Callable[[], bool] | None = None,
              progress: Callable[[int, int], None] | None = None) -> tuple[int, bytes]:
    """POST `fields` and the WAV file at `wav_path` to `path` as a form, and return the reply's status and body.

    Raises NetworkError if it fails before the request has been sent in full, which can't have started anything,
    and MaybeCharged if it fails after. Cancelling aborts the upload. `progress(sent, total)` follows it, in bytes.
    """
    boundary = "stemgraph-" + secrets.token_hex(16)
    head = b"".join(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
        for name, value in fields.items()
    ) + (f'--{boundary}\r\nContent-Disposition: form-data; name="audiofile"; filename="audio.wav"\r\n'
         f"Content-Type: audio/wav\r\n\r\n").encode()
    tail = f"\r\n--{boundary}--\r\n".encode()
    total = len(head) + os.path.getsize(wav_path) + len(tail)
    link = connection()
    try:
        try:
            link.putrequest("POST", path)
            for name, value in (("User-Agent", USER_AGENT), ("Accept", "application/json"),
                                ("Content-Type", f"multipart/form-data; boundary={boundary}"),
                                ("Content-Length", str(total))):
                link.putheader(name, value)
            link.endheaders()
            link.send(head)
            sent = len(head)
            with open(wav_path, "rb") as file:
                while chunk := file.read(CHUNK):
                    if cancelled and cancelled():
                        raise Cancelled  # the request is incomplete, so nothing was started
                    link.send(chunk)
                    sent += len(chunk)
                    if progress:
                        progress(sent, total)
            link.send(tail)
        except (OSError, http.client.HTTPException):
            raise NetworkError(mvsep_text.MVSEP_UNREACHABLE) from None
        try:  # the request is complete: from here on, MVSEP may have started a job
            response = link.getresponse()
            return response.status, response.read()
        except (OSError, http.client.HTTPException):
            raise MaybeCharged(mvsep_text.MVSEP_MAYBE_CHARGED) from None
    finally:
        link.close()

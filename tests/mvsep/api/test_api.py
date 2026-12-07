import http.client
import http.server
import json
import threading

import pytest

from dsp.audio import Cancelled
from mvsep.api import mvsep, web
from strings import mvsep_text


class FakeMvsep:
    """A local HTTP server standing in for MVSEP. `routes[path]` lists the replies, as (status, body), given to
    successive requests for that path (the last repeats); `requests` records each one."""

    def __init__(self) -> None:
        self.routes: dict[str, list] = {}
        self.requests: list[tuple[str, str, bytes]] = []
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def _reply(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                path = self.path.split("?")[0]
                fake.requests.append((self.command, self.path, body))
                replies = fake.routes.get(path, [(404, b"")])
                status, payload = replies.pop(0) if len(replies) > 1 else replies[0]
                if status is None:  # drop the connection without replying
                    self.close_connection = True
                    self.wfile.flush()
                    self.connection.shutdown(2)
                    return
                payload = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_GET = do_POST = _reply

            def log_message(self, *args) -> None:
                pass

        class Server(http.server.ThreadingHTTPServer):
            def handle_error(self, request, client_address) -> None:
                pass  # a connection a test dropped on purpose

        self.server = Server(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def url(self, path: str) -> str:
        return f"http://127.0.0.1:{self.port}{path}"


@pytest.fixture
def fake(monkeypatch):
    server = FakeMvsep()
    monkeypatch.setattr(mvsep, "API", f"http://127.0.0.1:{server.port}")
    def local():
        return http.client.HTTPConnection("127.0.0.1", server.port, timeout=5)
    monkeypatch.setattr(web, "connection", local)
    monkeypatch.setattr(web, "trusted", lambda url: True)
    monkeypatch.setattr(web, "sleep", lambda seconds, cancelled=None: None)
    monkeypatch.setattr(web, "RETRY_FOR", 1000)
    yield server
    server.server.shutdown()


TOKEN = "secret-token-123"


def test_passing_problems_are_retried(fake):
    fake.routes["/api/app/algorithms"] = [(503, b""), (502, b""), (200, [{"render_id": 1}])]
    assert mvsep.fetch_catalog() == [{"render_id": 1}]
    assert len(fake.requests) == 3


def test_retrying_gives_up_eventually(fake, monkeypatch):
    monkeypatch.setattr(web, "RETRY_FOR", 0.5)
    fake.routes["/api/app/algorithms"] = [(503, b"")]
    with pytest.raises(web.NetworkError):
        mvsep.fetch_catalog()


def test_a_rejected_key_is_an_auth_error_that_doesnt_show_the_key(fake):
    fake.routes["/api/app/user"] = [(400, {"success": False, "message": "incorrect credentials"})]
    with pytest.raises(web.AuthError) as error:
        mvsep.account(TOKEN)
    assert str(error.value) == mvsep_text.MVSEP_BAD_KEY


def test_account(fake):
    fake.routes["/api/app/user"] = [(200, {"success": True, "data": {"name": "J", "premium_minutes": 120,
                                                                      "premium_enabled": 1}})]
    assert mvsep.account(TOKEN) == mvsep.Account("J", 120, True)
    fake.routes["/api/app/user"] = [(200, {"success": True, "data": {"name": "J"}})]
    with pytest.raises(web.ServiceError):  # can't tell the balance: never guess it
        mvsep.account(TOKEN)


def form_fields(body: bytes) -> dict[str, str]:
    fields = {}
    for part in body.split(b"--stemgraph-")[1:]:
        header, _, value = part.partition(b"\r\n\r\n")
        if b'name="' in header and b"filename" not in header:
            name = header.split(b'name="')[1].split(b'"')[0].decode()
            fields[name] = value.rsplit(b"\r\n", 1)[0].decode()
    return fields


@pytest.fixture
def wav(tmp_path) -> str:
    path = tmp_path / "in.wav"
    path.write_bytes(b"RIFF" + b"\0" * 3_000_000)
    return str(path)


def test_create_sends_float_wav_and_never_publishes(fake, wav):
    fake.routes["/api/separation/create"] = [(200, {"success": True, "data": {"hash": "job-1", "link": "x"}})]
    sent = []
    job = mvsep.create(TOKEN, wav, "40", {"add_opt1": "81"}, progress=lambda done, total: sent.append((done, total)))
    assert job == "job-1"
    method, path, body = fake.requests[0]
    assert method == "POST" and path == "/api/separation/create" and TOKEN not in path
    assert form_fields(body) == {"api_token": TOKEN, "sep_type": "40", "output_format": "4", "is_demo": "0",
                                 "add_opt1": "81"}
    assert b'name="audiofile"; filename="audio.wav"' in body
    assert sent[-1][0] < sent[-1][1] == len(body)  # all but the closing boundary, which completes the request


def test_create_is_retried_when_turned_away_before_starting(fake, wav):
    fake.routes["/api/separation/create"] = [(429, b""), (200, {"success": True, "data": {"hash": "job-1"}})]
    assert mvsep.create(TOKEN, wav, "40", {}) == "job-1"
    assert len(fake.requests) == 2


@pytest.mark.parametrize("reply", [(500, b""), (None, b""), (200, b"not json")])
def test_create_is_never_retried_once_sent(fake, wav, reply):
    fake.routes["/api/separation/create"] = [reply, (200, {"success": True, "data": {"hash": "job-2"}})]
    with pytest.raises(web.MaybeCharged):
        mvsep.create(TOKEN, wav, "40", {})
    assert len(fake.requests) == 1


def test_create_refused(fake, wav):
    fake.routes["/api/separation/create"] = [(400, {"success": False, "errors": ["File too large"]})]
    with pytest.raises(web.ServiceError, match="File too large"):
        mvsep.create(TOKEN, wav, "40", {})


def test_cancelling_an_upload(fake, wav):
    fake.routes["/api/separation/create"] = [(200, {"success": True, "data": {"hash": "job-1"}})]
    with pytest.raises(Cancelled):
        mvsep.create(TOKEN, wav, "40", {}, cancelled=lambda: True)


def test_recovering_a_job_whose_reply_was_lost(fake):
    history = [{"id": 12, "hash": "new", "credits": 4, "algorithm": {"render_id": 40}},
               {"id": 11, "hash": "other-model", "algorithm": {"render_id": 20}},
               {"id": 10, "hash": "old", "algorithm": {"render_id": 40}}]
    fake.routes["/api/app/separation_history"] = [(200, {"success": True, "data": history})]
    assert mvsep.latest_job_id(TOKEN) == 12
    assert mvsep.recover(TOKEN, "40", after=10) == "new"
    assert mvsep.recover(TOKEN, "40", after=12) is None
    assert mvsep.charged_credits(TOKEN, "new") == 4
    assert mvsep.charged_credits(TOKEN, "missing") is None


def test_status(fake):
    fake.routes["/api/separation/get"] = [
        (200, {"success": True, "status": "waiting", "data": {"queue_count": 3, "current_order": 2}}),
        (200, {"success": True, "status": "done", "data": {"files": [{"url": "u", "download": "a_vocals.wav"}]}}),
        (200, {"success": True, "status": "failed", "data": {"message": "Out of memory"}}),
        (200, {"success": False, "status": "not_found"}),
    ]
    assert mvsep.status("job") == mvsep.Status("waiting", 2)
    assert mvsep.status("job").files == [{"url": "u", "download": "a_vocals.wav"}]
    assert mvsep.status("job").message == "Out of memory"
    assert mvsep.status("job").state == mvsep.NOT_FOUND


def test_output_keys_come_from_file_names():
    assert mvsep.output_key({"download": "song_mt_1_vocalslead.wav"}) == "vocalslead"
    assert mvsep.output_key({"download": "n-a_bs6stem_mt_0_music-scnet.wav"}) == "music-scnet"
    assert mvsep.output_key({"download": "song_pitch.mid"}) is None
    assert mvsep.output_key({"url": "https://de.mvsep.com/x/song_vocals.WAV"}) == "vocals"


def test_download(fake, tmp_path):
    fake.routes["/file.wav"] = [(503, b""), (200, b"x" * 2_500_000)]
    path = tmp_path / "out.wav"
    progress = []
    mvsep.download(fake.url("/file.wav"), str(path), progress=lambda done, total: progress.append((done, total)))
    assert path.read_bytes() == b"x" * 2_500_000
    assert progress[-1] == (2_500_000, 2_500_000) and progress == sorted(progress)
    fake.routes["/gone.wav"] = [(404, b"")]
    with pytest.raises(web.ServiceError):
        mvsep.download(fake.url("/gone.wav"), str(path))


def test_results_are_only_downloaded_from_mvsep():
    assert web.trusted("https://de2.mvsep.com/storage/processed/a.wav")
    assert web.trusted("https://mvsep.com/a.wav")
    assert not web.trusted("http://de2.mvsep.com/a.wav")
    assert not web.trusted("https://evilmvsep.com/a.wav")
    assert not web.trusted("https://mvsep.com.evil.org/a.wav")

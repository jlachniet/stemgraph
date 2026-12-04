import dataclasses
import http.client
import http.server
import json
import threading
from decimal import Decimal
from pathlib import Path

import pytest

import mvsep
from audio import Cancelled

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def models() -> dict[str, mvsep.Model]:
    data = json.loads((FIXTURES / "mvsep_algorithms.json").read_text(encoding="utf-8"))
    return {model.id: model for model in mvsep.parse_catalog(data)}


# --- Models ---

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
    (model,) = mvsep.parse_catalog([entry])  # still usable, page or not
    assert model.help_url == url


def test_a_model_that_cant_be_understood_is_left_out():
    entry = json.loads((FIXTURES / "mvsep_algorithms.json").read_text(encoding="utf-8"))[0]
    entry = {**entry, "algorithm_fields": [{**entry["algorithm_fields"][0],
                                            "price_rules": [{"option_key": "1", "mode": "per_second", "value": 1}]}]}
    assert mvsep.parse_catalog([entry]) == []
    with pytest.raises(ValueError):
        mvsep.parse_catalog({"not": "a list"})


def test_outputs_follow_the_variant_the_options_match(models):
    karaoke = models["12"]
    # MVSEP's own list says two outputs, but this model type makes five.
    assert [key for key, _ in mvsep.resolve_outputs(karaoke, {})] == ["instrum", "vocalslead"]
    assert [key for key, _ in mvsep.resolve_outputs(karaoke, {"add_opt1": "1"})] == [
        "instrum", "instrumonly", "vocalsback", "vocalsfull", "vocalslead"]
    assert len(mvsep.resolve_outputs(models["49"], {"add_opt1": "6", "add_opt2": "1"})) == 5


def test_options_can_add_or_set_outputs(models):
    roformer = models["40"]
    assert dict(mvsep.resolve_outputs(roformer, {"add_opt1": "171"})) == {"vocals": "Vocals", "instrum": "Instrumental"}
    added = dict(mvsep.resolve_outputs(roformer, {"add_opt1": "171", "add_opt3": "1"}))
    assert "vocals-fullness-level-1" in added and "instrum" in added
    # Without model 171 the "set of stems" option doesn't apply, so neither does what it adds.
    assert "vocals-fullness-level-1" not in dict(mvsep.resolve_outputs(roformer, {"add_opt1": "81", "add_opt3": "1"}))


def test_options_shown_and_sent_follow_the_conditions(models):
    roformer, polar = models["40"], models["123"]
    assert [f.name for f in mvsep.visible_fields(roformer, {})] == ["add_opt1", "add_opt2"]
    assert [f.name for f in mvsep.visible_fields(roformer, {"add_opt1": "171"})] == ["add_opt1", "add_opt2", "add_opt3"]
    assert mvsep.request_options(roformer, {"add_opt1": "171"}) == {"add_opt1": "171", "add_opt2": "2", "add_opt3": "0"}
    assert [f.name for f in mvsep.visible_fields(polar, {"add_opt1": "163"})] == ["add_opt1"]
    assert [f.name for f in mvsep.visible_fields(polar, {"add_opt1": "158"})] == ["add_opt1", "add_opt2"]


def test_options_no_longer_offered(models):
    roformer = models["40"]
    assert mvsep.invalid_options(roformer, {"add_opt1": "81"}) == []
    assert mvsep.invalid_options(roformer, {"add_opt1": "999"}) == ["Vocal model type"]
    assert mvsep.values(roformer, {"add_opt1": "999"})["add_opt1"] == "81"  # the default stands in


def test_outputs_mvsep_returned_win_over_its_description():
    described = [("vocals", "Vocals"), ("accompaniment", "Accompaniment")]
    returned = [("drums", "drums"), ("vocals", "vocals"), ("bass", "bass")]
    assert mvsep.merge_outputs(described, returned) == [("vocals", "Vocals"), ("drums", "drums"), ("bass", "bass")]


@pytest.mark.parametrize("file, key, label", [
    ({"type": "Vocals max fft"}, "vocals-max-fft", "Vocals max fft"),
    ({}, "vocals-max-fft", "Vocals max fft"),
    ({"type": "drums"}, "drums", "Drums"),
])
def test_an_undescribed_output_is_labelled_from_the_file(file, key, label):
    assert mvsep.output_label(file, key) == label


def test_credits_follow_mvseps_rule(models):
    ensemble, roformer, polar = models["26"], models["40"], models["123"]
    assert mvsep.credits(roformer, {}, 10) == 1                 # at least 1
    assert mvsep.credits(roformer, {}, 119) == 1                # ⌊seconds / 60⌋
    assert mvsep.credits(roformer, {}, 120) == 2
    assert mvsep.credits(roformer, {}, 380) == 6                # mvsep.com/en/credits: "6:20 minutes → 6 credits"
    assert mvsep.credits(ensemble, {}, 380) == 12               # times the model's coefficient: ⌊12.67⌋
    assert mvsep.credits(roformer, {"add_opt2": "8"}, 380) == 12  # times an option's multiplier
    assert mvsep.credits(polar, {"add_opt1": "158", "add_opt2": "8"}, 180) == 4  # ⌊3 × 1.5⌋
    # An option that doesn't apply is sent as nothing, which MVSEP takes as its (unmultiplied) default.
    assert mvsep.credits(polar, {"add_opt1": "163", "add_opt2": "8"}, 180) == 3


def test_credits_round_down_only_once_at_the_end(models):
    four_times = dataclasses.replace(models["26"], coefficient=4, fields=[])
    assert mvsep.credits(four_times, {}, 380) == 25  # mvsep.com/en/credits: "6:20 minutes × 4 = 25 credits"


def test_a_credit_is_priced_as_in_the_10_dollar_pack():
    assert mvsep.CREDIT_PRICE == Decimal(10) / 600


# --- The API, against a fake MVSEP ---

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
    monkeypatch.setattr(mvsep, "_connection", lambda: http.client.HTTPConnection("127.0.0.1", server.port, timeout=5))
    monkeypatch.setattr(mvsep, "_trusted", lambda url: True)
    monkeypatch.setattr(mvsep, "sleep", lambda seconds, cancelled=None: None)
    monkeypatch.setattr(mvsep, "RETRY_FOR", 1000)
    yield server
    server.server.shutdown()


TOKEN = "secret-token-123"


def test_passing_problems_are_retried(fake):
    fake.routes["/api/app/algorithms"] = [(503, b""), (502, b""), (200, [{"render_id": 1}])]
    assert mvsep.fetch_catalog() == [{"render_id": 1}]
    assert len(fake.requests) == 3


def test_retrying_gives_up_eventually(fake, monkeypatch):
    monkeypatch.setattr(mvsep, "RETRY_FOR", 0.5)
    fake.routes["/api/app/algorithms"] = [(503, b"")]
    with pytest.raises(mvsep.NetworkError):
        mvsep.fetch_catalog()


def test_a_rejected_key_is_an_auth_error_that_doesnt_show_the_key(fake):
    fake.routes["/api/app/user"] = [(400, {"success": False, "message": "incorrect credentials"})]
    with pytest.raises(mvsep.AuthError) as error:
        mvsep.account(TOKEN)
    assert TOKEN not in str(error.value) and mvsep.KEY_URL in str(error.value)


def test_account(fake):
    fake.routes["/api/app/user"] = [(200, {"success": True, "data": {"name": "J", "premium_minutes": 120,
                                                                      "premium_enabled": 1}})]
    assert mvsep.account(TOKEN) == mvsep.Account("J", 120, True)
    fake.routes["/api/app/user"] = [(200, {"success": True, "data": {"name": "J"}})]
    with pytest.raises(mvsep.ServiceError):  # can't tell the balance: never guess it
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
    with pytest.raises(mvsep.MaybeCharged):
        mvsep.create(TOKEN, wav, "40", {})
    assert len(fake.requests) == 1


def test_create_refused(fake, wav):
    fake.routes["/api/separation/create"] = [(400, {"success": False, "errors": ["File too large"]})]
    with pytest.raises(mvsep.ServiceError, match="File too large"):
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
    mvsep.download(fake.url("/file.wav"), str(path))
    assert path.read_bytes() == b"x" * 2_500_000
    fake.routes["/gone.wav"] = [(404, b"")]
    with pytest.raises(mvsep.ServiceError):
        mvsep.download(fake.url("/gone.wav"), str(path))


def test_results_are_only_downloaded_from_mvsep():
    assert mvsep._trusted("https://de2.mvsep.com/storage/processed/a.wav")
    assert mvsep._trusted("https://mvsep.com/a.wav")
    assert not mvsep._trusted("http://de2.mvsep.com/a.wav")
    assert not mvsep._trusted("https://evilmvsep.com/a.wav")
    assert not mvsep._trusted("https://mvsep.com.evil.org/a.wav")

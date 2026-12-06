"""Confirming what a build pays MVSEP."""

import time
from decimal import Decimal

import numpy as np
import pytest
import soundfile

from building.plan import PaidJob, Plan
from document.graph import Graph
from separation.mvsep import mvsep, web
from separation.mvsep.models import resolve_outputs, values
from strings import build_text, mvsep_text
from ui import dialogs, export, paid
from ui.paid import PaidDialog
from ui.window import build
from ui.window.window import MainWindow

RICH = mvsep.Account("someone", 500, True)


def plan_with(*jobs) -> Plan:
    return Plan([], [], 44100, paid=list(jobs))


SONG = PaidJob("Song", "BS Roformer", 380.0, 6)
DRUMS = PaidJob("Drums", "Demucs4 HT", 61.0, 1)
RESUMED = PaidJob("Bass", "Demucs4 HT", 30.0, 0, resumed=True)


def checked(qapp, dialog: PaidDialog) -> PaidDialog:
    """Wait for the dialog's account check to come back."""
    deadline = time.monotonic() + 5
    while dialog.task is not None and time.monotonic() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    assert dialog.task is None
    return dialog


def returning(value):
    return lambda: value


def raising(error):
    def check():
        raise error
    return check


@pytest.mark.parametrize("value, text", [
    (Decimal("0.35"), "$0.35"), (Decimal("0.351"), "$0.35"), (Decimal("0.355"), "$0.36"), (Decimal("12"), "$12.00"),
])
def test_dollars_round_to_the_nearest_cent(value, text):
    assert paid.dollars(value) == text


def test_lengths_are_minutes_and_seconds_rounded_up():
    assert paid.length_text(380.0) == "6:20"
    assert paid.length_text(59.2) == "1:00"
    assert paid.length_text(0.1) == "0:01"


def test_the_dialog_lists_each_job_and_what_it_all_costs(qapp):
    dialog = PaidDialog(None, plan_with(SONG, DRUMS, RESUMED), "key", returning(RICH))
    # The cost shows at once: only the account needs checking.
    assert dialog.total.text() == "Total: 7 credits (approximately $0.12)"
    assert dialog.status.text() == mvsep_text.PAID_CHECKING
    assert not dialog.pay_button.isEnabled()
    assert dialog.cancel_button.isDefault()

    checked(qapp, dialog)
    labels = [label.text() for label in dialog.findChildren(type(dialog.total))]
    for text in ("Song", "BS Roformer", "6:20", "6", "Drums", "1:01", "1", "Bass", mvsep_text.PAID_ALREADY_PAID):
        assert text in labels
    assert dialog.status.text() == mvsep_text.PAID_BALANCE.format(credits=500)


def test_pay_and_build_is_enabled_only_after_a_countdown(qapp):
    dialog = checked(qapp, PaidDialog(None, plan_with(SONG), "key", returning(RICH)))
    assert dialog.pay_button.text() == mvsep_text.PAID_BUTTON_WAIT.format(seconds=3)
    assert not dialog.pay_button.isEnabled()
    dialog._tick()
    dialog._tick()
    assert dialog.pay_button.text() == mvsep_text.PAID_BUTTON_WAIT.format(seconds=1)
    assert not dialog.pay_button.isEnabled()
    dialog._tick()
    assert dialog.pay_button.text() == mvsep_text.PAID_BUTTON and dialog.pay_button.isEnabled()
    assert dialog.cancel_button.isDefault() and not dialog.pay_button.isDefault()
    dialog.pay_button.click()
    assert dialog.result() == PaidDialog.Accepted


def test_what_may_turn_out_shorter_is_shown_as_the_most_it_can_cost(qapp):
    aligned = PaidJob("Song aligned", "BS Roformer", 380.0, 6, exact=False)
    dialog = checked(qapp, PaidDialog(None, plan_with(aligned, DRUMS), "key", returning(RICH)))
    labels = [label.text() for label in dialog.findChildren(type(dialog.total))]
    assert "up to 6:20" in labels and "up to 6" in labels and "1:01" in labels
    assert dialog.total.text() == "Total: up to 7 credits (approximately $0.12)"
    assert dialog.note.text() == mvsep_text.PAID_AT_MOST_NOTE

    dialog = checked(qapp, PaidDialog(None, plan_with(SONG, DRUMS), "key", returning(RICH)))
    assert dialog.total.text() == "Total: 7 credits (approximately $0.12)" and dialog.note is None


def test_one_credit_is_singular(qapp):
    dialog = PaidDialog(None, plan_with(PaidJob("Song", "M", 10.0, 1)), "key", returning(RICH))
    assert dialog.total.text() == "Total: 1 credit (approximately $0.02)"
    checked(qapp, dialog)


@pytest.mark.parametrize("check, text, retry", [
    (raising(web.AuthError("no")), mvsep_text.MVSEP_BAD_KEY.format(url=web.KEY_URL), False),
    (raising(web.NetworkError(mvsep_text.MVSEP_UNREACHABLE)), mvsep_text.MVSEP_UNREACHABLE, True),
    (returning(mvsep.Account("", 500, False)), mvsep_text.PAID_PREMIUM_OFF, True),
    (returning(mvsep.Account("", 6, True)), mvsep_text.PAID_NOT_ENOUGH.format(credits=6), True),
])
def test_the_build_cant_be_paid_for_unless_the_account_checks_out(qapp, check, text, retry):
    dialog = checked(qapp, PaidDialog(None, plan_with(SONG, DRUMS), "key", check))
    assert dialog.status.text() == text
    assert dialog.retry_button.isVisibleTo(dialog) == retry
    assert not dialog.pay_button.isEnabled()
    dialog._tick()
    dialog._tick()
    dialog._tick()
    assert not dialog.pay_button.isEnabled()


def test_trying_again_checks_again(qapp):
    results = [raising(web.NetworkError(mvsep_text.MVSEP_UNREACHABLE)), returning(RICH)]
    dialog = checked(qapp, PaidDialog(None, plan_with(SONG), "key", lambda: results.pop(0)()))
    assert dialog.status.text() == mvsep_text.MVSEP_UNREACHABLE
    dialog.retry_button.click()
    checked(qapp, dialog)
    assert dialog.status.text() == mvsep_text.PAID_BALANCE.format(credits=500)
    assert not dialog.retry_button.isVisibleTo(dialog)


# --- In the window ---

def separable(w: MainWindow, tmp_path, models) -> None:
    """Put Input → MVSEP (BS Roformer) → Output on the canvas."""
    path = tmp_path / "song.wav"
    soundfile.write(path, np.zeros((4410, 2), dtype=np.float32), 44100, subtype="FLOAT")
    g = Graph()
    source = g.add_node("input", 0, 0)
    g.set_value(source.id, "file", str(path))
    separate = g.add_node("mvsep", 200, 0)
    model = models.model("40")
    for name, value in {"model": model.id, "model_name": model.name, **values(model, {})}.items():
        g.set_value(separate.id, name, value)
    g.set_outputs(separate.id, resolve_outputs(model, {}))
    g.connect(source.id, 0, separate.id, 0)
    out = g.add_node("output", 400, 0)
    g.set_value(out.id, "name", "Vocals")
    g.connect(separate.id, 0, out.id, 0)
    w.view.set_graph(g, w.view.view_state())


@pytest.fixture
def win(qapp, monkeypatch, tmp_path):
    w = MainWindow()
    monkeypatch.setattr(dialogs, "choose_build", lambda parent, graph, name, start, chosen: export.BuildChoice(
        {n.id: True for n in graph.nodes.values() if n.type_key == "output"}, str(tmp_path), chosen))
    yield w
    w._saved = None
    w.is_modified = lambda: False
    w.close()


def test_a_build_that_costs_credits_is_confirmed_first(win, tmp_path, models, monkeypatch, memory_keyring):
    from separation.mvsep import credentials
    credentials.set_key("k" * 32)
    asked, started = [], []
    monkeypatch.setattr(paid, "confirm", lambda parent, plan, token: asked.append((plan.credits, token)) or False)
    monkeypatch.setattr(build, "ProgressDialog", lambda *args: started.append(args))
    separable(win, tmp_path, models)
    win.build()
    assert asked == [(1, "k" * 32)]
    assert started == []  # cancelled: nothing built, nothing paid

    monkeypatch.setattr(paid, "confirm", lambda parent, plan, token: True)

    class Dialog:
        def __init__(self, *args) -> None:
            started.append(args)

        def exec(self) -> int:
            return 0

    monkeypatch.setattr(build, "ProgressDialog", Dialog)
    win.build()
    assert len(started) == 1 and started[0][-1] == "k" * 32


def test_a_build_without_an_api_key_says_where_to_enter_it(win, tmp_path, models, monkeypatch):
    shown = []
    monkeypatch.setattr(dialogs, "show_error", lambda parent, text: shown.append(text))
    separable(win, tmp_path, models)
    win.build()
    assert build_text.SEPARATE_NO_KEY in shown[0]

import os

import numpy as np
import pytest
import soundfile
from PySide6.QtCore import QTimer

import theme
from building import build
from document.graph import Graph
from dsp import audio, formats
from strings import build_text, progress_text
from ui import progress
from ui.clip_dialog import ClipDialog, turn_down_default
from ui.progress import ProgressDialog
from ui.window.window import MainWindow
from ui_helpers import buildable


def run_dialog(qapp, dialog: ProgressDialog) -> None:
    dialog.thread.start()
    dialog.thread.wait()
    qapp.processEvents()  # deliver the thread's queued signals


def test_progress_window_shows_steps_log_and_done(qapp, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    w = MainWindow()
    buildable(w, tmp_path)
    plan = build.make_plan(w.view.scene().graph)
    dialog = ProgressDialog(w, plan, str(out), "Building Untitled")
    assert dialog.count.text() == progress_text.STEP_COUNT.format(done=0, total=4) and dialog.close_button.isHidden()
    dialog._activity(progress_text.ACTIVITY_READING)
    assert dialog.count.text() == progress_text.STEP_COUNT_ACTIVITY.format(done=0, total=4,
                                                                     activity=progress_text.ACTIVITY_READING)

    run_dialog(qapp, dialog)
    assert dialog.succeeded and dialog.step.text() == progress_text.DONE
    assert dialog.count.text() == progress_text.STEP_COUNT.format(done=4, total=4)
    assert dialog.log.toPlainText().splitlines() == [
        "Loading song.wav", "Preparing Vocals.flac", "Checking levels", "Writing Vocals.flac",
        f"Done. Wrote 1 file to {out}."]
    block = dialog.log.document().lastBlock().begin()
    done = block.fragment()
    block += 1
    rest = block.fragment()
    assert done.text() == progress_text.LOG_DONE
    assert done.charFormat().foreground().color().name() == progress.DONE_COLOR
    assert rest.text() == f" Wrote 1 file to {out}." and rest.charFormat().foreground().color() == theme.TEXT
    assert not dialog.open_button.isHidden() and not dialog.close_button.isHidden()
    assert dialog.cancel_button.isHidden()
    assert os.listdir(out) == ["Vocals.flac"]
    w._saved = None
    w.is_modified = lambda: False
    w.close()


def test_progress_window_cancel(qapp, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    w = MainWindow()
    buildable(w, tmp_path)
    dialog = ProgressDialog(w, build.make_plan(w.view.scene().graph), str(out), "Building")
    dialog.reject()  # Esc before it starts running: cancels rather than closing
    assert dialog.thread.cancel_requested.is_set()
    run_dialog(qapp, dialog)
    assert not dialog.succeeded and dialog.step.text() == "Cancelled"
    assert dialog.open_button.isHidden() and os.listdir(out) == []
    w._saved = None
    w.is_modified = lambda: False
    w.close()


@pytest.mark.parametrize("peak, suggested", [(2.96, 3.0), (3.0, 3.0), (3.0000000001, 3.0), (0.01, 1.0)])
def test_the_suggested_turn_down_is_the_whole_db_that_stops_the_clipping(peak, suggested):
    assert turn_down_default(peak) == suggested


@pytest.mark.parametrize("press, answer", [("turn_down_button", 3.0), ("let_clip_button", 0.0),
                                            ("cancel_button", None)])
def test_the_clipping_prompt_answers(qapp, press, answer):
    dialog = ClipDialog(None, [("Quiet.wav", 0.4), ("Loud.wav", 2.96)], floating=False)
    assert dialog.gain.value() == 3.0
    assert dialog.result_label.text() == build_text.CLIP_RESULT.format(db="−0.04")
    QTimer.singleShot(0, getattr(dialog, press).click)
    assert dialog.chosen() == answer


def test_the_clipping_prompt_warns_while_the_turn_down_isnt_enough(qapp):
    dialog = ClipDialog(None, [("Loud.wav", 2.96)], floating=True)
    dialog.gain.setValue(1.0)
    assert dialog.result_label.text() == build_text.CLIP_RESULT.format(db="+1.96")
    dialog.gain.setValue(0.0)
    assert not dialog.turn_down_button.isEnabled()
    assert dialog.let_clip_button.text() == build_text.CLIP_KEEP


def test_the_clipping_prompt_opens_on_turn_down_with_nothing_selected(qapp):
    dialog = ClipDialog(None, [("Loud.flac", 7.11)], floating=False)
    dialog.show()
    qapp.processEvents()
    assert dialog.focusWidget() is dialog.turn_down_button
    assert not dialog.gain.lineEdit().hasSelectedText()
    dialog.close()


def loud_plan(tmp_path):
    path = tmp_path / "loud.wav"
    soundfile.write(path, np.full((100, 2), 2.0, dtype=np.float32), 44100, subtype="FLOAT")
    g = Graph()
    source = g.add_node("input", 0, 0)
    g.set_value(source.id, "file", str(path))
    out = g.add_node("output", 300, 0)
    g.set_value(out.id, "name", "Loud")
    g.connect(source.id, 0, out.id, 0)
    return build.make_plan(g, export=formats.Export(formats.WAV, {"wav_depth": formats.DEPTH_24}))


def run_until_done(qapp, dialog: ProgressDialog) -> None:
    dialog.thread.start()
    while dialog.running():
        qapp.processEvents()  # the build waits on the main thread's answer to the clipping prompt
    qapp.processEvents()


@pytest.mark.parametrize("answer", [6.0, None])
def test_the_progress_window_asks_about_clipping_before_writing(qapp, tmp_path, monkeypatch, answer):
    out = tmp_path / "out"
    out.mkdir()
    asked = []
    monkeypatch.setattr(progress, "ask_about_clipping",
                        lambda parent, peaks, floating: asked.append((peaks, floating)) or answer)
    dialog = ProgressDialog(None, loud_plan(tmp_path), str(out), "Building Untitled")
    run_until_done(qapp, dialog)
    assert [([(name, round(peak, 2)) for name, peak in peaks], floating) for peaks, floating in asked] == [
        ([("Loud.wav", 6.02)], False)]
    if answer is None:
        assert not dialog.succeeded and dialog.step.text() == progress_text.CANCELLED and os.listdir(out) == []
    else:
        assert dialog.succeeded and audio.peak_dbfs(soundfile.read(out / "Loud.wav")[0]) < 0

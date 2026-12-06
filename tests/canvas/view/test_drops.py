from pathlib import Path

from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDropEvent

from canvas.scene.inputs import INPUT_SPACING
from canvas.view.view import EditorView
from canvas_helpers import add_node, drag, stems_and_mix
from document.graph import Graph
from document.project import ViewState
from ui.audio_files import audio_files


def touch(folder, *names) -> list[str]:
    for name in names:
        (folder / name).write_bytes(b"")
    return [str(folder / name) for name in names]


def test_audio_files_expand_folders_one_level_in_natural_order(tmp_path):
    stems = tmp_path / "stems"
    (stems / "old takes").mkdir(parents=True)
    touch(stems, "10 Vox.wav", "2 Bass.FLAC", "notes.txt", "1 Kick.mp3")
    touch(stems / "old takes", "Vox take 1.wav")
    (loose,) = touch(tmp_path, "Song.wav")
    found = audio_files([str(stems), loose, loose, str(tmp_path / "missing.wav")])
    assert [Path(path).name for path in found] == ["1 Kick.mp3", "2 Bass.FLAC", "10 Vox.wav", "Song.wav"]


def test_add_inputs_makes_a_selected_column_in_one_undo_step(view, tmp_path):
    paths = touch(tmp_path, "a.wav", "b.wav", "c.wav")
    add_node(view, "output", 480, 0)
    scene = view.scene()
    scene.add_inputs(paths, QPointF(5, 10))
    inputs = sorted((n for n in scene.graph.nodes.values() if n.type_key == "input"), key=lambda n: n.y)
    assert [n.values for n in inputs] == [{"file": path} for path in paths]  # names left blank
    assert {(n.x, n.y) for n in inputs} == {(0, 0), (0, INPUT_SPACING), (0, 2 * INPUT_SPACING)}
    assert {item.node.id for item in scene.selectedItems()} == {n.id for n in inputs}
    bottom = scene.node_items[inputs[0].id].sceneBoundingRect().bottom()
    assert bottom < scene.node_items[inputs[1].id].sceneBoundingRect().top()  # they don't overlap
    scene.undo()
    assert [n.type_key for n in scene.graph.nodes.values()] == ["output"]


def drop(view: EditorView, paths: list[str], at: QPointF) -> None:
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(path) for path in paths])
    point = QPointF(view.mapFromScene(at))
    view.dropEvent(QDropEvent(point, Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier))


def test_a_drop_reports_its_files_place_and_the_input_a_single_file_landed_on(view, tmp_path):
    graph = Graph()
    song = graph.add_node("input", 0, 0)
    view.set_graph(graph, ViewState())
    dropped = []
    view.files_dropped.connect(lambda *args: dropped.append(args))
    one = touch(tmp_path, "b.wav")
    two = touch(tmp_path, "c.wav", "a.wav")
    on_song = QPointF(30, 30)
    drop(view, one, on_song)
    drop(view, two, on_song)  # several files: added, not put in the Input
    drop(view, [str(tmp_path)], on_song)  # a folder, even with one file in it
    drop(view, one, QPointF(480, 240))
    assert [([Path(p) for p in paths], target) for paths, _, target in dropped] == [
        ([Path(one[0])], song.id), ([Path(p) for p in sorted(two)], None), ([tmp_path], None), ([Path(one[0])], None)]
    assert abs(dropped[-1][1].x() - 480) <= 1 and abs(dropped[-1][1].y() - 240) <= 1


def test_set_input_file_shows_the_new_file(view, tmp_path):
    graph = Graph()
    song = graph.add_node("input", 0, 0)
    view.set_graph(graph, ViewState())
    (path,) = touch(tmp_path, "Song.wav")
    view.scene().set_input_file(song.id, path)
    assert graph.nodes[song.id].values["file"] == path
    assert view.scene().node_items[song.id].file_button.text() == "Song.wav"


def drag_wire(view: EditorView, start, end) -> None:
    """Drag a wire from one port to another with the mouse."""
    drag(view, start.scenePos(), end.scenePos())


def test_dragging_one_of_several_selected_outputs_wires_them_all_into_a_mix(view):
    graph, scene, stems, mix, _ = stems_and_mix(view, 3, wired=(2,))  # already in: skipped
    for stem in stems:
        scene.node_items[stem.id].setSelected(True)
    scene.node_items[mix.id].setSelected(True)  # selected, but can't feed itself
    mix_item = scene.node_items[mix.id]
    drag_wire(view, scene.node_items[stems[1].id].outputs[0], mix_item.inputs[-1])
    assert [c.src for c in graph.sources(mix.id)] == [stems[2].id, stems[0].id, stems[1].id]  # top to bottom
    assert len(mix_item.inputs) == 4
    scene.undo()
    assert [c.src for c in graph.sources(mix.id)] == [stems[2].id]  # one undo step


def test_several_outputs_dropped_on_an_ordinary_input_connect_nothing(view):
    graph, scene, stems, _, out = stems_and_mix(view, 2)
    for stem in stems:
        scene.node_items[stem.id].setSelected(True)
    drag_wire(view, scene.node_items[stems[0].id].outputs[0], scene.node_items[out.id].inputs[0])
    assert not graph.connections


def test_an_unselected_output_drags_just_itself(view):
    graph, scene, stems, mix, _ = stems_and_mix(view, 2)
    scene.node_items[stems[0].id].setSelected(True)
    drag_wire(view, scene.node_items[stems[1].id].outputs[0], scene.node_items[mix.id].inputs[0])
    assert [c.src for c in graph.sources(mix.id)] == [stems[1].id]

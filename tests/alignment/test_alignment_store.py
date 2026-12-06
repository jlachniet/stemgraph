import json

import pytest

from alignment.alignments import Alignment, AlignmentStore
from store_helpers import KEY_A, KEY_B, KEY_C


def test_alignments_are_kept_in_their_file(tmp_path):
    path = str(tmp_path / "data" / "alignments.json")
    store = AlignmentStore(path)
    store.use(KEY_A, Alignment(1.00025, -12.5, -1, False))
    store.save()
    assert AlignmentStore(path).get(KEY_A) == Alignment(1.00025, -12.5, -1, False)
    assert AlignmentStore(path).get(KEY_B) is None


def test_saving_alignments_merges_with_what_another_window_saved(tmp_path):
    path = str(tmp_path / "alignments.json")
    first, second = AlignmentStore(path), AlignmentStore(path)
    first.use(KEY_A, Alignment(1.0, 5, 1))
    second.use(KEY_B, Alignment(1.0, 6, 1))
    first.save()
    second.save()
    reread = AlignmentStore(path)
    assert reread.get(KEY_A) == Alignment(1.0, 5, 1) and reread.get(KEY_B) == Alignment(1.0, 6, 1)


def test_only_the_alignments_used_most_recently_are_kept(tmp_path, monkeypatch):
    path = str(tmp_path / "alignments.json")
    store = AlignmentStore(path, limit=2)
    for when, key in enumerate((KEY_A, KEY_B, KEY_C)):
        monkeypatch.setattr("time.time", lambda when=when: 1000.0 + when)
        store.use(key, Alignment(1.0, when, 1))
    store.save()
    reread = AlignmentStore(path)
    assert reread.get(KEY_A) is None and reread.get(KEY_B) and reread.get(KEY_C)


@pytest.mark.parametrize("text", ["not json", "[]", json.dumps({KEY_A: {"speed": 1}}),
                                  json.dumps({"short": {"speed": 1, "lag": 0, "sign": 1, "sure": True, "used": 1}})])
def test_a_damaged_alignments_file_holds_nothing(tmp_path, text):
    path = tmp_path / "alignments.json"
    path.write_text(text)
    store = AlignmentStore(str(path))
    assert store.get(KEY_A) is None
    store.use(KEY_B, Alignment(1.0, 6, 1))
    store.save()
    assert AlignmentStore(str(path)).get(KEY_B) == Alignment(1.0, 6, 1)

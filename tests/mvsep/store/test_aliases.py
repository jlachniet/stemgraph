import os

from mvsep.store.aliases import ALIASES
from mvsep.store.store import ResultStore
from store_helpers import KEY_A, KEY_B, KEY_C, download

KEY_D = "d" * 64


def test_a_key_leads_to_the_one_it_is_an_alias_of(tmp_path):
    store = ResultStore(str(tmp_path / "store"))
    assert store.aliased(KEY_B) is None and store.resolve(KEY_B) == KEY_B
    store.alias(KEY_B, KEY_A)
    assert store.aliased(KEY_B) == KEY_A and store.resolve(KEY_B) == KEY_A
    assert store.resolve(KEY_A) == KEY_A


def test_a_damaged_alias_is_ignored(tmp_path):
    store = ResultStore(str(tmp_path / "store"))
    os.makedirs(os.path.join(store.folder, ALIASES))
    for key, text in ((KEY_A, "not json"), (KEY_B, '{"key": "short"}'), (KEY_C, '["list"]'),
                      (KEY_D, '{"key": "' + KEY_D + '"}')):
        with open(os.path.join(store.folder, ALIASES, f"{key}.json"), "w", encoding="utf-8") as file:
            file.write(text)
        assert store.resolve(key) == key


def test_a_store_without_aliases_reads_as_before(tmp_path):
    """As 0.1.0 left it: results, pending jobs and evicted results are found by their own keys."""
    store = ResultStore(str(tmp_path / "store"))
    download(store, KEY_A, {"vocals": "Vocals"})
    store.set_pending(KEY_B, "job-2")
    assert not os.path.exists(os.path.join(store.folder, ALIASES))
    assert store.get(store.resolve(KEY_A)).key == KEY_A
    assert store.pending(store.resolve(KEY_B)) == "job-2"
    assert sorted(os.listdir(store.folder)) == [KEY_A, "pending"]  # looking leaves nothing behind


def test_tidying_deletes_only_old_aliases_that_lead_nowhere(tmp_path):
    store = ResultStore(str(tmp_path / "store"))
    download(store, KEY_A, {"vocals": "Vocals"})
    store.set_pending(KEY_B, "job-2")
    store.alias("1" * 64, KEY_A)  # to a result
    store.alias("2" * 64, KEY_B)  # to a pending job
    store.alias("3" * 64, KEY_C)  # to nothing: its job failed
    store.alias("4" * 64, KEY_D)  # to nothing yet, but recent: its job may be uploading in another window
    for key in "123":
        path = os.path.join(store.folder, ALIASES, f"{key * 64}.json")
        os.utime(path, (1000, 1000))
    store.tidy()
    assert [store.aliased(key * 64) for key in "1234"] == [KEY_A, KEY_B, None, KEY_D]

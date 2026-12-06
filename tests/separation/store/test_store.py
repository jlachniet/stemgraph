import os
import shutil

import numpy as np
import pytest

from separation.store.eviction import GB
from separation.store.store import MANIFEST, SeparationStore
from store_helpers import KEY_A, KEY_B, KEY_C, RATE, download, float_wav, network_like, separation


class Trash:
    """Stands in for the Recycle Bin: moves folders into its own."""

    def __init__(self, folder, refuse: set[str] = frozenset()) -> None:
        self.folder = str(folder)
        self.refuse = refuse
        self.moved: list[str] = []
        os.makedirs(self.folder, exist_ok=True)

    def __call__(self, path: str, size: int) -> bool:
        name = os.path.basename(path)
        if name in self.refuse:
            return False
        shutil.move(path, os.path.join(self.folder, name))
        self.moved.append(name)
        return True

    def restore(self, name: str, store: SeparationStore) -> None:
        shutil.move(os.path.join(self.folder, name), os.path.join(store.folder, name))


def test_a_download_is_kept_as_flac_with_its_gains(tmp_path):
    store = SeparationStore(str(tmp_path / "store"))
    made = download(store, KEY_A, {"vocals": "Vocals", "instrum": "Instrumental"}, peak=4.0)
    assert sorted(os.listdir(os.path.join(store.folder, KEY_A))) == ["instrum.flac", MANIFEST, "vocals.flac"]
    found = SeparationStore(store.folder).get(KEY_A)
    assert found == made and set(found.gains) == {"vocals", "instrum"}
    samples, rate = store.read(KEY_A, "vocals")
    assert rate == RATE and np.isclose(np.max(np.abs(samples)), 4.0, rtol=1e-6)
    assert KEY_A in store.protected  # made since stemgraph started
    with pytest.raises(KeyError):
        store.read(KEY_B, "vocals")


def test_a_separation_missing_a_stem_is_not_found(tmp_path):
    store = SeparationStore(str(tmp_path / "store"))
    download(store, KEY_A, {"vocals": "Vocals"})
    os.remove(store.path(KEY_A, "vocals"))
    assert store.get(KEY_A) is None


def test_pending_jobs_are_remembered(tmp_path):
    store = SeparationStore(str(tmp_path / "store"))
    assert store.pending(KEY_A) is None
    store.set_pending(KEY_A, "job-1")
    assert SeparationStore(store.folder).pending(KEY_A) == "job-1"
    store.clear_pending(KEY_A)
    assert store.pending(KEY_A) is None


def test_credits_are_recorded_and_counted(tmp_path):
    store = SeparationStore(str(tmp_path / "store"))
    download(store, KEY_A, {"vocals": "Vocals"})
    download(store, KEY_B, {"vocals": "Vocals"})
    store.set_credits(KEY_A, 25)
    assert store.get(KEY_A).credits == 25
    usage = store.usage()
    assert usage.count == 2 and usage.credits == 25 and usage.size > 0


def filled(tmp_path, limit: int, trash=None) -> SeparationStore:
    """A store holding A, B and C, used in that order (A longest ago), none since stemgraph started."""
    store = SeparationStore(str(tmp_path / "store"), trash, limit)
    for when, key in enumerate((KEY_A, KEY_B, KEY_C)):
        download(store, key, {"vocals": "Vocals"}, frames=20000)
        os.utime(os.path.join(store.folder, key), (1000 + when, 1000 + when))
    store.protected.clear()
    return store


def test_past_its_limit_the_store_moves_what_was_used_longest_ago_to_the_recycle_bin(tmp_path):
    trash = Trash(tmp_path / "bin")
    store = filled(tmp_path, 0, trash)
    size = store.usage().size
    store.limit = size - 1  # one has to go
    assert store.would_evict(store.limit).count == 1
    evicted = store.enforce()
    assert evicted.count == 1 and evicted.failed == 0 and trash.moved == [KEY_A]
    assert store.get(KEY_A) is None and store.get(KEY_B) and store.get(KEY_C)
    record = store.evicted(KEY_A)
    assert record["job"] == "job-1" and record["made"] == "2026-12-04 12:00:00"


def test_separations_used_since_stemgraph_started_stay(tmp_path):
    trash = Trash(tmp_path / "bin")
    store = filled(tmp_path, 1, trash)
    store.touch(KEY_A)
    store.enforce()
    assert trash.moved == [KEY_B, KEY_C] and store.get(KEY_A)


def test_without_a_limit_nothing_is_moved(tmp_path):
    trash = Trash(tmp_path / "bin")
    store = filled(tmp_path, 0, trash)
    assert store.enforce().count == 0 and store.would_evict(0).count == 0 and trash.moved == []


def test_a_separation_the_recycle_bin_wont_take_stays(tmp_path):
    trash = Trash(tmp_path / "bin", refuse={KEY_A})
    store = filled(tmp_path, 1, trash)
    evicted = store.enforce()
    assert evicted.failed == 1 and evicted.count == 2 and store.get(KEY_A)
    assert store.evicted(KEY_A) is None


def test_a_separation_restored_from_the_recycle_bin_is_found_again(tmp_path):
    trash = Trash(tmp_path / "bin")
    store = filled(tmp_path, 1, trash)
    store.enforce()
    trash.restore(KEY_A, store)
    assert store.get(KEY_A) is not None


def test_downloading_an_evicted_separation_again_forgets_that_it_was_evicted(tmp_path):
    trash = Trash(tmp_path / "bin")
    store = filled(tmp_path, 1, trash)
    store.enforce()
    store.forget_job(KEY_B)
    assert store.evicted(KEY_B)["job"] == ""  # MVSEP no longer has it
    download(store, KEY_A, {"vocals": "Vocals"})
    assert store.evicted(KEY_A) is None and store.evicted(KEY_B) is not None


def test_clearing_moves_everything_to_the_recycle_bin(tmp_path):
    trash = Trash(tmp_path / "bin")
    store = filled(tmp_path, 0, trash)
    store.touch(KEY_A)
    evicted = store.clear()
    assert evicted.count == 3 and sorted(trash.moved) == [KEY_A, KEY_B, KEY_C] and store.usage().count == 0


def test_without_a_recycle_bin_nothing_is_ever_moved(tmp_path):
    store = filled(tmp_path, 1)
    assert store.enforce().count == 0 and store.clear().count == 0 and store.usage().count == 3


def test_a_drive_running_out_of_space_is_reported(tmp_path, monkeypatch):
    store = filled(tmp_path, 0)
    usage = shutil._ntuple_diskusage(total=100 * GB, used=97 * GB, free=3 * GB)
    monkeypatch.setattr(shutil, "disk_usage", lambda path: usage)
    assert store.low_disk() == (3 * GB, store.usage().size)
    roomy = shutil._ntuple_diskusage(total=100 * GB, used=50 * GB, free=50 * GB)
    monkeypatch.setattr(shutil, "disk_usage", lambda path: roomy)
    assert store.low_disk() is None
    small = shutil._ntuple_diskusage(total=40 * GB, used=37 * GB, free=3 * GB)  # 5% of it is 2 GB
    monkeypatch.setattr(shutil, "disk_usage", lambda path: small)
    assert store.low_disk() is None


def test_replacing_a_separation_keeps_the_old_one_until_the_new_one_is_in_place(tmp_path, monkeypatch):
    store = SeparationStore(str(tmp_path / "store"))
    download(store, KEY_A, {"vocals": "Vocals"}, peak=0.5)
    folder = store.begin(KEY_A)
    float_wav(os.path.join(folder, "vocals.wav"), network_like(0.9))
    real_replace = os.replace

    def crash(source, target):
        if target == os.path.join(store.folder, KEY_A) and source == folder:
            raise OSError("crash")  # the old one has moved aside; the new one never arrives
        real_replace(source, target)

    monkeypatch.setattr(os, "replace", crash)
    with pytest.raises(OSError):
        store.finish_download(folder, separation(KEY_A, {"vocals": "Vocals"}))
    monkeypatch.setattr(os, "replace", real_replace)
    assert store.get(KEY_A) is None
    for name in os.listdir(store.folder):  # as if it happened long ago
        os.utime(os.path.join(store.folder, name), (1000, 1000))
    store.tidy()
    assert np.isclose(np.max(np.abs(store.read(KEY_A, "vocals")[0])), 0.5, rtol=1e-6)  # the old one, put back
    assert sorted(os.listdir(store.folder)) == [KEY_A]  # the unfinished new one is gone


def test_tidying_deletes_old_unfinished_downloads_only(tmp_path):
    store = SeparationStore(str(tmp_path / "store"))
    download(store, KEY_A, {"vocals": "Vocals"})
    old, recent = store.begin(KEY_B), store.begin(KEY_C)
    os.utime(old, (1000, 1000))
    os.utime(os.path.join(store.folder, KEY_A), (1000, 1000))  # a separation, however old, stays
    store.tidy()
    assert not os.path.exists(old) and os.path.exists(recent) and store.get(KEY_A)


def test_upkeep_tidies_and_keeps_within_the_limit(tmp_path):
    trash = Trash(tmp_path / "bin")
    store = filled(tmp_path, 1, trash)
    leftover = store.begin(KEY_A)
    os.utime(leftover, (1000, 1000))
    evicted = store.upkeep()
    assert evicted.count == 3 and not os.path.exists(leftover)

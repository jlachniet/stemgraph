import io
import json
import os
import shutil

import numpy as np
import pytest
import soundfile

import separations
from alignments import Alignment, AlignmentStore
from separations import (
    FULL_SCALE,
    GB,
    LARGEST,
    MANIFEST,
    Separation,
    SeparationStore,
    decode,
    encode,
)

KEY_A, KEY_B, KEY_C = "a" * 64, "b" * 64, "c" * 64
RATE = 44100


def network_like(peak: float, channels: int = 2, frames: int = 20000, seed: int = 0) -> np.ndarray:
    """Float32 audio with a full mantissa, as a separation model returns, peaking at `peak`."""
    rng = np.random.default_rng(seed)
    x = np.cumsum(rng.standard_normal((frames, channels)), axis=0)
    x = np.sin(x / 7) + rng.standard_normal((frames, channels)) * 1e-4
    return (x / np.max(np.abs(x)) * peak).astype(np.float32)


def float_wav(path, samples: np.ndarray) -> str:
    soundfile.write(str(path), samples, RATE, subtype="FLOAT")
    return str(path)


# --- Stems ---


@pytest.mark.parametrize("peak", [1e-3, 0.7, 1.0, 37.5])
@pytest.mark.parametrize("channels", [1, 2])
def test_stems_round_trip_within_half_a_24_bit_step_of_their_peak(tmp_path, peak, channels):
    y = network_like(peak, channels)
    gain, bad = encode(float_wav(tmp_path / "in.wav", y), str(tmp_path / "out.flac"))
    assert not bad
    assert soundfile.info(str(tmp_path / "out.flac")).subtype == "PCM_24"
    back, rate = decode(str(tmp_path / "out.flac"), gain)
    assert rate == RATE and back.shape == (len(y), channels) and back.dtype == np.float64
    step = gain / FULL_SCALE
    assert np.max(np.abs(back - y.astype(np.float64))) <= step / 2 * (1 + 1e-9)
    assert np.isclose(np.max(np.abs(back)), peak, rtol=1e-6)  # the loudest sample is the largest 24-bit value


def test_decoding_always_gives_the_same_samples_and_encoding_them_again_changes_nothing(tmp_path):
    y = network_like(2.3)
    gain, _ = encode(float_wav(tmp_path / "in.wav", y), str(tmp_path / "a.flac"))
    first, _ = decode(str(tmp_path / "a.flac"), gain)
    assert np.array_equal(first, decode(str(tmp_path / "a.flac"), gain)[0])
    again, _ = encode(float_wav(tmp_path / "again.wav", first.astype(np.float32)), str(tmp_path / "b.flac"))
    second, _ = decode(str(tmp_path / "b.flac"), again)
    assert np.max(np.abs(second - first)) <= again / FULL_SCALE  # within a step


def test_silence_and_samples_that_are_not_numbers(tmp_path):
    gain, bad = encode(float_wav(tmp_path / "silent.wav", np.zeros((100, 2), np.float32)), str(tmp_path / "s.flac"))
    assert gain == 1.0 and not bad
    assert np.array_equal(decode(str(tmp_path / "s.flac"), gain)[0], np.zeros((100, 2)))
    y = network_like(0.5, frames=100)
    y[10, 0], y[20, 1], y[30, 0] = np.nan, np.inf, -np.inf
    gain, bad = encode(float_wav(tmp_path / "bad.wav", y), str(tmp_path / "b.flac"))
    back, _ = decode(str(tmp_path / "b.flac"), gain)
    assert bad and back[10, 0] == back[20, 1] == back[30, 0] == 0
    assert np.isclose(np.max(np.abs(back)), np.max(np.abs(np.nan_to_num(y, posinf=0, neginf=0))), rtol=1e-6)


def test_the_largest_sample_is_the_largest_24_bit_value(tmp_path):
    y = network_like(5.0)
    encode(float_wav(tmp_path / "in.wav", y), str(tmp_path / "out.flac"))
    raw, _ = soundfile.read(str(tmp_path / "out.flac"), dtype="int32")
    assert np.max(np.abs(raw >> 8)) == LARGEST


def test_compression_level_5_is_libflacs_default(tmp_path):
    """libsndfile turns compression_level × 8 into FLAC's level; its default is level 5."""
    y = (network_like(1.0) * 1e6).astype(np.int32) << 8

    def flac(**options) -> bytes:
        out = io.BytesIO()
        soundfile.write(out, y, RATE, format="FLAC", subtype="PCM_24", **options)
        return out.getvalue()

    assert flac(compression_level=separations.FLAC_LEVEL / 8) == flac()


# --- The store ---


def separation(key: str, outputs: dict[str, str], job: str = "job-1") -> Separation:
    return Separation(key, "40", "BS Roformer", {"add_opt1": "81"}, job, "2026-12-04 12:00:00", outputs)


def download(store: SeparationStore, key: str, outputs: dict[str, str], peak: float = 0.5,
             frames: int = 1000) -> Separation:
    """A separation downloaded into the store, as remote._download does."""
    folder = store.begin(key)
    for n, output in enumerate(outputs):
        float_wav(os.path.join(folder, f"{output}.wav"), network_like(peak, frames=frames, seed=n))
    made, bad = store.finish_download(folder, separation(key, outputs))
    assert not bad
    return made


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


def test_a_separation_kept_as_wavs_becomes_flac_keeping_when_it_was_used(tmp_path):
    store = SeparationStore(str(tmp_path / "store"))
    folder = os.path.join(store.folder, KEY_A)
    os.makedirs(folder)
    y = network_like(1.5)
    float_wav(os.path.join(folder, "vocals.wav"), y)
    old = separation(KEY_A, {"vocals": "Vocals"}).to_json()
    del old["gains"]
    with open(os.path.join(folder, MANIFEST), "w", encoding="utf-8") as file:
        json.dump(old, file)
    os.utime(folder, (1000, 1000))
    found = store.get(KEY_A)
    assert found and found.gains and sorted(os.listdir(folder)) == [MANIFEST, "vocals.flac"]
    assert os.path.getmtime(folder) == 1000 and KEY_A not in store.protected
    assert np.max(np.abs(store.read(KEY_A, "vocals")[0] - y)) <= found.gains["vocals"] / FULL_SCALE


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


def test_upkeep_converts_tidies_and_keeps_within_the_limit(tmp_path):
    trash = Trash(tmp_path / "bin")
    store = filled(tmp_path, 1, trash)
    leftover = store.begin(KEY_A)
    os.utime(leftover, (1000, 1000))
    evicted = store.upkeep()
    assert evicted.count == 3 and not os.path.exists(leftover)


# --- Alignments ---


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


@pytest.mark.parametrize("data", [
    {"entries": {KEY_A: {"speed": 0, "lag": 0, "sign": 1, "sure": True}}},
    {"entries": {KEY_A: {"speed": 1, "lag": float("nan"), "sign": 1, "sure": True}}},
    {"entries": {KEY_A: {"speed": 1, "lag": 0, "sign": 2, "sure": True}}},
    {"entries": {KEY_A: {"speed": 1, "lag": 0, "sign": True, "sure": True}}},
    {"entries": {KEY_A: {"speed": 1, "lag": "0", "sign": 1, "sure": True}}},
    {"entries": {KEY_A: {"speed": 1, "lag": 0, "sign": 1}}},
    {"entries": {"short": {"speed": 1, "lag": 0, "sign": 1, "sure": True}}},
    {"entries": []},
    [],
])
def test_invalid_alignments_from_a_project_file_are_left_out(data):
    store = AlignmentStore()
    store.add_from_project(data)
    assert store.get(KEY_A) is None and store.get("short") is None

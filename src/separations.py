"""Separation results from MVSEP, kept on this computer so that nothing paid for is ever separated twice. No Qt.

A separation is found by its key: a hash of everything that decides its result (see build.separation_key). The
store is a folder in stemgraph's data folder that holds every separation made on this computer, whichever project
made it: <key>/manifest.json and one <key>/<output>.flac per stem. It also holds:

- a record of each job started on MVSEP and not yet downloaded (pending/<key>.json), so that a cancelled or crashed
  build picks up the same job instead of paying for a new one;
- a record of each separation moved to the Recycle Bin (evicted.json), so that a build can say where it went, and
  first try MVSEP for it again, free, with the job it came from.

The store has a size limit: past it, the separations used longest ago go to the Recycle Bin, never deleted outright
(see `enforce`). A separation restored from the Recycle Bin goes back to its folder, where it's found again.

Stems are kept as 24-bit FLAC. MVSEP sends 32-bit float, which may go far past ±1 and which FLAC can't hold: each
stem is scaled so that its loudest sample is the largest 24-bit value, by a gain the manifest keeps (see `encode`).
That's within about −144 dB of the loudest sample, and builds only ever read the stored stems, never what MVSEP
sent, so a build gets exactly the same audio whether the separation was just made or made long ago.
"""

import json
import os
import re
import shutil
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np
import soundfile

KEY = re.compile(r"[0-9a-f]{64}")
# An output's key, which names its file: MVSEP's own keys ("vocals", "back-instrum", "vocals-fullness-level-1").
OUTPUT_KEY = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
MANIFEST = "manifest.json"
PENDING = "pending"
EVICTED = "evicted.json"
OLD = ".old-"                 # a separation's folder while a new one takes its place (see `finish`)
LEFTOVER_HOURS = 24           # unfinished downloads older than this are deleted (their jobs stay pending)

GB = 1_000_000_000
LIMITS = (5 * GB, 10 * GB, 20 * GB, 50 * GB, 100 * GB, 0)  # the size limits to choose from; 0 for none
DEFAULT_LIMIT = 20 * GB
# Below this much free space on the store's drive, a build warns about it: the smaller of these.
LOW_DISK_BYTES = 10 * GB
LOW_DISK_SHARE = 0.05

FULL_SCALE = 1 << 23          # what a 24-bit sample's value is divided by
LARGEST = FULL_SCALE - 1      # the largest 24-bit sample
FLAC_LEVEL = 5                # FLAC's compression level, 0 to 8: libFLAC's default
BLOCK = 1 << 18               # frames encoded or decoded at a time


def now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())


# --- Stems ---

def encode(source, target: str) -> tuple[float, bool]:
    """Write the audio file `source` (a path, or a file opened in binary) as a 24-bit FLAC at `target`, scaled so
    that its loudest sample is the largest 24-bit value. Returns (gain, whether any samples weren't finite numbers,
    which are written as silence). `decode` with that gain gives the audio back.

    Raises soundfile.LibsndfileError (or RuntimeError) if `source` isn't audio, and OSError if `target` can't be
    written.
    """
    with soundfile.SoundFile(source) as file:
        peak = 0.0
        bad = False
        for block in file.blocks(BLOCK, dtype="float64", always_2d=True):
            finite = np.isfinite(block)
            if not finite.all():
                bad = True
                block = np.where(finite, block, 0.0)
            if block.size:
                peak = max(peak, float(np.max(np.abs(block))))
        gain = peak * FULL_SCALE / LARGEST if peak > 0 else 1.0
        step = gain / FULL_SCALE
        file.seek(0)
        with soundfile.SoundFile(target, "w", file.samplerate, file.channels, "PCM_24", format="FLAC",
                                 compression_level=FLAC_LEVEL / 8) as out:
            for block in file.blocks(BLOCK, dtype="float64", always_2d=True):
                block = np.where(np.isfinite(block), block, 0.0)
                samples = np.clip(np.rint(block / step), -LARGEST, LARGEST).astype(np.int32)
                # soundfile keeps the top 24 bits of 32-bit integers: as exact as integers get.
                out.write(samples << 8)
    return gain, bad


def decode(source, gain: float) -> tuple[np.ndarray, int]:
    """A stem `encode` wrote, as float64 of shape (frames, channels), and its sample rate. The same file and gain
    always give exactly the same samples. Raises soundfile.LibsndfileError (or RuntimeError) or OSError if it can't
    be read."""
    step = gain / FULL_SCALE
    with soundfile.SoundFile(source) as file:
        samples = np.empty((file.frames, file.channels), np.float64)
        position = 0
        for block in file.blocks(BLOCK, dtype="int32", always_2d=True):
            samples[position:position + len(block)] = (block >> 8) * step
            position += len(block)
        return samples[:position], file.samplerate


class NotAudio(Exception):
    """An output's file isn't audio. Its argument is the output's key."""


# --- Separations ---

@dataclass
class Separation:
    key: str
    model: str                  # MVSEP's render_id, as a string
    model_name: str
    options: dict[str, str]     # add_opt1… -> option key
    job: str                    # MVSEP's job hash
    date: str                   # when it was made, "YYYY-MM-DD HH:MM:SS" UTC
    outputs: dict[str, str] = field(default_factory=dict)  # output key -> label, one stem each
    gains: dict[str, float] = field(default_factory=dict)  # output key -> its stem's gain (see `encode`)
    credits: int | None = None  # what MVSEP charged for it, if known

    def to_json(self) -> dict:
        data = {"model": self.model, "model_name": self.model_name, "options": self.options, "job": self.job,
                "date": self.date, "outputs": self.outputs, "gains": self.gains}
        if self.credits is not None:
            data["credits"] = self.credits
        return data

    @classmethod
    def from_json(cls, key: str, data) -> "Separation":
        """Raises ValueError if `data` isn't a valid separation, whatever it holds. A separation kept before stems
        were FLAC has no gains: its stems are WAVs (see SeparationStore.get)."""
        if not KEY.fullmatch(key) or not isinstance(data, dict):
            raise ValueError("invalid separation")
        model, model_name, job, date = (data.get(name) for name in ("model", "model_name", "job", "date"))
        options, outputs = data.get("options"), data.get("outputs")
        gains, credits = data.get("gains", {}), data.get("credits")
        if not all(isinstance(s, str) for s in (model, model_name, job, date)):
            raise ValueError("invalid separation")
        if not _str_dict(options) or not _str_dict(outputs) or not outputs:
            raise ValueError("invalid separation")
        if not all(OUTPUT_KEY.fullmatch(k) for k in outputs):
            raise ValueError("invalid separation")
        if not isinstance(gains, dict) or (gains and set(gains) != set(outputs)):
            raise ValueError("invalid separation")
        if not all(_positive(gain) for gain in gains.values()):
            raise ValueError("invalid separation")
        if credits is not None and (isinstance(credits, bool) or not isinstance(credits, int) or credits < 0):
            raise ValueError("invalid separation")
        return cls(key, model, model_name, dict(options), job, date, dict(outputs),
                   {k: float(v) for k, v in gains.items()}, credits)


def _str_dict(value) -> bool:
    return isinstance(value, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in value.items())


def _positive(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value < float("inf")


@dataclass
class Usage:
    """How much the store holds."""

    count: int = 0              # separations
    size: int = 0               # bytes
    credits: int = 0            # what those whose cost is known cost


@dataclass
class Evicted:
    """What `enforce` moved to the Recycle Bin."""

    count: int = 0
    size: int = 0
    failed: int = 0             # separations that couldn't be moved, and stay


# --- The store ---

class SeparationStore:
    """The per-user folder of separations made on this computer, and of jobs started and not yet downloaded.

    `trash(path, size)` moves a folder of `size` bytes to the Recycle Bin, and returns whether it did; it must never
    delete it outright. Without it, nothing is ever evicted. `limit` is the size limit in bytes, 0 for none. Builds
    and the window use the store from several threads.
    """

    def __init__(self, folder: str, trash: Callable[[str, int], bool] | None = None,
                 limit: int = DEFAULT_LIMIT) -> None:
        self.folder = folder
        self.trash = trash
        self.limit = limit
        self.protected: set[str] = set()  # keys used since stemgraph started, never evicted while it runs
        self._lock = threading.RLock()

    def _dir(self, key: str) -> str:
        return os.path.join(self.folder, key)

    def path(self, key: str, output: str) -> str:
        """An output's stem."""
        return os.path.join(self._dir(key), f"{output}.flac")

    def _manifest(self, key: str) -> Separation | None:
        try:
            with open(os.path.join(self._dir(key), MANIFEST), encoding="utf-8") as file:
                return Separation.from_json(key, json.load(file))
        except (OSError, ValueError):
            return None

    def get(self, key: str) -> Separation | None:
        """The separation with this key, if the store has it and all of its stems. One kept as WAVs, from before
        stems were FLAC, is made FLAC first."""
        with self._lock:
            separation = self._manifest(key)
            if separation is None:
                return None
            if not separation.gains:
                if not all(os.path.isfile(self._wav(key, output)) for output in separation.outputs):
                    return None
                try:
                    separation = self._convert(separation)
                except (soundfile.LibsndfileError, RuntimeError, OSError):
                    return None
            if not all(os.path.isfile(self.path(key, output)) for output in separation.outputs):
                return None
            return separation

    def read(self, key: str, output: str) -> tuple[np.ndarray, int]:
        """An output's stem: float64 of shape (frames, channels), and its sample rate. Raises KeyError if the store
        doesn't have it, and OSError or soundfile.LibsndfileError if it can't be read."""
        separation = self.get(key)
        if separation is None or output not in separation.outputs:
            raise KeyError(key)
        return decode(self.path(key, output), separation.gains[output])

    def touch(self, key: str) -> None:
        """Mark a separation as just used: it's evicted last, and not at all while stemgraph runs."""
        self.protected.add(key)
        try:
            os.utime(self._dir(key))
        except OSError:
            pass

    # Adding separations.

    def begin(self, key: str) -> str:
        """A new empty folder to download a separation's files into; `finish` makes it the separation's."""
        os.makedirs(self.folder, exist_ok=True)
        return tempfile.mkdtemp(prefix=f".{key[:8]}-", dir=self.folder)

    def finish(self, folder: str, separation: Separation) -> None:
        """Make the stems in `folder` (made by `begin`) the separation's, with its manifest. A separation already
        under its key is replaced; until the new one is in place, the old one stays, under another name."""
        _write_json(os.path.join(folder, MANIFEST), separation.to_json())
        target = self._dir(separation.key)
        with self._lock:
            old = None
            if os.path.isdir(target):
                old = tempfile.mkdtemp(prefix=OLD + separation.key + "-", dir=self.folder)
                os.rmdir(old)
                os.replace(target, old)
            os.replace(folder, target)
            if old:
                shutil.rmtree(old, ignore_errors=True)
            self.protected.add(separation.key)
            self._forget_evicted(separation.key)

    def finish_download(self, folder: str, separation: Separation) -> tuple[Separation, list[str]]:
        """Make the float WAVs downloaded into `folder` (by `begin`), one per output, the separation's: each becomes
        FLAC (see `encode`). Returns the separation, with its gains, and the outputs that had samples that weren't
        finite numbers. Raises NotAudio if a WAV isn't audio, and OSError."""
        gains = {}
        bad = []
        for output in separation.outputs:
            wav = os.path.join(folder, f"{output}.wav")
            try:
                gains[output], nonfinite = encode(wav, os.path.join(folder, f"{output}.flac"))
            except (soundfile.LibsndfileError, RuntimeError):
                raise NotAudio(output) from None
            os.remove(wav)
            if nonfinite:
                bad.append(output)
        separation = Separation(separation.key, separation.model, separation.model_name, separation.options,
                                separation.job, separation.date, separation.outputs, gains, separation.credits)
        self.finish(folder, separation)
        return separation, bad

    def put_from(self, separation: Separation, read_output) -> None:
        """Store a separation whose float stems come from elsewhere, such as a project file from before
        separations were kept here: `read_output(output)` opens each as a binary file."""
        folder = self.begin(separation.key)
        try:
            for output in separation.outputs:
                with read_output(output) as source, open(os.path.join(folder, f"{output}.wav"), "wb") as target:
                    shutil.copyfileobj(source, target, 1 << 20)
            self.finish_download(folder, separation)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise

    def set_credits(self, key: str, credits: int) -> None:
        """Record what MVSEP charged for a separation."""
        with self._lock:
            separation = self._manifest(key)
            if separation is None:
                return
            separation.credits = credits
            try:
                _write_json(os.path.join(self._dir(key), MANIFEST), separation.to_json())
            except OSError:
                pass

    # Separations kept before stems were FLAC.

    def _wav(self, key: str, output: str) -> str:
        return os.path.join(self._dir(key), f"{output}.wav")

    def _convert(self, separation: Separation) -> Separation:
        """Make a separation kept as WAVs FLAC, keeping when it was last used."""
        key = separation.key
        used = os.path.getmtime(self._dir(key))
        folder = self.begin(key)
        try:
            gains = {}
            for output in separation.outputs:
                gains[output], _ = encode(self._wav(key, output), os.path.join(folder, f"{output}.flac"))
            separation.gains = gains
            self.finish(folder, separation)
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        self.protected.discard(key)  # converting isn't using
        try:
            os.utime(self._dir(key), (used, used))
        except OSError:
            pass
        return separation

    # Pending jobs: started on MVSEP (so paid for) but not yet downloaded.

    def _pending_path(self, key: str) -> str:
        return os.path.join(self.folder, PENDING, f"{key}.json")

    def pending(self, key: str) -> str | None:
        """The MVSEP job hash of a job started for this key and not yet downloaded, if any."""
        try:
            with open(self._pending_path(key), encoding="utf-8") as file:
                job = json.load(file).get("job")
        except (OSError, ValueError, AttributeError):
            return None
        return job if isinstance(job, str) and job else None

    def set_pending(self, key: str, job: str) -> None:
        os.makedirs(os.path.join(self.folder, PENDING), exist_ok=True)
        _write_json(self._pending_path(key), {"job": job, "date": now()})

    def clear_pending(self, key: str) -> None:
        try:
            os.remove(self._pending_path(key))
        except OSError:
            pass

    # Evicted separations: moved to the Recycle Bin.

    def _evicted(self) -> dict:
        try:
            with open(os.path.join(self.folder, EVICTED), encoding="utf-8") as file:
                data = json.load(file)
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def evicted(self, key: str) -> dict | None:
        """What's known of a separation moved to the Recycle Bin and not found again: {"job": MVSEP's job hash,
        "date": when it was moved, "made": when it was made}. Its job is "" once MVSEP has been found not to have
        it any more."""
        with self._lock:
            entry = self._evicted().get(key)
        if not isinstance(entry, dict) or not all(isinstance(entry.get(k), str) for k in ("job", "date", "made")):
            return None
        return entry

    def forget_job(self, key: str) -> None:
        """MVSEP no longer has an evicted separation's result: the next build pays for it again."""
        with self._lock:
            records = self._evicted()
            if isinstance(records.get(key), dict):
                records[key]["job"] = ""
                self._write_evicted(records)

    def _forget_evicted(self, key: str) -> None:
        records = self._evicted()
        if key in records:
            del records[key]
            self._write_evicted(records)

    def _write_evicted(self, records: dict) -> None:
        try:
            _write_json(os.path.join(self.folder, EVICTED), records)
        except OSError:
            pass

    # Size.

    def _entries(self) -> list[tuple[str, float, int]]:
        """(key, when last used, size in bytes) of every separation's folder, used longest ago first."""
        try:
            names = os.listdir(self.folder)
        except OSError:
            return []
        entries = []
        for name in names:
            if not KEY.fullmatch(name):
                continue
            path = self._dir(name)
            try:
                used = os.path.getmtime(path)
            except OSError:
                continue
            entries.append((name, used, _size(path)))
        entries.sort(key=lambda entry: (entry[1], entry[0]))
        return entries

    def usage(self) -> Usage:
        usage = Usage()
        for key, _, size in self._entries():
            usage.count += 1
            usage.size += size
            separation = self._manifest(key)
            if separation and separation.credits:
                usage.credits += separation.credits
        return usage

    def _over(self, limit: int) -> list[tuple[str, int]]:
        """(key, size) of the separations to move to the Recycle Bin, used longest ago first, for the store to be
        within `limit`, leaving those used since stemgraph started."""
        if not limit:
            return []
        entries = self._entries()
        total = sum(size for _, _, size in entries)
        over = []
        for key, _, size in entries:
            if total <= limit:
                break
            if key not in self.protected:
                over.append((key, size))
                total -= size
        return over

    def would_evict(self, limit: int) -> Evicted:
        """What `enforce` would move to the Recycle Bin with this limit."""
        over = self._over(limit)
        return Evicted(len(over), sum(size for _, size in over))

    def enforce(self) -> Evicted:
        """Move the separations used longest ago to the Recycle Bin until the store is within its limit. Those used
        since stemgraph started stay; so does any the Recycle Bin won't take."""
        evicted = Evicted()
        if self.trash is None:
            return evicted
        with self._lock:
            for key, size in self._over(self.limit):
                if self._evict(key, size):
                    evicted.count += 1
                    evicted.size += size
                else:
                    evicted.failed += 1
        return evicted

    def clear(self) -> Evicted:
        """Move every separation to the Recycle Bin."""
        evicted = Evicted()
        if self.trash is None:
            return evicted
        with self._lock:
            for key, _, size in self._entries():
                if self._evict(key, size):
                    evicted.count += 1
                    evicted.size += size
                    self.protected.discard(key)
                else:
                    evicted.failed += 1
        return evicted

    def _evict(self, key: str, size: int) -> bool:
        separation = self._manifest(key)
        if not self.trash(self._dir(key), size):
            return False
        if separation:
            records = self._evicted()
            records[key] = {"job": separation.job, "date": now(), "made": separation.date}
            self._write_evicted(records)
        return True

    def low_disk(self) -> tuple[int, int] | None:
        """(free bytes, bytes the store holds) if its drive is running out of space (see LOW_DISK_BYTES), else
        None."""
        try:
            disk = shutil.disk_usage(self.folder)
        except OSError:
            return None
        if disk.free >= min(LOW_DISK_BYTES, disk.total * LOW_DISK_SHARE):
            return None
        return disk.free, sum(size for _, _, size in self._entries())

    # Upkeep.

    def tidy(self) -> None:
        """Put back a separation whose replacement never arrived (see `finish`), and delete what's left of
        downloads that never finished."""
        cutoff = time.time() - LEFTOVER_HOURS * 3600
        try:
            names = os.listdir(self.folder)
        except OSError:
            return
        with self._lock:
            for name in names:
                path = os.path.join(self.folder, name)
                if not name.startswith(".") or not os.path.isdir(path):
                    continue
                try:
                    if os.path.getmtime(path) >= cutoff:
                        continue  # may still be under way in another window
                except OSError:
                    continue
                key = name[len(OLD):len(OLD) + 64] if name.startswith(OLD) else ""
                if KEY.fullmatch(key) and not os.path.isdir(self._dir(key)):
                    try:
                        os.replace(path, self._dir(key))
                        continue
                    except OSError:
                        pass
                shutil.rmtree(path, ignore_errors=True)

    def upkeep(self) -> Evicted:
        """What stemgraph does with the store when it starts: tidy it, make separations kept as WAVs FLAC, and
        keep it within its limit."""
        self.tidy()
        for key, _, _ in self._entries():
            self.get(key)  # converts one kept as WAVs
        return self.enforce()


def _size(folder: str) -> int:
    total = 0
    try:
        with os.scandir(folder) as found:
            for entry in found:
                try:
                    total += entry.stat().st_size if entry.is_file() else 0
                except OSError:
                    pass
    except OSError:
        pass
    return total


def _write_json(path: str, data) -> None:
    """Write a JSON file whole or not at all."""
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=1)
    os.replace(temp, path)

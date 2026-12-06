"""Results from MVSEP, kept on this computer so that nothing paid for is ever processed twice. No Qt.

A result is found by its key: a hash of everything that decides it (see
recipes.result_key). The store is a folder in stemgraph's data folder that holds every result made
on this computer, whichever project made it: <key>/manifest.json and one <key>/<output>.flac per stem. It also holds:

- a record of each job started on MVSEP and not yet downloaded (pending/<key>.json), so that a cancelled or crashed
  build picks up the same job instead of paying for a new one;
- a record of each result moved to the Recycle Bin (evicted.json), so that a build can say where it went, and
  first try MVSEP for it again, free, with the job it came from.

The store has a size limit: past it, the results used longest ago go to the Recycle Bin, never deleted outright
(see `enforce`). A result restored from the Recycle Bin goes back to its folder, where it's found again.

Stems are kept as 24-bit FLAC, with a gain (see stems.py).
"""

import json
import os
import shutil
import tempfile
import threading
import time
from collections.abc import Callable

import numpy as np
import soundfile

from mvsep.store.eviction import GB, Evicted, StoreEviction
from mvsep.store.records import KEY, Result, now, write_json
from mvsep.store.stems import NotAudio, decode, encode

MANIFEST = "manifest.json"
PENDING = "pending"
OLD = ".old-"                 # a result's folder while a new one takes its place (see `finish`)
LEFTOVER_HOURS = 24           # unfinished downloads older than this are deleted (their jobs stay pending)

LIMITS = (5 * GB, 10 * GB, 20 * GB, 50 * GB, 100 * GB, 0)  # the size limits to choose from; 0 for none
DEFAULT_LIMIT = 20 * GB


class ResultStore(StoreEviction):
    """The per-user folder of results made on this computer, and of jobs started and not yet downloaded.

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

    def _manifest(self, key: str) -> Result | None:
        try:
            with open(os.path.join(self._dir(key), MANIFEST), encoding="utf-8") as file:
                return Result.from_json(key, json.load(file))
        except (OSError, ValueError):
            return None

    def get(self, key: str) -> Result | None:
        """The result with this key, if the store has it and all of its stems."""
        with self._lock:
            result = self._manifest(key)
            if result is None:
                return None
            if not all(os.path.isfile(self.path(key, output)) for output in result.outputs):
                return None
            return result

    def read(self, key: str, output: str) -> tuple[np.ndarray, int]:
        """An output's stem: float64 of shape (frames, channels), and its sample rate. Raises KeyError if the store
        doesn't have it, and OSError or soundfile.LibsndfileError if it can't be read."""
        result = self.get(key)
        if result is None or output not in result.outputs:
            raise KeyError(key)
        return decode(self.path(key, output), result.gains[output])

    def touch(self, key: str) -> None:
        """Mark a result as just used: it's evicted last, and not at all while stemgraph runs."""
        self.protected.add(key)
        try:
            os.utime(self._dir(key))
        except OSError:
            pass

    # Adding results.

    def begin(self, key: str) -> str:
        """A new empty folder to download a result's files into; `finish` makes it the result's."""
        os.makedirs(self.folder, exist_ok=True)
        return tempfile.mkdtemp(prefix=f".{key[:8]}-", dir=self.folder)

    def finish(self, folder: str, result: Result) -> None:
        """Make the stems in `folder` (made by `begin`) the result's, with its manifest. A result already
        under its key is replaced; until the new one is in place, the old one stays, under another name."""
        write_json(os.path.join(folder, MANIFEST), result.to_json())
        target = self._dir(result.key)
        with self._lock:
            old = None
            if os.path.isdir(target):
                old = tempfile.mkdtemp(prefix=OLD + result.key + "-", dir=self.folder)
                os.rmdir(old)
                os.replace(target, old)
            os.replace(folder, target)
            if old:
                shutil.rmtree(old, ignore_errors=True)
            self.protected.add(result.key)
            self._forget_evicted(result.key)

    def finish_download(self, folder: str, result: Result) -> tuple[Result, list[str]]:
        """Make the float WAVs downloaded into `folder` (by `begin`), one per output, the result's: each becomes
        FLAC (see `encode`). Returns the result, with its gains, and the outputs that had samples that weren't
        finite numbers. Raises NotAudio if a WAV isn't audio, and OSError."""
        gains = {}
        bad = []
        for output in result.outputs:
            wav = os.path.join(folder, f"{output}.wav")
            try:
                gains[output], nonfinite = encode(wav, os.path.join(folder, f"{output}.flac"))
            except (soundfile.LibsndfileError, RuntimeError):
                raise NotAudio(output) from None
            os.remove(wav)
            if nonfinite:
                bad.append(output)
        result = Result(result.key, result.model, result.model_name, result.options,
                        result.job, result.date, result.outputs, gains, result.credits)
        self.finish(folder, result)
        return result, bad

    def set_credits(self, key: str, credits: int) -> None:
        """Record what MVSEP charged for a result."""
        with self._lock:
            result = self._manifest(key)
            if result is None:
                return
            result.credits = credits
            try:
                write_json(os.path.join(self._dir(key), MANIFEST), result.to_json())
            except OSError:
                pass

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
        write_json(self._pending_path(key), {"job": job, "date": now()})

    def clear_pending(self, key: str) -> None:
        try:
            os.remove(self._pending_path(key))
        except OSError:
            pass

    # Upkeep.

    def tidy(self) -> None:
        """Put back a result whose replacement never arrived (see `finish`), and delete what's left of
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
        """What stemgraph does with the store when it starts: tidy it and keep it within its limit."""
        self.tidy()
        return self.enforce()

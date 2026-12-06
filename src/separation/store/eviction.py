"""The separation store's size limit, and the separations it has moved to the Recycle Bin. No Qt."""

import json
import os
import shutil
import threading
from collections.abc import Callable
from dataclasses import dataclass

from separation.store.records import KEY, now, write_json

EVICTED = "evicted.json"
GB = 1_000_000_000
# Below this much free space on the store's drive, a build warns about it: the smaller of these.
LOW_DISK_BYTES = 10 * GB
LOW_DISK_SHARE = 0.05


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


class StoreEviction:
    """The part of SeparationStore that keeps it within its size limit, by moving separations to the Recycle Bin,
    and remembers what it moved."""

    folder: str
    trash: Callable[[str, int], bool] | None
    limit: int
    protected: set[str]
    _lock: threading.RLock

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
            write_json(os.path.join(self.folder, EVICTED), records)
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
            entries.append((name, used, folder_size(path)))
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


def folder_size(folder: str) -> int:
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

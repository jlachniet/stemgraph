"""The result store's aliases: other keys a result is known by. No Qt.

A result is saved under the key of the job that made it. Two kinds of key can lead to it as well:

- the key of the audio that job sent (see recipes.audio_key), recorded once MVSEP has started the job, so that a
  build sending the same audio again, by whatever chain of nodes made it, finds the job instead of paying again;
- the recipe key of a node whose audio turned out to be the same (see recipes.Recipes.key), recorded as soon as a
  build finds that out, so that later builds know before they start that the node costs nothing.

Each alias is a file of its own (aliases/<key>.json), so that windows building at once don't overwrite each other's.
"""

import json
import os
import threading

from mvsep.store.records import KEY, now, write_json

ALIASES = "aliases"


class StoreAliases:
    """The part of ResultStore that records other keys its results are known by."""

    folder: str
    _lock: threading.RLock

    def _alias_path(self, key: str) -> str:
        return os.path.join(self.folder, ALIASES, f"{key}.json")

    def alias(self, key: str, target: str) -> None:
        """Record that `key` leads to the result (or pending job) saved under `target`."""
        try:
            os.makedirs(os.path.join(self.folder, ALIASES), exist_ok=True)
            write_json(self._alias_path(key), {"key": target, "date": now()})
        except OSError:
            pass  # only a shortcut: without it, the audio is sent again

    def aliased(self, key: str) -> str | None:
        """The key `key` leads to, if it's an alias."""
        try:
            with open(self._alias_path(key), encoding="utf-8") as file:
                target = json.load(file).get("key")
        except (OSError, ValueError, AttributeError):
            return None
        return target if isinstance(target, str) and KEY.fullmatch(target) and target != key else None

    def resolve(self, key: str) -> str:
        """The key a result for `key` is saved under: the one it's an alias of, or itself. An alias always leads to
        the key a job ran under, which is never an alias itself."""
        return self.aliased(key) or key

    def _tidy_aliases(self, cutoff: float) -> None:
        """Delete aliases older than `cutoff` that lead to nothing: no result, no pending job, no evicted result."""
        folder = os.path.join(self.folder, ALIASES)
        try:
            names = os.listdir(folder)
        except OSError:
            return
        for name in names:
            key = name.removesuffix(".json")
            path = os.path.join(folder, name)
            try:
                if not KEY.fullmatch(key) or os.path.getmtime(path) >= cutoff:
                    continue
            except OSError:
                continue
            target = self.aliased(key)
            if target is None or not self._leads_somewhere(target):
                try:
                    os.remove(path)
                except OSError:
                    pass

    def _leads_somewhere(self, key: str) -> bool:
        return (os.path.isdir(os.path.join(self.folder, key)) or self.pending(key) is not None
                or self.evicted(key) is not None)

"""Finding the audio files among chosen or dropped paths."""

import os
import re
from pathlib import Path

from PySide6.QtCore import QMimeData

from strings import file_text

# Common formats that soundfile (libsndfile) can read, alphabetical; it has no M4A/AAC support.
AUDIO_EXTENSIONS = ("aif", "aiff", "flac", "mp3", "ogg", "opus", "wav")
AUDIO_FILTER = ";;".join([
    file_text.AUDIO_FILES_FILTER.format(patterns=" ".join(f"*.{e}" for e in AUDIO_EXTENSIONS)),
    file_text.ALL_FILES_FILTER,
])


def _natural_key(path: str) -> tuple:
    """Sorts file names the way people count: "2 Bass" before "10 Vox"."""
    parts = re.split(r"(\d+)", Path(path).name.casefold())
    return tuple((0, int(part), "") if part.isdigit() else (1, 0, part) for part in parts), path


def is_audio_file(path: str) -> bool:
    return Path(path).suffix.lower().lstrip(".") in AUDIO_EXTENSIONS and os.path.isfile(path)


def audio_files(paths: list[str]) -> list[str]:
    """The audio files among `paths`, each folder standing for the audio files directly inside it (not in its
    subfolders), in natural name order. Anything else is left out."""
    found = []
    for path in paths:
        if os.path.isdir(path):
            try:
                entries = [os.path.join(path, name) for name in os.listdir(path)]
            except OSError:
                continue
            found += [entry for entry in entries if is_audio_file(entry)]
        elif is_audio_file(path):
            found.append(path)
    unique = {os.path.normcase(os.path.abspath(path)): path for path in found}
    return sorted(unique.values(), key=_natural_key)


def dropped_paths(mime: QMimeData | None) -> list[str]:
    """The local files and folders being dragged, in natural name order."""
    if mime is None or not mime.hasUrls():
        return []
    return sorted((url.toLocalFile() for url in mime.urls() if url.isLocalFile()), key=_natural_key)

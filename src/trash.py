"""Moving folders to the Recycle Bin (the Trash, elsewhere), never deleting them outright.

On Windows, a file the Recycle Bin can't take (it's larger than the bin's size, or the bin is turned off for its
drive) is deleted outright instead, and Qt reports that only once it's gone. So a folder is only moved after
checking, in the bin's settings, that the bin will take it.
"""

import os
import sys

from PySide6.QtCore import QFile

BIT_BUCKET = r"Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket"
POLICIES = r"Software\Microsoft\Windows\CurrentVersion\Policies\Explorer"


def move_to_trash(path: str, size: int) -> bool:
    """Move the folder (or file) at `path`, of `size` bytes, to the Recycle Bin. False if it wasn't moved, in which
    case it's still there."""
    if sys.platform == "win32":
        room = _recycle_bin_room(path)
        if room is not None and size > room:
            return False
    return QFile.moveToTrash(path)


def _recycle_bin_room(path: str) -> int | None:
    """The most bytes the Recycle Bin of `path`'s drive takes at once: 0 if it deletes files outright. None if it
    can't be told, as for a drive whose bin is on its default settings."""
    import ctypes
    import winreg

    def value(root, key: str, name: str):
        try:
            with winreg.OpenKey(root, key) as handle:
                return winreg.QueryValueEx(handle, name)[0]
        except OSError:
            return None

    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        if value(root, POLICIES, "NoRecycleFiles") == 1:
            return 0
    kernel32 = ctypes.windll.kernel32
    mount = ctypes.create_unicode_buffer(260)
    volume = ctypes.create_unicode_buffer(260)
    if not kernel32.GetVolumePathNameW(os.path.abspath(path), mount, len(mount)):
        return None
    if not kernel32.GetVolumeNameForVolumeMountPointW(mount.value, volume, len(volume)):
        return None
    guid = volume.value.rstrip("\\").rsplit("\\", 1)[-1].removeprefix("Volume")  # "\\?\Volume{…}\"
    key = rf"{BIT_BUCKET}\Volume\{guid}"
    if value(winreg.HKEY_CURRENT_USER, key, "NukeOnDelete") == 1:
        return 0
    capacity = value(winreg.HKEY_CURRENT_USER, key, "MaxCapacity")  # in MB
    return capacity * 1024 * 1024 if isinstance(capacity, int) else None

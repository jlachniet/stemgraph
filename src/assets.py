"""Where the app's own files (logo, lockup, icons) are, whether it runs from source or as a PyInstaller build."""

import sys
from pathlib import Path


def asset_dir() -> Path:
    """The assets folder: next to src when run from source, inside the bundle when frozen by PyInstaller."""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "assets"
    return Path(__file__).parent.parent / "assets"


ASSET_DIR = asset_dir()

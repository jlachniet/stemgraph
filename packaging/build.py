"""Builds the Windows installer, dist/stemgraph-<version>-windows-x64-setup.exe.

Needs the packages in requirements-build.txt and Inno Setup 6 (see README.md). Run from anywhere:

    python packaging/build.py
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from images import WIZARD_IMAGE_SIZES, WIZARD_SMALL_IMAGE_SIZES, make_icon, make_pngs  # noqa: E402

from strings import app_text, install_text  # noqa: E402
from ui.panels.about import GITHUB_URL  # noqa: E402

BUILD_DIR = ROOT / "build"  # PyInstaller's work files and the icon
DIST_DIR = ROOT / "dist"  # the app folder and the installer
ICON = BUILD_DIR / "stemgraph.ico"
# Where Inno Setup 6 installs ISCC.exe, its compiler: for the current user, then for all users
ISCC_PLACES = [
    Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
    Path(os.environ.get("ProgramFiles(x86)", "")) / "Inno Setup 6" / "ISCC.exe",
]


def freeze() -> None:
    """Build the app folder, dist/stemgraph, with PyInstaller."""
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--workpath", str(BUILD_DIR),
         "--distpath", str(DIST_DIR), str(ROOT / "packaging" / "stemgraph.spec")],
        check=True,
    )


def iscc() -> str:
    """The path of Inno Setup's compiler."""
    found = shutil.which("ISCC") or next((str(path) for path in ISCC_PLACES if path.is_file()), None)
    if not found:
        sys.exit("Inno Setup 6 isn't installed: winget install --id JRSoftware.InnoSetup -e --scope user")
    return found


def wizard_images() -> dict[str, str]:
    """Render the installer's images at each display scaling; their paths, comma-separated, as the .iss defines them.
    The tall one is the lockup standing up (assets/wizard-image.svg), the small one the logo with a margin."""
    images = BUILD_DIR / "wizard"
    large = make_pngs(ROOT / "assets" / "wizard-image.svg", WIZARD_IMAGE_SIZES, images, "wizard-image")
    small_sizes = [(size, size) for size in WIZARD_SMALL_IMAGE_SIZES]
    small = make_pngs(ROOT / "assets" / "wizard-small-image.svg", small_sizes, images, "wizard-small-image")
    return {"WizardImages": ",".join(map(str, large)), "WizardSmallImages": ",".join(map(str, small))}


def installer_defines() -> dict[str, str]:
    """What packaging/stemgraph.iss expects defined: the version, texts and paths."""
    return wizard_images() | {
        "AppVersion": app_text.VERSION,
        "Publisher": install_text.PUBLISHER,
        "Copyright": install_text.COPYRIGHT,
        "Url": GITHUB_URL,
        "ProjectTypeName": install_text.PROJECT_TYPE_NAME,
        "DeleteDataPrompt": install_text.DELETE_DATA_PROMPT,
        "Welcome": install_text.WELCOME,
        "AppDir": str(DIST_DIR / "stemgraph"),
        "LicenseFile": str(ROOT / "LICENSE"),
        "IconFile": str(ICON),
        "OutputDir": str(DIST_DIR),
    }


def package() -> None:
    """Wrap the app folder in the installer with Inno Setup."""
    defines = [f"/D{name}={value}" for name, value in installer_defines().items()]
    subprocess.run([iscc(), "/Q", *defines, str(ROOT / "packaging" / "stemgraph.iss")], check=True)


def main() -> None:
    make_icon(ROOT / "assets" / "logo.svg", ICON)
    freeze()
    package()
    print(f"Built {DIST_DIR / f'stemgraph-{app_text.VERSION}-windows-x64-setup.exe'}")


if __name__ == "__main__":
    main()

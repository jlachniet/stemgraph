# PyInstaller spec: stemgraph as a one-folder Windows app, dist/stemgraph. Run through packaging/build.py, which
# renders the icon first.
import sys
from pathlib import Path

from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo,
    StringFileInfo,
    StringStruct,
    StringTable,
    VarFileInfo,
    VarStruct,
    VSVersionInfo,
)

ROOT = Path(SPECPATH).parent  # SPECPATH, Analysis, PYZ, EXE and COLLECT are defined by PyInstaller
sys.path.insert(0, str(ROOT / "src"))

from strings import app_text, install_text

ASSETS = ROOT / "assets"
# Modules the app never runs that would be bundled anyway: setuptools comes with cffi, which only needs it to compile
# (soundfile only loads libsndfile), and the Qt modules come with plugins or with the PySide6 package itself.
EXCLUDES = ["tkinter", "setuptools", "pkg_resources"] + [
    f"PySide6.{module}" for module in ["QtNetwork", "QtOpenGL", "QtPdf", "QtQml", "QtQuick", "QtVirtualKeyboard"]
]
# Bundled files the app doesn't use, by the start of their path in the bundle. Of Qt's plugins it needs only the
# Windows platform, the Windows 11 style and SVG, and none of the libraries that only the others link. It draws
# without OpenGL, so no software OpenGL, and it's English only, so none of Qt's translations.
UNUSED = ["PySide6/translations/", "PySide6/opengl32sw.dll"] + [
    f"PySide6/Qt6{module}" for module in ["Network", "OpenGL", "Pdf", "Qml", "Quick", "VirtualKeyboard"]
]
PLUGINS_USED = [
    "platforms/qwindows.dll", "styles/qmodernwindowsstyle.dll", "iconengines/qsvgicon.dll", "imageformats/qsvg.dll",
]
NUMBERS = (*(int(part) for part in app_text.VERSION.split(".")), 0)  # Windows versions have four parts

version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=NUMBERS, prodvers=NUMBERS),
    kids=[
        StringFileInfo([StringTable("040904B0", [  # US English, Unicode
            StringStruct("CompanyName", install_text.PUBLISHER),
            StringStruct("FileDescription", app_text.APP_NAME),
            StringStruct("FileVersion", app_text.VERSION),
            StringStruct("InternalName", app_text.APP_NAME),
            StringStruct("LegalCopyright", install_text.COPYRIGHT),
            StringStruct("OriginalFilename", "stemgraph.exe"),
            StringStruct("ProductName", app_text.APP_NAME),
            StringStruct("ProductVersion", app_text.VERSION),
        ])]),
        VarFileInfo([VarStruct("Translation", [0x0409, 1200])]),
    ],
)

a = Analysis(
    [str(ROOT / "src" / "main.py")],
    pathex=[str(ROOT / "src")],
    datas=[
        (str(ASSETS / "logo.svg"), "assets"),
        (str(ASSETS / "lockup.svg"), "assets"),
        (str(ASSETS / "icons"), "assets/icons"),
    ],
    excludes=EXCLUDES,
)


def used(entry) -> bool:
    """Whether a bundled file, given as PyInstaller's (destination, source, kind), is one the app needs."""
    path = entry[0].replace("\\", "/")
    if path.startswith("PySide6/plugins/"):
        return path.removeprefix("PySide6/plugins/") in PLUGINS_USED
    return not any(path.startswith(unused) for unused in UNUSED)


a.binaries = [entry for entry in a.binaries if used(entry)]
a.datas = [entry for entry in a.datas if used(entry)]
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    exclude_binaries=True,
    name="stemgraph",
    console=False,
    upx=False,
    icon=str(ROOT / "build" / "stemgraph.ico"),
    version=version_info,
)
coll = COLLECT(exe, a.binaries, a.datas, name="stemgraph", upx=False)

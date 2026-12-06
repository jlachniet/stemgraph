"""Renders the app's SVG artwork into the images Windows and the installer show: the .ico for the exe, its shortcuts
and the installer, and the installer's wizard images."""

import os
import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

# The sizes Windows asks an icon for, at 100% to 200% display scaling, from title bars up to Explorer's largest view
ICON_SIZES = [16, 20, 24, 32, 40, 48, 64, 256]
# The installer's image areas at 100% to 250% display scaling (Inno Setup's help on WizardImageFile and
# WizardSmallImageFile); given one image per size, it shows the one that fits best, unscaled
WIZARD_IMAGE_SIZES = [(202, 386), (269, 515), (336, 643), (403, 772), (430, 824), (498, 953), (534, 1022)]
WIZARD_SMALL_IMAGE_SIZES = [58, 77, 97, 116, 124, 143, 159]


def renderer(svg: Path) -> QSvgRenderer:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")  # no window is shown; works without a display
    _app = QGuiApplication.instance() or QGuiApplication([])
    return QSvgRenderer(str(svg))


def png_at(svg: QSvgRenderer, width: int, height: int) -> bytes:
    """The SVG drawn on a transparent `width` x `height` px image, as PNG data."""
    image = QImage(width, height, QImage.Format_ARGB32_Premultiplied)
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    svg.render(painter, QRectF(0, 0, width, height))
    painter.end()
    buffer = QBuffer()
    buffer.open(QIODevice.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


def ico_data(images: dict[int, bytes]) -> bytes:
    """An .ico holding PNG images by size, which Windows reads since Vista."""
    header = struct.pack("<HHH", 0, 1, len(images))  # reserved, type 1 = icon, image count
    directory = b""
    offset = len(header) + 16 * len(images)
    for size, png in images.items():
        side = size % 256  # 0 means 256
        directory += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32, len(png), offset)
        offset += len(png)
    return header + directory + b"".join(images.values())


def make_icon(svg: Path, ico: Path) -> None:
    """Write `svg` as a multi-size `ico`."""
    drawing = renderer(svg)
    ico.parent.mkdir(parents=True, exist_ok=True)
    ico.write_bytes(ico_data({size: png_at(drawing, size, size) for size in ICON_SIZES}))


def make_pngs(svg: Path, sizes: list[tuple[int, int]], folder: Path, name: str) -> list[Path]:
    """Write `svg` as a PNG of each size, named `name`-<width>x<height>.png in `folder`; their paths."""
    drawing = renderer(svg)
    folder.mkdir(parents=True, exist_ok=True)
    paths = []
    for width, height in sizes:
        path = folder / f"{name}-{width}x{height}.png"
        path.write_bytes(png_at(drawing, width, height))
        paths.append(path)
    return paths

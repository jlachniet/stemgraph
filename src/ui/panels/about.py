"""The About panel: the app's version, credits and licenses."""

import html

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from strings import app_text
from ui.panels.panels import (
    LOCKUP_GAP,
    PANEL_MARGIN,
    SCROLL_BAR_WIDTH,
    Panel,
    PanelButton,
    fit_height,
    link,
    lockup_label,
    muted_label,
)

GITHUB_URL = "https://github.com/jlachniet/stemgraph"
LICENSE_URL = GITHUB_URL + "/blob/main/LICENSE"
# Links in strings.THIRD_PARTY, by field name, in the order they're shown
THIRD_PARTY_URLS = {
    "keyring": "https://github.com/jaraco/keyring",
    "jaraco": "https://github.com/jaraco",
    "more_itertools": "https://github.com/more-itertools/more-itertools",
    "pywin32_ctypes": "https://github.com/enthought/pywin32-ctypes",
    "numpy": "https://numpy.org/",
    "openblas": "https://www.openblas.net/",
    "lapack": "https://www.netlib.org/lapack/",
    "gcc_runtime": "https://gcc.gnu.org/",
    "pyinstaller": "https://pyinstaller.org/",
    "python": "https://www.python.org/",
    "bzip2": "https://sourceware.org/bzip2/",
    "expat": "https://libexpat.github.io/",
    "libffi": "https://sourceware.org/libffi/",
    "mpdecimal": "https://www.bytereef.org/mpdecimal/",
    "openssl": "https://www.openssl.org/",
    "xz": "https://tukaani.org/xz/",
    "zlib_ng": "https://github.com/zlib-ng/zlib-ng",
    "zstd": "https://facebook.github.io/zstd/",
    "soundfile": "https://github.com/bastibe/python-soundfile",
    "cffi": "https://cffi.readthedocs.io/",
    "pycparser": "https://github.com/eliben/pycparser",
    "libsndfile": "https://libsndfile.github.io/libsndfile/",
    "flac": "https://xiph.org/flac/",
    "lame": "https://lame.sourceforge.io/",
    "mpg123": "https://mpg123.org/",
    "vorbis": "https://xiph.org/vorbis/",
    "opus": "https://opus-codec.org/",
    "soxr": "https://github.com/dofuuz/python-soxr",
    "libsoxr": "https://sourceforge.net/projects/soxr/",
    "pffft": "https://bitbucket.org/jpommier/pffft",
    "qt": "https://doc.qt.io/qtforpython-6/",
    "radix_icons": "https://github.com/radix-ui/icons",
    "radix_colors": "https://www.radix-ui.com/colors",
    "truststore": "https://truststore.readthedocs.io/",
    "typing_extensions": "https://github.com/python/typing_extensions",
    "breiman_cutler": "https://doi.org/10.1007/BF01581266",
    "donohue_hannemann_dietz": "https://doi.org/10.1016/j.sigpro.2007.01.013",
    "fischler_bolles": "https://doi.org/10.1145/358669.358692",
    "itu_bs1770": "https://www.itu.int/rec/R-REC-BS.1770",
    "jackson": "https://arxiv.org/abs/math/0309285",
    "jin_wong_luo": "https://doi.org/10.1109/78.376843",
    "knapp_carter": "https://doi.org/10.1109/TASSP.1976.1162830",
    "paulus_torcoli": "https://arxiv.org/abs/2206.02125",
    "schmalenstroeer": "https://doi.org/10.1109/MMSP.2017.8122278",
    "schwarz": "https://doi.org/10.1214/aos/1176344136",
    "wang_doclo": "https://doi.org/10.1109/TASLP.2016.2517326",
    "welch": "https://doi.org/10.1109/TAU.1967.1161901",
}


ABOUT_WIDTH = 400
ABOUT_MAX_HEIGHT = ABOUT_WIDTH  # never taller than wide, however tall the window; the credits scroll instead


SCROLL_BAR_GAP = 8  # between scrolling text and its scroll bar, which sits in the panel's right margin
MIN_SCROLL_HEIGHT = 64  # the About credits never shrink below this, however short the window


def credits_html() -> str:
    license = link(LICENSE_URL) + html.escape(app_text.LICENSE_NAME) + "</a>"
    return html.escape(app_text.CREDITS, quote=False).format(license=license)


def third_party_html(text: str) -> str:
    links = {key: link(url) for key, url in THIRD_PARTY_URLS.items()}
    return html.escape(text, quote=False).format(end="</a>", **links)


class AboutPanel(Panel):
    """The logo, version, credits and third-party credits, with an OK button.

    The panel is at most ABOUT_MAX_HEIGHT tall, and shorter in a short window; the credits scroll when they don't
    fit, while the logo, version and OK button stay put. The scroll bar sits in the panel's right margin, so the text
    keeps its width either way.
    """

    def __init__(self, window) -> None:
        super().__init__(window)
        width = ABOUT_WIDTH - 2 * PANEL_MARGIN
        bar_room = SCROLL_BAR_GAP + SCROLL_BAR_WIDTH
        layout = QVBoxLayout(self)
        layout.setContentsMargins(PANEL_MARGIN, PANEL_MARGIN, PANEL_MARGIN - bar_room, PANEL_MARGIN)
        layout.setSpacing(0)
        layout.addWidget(lockup_label(window.devicePixelRatioF()))
        layout.addSpacing(LOCKUP_GAP)
        layout.addWidget(muted_label(app_text.VERSION_LABEL.format(version=app_text.VERSION)))
        layout.addSpacing(16)

        content = QWidget()
        column = QVBoxLayout(content)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        self.links = [muted_label(credits_html(), rich=True)]
        fit_height(self.links[0], width)
        column.addWidget(self.links[0])
        column.addSpacing(16)
        column.addWidget(QLabel(app_text.ABOUT_THIRD_PARTY_HEADING))
        for text in app_text.THIRD_PARTY:
            column.addSpacing(6)
            label = muted_label(third_party_html(text), rich=True)
            fit_height(label, width)
            self.links.append(label)
            column.addWidget(label)
        self.content_height = content.sizeHint().height()
        self.scroll = QScrollArea()
        self.scroll.setWidget(content)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFocusPolicy(Qt.NoFocus)  # the links inside are the Tab stops
        self.scroll.setFixedSize(width + bar_room, self.content_height)
        layout.addWidget(self.scroll)

        layout.addSpacing(24)
        self.ok = PanelButton(app_text.ABOUT_OK)
        self.ok.setObjectName("ok")
        self.ok.setFocusPolicy(Qt.TabFocus)
        self.ok.clicked.connect(self.dismiss)
        ok_row = QHBoxLayout()
        ok_row.setContentsMargins(0, 0, bar_room, 0)
        ok_row.addStretch()
        ok_row.addWidget(self.ok)
        layout.addLayout(ok_row)
        self.setFixedWidth(ABOUT_WIDTH)
        self.frame_height = self.sizeHint().height() - self.content_height  # everything but the credits

    def place(self) -> None:
        """Fit the window, leaving a margin above and below, up to ABOUT_MAX_HEIGHT, then center."""
        tallest = min(self.window_.centralWidget().height() - 2 * PANEL_MARGIN, ABOUT_MAX_HEIGHT)
        room = tallest - self.frame_height
        self.scroll.setFixedHeight(max(MIN_SCROLL_HEIGHT, min(self.content_height, room)))
        self.setFixedSize(ABOUT_WIDTH, self.frame_height + self.scroll.height())
        super().place()

    def tab_order(self) -> list[QWidget]:
        return [*self.links, self.ok]

    def focusNextPrevChild(self, next: bool) -> bool:
        result = super().focusNextPrevChild(next)
        if QApplication.focusWidget() in self.links:
            self.scroll.ensureWidgetVisible(QApplication.focusWidget(), 0, 0)
        return result

    def open(self) -> None:
        super().open()
        self.ok.setFocus(Qt.OtherFocusReason)

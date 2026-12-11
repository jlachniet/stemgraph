"""The app's name and version, the window title, and the text of the start window and About. No Qt."""

APP_NAME = "stemgraph"
VERSION = "0.1.0"  # semantic versioning; the one place the version is defined
UNTITLED = "Untitled"
WINDOW_TITLE = "{name}[*] - {app}"  # [*] is where Qt shows the unsaved-changes marker

VERSION_LABEL = "Version {version}"
START_NEW = "New"
START_OPEN = "Open…"
START_RECENT_HEADING = "Recent"
NO_RECENT = "No recent projects."
# Rich text: {license} is a link to the license
CREDITS = "stemgraph © 2026 Julian Lachniet. Licensed under the {license}."
LICENSE_NAME = "GNU General Public License v3.0"
ABOUT_THIRD_PARTY_HEADING = "Third-party credits"
# Rich text: {qt}, {numpy} etc. open a link (to the URL of that name in ui/panels/about.py) and {end} closes it.
#
# How to write a credit:
# - A library, font, icon set or other asset goes in THIRD_PARTY_SOFTWARE, in alphabetical order of its name (as
#   shown, ignoring case): its name, linked to its home page, then its license, e.g. "{numpy}NumPy{end}, BSD
#   license". Name a bundled part the same way: "..., with {libsndfile}libsndfile{end}, LGPL v2.1". There's no
#   formal standard for this; it's the usual short form of an About screen.
# - A paper goes in THIRD_PARTY_PAPERS, ordered by the first author's surname, then by year. Write what stemgraph
#   uses from it, in the paper's own words and in sentence case, then "from", then the paper's IEEE citation
#   exactly as IEEE Xplore's "Cite This" > IEEE button gives it for the published version (not a preprint). That
#   is, with every field copied unchanged from the DOI's record (https://api.crossref.org/works/<doi>):
#       <initial>. <surname> and <initial>. <surname>, "<title>," <venue>, <location>, <year>, pp. <pages>, doi: <doi>.
#   (three or more authors: "A, B and C"; a journal article: "<journal>, vol. <v>, no. <n>, pp. <pages>,
#   <month> <year>, doi: <doi>."). Link the title (inside the quotation marks) to the paper's free arXiv page,
#   https://arxiv.org/abs/<id>, or to https://doi.org/<doi> if it isn't on arXiv.
# - A standard without a DOI, such as an ITU Recommendation, goes among the papers, ordered by its body's name as
#   if it were a surname: "<what stemgraph uses> from <body>, "<title>," <its number>, <month> <year>." Link the
#   title to the standard's page at that body.
THIRD_PARTY_SOFTWARE = [
    "{keyring}keyring{end}, MIT license, with {jaraco}jaraco.classes, jaraco.context and jaraco.functools{end}, MIT "
    "license, {more_itertools}more-itertools{end}, MIT license, and {pywin32_ctypes}pywin32-ctypes{end}, BSD license",
    "{numpy}NumPy{end}, BSD license, with {openblas}OpenBLAS{end}, BSD license, {lapack}LAPACK{end}, BSD license, and "
    "the {gcc_runtime}GCC runtime library{end}, GPL v3 with the GCC runtime library exception",
    "{pyinstaller}PyInstaller{end}, GPL v2 with the bootloader exception",
    "{python}Python{end}, PSF license, with {bzip2}bzip2{end}, bzip2 license, {expat}Expat{end}, MIT license, "
    "{libffi}libffi{end}, MIT license, {mpdecimal}mpdecimal{end}, BSD license, {openssl}OpenSSL{end}, Apache license "
    "2.0, {xz}XZ Utils{end}, BSD Zero Clause license, {zlib_ng}zlib-ng{end}, zlib license, and {zstd}Zstandard{end}, "
    "BSD license",
    "{soundfile}python-soundfile{end}, BSD license, with {cffi}CFFI{end}, MIT No Attribution license, "
    "{pycparser}pycparser{end}, BSD license, {libsndfile}libsndfile{end}, LGPL v2.1, {flac}FLAC{end}, BSD license, "
    "{lame}LAME{end}, LGPL v2, {mpg123}mpg123{end}, LGPL v2.1, {vorbis}Ogg Vorbis{end}, BSD license, and "
    "{opus}Opus{end}, BSD license",
    "{soxr}python-soxr{end}, LGPL v2.1, with {libsoxr}libsoxr{end}, LGPL v2.1, and {pffft}PFFFT{end}, FFTPACK license",
    "{qt}Qt for Python{end} (PySide6), LGPL v3",
    "{radix_icons}Radix Icons{end} and {radix_colors}Radix Colors{end}, MIT license",
    "{truststore}Truststore{end}, MIT license",
    "{typing_extensions}typing_extensions{end}, PSF license",
]
THIRD_PARTY_PAPERS = [
    'Deterministic global optimization from L. Breiman and A. Cutler, "{breiman_cutler}A deterministic algorithm for '
    'global optimization{end}," Mathematical Programming, vol. 58, no. 1-3, pp. 179-199, Jan. 1993, '
    "doi: 10.1007/BF01581266.",
    'The PHAT-β weighting from K. D. Donohue, J. Hannemann and H. G. Dietz, "{donohue_hannemann_dietz}Performance of '
    'phase transform for detecting sound sources with microphone arrays in reverberant and noisy environments{end}," '
    "Signal Processing, vol. 87, no. 7, pp. 1677-1691, Jul. 2007, doi: 10.1016/j.sigpro.2007.01.013.",
    'Random sample consensus from M. A. Fischler and R. C. Bolles, "{fischler_bolles}Random sample consensus: a '
    'paradigm for model fitting with applications to image analysis and automated cartography{end}," '
    "Communications of the ACM, vol. 24, no. 6, pp. 381-395, Jun. 1981, doi: 10.1145/358669.358692.",
    'Integrated loudness and K-weighting from ITU-R, "{itu_bs1770}Algorithms to measure audio programme loudness and '
    'true-peak audio level{end}," Recommendation ITU-R BS.1770-5, Nov. 2023.',
    'Optimal partitioning of data from B. Jackson et al., "{jackson}An algorithm for optimal partitioning of data on '
    'an interval{end}," IEEE Signal Processing Letters, vol. 12, no. 2, pp. 105-108, Feb. 2005, '
    "doi: 10.1109/lsp.2001.838216.",
    'Estimation of time delay and Doppler stretch from Qu Jin, Kon Max Wong and Zhi-Quan Luo, "{jin_wong_luo}The '
    'estimation of time delay and Doppler stretch of wideband signals{end}," IEEE Transactions on Signal Processing, '
    "vol. 43, no. 4, pp. 904-916, Apr. 1995, doi: 10.1109/78.376843.",
    'Generalized correlation with the phase transform (PHAT) from C. Knapp and G. Carter, "{knapp_carter}The '
    'generalized correlation method for estimation of time delay{end}," IEEE Transactions on Acoustics, Speech, '
    "and Signal Processing, vol. 24, no. 4, pp. 320-327, Aug. 1976, doi: 10.1109/TASSP.1976.1162830.",
    'Center-channel extraction from J. Paulus and M. Torcoli, "{paulus_torcoli}Geometrically-Motivated Primary-Ambient '
    'Decomposition With Center-Channel Extraction{end}," 2022 30th European Signal Processing Conference '
    "(EUSIPCO), Belgrade, Serbia, 2022, pp. 299-303, doi: 10.23919/EUSIPCO55093.2022.9909879.",
    'Multi-stage sampling rate synchronization from J. Schmalenstroeer, J. Heymann, L. Drude, C. Boeddecker and '
    'R. Haeb-Umbach, "{schmalenstroeer}Multi-stage coherence drift based sampling rate synchronization for acoustic '
    'beamforming{end}," 2017 IEEE 19th International Workshop on Multimedia Signal Processing (MMSP), Luton, 2017, '
    "pp. 1-6, doi: 10.1109/MMSP.2017.8122278.",
    'Choosing the dimension of a model from G. Schwarz, "{schwarz}Estimating the Dimension of a Model{end}," The '
    "Annals of Statistics, vol. 6, no. 2, pp. 461-464, Mar. 1978, doi: 10.1214/aos/1176344136.",
    'Correlation maximization-based sampling rate offset estimation from L. Wang and S. Doclo, "{wang_doclo}'
    'Correlation Maximization-Based Sampling Rate Offset Estimation for Distributed Microphone Arrays{end}," IEEE/ACM '
    "Transactions on Audio, Speech, and Language Processing, vol. 24, no. 3, pp. 571-582, Mar. 2016, "
    "doi: 10.1109/TASLP.2016.2517326.",
    'Averaging over short, modified periodograms from P. Welch, "{welch}The use of fast Fourier transform for the '
    'estimation of power spectra: A method based on time averaging over short, modified periodograms{end}," IEEE '
    "Transactions on Audio and Electroacoustics, vol. 15, no. 2, pp. 70-73, Jun. 1967, doi: 10.1109/TAU.1967.1161901.",
]
THIRD_PARTY = THIRD_PARTY_SOFTWARE + THIRD_PARTY_PAPERS
ABOUT_OK = "OK"

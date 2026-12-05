"""Every piece of text the user can see, in one place. No Qt.

Templates use str.format with named fields, e.g. SAVE_CHANGES.format(name=...). "&" in menu text marks the
Alt-key letter. Error messages from Python itself (like OSError's strerror) are shown as they come.
"""

APP_NAME = "stemgraph"
VERSION = "0.1.0"  # semantic versioning; the one place the version is defined
UNTITLED = "Untitled"
WINDOW_TITLE = "{name}[*] - {app}"  # [*] is where Qt shows the unsaved-changes marker

# --- Nodes ---

NODE_INPUT = "Input"
NODE_OUTPUT = "Output"
NODE_SPLIT_CENTER_SIDE = "Split Center/Side"
NODE_INVERT = "Invert"
NODE_MIX = "Mix"
NODE_ALIGN = "Align"
NODE_SUBTRACT = "Subtract"
NODE_MVSEP = "MVSEP"
NODE_GAIN = "Gain"
NODE_PAN = "Pan"
NODE_MATCH = "Match Level"
NODE_MAP_CHANNELS = "Map Channels"
PORT_AUDIO = "audio"
PORT_REFERENCE = "reference"
PORT_MINUS = "minus"
# A Subtract's output beside each minus: what it took away for that minus (all of them added to the first output, the
# audio, give back the audio input)
PORT_SUBTRACTED = "subtracted"
PORT_CENTER = "center"
PORT_SIDE = "side"
NAME_CAPTION = "Name:"
ALGORITHM_CAPTION = "Algorithm:"
ALGORITHM_AUTO = "Auto"
ALGORITHM_PAULUS_TORCOLI = "Paulus–Torcoli"
ALGORITHM_MID_SIDE = "Mid/side"
AUTO_LIST_LABEL = "Auto ({choice})"  # Auto in an opened dropdown, naming what it currently stands for
DEFAULT_LIST_LABEL = "{choice} (default)"  # a project setting's default, in its opened dropdown
AUTO_SETTINGS_LIST_LABEL = "Auto ({choice}, defaults)"  # the same for an Auto that hides the settings below
AUTO_SETTINGS_TIP = "Uses the recommended settings. Choose another option to change them."
ALGORITHM_PAULUS_TORCOLI_TIP = "Side output is stereo"
ALGORITHM_MID_SIDE_TIP = "Side output is mono, inverted on the right"
CHANNELS_CAPTION = "Channels:"
GAIN_CAPTION = "Gain:"
DB_SUFFIX = " dB"  # after a level in its number box: "-6.0 dB"
PAN_CAPTION = "Pan:"
PAN_TIP = "Turns down the channel on the other side, until hard left or right silences it"
# A pan position in its number box: "30L", "C", "30R". These letters can also be typed before the number: "L30".
PAN_LEFT_LETTER = "L"
PAN_RIGHT_LETTER = "R"
PAN_CENTER_LETTER = "C"
CHANNELS_BOTH = "Both"
CHANNELS_LEFT = "Left"
CHANNELS_RIGHT = "Right"
CHANNELS_BOTH_TIP = "Inverts both channels"
CHANNELS_LEFT_TIP = "Inverts only the left channel"
CHANNELS_RIGHT_TIP = "Inverts only the right channel"
LEFT_CAPTION = "Left:"  # a Map Channels node's: what its output's left channel is taken from
RIGHT_CAPTION = "Right:"
CHANNELS_MONO = "Mono"
TAKES_LEFT_TIP = "Takes the input's left channel"
TAKES_RIGHT_TIP = "Takes the input's right channel"
TAKES_MONO_TIP = "Takes the average of the input's two channels"
# How an Align or Subtract lines the audio up: by a lag, or with drift correction, also a change of speed
ALIGNMENT_CORRELATION = "Correlation"
ALIGNMENT_DRIFT = "Drift correction"
ALIGNMENT_CORRELATION_TIP = "Finds the best lag, without changing the speed"
ALIGNMENT_DRIFT_TIP = "Also corrects a speed difference of up to 0.1%, as between two recorders' clocks"
PRECISION_CAPTION = "Precision:"  # how finely correlation finds the lag
PRECISION_SUBSAMPLE = "Sub-sample"
PRECISION_WHOLE_SAMPLE = "Whole sample"
PRECISION_SUBSAMPLE_TIP = "Finds the best lag to a fraction of a sample"
PRECISION_WHOLE_SAMPLE_TIP = "Finds the best whole-sample lag"
DRIFT_CAPTION = "Drift mode:"  # how drift correction searches
DRIFT_FAST = "Fast"
DRIFT_EXHAUSTIVE = "Exhaustive"
DRIFT_FAST_TIP = "Finds the speed and lag in seconds"
DRIFT_EXHAUSTIVE_TIP = "Searches every speed difference up to 0.1% for the best match; may take several minutes"
WHITEN = "Whiten"  # an Align's or Subtract's checkbox: GCC-PHAT rather than plain correlation
WHITEN_TIP = "Weighs every frequency equally, which handles mixing differences better"
POLARITY_CAPTION = "Polarity:"
POLARITY_MATCH = "Match"
POLARITY_KEEP = "Keep"
POLARITY_MATCH_TIP = "Matches the polarity of the reference"
POLARITY_KEEP_TIP = "Keeps the polarity as is"
ALIGN_FIRST = "Align first"  # a Subtract's checkbox
ALIGN_FIRST_TIP = "Align the audio before subtracting"
MATCH_LEVEL = "Match level"  # a Subtract's checkbox
MATCH_LEVEL_TIP = "Scales what's subtracted to leave as little of it behind as possible"
CATEGORY_CAPTION = "Category:"  # an MVSEP node's model group
MODEL_CAPTION = "Model:"
MODEL_HELP_TIP = "Open MVSEP's page about this model"
MODEL_NO_HELP_TIP = "MVSEP has no page about this model"
OPTION_CAPTION = "{label}:"  # an MVSEP model's option, captioned with MVSEP's name for it
CHOOSE_CATEGORY = "Choose…"
CHOOSE_MODEL = "Choose a category first"
PAID_TAG = "Paid"  # on an MVSEP node's title bar
PAID_TIP = ("Running this node on MVSEP costs credits from your MVSEP account. Each build that runs it shows the "
            "cost and asks you to confirm first; a result from an earlier build is reused.")
MVSEP_MODELS_LOADING = "Loading MVSEP models…"
MVSEP_MODELS_UNAVAILABLE = "Couldn't load MVSEP's models."
MODEL_REMOVED = "{name} (no longer offered)"
MODEL_REMOVED_TIP = ("MVSEP no longer offers this model. A build can still use its result if it has been run before; "
                     "otherwise, choose another model.")
ADD_INPUT = "Add input"  # the empty input below the connected ones of a growing input (a Mix's, an Align's audio)
CHOOSE_FILE = "Choose file…"
EMPTY_HINT = "Drop audio files here, or right-click and choose Add Inputs…"  # on an empty canvas

# --- Project settings ---

PROJECT_SETTINGS_HEADING = "Project Settings"
PROJECT_SETTINGS_CLOSE = "Close"
RATE_CAPTION = "Sample rate:"
RATE_44100 = "44.1 kHz"
RATE_48000 = "48 kHz"
RATE_88200 = "88.2 kHz"
RATE_96000 = "96 kHz"
RATE_176400 = "176.4 kHz"
RATE_192000 = "192 kHz"
RATE_44100_TIP = "CD quality, and the rate of most music releases"
RATE_48000_TIP = "The usual rate for video and recording"
RATE_88200_TIP = "High resolution; builds take about twice as long"
RATE_96000_TIP = "High resolution; builds take about twice as long"
RATE_176400_TIP = "Very high resolution; builds take about four times as long and need much more memory"
RATE_192000_TIP = "Very high resolution; builds take about four times as long and need much more memory"
RESAMPLING_CAPTION = "Resampling quality:"
RESAMPLING_LOW = "Low"
RESAMPLING_MEDIUM = "Medium"
RESAMPLING_HIGH = "High"
RESAMPLING_EXACT = "Exact"
RESAMPLING_LOW_TIP = "Fast, but may leave a little audible residue when subtracting"
RESAMPLING_MEDIUM_TIP = "Fast, and nearly as precise as High"
RESAMPLING_HIGH_TIP = "Fast, and inaudibly different from Exact, but leaves out the top kHz below the Nyquist frequency"
RESAMPLING_EXACT_TIP = "Ideal band-limited resampling, exact to rounding; much slower"

# --- Canvas controls ---

EDIT_MODE_TIP = "Edit mode (V)"
DRAG_MODE_TIP = "Drag mode (H, or hold Space)"
ZOOM_OUT_TIP = "Zoom out (Ctrl+-)"
RESET_ZOOM_TIP = "Reset zoom to 100% (Ctrl+0)"
ZOOM_IN_TIP = "Zoom in (Ctrl+=)"
ZOOM_PERCENT = "{percent}%"
BUILD_BUTTON = "Build"
BUILD_TIP = "Build (Ctrl+B)"

# --- Menus ---

MENU_FILE = "&File"
MENU_NEW = "&New"
MENU_OPEN = "&Open…"
MENU_OPEN_RECENT = "Open &Recent"
MENU_CLEAR_RECENT = "&Clear Recent"
MENU_SAVE = "&Save"
MENU_SAVE_AS = "Save &As…"
MENU_EXIT = "E&xit"
MENU_EDIT = "&Edit"
MENU_UNDO = "&Undo"
MENU_REDO = "&Redo"
MENU_CUT = "Cu&t"
MENU_COPY = "&Copy"
MENU_PASTE = "&Paste"
MENU_ADD_NODE = "Add &Node"
MENU_ADD_INPUTS = "Add &Inputs…"
MENU_DUPLICATE = "&Duplicate"
MENU_DELETE = "De&lete"
MENU_SELECT_ALL = "Select &All"
MENU_VIEW = "&View"
MENU_ZOOM_IN = "Zoom &In"
MENU_ZOOM_OUT = "Zoom &Out"
MENU_ACTUAL_SIZE = "&100%"
MENU_ZOOM_TO_FIT = "Zoom to &Fit"
MENU_EDIT_MODE = "&Edit Mode"
MENU_DRAG_MODE = "&Drag Mode"
MENU_PROJECT_SETTINGS = "&Project Settings…"
MENU_SETTINGS = "Se&ttings…"
MENU_BUILD_ACTION = "&Build…"
RECENT_ITEM = "{number} {name}"
RECENT_ITEM_FOLDER = "{name} ({folder})"  # when two recent projects have the same name
MENU_HELP = "&Help"
MENU_ABOUT = "&About"

# --- Start window and About ---

VERSION_LABEL = "Version {version}"
START_NEW = "New"
START_OPEN = "Open…"
START_RECENT_HEADING = "Recent"
NO_RECENT = "No recent projects."
# Rich text: {license} is a link to the license; {github} opens a link to the source code and {end} closes it
CREDITS = "stemgraph © 2026 Julian Lachniet. Licensed under the {license}. Source code on {github}GitHub{end}."
LICENSE_NAME = "GNU General Public License v3.0"
ABOUT_THIRD_PARTY_HEADING = "Third-party credits"
# Rich text: {qt}, {numpy} etc. open a link (to the URL of that name in welcome.py) and {end} closes it.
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
THIRD_PARTY_SOFTWARE = [
    "{keyring}keyring{end}, MIT license, with {jaraco}jaraco.classes, jaraco.context and jaraco.functools{end}, MIT "
    "license, {more_itertools}more-itertools{end}, MIT license, and {pywin32_ctypes}pywin32-ctypes{end}, BSD license",
    "{numpy}NumPy{end}, BSD license",
    "{soundfile}python-soundfile{end}, BSD license, with {libsndfile}libsndfile{end}, LGPL v2.1, {flac}FLAC{end}, BSD "
    "license, {lame}LAME{end}, LGPL v2, {mpg123}mpg123{end}, LGPL v2.1, {vorbis}Ogg Vorbis{end}, BSD license, and "
    "{opus}Opus{end}, BSD license",
    "{soxr}python-soxr{end}, LGPL v2.1, with {libsoxr}libsoxr{end}, LGPL v2.1, and {pffft}PFFFT{end}, FFTPACK license",
    "{qt}Qt for Python{end} (PySide6), LGPL v3",
    "{radix_icons}Radix Icons{end} and {radix_colors}Radix Colors{end}, MIT license",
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
    'Correlation maximization-based sampling rate offset estimation from L. Wang and S. Doclo, "{wang_doclo}'
    'Correlation Maximization-Based Sampling Rate Offset Estimation for Distributed Microphone Arrays{end}," IEEE/ACM '
    "Transactions on Audio, Speech, and Language Processing, vol. 24, no. 3, pp. 571-582, Mar. 2016, "
    "doi: 10.1109/TASLP.2016.2517326.",
]
THIRD_PARTY = THIRD_PARTY_SOFTWARE + THIRD_PARTY_PAPERS
ABOUT_OK = "OK"

# --- File dialogs ---

OPEN_PROJECT_TITLE = "Open Project"
SAVE_PROJECT_TITLE = "Save Project As"
PROJECT_FILTER = "stemgraph Project Files (*{extension})"
ALL_FILES_FILTER = "All Files (*)"
CHOOSE_AUDIO_TITLE = "Choose Audio File"
CHOOSE_AUDIO_FILES_TITLE = "Add Inputs"
AUDIO_FILES_FILTER = "Audio Files ({patterns})"
EXPORT_FOLDER_TITLE = "Export To"

# --- Project files ---

SAVE_CHANGES = "Save changes to {name}?"
DONT_SAVE = "Don't Save"
PROJECT_NOT_FOUND = "{file} couldn't be found.\n\n{path}"
CANT_OPEN = "Couldn't open {file}.\n\n{reason}"
NO_AUDIO_FILES = "No audio files to add."
CANT_SAVE = "Couldn't save {file}.\n\n{reason}"
NOT_A_PROJECT_OR_DAMAGED = "The file isn't a stemgraph project, or it is damaged."
NOT_A_PROJECT = "The file isn't a stemgraph project."
NEWER_VERSION = "The file was saved by a newer version of stemgraph."
INVALID_VALUE = "The file contains an invalid value."
INVALID_NODE = "The file contains an invalid node."
INVALID_CONNECTION = "The file contains an invalid connection."
UNKNOWN_NODE = "The file contains an unknown type of node: {type}."

# --- Audio files ---

AUDIO_UNREADABLE = "{file} couldn't be read as audio."
AUDIO_TOO_MANY_CHANNELS = "{file} has too many channels: (has {channels}, expected 1 or 2)"

# --- Settings ---

SETTINGS_HEADING = "Settings"
SETTINGS_CLOSE = "Close"
NEW_PROJECT_SETTINGS_HEADING = "New project default settings:"
MVSEP_SETTINGS_HEADING = "MVSEP:"
API_KEY_CAPTION = "API key:"
API_KEY_PLACEHOLDER = "Paste your key"
API_KEY_SAVED_PLACEHOLDER = "Saved (ends in {hint})"
API_KEY_SAVED_PLACEHOLDER_SHORT = "Saved"
# Rich text: {link} opens a link to MVSEP's API key page and {end} closes it
API_KEY_HELP = ("Using MVSEP costs credits from your MVSEP account. Get your API key at "
                "{link}mvsep.com/user-api{end}.")
API_KEY_SAVE = "Save"
API_KEY_REMOVE = "Remove"
API_KEY_CHECKING = "Checking your MVSEP account…"
API_KEY_ACCOUNT = "MVSEP account {name}: {credits} credits. Premium is {premium}."
API_KEY_ACCOUNT_NO_NAME = "MVSEP account: {credits} credits. Premium is {premium}."
PREMIUM_ON = "on"
PREMIUM_OFF = "off; turn it on at mvsep.com to use MVSEP nodes"
API_KEY_SAVED_UNCHECKED = "Saved, but couldn't check it: {reason}"
API_KEY_NONE = "No API key saved."
API_KEY_REMOVED = "Removed your API key."
KEY_STORE_FAILED = "Couldn't use your system's password store to keep the API key."
CACHE_SETTINGS_HEADING = "Saved MVSEP results:"
CACHE_LIMIT_CAPTION = "Size limit:"
CACHE_LIMIT_CHOICE = "{size} GB"
CACHE_NO_LIMIT = "No limit"
CACHE_HELP = ("stemgraph keeps every MVSEP result on this computer, so nothing is paid for twice. Past the size "
              "limit, the results used longest ago go to the Recycle Bin.")
CACHE_USAGE_COUNTING = "Counting…"
CACHE_USAGE = "{count} results, {size} GB."
CACHE_USAGE_ONE = "1 result, {size} GB."
CACHE_USAGE_NONE = "No results saved."
CACHE_USAGE_CREDITS = " MVSEP charged {credits} credits for them."  # appended to CACHE_USAGE when known
CACHE_OPEN_FOLDER = "Open Folder"
CACHE_CLEAR = "Clear…"
CACHE_LIMIT_CONFIRM = ("{count} saved MVSEP results ({size} GB) will go to the Recycle Bin. Using them again will cost "
                       "credits unless you restore them from there first.")
CACHE_LIMIT_CONFIRM_ONE = ("1 saved MVSEP result ({size} GB) will go to the Recycle Bin. Using it again will cost "
                           "credits unless you restore it from there first.")
CACHE_LIMIT_BUTTON = "Move to Recycle Bin"
CACHE_CLEAR_CONFIRM = ("All {count} saved MVSEP results ({size} GB) will go to the Recycle Bin. Using them again will "
                       "cost credits unless you restore them from there first.")
CACHE_CLEAR_CONFIRM_CREDITS = " MVSEP charged {credits} credits for them."  # appended to CACHE_CLEAR_CONFIRM
CACHE_CLEAR_BUTTON = "Move to Recycle Bin"
CACHE_EVICT_FAILED = ("{count} saved MVSEP results couldn't be moved to the Recycle Bin, so they're still saved. The "
                      "Recycle Bin may be turned off or too small for them.")

# --- MVSEP ---

MVSEP_UNREACHABLE = "Couldn't connect to MVSEP. Check your internet connection."
MVSEP_UNAVAILABLE = "MVSEP is unavailable at the moment (error {status}). Try again later."
MVSEP_BAD_REPLY = "MVSEP sent a reply stemgraph doesn't understand."
MVSEP_BAD_KEY = "MVSEP didn't accept your API key. Get your current key at {url} and enter it in Settings."
MVSEP_REFUSED = "MVSEP refused: {reason}"
MVSEP_MAYBE_CHARGED = ("The connection to MVSEP was lost after the audio was sent, so it may have started processing "
                       "it and charged for it. Check your history at mvsep.com.")
MVSEP_DOWNLOAD_GONE = "MVSEP no longer has the result files."

# --- Build dialog ---

BUILD_TITLE = "Build {name}"
BUILD_OUTPUTS_HEADING = "Outputs to build:"
BUILD_OUTPUTS_TIP = "Ctrl-click to add or remove one, Shift-click or drag to choose a run of them, Ctrl+A for all"
BUILD_FOLDER_CAPTION = "Folder:"
BUILD_BROWSE = "Browse…"
BUILD_OK = "Build"
BUILD_FORMAT_CAPTION = "Format:"
# {format} is a FORMAT_ label, {rate} and {target} RATE_ labels: "MP3 can't be 96 kHz, so files will be resampled to
# 48 kHz."
BUILD_RESAMPLED = "{format} can't be {rate}, so files will be resampled to {target}."
FORMAT_WAV = "WAV"
FORMAT_FLAC = "FLAC"
FORMAT_MP3 = "MP3"
FORMAT_VORBIS = "Ogg Vorbis"
FORMAT_OPUS = "Opus"
FORMAT_WAV_TIP = "Uncompressed; opens anywhere"
FORMAT_FLAC_TIP = "Lossless and about half the size of WAV"
FORMAT_MP3_TIP = "Lossy; plays almost anywhere"
FORMAT_VORBIS_TIP = "Lossy; smaller than MP3 at the same quality"
FORMAT_OPUS_TIP = "Lossy; the smallest at the same quality. Always 48 kHz."
DEPTH_CAPTION = "Bit depth:"
DEPTH_16_LABEL = "16-bit"
DEPTH_24_LABEL = "24-bit"
DEPTH_FLOAT_LABEL = "32-bit float"
DEPTH_16_TIP = "CD quality"
DEPTH_24_TIP = "Studio quality"
DEPTH_FLOAT_TIP = "Keeps peaks above 0 dBFS, and every detail of the build's audio"
FLAC_LEVEL_CAPTION = "Compression:"
FLAC_LEVELS = {0: "0 (fastest)", 8: "8 (smallest)"}  # labels of some FLAC levels; the rest are just the number
FLAC_LEVEL_TIP = "Higher levels make slightly smaller files, more slowly. All are lossless."
BITRATE_MODE_CAPTION = "Bitrate mode:"
BITRATE_CONSTANT = "Constant"
BITRATE_VARIABLE = "Variable"
BITRATE_CONSTANT_TIP = "The same bitrate throughout"
BITRATE_VARIABLE_TIP = "More bits where the audio needs them; usually smaller files at the same quality"
BITRATE_CAPTION = "Bitrate:"
KBPS = "{kbps} kbps"
QUALITY_CAPTION = "Quality:"
MP3_QUALITY = "V{level} (about {kbps} kbps)"
MP3_QUALITY_TIP = "LAME's variable bitrate quality: V0 is the best"
VORBIS_QUALITY = "{level} (about {kbps} kbps)"
VORBIS_QUALITY_TIP = "Vorbis quality: 10 is the best"

# --- Before building ---

CANT_BUILD_YET = "The project couldn't be built:\n\n{problems}"
PROBLEM_ITEM = "• {problem}"
NOTHING_TO_BUILD = "No output nodes are present"
NOTHING_CHOSEN = "No outputs are chosen to build."
OUTPUT_NOT_CONNECTED = 'Output "{output}" has nothing connected to it.'
NODE_NOT_CONNECTED = "A {node} node has nothing connected to its input."
NODE_INPUT_NOT_CONNECTED = "The {port} input of {node} has nothing connected to it."  # for nodes with several
NODE_NOTHING_CONNECTED = "A {node} node has nothing connected to it."  # for nodes whose inputs grow
INPUT_NO_FILE = 'Input "{input}" has no file chosen.'
INPUT_PROBLEM = 'Input "{input}": {problem}'
INPUT_FILE_NOT_FOUND = "{file} couldn't be found."
NUMBERED_NAME = "{name} {number}"  # a default Output name already taken: "Song center 2"
OUTPUT_NAME_TOO_LONG = 'Output "{output}" has a name too long for a file name.'
OUTPUTS_CLASH = 'Outputs "{first}" and "{second}" would both be saved as {file}.'
SEPARATE_NO_MODEL = "A {node} node has no model chosen."
SEPARATE_MODEL_REMOVED = ("MVSEP no longer offers the model \"{model}\", and there's no saved result of it for "
                          "{source}. Choose another model.")
SEPARATE_OPTION_REMOVED = 'MVSEP no longer offers the {option} chosen for "{model}". Choose another.'
SEPARATE_NO_CATALOG = ("MVSEP's list of models couldn't be loaded, so {source} can't be processed with "
                       '"{model}". Check your internet connection.')
SEPARATE_OUTPUT_GONE = '"{model}" no longer makes the {output} output connected to it.'
SEPARATE_NO_KEY = "Using MVSEP needs your MVSEP API key. Enter it in File › Settings."
SEPARATE_TOO_LONG = "{source} is longer than MVSEP's limit of {minutes} minutes a file."
SEPARATE_TOO_BIG = "{source} would be larger than MVSEP's limit of {size} MB a file, as a 32-bit WAV."
REPLACE_ONE = "This file already exists in the export folder:\n\n{files}\n\nReplace it?"
REPLACE_MANY = "These files already exist in the export folder:\n\n{files}\n\nReplace them?"
REPLACE_ITEM = "    {file}"
REPLACE_BUTTON = "Replace"

# --- Confirming what a build costs ---

PAID_TITLE = "Confirm MVSEP Credits"
PAID_INTRO = "This build uses MVSEP, which costs credits from your MVSEP account:"
PAID_AUDIO = "Audio"
PAID_MODEL = "Model"
PAID_LENGTH = "Length"
PAID_CREDITS = "Credits"
PAID_LENGTH_VALUE = "{minutes}:{seconds:02d}"
PAID_ALREADY_PAID = "already paid"  # an MVSEP job an earlier build started, picked up again
PAID_AT_MOST = "up to {value}"  # a length or cost that may turn out lower, as after an Align
PAID_TOTAL = "Total: {credits} credits (approximately {money})"
PAID_TOTAL_ONE = "Total: 1 credit (approximately {money})"
PAID_TOTAL_AT_MOST = "Total: up to {credits} credits (approximately {money})"
PAID_TOTAL_AT_MOST_ONE = "Total: up to 1 credit (approximately {money})"
PAID_AT_MOST_NOTE = ('Aligning can make audio longer, by as much as only the build finds out, so "up to" is the most '
                     "it can cost. MVSEP charges for the length the audio turns out to be.")
PAID_UPLOAD = "Your audio will be uploaded to MVSEP."
PAID_EVICTED = ("{source} was processed this way before, but the result was moved to the Recycle Bin on {date} to "
                "stay within the size limit in Settings. Restore it from there to use it again for free.")
PAID_CHECKING = "Checking your MVSEP account…"
PAID_BALANCE = "Your MVSEP balance: {credits} credits."
PAID_PREMIUM_OFF = ("Premium is off in your MVSEP account, so MVSEP wouldn't use your credits and would send 16-bit "
                    "files. Turn premium on at mvsep.com, then try again.")
PAID_NOT_ENOUGH = ("Your MVSEP balance is {credits} credits, less than this build costs. Buy credits at "
                   "mvsep.com, then try again.")
PAID_RETRY = "Try Again"
PAID_BUTTON = "Pay and Build"
PAID_BUTTON_WAIT = "Pay and Build ({seconds})"

# --- Building ---

PROGRESS_TITLE = "Building {name}"
STEP_COUNT = "Step {done}/{total}"
STEP_COUNT_ACTIVITY = "Step {done}/{total} · {activity}"  # {activity} is an ACTIVITY_ text: what the build waits on
ACTIVITY_READING = "reading files"
ACTIVITY_PROCESSING = "processing"
ACTIVITY_WRITING = "writing files"
ACTIVITY_UPLOAD = "uploading to MVSEP"
ACTIVITY_QUEUED = "in MVSEP's queue"
ACTIVITY_QUEUE_POSITION = "in MVSEP's queue (#{position})"
ACTIVITY_SEPARATING = "MVSEP is separating"
ACTIVITY_DOWNLOAD = "downloading from MVSEP"
STARTING = "Starting…"
OPEN_FOLDER = "Open Folder"
DONE = "Done"
CANCELLED = "Cancelled"
BUILD_FAILED = "Build failed"
CANCELLING = "Cancelling after this step…"

STEP_LOAD = "Loading {file}"
STEP_RESAMPLE = "Resampling {file} from {rate} Hz to {target} Hz ({method})"
METHOD_SOXR = "soxr, {quality} quality"  # {quality} is a RESAMPLING_ label, lower-cased: "soxr, high quality"
METHOD_EXACT = "exact"
STEP_SPLIT = "Splitting {source} into center and side"
STEP_INVERT = "Inverting {source}"
STEP_SWAP = "Swapping the channels of {source}"
STEP_COPY_CHANNEL = "Copying the {channel} channel of {source} to both channels"  # {channel} is CHANNEL_LEFT/RIGHT
STEP_MONO = "Mixing {source} down to mono"
STEP_REROUTE = "Rerouting the channels of {source}"  # a Map Channels node taking Mono on one side only
STEP_MIX = "Mixing {sources}"
STEP_GAIN = "Changing the level of {source} by {gain} dB"  # {gain} is signed: "+3", "−6"
STEP_PAN = "Panning {source} {pan}"  # {pan} is PAN_LEFT or PAN_RIGHT
STEP_ALIGN = "Aligning {source} to {reference}"
STEP_SUBTRACT = "Subtracting {minus} from {source}"  # {minus} names several as a Mix of them: "Vocals + Drums"
STEP_MATCH = "Matching the level of {source} to {reference}"
STEP_PREPARE = "Preparing {file}"
STEP_PREPARE_RESAMPLE = "Preparing {file}, resampled from {rate} Hz to {target} Hz ({method})"
STEP_LEVELS = "Checking levels"
STEP_WRITE = "Writing {file}"
STEP_SEND = "Preparing {source} for MVSEP ({model})"
STEP_RESUME = "Picking up the earlier MVSEP job for {source}"  # started by a build that didn't finish
STEP_COLLECT = "Waiting for MVSEP's result for {source}"
STEP_WAITING_MVSEP = "Waiting for MVSEP's results"  # for whichever of several separations comes first
STEP_CACHED = "Loading the saved MVSEP result for {source}"
SOURCE_OUTPUT = "{source} {port}"  # a split's output, as a source: "Song center"
SOURCE_INVERTED = "{source} inverted"  # an Invert's output, as a source: "Song inverted"
# A Map Channels node's output, as a source: "Song channels swapped", "Song left channel", "Song mono", and with Mono
# on one side only, "Song channels rerouted". Left as it is, it's named after its source.
SOURCE_SWAPPED = "{source} channels swapped"
SOURCE_CHANNEL = "{source} {channel} channel"  # {channel} is CHANNEL_LEFT or CHANNEL_RIGHT
SOURCE_MONO = "{source} mono"
SOURCE_REROUTED = "{source} channels rerouted"
CHANNEL_LEFT = "left"
CHANNEL_RIGHT = "right"
SOURCE_GAIN = "{source} {gain} dB"  # a Gain's output, as a source: "Vocals −6 dB", "Vocals +2.5 dB"
SOURCE_PAN = "{source} panned {pan}"  # a Pan's output, as a source: "Vocals panned 30% left", "Vocals panned center"
PAN_LEFT = "{percent}% left"
PAN_RIGHT = "{percent}% right"
PAN_CENTER = "center"
SOURCE_ALIGNED = "{source} aligned"  # an Align's output, as a source: "Vocals aligned"
# A Subtract's output, as a source, built up from its minuses: "Song − Vocals − Drums", and past MIX_NAMED_SOURCES of
# them, "Song − Vocals − 3 more".
SOURCE_SUBTRACTED = "{source} − {minus}"
SUBTRACT_MORE = "{source} − {count} more"
SOURCE_MATCHED = "{source} matched"  # a Match Level's output, as a source: "Vocals matched"
# A Mix's output, as a source, built up from its sources: "Drums + Bass", and past MIX_NAMED_SOURCES of them,
# "Drums + Bass + 4 more".
MIX_ADDED = "{mix} + {source}"
MIX_MORE = "{mix} + {count} more"

LOG_MONO = "{file} is mono; using it on both channels."
LOG_SLOW = "This step may take several minutes."  # logged as a step known to be slow starts
LOG_DRIFT_UNSURE = ("Couldn't measure the clock drift of {source} against {reference}, so it was aligned without "
                    "correcting drift.")
LOG_TURNED_DOWN = "Turned every file down by {db} dB."  # {db}: "3", "2.5"
LOG_LEFT_CLIPPING = "Left {files} to clip."  # {files}: "Vocals.wav", "Vocals.wav and Drums.wav", "3 files"
LOG_LEFT_LOUD = "Left {files} peaking above 0 dBFS."  # for 32-bit float files, which keep the peaks
FILES_COUNT = "{count} files"
FILES_TWO = "{first} and {second}"
LOG_ALIGN_SAVED = "Used the alignment of {source} to {reference} that an earlier build found."
LOG_ALIGN_LATER = "Moved {source} later by {samples} ({ms:.3f} ms)."
LOG_ALIGN_EARLIER = "Moved {source} earlier by {samples} ({ms:.3f} ms)."
LOG_ALIGN_ALREADY = "{source} already lines up with {reference}."
LOG_ALIGN_FASTER = "Sped {source} up by {ppm:.3f} ppm to match the clock of {reference}."
LOG_ALIGN_SLOWER = "Slowed {source} down by {ppm:.3f} ppm to match the clock of {reference}."
LOG_ALIGN_MIDDLE_LATER = "Moved the middle of {source} later by {samples} ({ms:.3f} ms)."
LOG_ALIGN_MIDDLE_EARLIER = "Moved the middle of {source} earlier by {samples} ({ms:.3f} ms)."
LOG_ALIGN_ONE_SAMPLE = "1 sample"
LOG_ALIGN_SAMPLES = "{count} samples"
LOG_ALIGN_INVERTED = "Inverted {source} to match the polarity of {reference}."
LOG_ALIGN_OPPOSITE = "{source} has the opposite polarity to {reference}; left as it is."
LOG_ALIGN_NOTHING_IN_COMMON = "{source} has nothing in common with {reference}, so it was left as it is."
LOG_MATCH = "Changed the level of {source} by {gain} dB to match {reference}."  # {gain}: "+0.42", "−1.30"
LOG_MATCH_OPPOSITE = "{source} has the opposite polarity to {reference}; left as it is."
LOG_MATCH_NOTHING_IN_COMMON = ("{source} is silent or has nothing in common with {reference}, so its level was left as "
                               "it is.")
LOG_UPLOADING ="Uploading {source} to MVSEP ({model}, {size} MB)…"
LOG_UPLOAD_PROGRESS = "Uploaded {percent}% of {source}…"
LOG_UPLOADED = "Uploaded {source}."
LOG_QUEUED = "{source} is number {position} in MVSEP's queue."
LOG_SEPARATING = "MVSEP is processing {source}…"
LOG_SEPARATED = "MVSEP processed {source}."
LOG_DOWNLOADING = "Downloading output {number} of {count} for {source} ({output})…"
LOG_DOWNLOADED = "Downloaded MVSEP's result for {source}: {stems}."
LOG_MORE_OUTPUTS = ("MVSEP also returned outputs of {source} that its node didn't list: {stems}. The node gets them "
                    "once the build ends.")
LOG_NOT_FLOAT = ("MVSEP sent the {stem} output for {source} as {subtype} rather than 32-bit float, so its loudest "
                 "peaks may be clipped.")
LOG_CHARGED = "MVSEP charged {credits} credits for {source}."
LOG_CHARGED_ONE = "MVSEP charged 1 credit for {source}."
LOG_NOT_FINITE = "The {stem} output MVSEP sent for {source} had samples that weren't numbers, which are now silent."
LOG_EVICTED = ("Moved {count} saved MVSEP results used longest ago ({size} GB) to the Recycle Bin, to stay within the "
               "{limit} GB limit in Settings.")
LOG_EVICTED_ONE = ("Moved the saved MVSEP result used longest ago ({size} GB) to the Recycle Bin, to stay within the "
                   "{limit} GB limit in Settings.")
LOG_EVICT_FAILED = ("{count} saved MVSEP results couldn't be moved to the Recycle Bin to stay within the limit in "
                    "Settings, so they're still saved. The Recycle Bin may be turned off or too small for them.")
LOG_LOW_DISK = ("Your drive has only {free} GB free. Saved MVSEP results take {size} GB of it; you can lower their "
                "size limit in Settings.")
LOG_SEPARATION_LEFT_RUNNING = ("MVSEP is still processing {source}. The next build will use its result, at no further "
                               "cost.")
LOG_CANCELLED = "Cancelled. No files were written."
LOG_DONE = "Done."  # starts the last line of a build that finished; only it is green
LOG_DONE_ONE = LOG_DONE + " Wrote 1 file to {folder}."
LOG_DONE_MANY = LOG_DONE + " Wrote {count} files to {folder}."
CANT_WRITE_FILE = "Couldn't write {file}: {reason}."
CANT_ENCODE = "Couldn't encode {file}: {reason}."

# --- Clipping ---

CLIP_TITLE = "Clipping"
CLIP_ONE = "This file would clip:"
CLIP_MANY = "These files would clip:"
CLIP_ONE_FLOAT = "This file peaks above 0 dBFS:"
CLIP_MANY_FLOAT = "These files peak above 0 dBFS:"
CLIP_FILE = "{file}"
CLIP_PEAK = "+{db:.2f} dBFS"
CLIP_FLOAT_NOTE = "32-bit float files keep these peaks, but most players and apps will clip them."
CLIP_GAIN_CAPTION = "Turn every file down by:"
CLIP_RESULT = "The loudest file will then peak at {db} dBFS."  # {db}: "−0.04", "+0.50"
CLIP_TURN_DOWN = "Turn Down"
CLIP_LET_CLIP = "Let Clip"
CLIP_KEEP = "Keep Peaks"  # Let Clip, for 32-bit float files
CANT_WRITE_FOLDER = "Couldn't write to the export folder: {reason}."
NO_MEMORY_LOAD = "There isn't enough memory to load {file}."
NO_MEMORY_RESAMPLE = "There isn't enough memory to resample {file}."
NO_MEMORY_SPLIT = "There isn't enough memory to split {source}."
NO_MEMORY_INVERT = "There isn't enough memory to invert {source}."
NO_MEMORY_CHANNELS = "There isn't enough memory to change the channels of {source}."
NO_MEMORY_GAIN = "There isn't enough memory to change the level of {source}."
NO_MEMORY_PAN = "There isn't enough memory to pan {source}."
NO_MEMORY_MIX = "There isn't enough memory to mix {sources}."
NO_MEMORY_ALIGN = "There isn't enough memory to align {source}."
NO_MEMORY_SUBTRACT = "There isn't enough memory to subtract {minus} from {source}."
NO_MEMORY_MATCH = "There isn't enough memory to match the level of {source}."
SEPARATE_LONGER_THAN_CONFIRMED = ("{source} turned out longer than expected: processing it would cost {credits} "
                                  "credits, more than the {confirmed} confirmed. Nothing was sent; build again to "
                                  "confirm the new cost.")
SEPARATION_FAILED = "MVSEP couldn't process {source}: {reason}"
SEPARATION_GONE = "MVSEP no longer has its result for {source}."
SEPARATION_EVICTED_GONE = ("The saved MVSEP result for {source} was moved to the Recycle Bin on {date}, and MVSEP no "
                           "longer has it. Restore it from the Recycle Bin to use it again for free, or build again to "
                           "pay for it again.")
SEPARATION_NO_AUDIO = "MVSEP's result for {source} has no WAV files."
SEPARATION_UNREADABLE = "The {stem} output MVSEP sent for {source} can't be read."
SEPARATION_MISSING = "The saved MVSEP result for {source} can no longer be found."
SEPARATION_OUTPUT_MISSING = "MVSEP's result for {source} has no {output} output. It has: {outputs}."
CANT_WRITE_TEMP = "Couldn't write {source} to a temporary file to send to MVSEP: {reason}."
MVSEP_NO_REASON = "MVSEP gave no reason"
NO_MEMORY_WRITE = "There isn't enough memory to write {file}."
NO_MEMORY_COLLECT = "There isn't enough memory to load MVSEP's result for {source}."
NO_MEMORY_BUILD = "There isn't enough memory to finish the build."

"""The text of the Build dialog, of the checks before a build, and of the clipping prompt. No Qt."""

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

"""Export file formats: what each is called, its options, and writing audio in it. No Qt.

Every format is written by libsndfile (through python-soundfile), which bundles the encoders: libFLAC, LAME,
libvorbis and libopus. Its compression level, a number from 0 (best) to 1 (smallest), stands for a different
setting in each; the functions below turn each option into it, following libsndfile 1.2.2's own conversions.
"""

from dataclasses import dataclass, field

import numpy as np
import soundfile

from dsp import audio
from strings import build_text

# Formats
WAV = "wav"
FLAC = "flac"
MP3 = "mp3"
VORBIS = "vorbis"
OPUS = "opus"

# Bit depths
DEPTH_16 = "16"
DEPTH_24 = "24"
DEPTH_FLOAT = "float"

# MP3 bitrate modes
CONSTANT = "constant"
VARIABLE = "variable"

MP3_RATES = (32000, 44100, 48000)  # the MPEG-1 rates, of those LAME takes; others are resampled (see Export.file_rate)
OPUS_RATE = 48000  # the only one of Opus's rates that keeps the whole audible band


@dataclass(frozen=True)
class Option:
    caption: str
    choices: tuple[tuple[str, str, str], ...]  # (value, label, tip), in menu order, as in graph.CHOICES
    default: str


def _kbps(values: tuple[int, ...]) -> tuple[tuple[str, str, str], ...]:
    return tuple((str(kbps), build_text.KBPS.format(kbps=kbps), "") for kbps in values)


# Every format's options, by name. A name is the format's own, so that switching formats keeps each one's choices.
# The format is FLAC by default, and FLAC and WAV are 16-bit. The other defaults follow each codec's own documentation:
# - FLAC 5: flac's default, "tuned so that the default settings yield a good speed vs. compression tradeoff"
#   (https://xiph.org/flac/documentation_tools_flac.html).
# - MP3 V2: LAME's --preset standard, which "should generally be transparent to most people on most music"
#   (https://svn.code.sf.net/p/lame/svn/trunk/lame/doc/man/lame.1).
# - Vorbis 6: "Most people seeking very-near-CD-quality audio encode at a quality of 5 or, for lossless stereo
#   coupling, 6" (https://xiph.org/vorbis/faq/).
# - Opus 128 kbps: "Opus at 128 KB/s (VBR) is pretty much transparent" for stereo music
#   (https://wiki.xiph.org/Opus_Recommended_Settings).
OPTIONS = {
    "wav_depth": Option(build_text.DEPTH_CAPTION, (
        (DEPTH_16, build_text.DEPTH_16_LABEL, build_text.DEPTH_16_TIP),
        (DEPTH_24, build_text.DEPTH_24_LABEL, build_text.DEPTH_24_TIP),
        (DEPTH_FLOAT, build_text.DEPTH_FLOAT_LABEL, build_text.DEPTH_FLOAT_TIP),
    ), DEPTH_16),
    "flac_depth": Option(build_text.DEPTH_CAPTION, (
        (DEPTH_16, build_text.DEPTH_16_LABEL, build_text.DEPTH_16_TIP),
        (DEPTH_24, build_text.DEPTH_24_LABEL, build_text.DEPTH_24_TIP),
    ), DEPTH_16),
    "flac_level": Option(build_text.FLAC_LEVEL_CAPTION, tuple(
        (str(level), build_text.FLAC_LEVELS.get(level, str(level)), build_text.FLAC_LEVEL_TIP) for level in range(9)
    ), "5"),
    "mp3_mode": Option(build_text.BITRATE_MODE_CAPTION, (
        (CONSTANT, build_text.BITRATE_CONSTANT, build_text.BITRATE_CONSTANT_TIP),
        (VARIABLE, build_text.BITRATE_VARIABLE, build_text.BITRATE_VARIABLE_TIP),
    ), VARIABLE),
    "mp3_bitrate": Option(build_text.BITRATE_CAPTION, _kbps((128, 160, 192, 256, 320)), "320"),
    "mp3_quality": Option(build_text.QUALITY_CAPTION, tuple(
        (str(level), build_text.MP3_QUALITY.format(level=level, kbps=kbps), build_text.MP3_QUALITY_TIP)
        for level, kbps in enumerate((245, 225, 190, 175, 165, 130, 115))
    ), "2"),
    "vorbis_quality": Option(build_text.QUALITY_CAPTION, tuple(
        (str(level), build_text.VORBIS_QUALITY.format(level=level, kbps=kbps), build_text.VORBIS_QUALITY_TIP)
        for level, kbps in enumerate((64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 500))
    ), "6"),
    "opus_bitrate": Option(build_text.BITRATE_CAPTION, _kbps((64, 96, 128, 160, 192, 256)), "128"),
}


@dataclass(frozen=True)
class Format:
    label: str
    tip: str
    extension: str
    options: tuple[str, ...]  # its OPTIONS, top to bottom


FORMATS = {
    WAV: Format(build_text.FORMAT_WAV, build_text.FORMAT_WAV_TIP, ".wav", ("wav_depth",)),
    FLAC: Format(build_text.FORMAT_FLAC, build_text.FORMAT_FLAC_TIP, ".flac", ("flac_depth", "flac_level")),
    MP3: Format(build_text.FORMAT_MP3, build_text.FORMAT_MP3_TIP, ".mp3", ("mp3_mode", "mp3_bitrate", "mp3_quality")),
    VORBIS: Format(build_text.FORMAT_VORBIS, build_text.FORMAT_VORBIS_TIP, ".ogg", ("vorbis_quality",)),
    OPUS: Format(build_text.FORMAT_OPUS, build_text.FORMAT_OPUS_TIP, ".opus", ("opus_bitrate",)),
}
FORMAT_CHOICES = tuple((key, f.label, f.tip) for key, f in FORMATS.items())  # as Option.choices
# Options shown only while another is on one of its choices: by option, the option and the choices that show it.
SHOWN_ON = {"mp3_bitrate": ("mp3_mode", (CONSTANT,)), "mp3_quality": ("mp3_mode", (VARIABLE,))}


@dataclass
class Export:
    """A format to export in, with its options."""

    format: str = FLAC
    options: dict[str, str] = field(default_factory=dict)  # by name; one left out is its default

    def option(self, name: str) -> str:
        return self.options.get(name, OPTIONS[name].default)

    @property
    def extension(self) -> str:
        return FORMATS[self.format].extension

    @property
    def floating(self) -> bool:
        """Whether files are written as floating point, which keeps peaks above 0 dBFS."""
        return self.format == WAV and self.option("wav_depth") == DEPTH_FLOAT

    def shown_options(self) -> tuple[str, ...]:
        """The format's options that show for the choices made, top to bottom."""
        shown = []
        for name in FORMATS[self.format].options:
            if name in SHOWN_ON:
                other, choices = SHOWN_ON[name]
                if self.option(other) not in choices:
                    continue
            shown.append(name)
        return tuple(shown)

    def file_rate(self, rate: int) -> int:
        """The sample rate files are written at, for a project at `rate`: the project's, or for a format that can't
        hold it, the closest one it can that shares its base (44.1 or 48 kHz)."""
        if self.format == OPUS:
            return OPUS_RATE
        if self.format == MP3 and rate not in MP3_RATES:
            return 44100 if rate % 44100 == 0 else 48000
        return rate

    def with_option(self, name: str, value: str) -> "Export":
        return Export(self.format, {**self.options, name: value})

    def to_dict(self) -> dict:
        return {"format": self.format, **{name: self.option(name) for name in OPTIONS}}

    @classmethod
    def from_dict(cls, data) -> "Export":
        """An Export from `to_dict`'s data, each value that isn't one of its choices replaced by its default."""
        if not isinstance(data, dict):
            data = {}
        format_key = data.get("format")
        export = cls(format_key) if format_key in FORMATS else cls()
        for name, option in OPTIONS.items():
            value = data.get(name)
            if value in (choice[0] for choice in option.choices):
                export.options[name] = value
        return export


DEFAULT = Export()


# --- Compression levels, as libsndfile 1.2.2 reads them ---

def flac_level(level: int) -> float:
    """flac.c: FLAC's level is round(compression × 8)."""
    return level / 8


def mp3_constant_level(kbps: int) -> float:
    """mpeg_l3_encode.c: at MPEG-1 rates, the bitrate is 320 − compression × 288 kbps, truncated to whole kbps;
    the half kbps keeps the truncation from landing just below, and LAME takes the nearest bitrate it has."""
    return max(0.0, (320 - (kbps + 0.5)) / 288)


def mp3_variable_level(quality: int) -> float:
    """mpeg_l3_encode.c: LAME's VBR quality (V0–V9) is compression × 10."""
    return quality / 10


def vorbis_level(quality: int) -> float:
    """ogg_vorbis.c: Vorbis's quality, from 0 to 1 (the -q 0 to 10 of oggenc), is 1 − compression."""
    return 1 - quality / 10


def opus_level(kbps: int, channels: int) -> float:
    """ogg_opus.c: the bitrate per channel is 6 + (1 − compression) × 250 kbps."""
    per_channel = kbps * 1000 / channels
    return min(1.0, max(0.0, 1 - (per_channel - 6000) / 250000))


def _encoding(export: Export, channels: int) -> tuple[str, str, float | None, str | None]:
    """libsndfile's (format, subtype, compression level, bitrate mode) for an Export."""
    subtypes = {DEPTH_16: "PCM_16", DEPTH_24: "PCM_24", DEPTH_FLOAT: "FLOAT"}
    if export.format == WAV:
        return "WAV", subtypes[export.option("wav_depth")], None, None
    if export.format == FLAC:
        return "FLAC", subtypes[export.option("flac_depth")], flac_level(int(export.option("flac_level"))), None
    if export.format == MP3:
        if export.option("mp3_mode") == VARIABLE:
            return "MP3", "MPEG_LAYER_III", mp3_variable_level(int(export.option("mp3_quality"))), "VARIABLE"
        return "MP3", "MPEG_LAYER_III", mp3_constant_level(int(export.option("mp3_bitrate"))), "CONSTANT"
    if export.format == VORBIS:
        return "OGG", "VORBIS", vorbis_level(int(export.option("vorbis_quality"))), None
    return "OGG", "OPUS", opus_level(int(export.option("opus_bitrate")), channels), None


def write(path: str, samples: np.ndarray, rate: int, export: Export) -> None:
    """Write (frames × channels) audio to `path` as `export` says, at `rate` (see Export.file_rate). Samples past
    full scale are clipped, unless the format is floating point. Raises OSError if the file can't be written, or
    AudioError, with libsndfile's reason, if the encoder refuses the audio."""
    if export.floating:
        audio.write_wav(path, samples, rate)
        return
    samples = np.clip(audio.to_float32(samples), -1.0, 1.0)
    file_format, subtype, level, mode = _encoding(export, samples.shape[1])
    if file_format == "WAV":
        size = samples.shape[0] * samples.shape[1] * (2 if subtype == "PCM_16" else 3)
        if size > audio.MAX_WAV_DATA:
            file_format = "RF64"
    with open(path, "wb") as file:  # opened here, so that a file that can't be written raises OSError
        try:
            soundfile.write(file, samples, rate, subtype=subtype, format=file_format, compression_level=level,
                            bitrate_mode=mode)
        except soundfile.LibsndfileError as error:
            raise audio.AudioError(error.error_string) from None

"""Reading and writing audio files, and the simple processing steps: gain, pan, mixing and channel routing. No Qt.

Audio is handled as float64 arrays of shape (frames, 2) at the project's sample rate (RATE unless the project chooses
another; see graph.SETTINGS). It is rounded to float32 only once, when written.
"""

import math
import struct
from pathlib import Path

import numpy as np
import soundfile

from strings import file_text

RATE = 44100  # the default project sample rate
CHANNELS = 2


WAVE_FORMAT_IEEE_FLOAT = 3
NO_SIZE = 0xFFFFFFFF  # the largest 32-bit size; RF64 files put it where the real size is too big
MAX_WAV_DATA = NO_SIZE - 50  # the most audio a plain WAV holds: its RIFF size also counts 50 bytes of header


class AudioError(Exception):
    """A file that can't be read or written. The message is shown to the user."""


class Cancelled(Exception):
    """Raised by long operations when their `cancelled` callback returns True."""


# --- Reading ---


def info(path: str) -> tuple[int, int, int]:
    """(sample rate, channel count, frame count) of an audio file.

    Raises AudioError if it can't be read as audio, which includes files with no samples.
    """
    try:
        details = soundfile.info(path)
    except (soundfile.LibsndfileError, RuntimeError, OSError):
        details = None
    if details is None or details.frames <= 0:
        raise AudioError(file_text.AUDIO_UNREADABLE.format(file=Path(path).name))
    return details.samplerate, details.channels, details.frames


def read(path, name: str | None = None) -> tuple[np.ndarray, int, int]:
    """Read an audio file as float64 stereo. Returns (frames × 2 array, sample rate, channels in the file).

    `path` may also be a file opened in binary, which errors call `name`. Mono files are copied to both channels.
    Raises AudioError for unreadable files (including files with no samples) or more than 2 channels.
    """
    name = name or Path(path).name
    try:
        data, rate = soundfile.read(path, dtype="float64", always_2d=True)
    except (soundfile.LibsndfileError, RuntimeError, OSError):
        data = None
    if data is None or len(data) == 0:
        raise AudioError(file_text.AUDIO_UNREADABLE.format(file=name))
    return stereo(data, name), rate, data.shape[1]


def stereo(data: np.ndarray, name: str) -> np.ndarray:
    """Audio of shape (frames, channels) as stereo: mono is copied to both channels. Raises AudioError, naming the
    file `name`, for more than 2 channels."""
    channels = data.shape[1]
    if channels == 1:
        data = np.repeat(data, 2, axis=1)
    elif channels != 2:
        raise AudioError(file_text.AUDIO_TOO_MANY_CHANNELS.format(file=name, channels=channels))
    return np.ascontiguousarray(data)


# --- Processing ---


def invert(x: np.ndarray, channels: tuple[int, ...]) -> np.ndarray:
    """A copy of `x` with the given channels (column indices) flipped in polarity."""
    y = x.copy()
    y[:, list(channels)] *= -1
    return y


def route_channels(x: np.ndarray, left: int | None, right: int | None) -> np.ndarray:
    """Stereo audio whose left and right channels are each taken from one of `x`'s channels (a column index), or
    with None, from their average (L + R)/2, the classic split's mid. `x` is left alone."""
    mono = (x[:, 0] + x[:, 1]) / 2 if left is None or right is None else None
    return np.column_stack([mono if channel is None else x[:, channel] for channel in (left, right)])


def gain(x: np.ndarray, db: float) -> np.ndarray:
    """A copy of `x` made `db` decibels louder (quieter if negative)."""
    return x * 10 ** (db / 20)


def matching_gain(x: np.ndarray, reference: np.ndarray) -> tuple[float, int]:
    """(g, sign): the gain g ≥ 0 that best matches `x` to `reference`, and the sign of their correlation.

    g minimizes ‖reference − g·(±x)‖², one gain for both channels, with the shorter input padded with silence at the
    end (as in `mix`): g = |⟨reference, x⟩|/‖x‖². The polarity of x isn't changed, so g is the gain for whichever
    polarity of x fits better. If x is silent, or uncorrelated with the reference, the result is (0, 0)."""
    n = min(len(x), len(reference))
    energy = float(np.vdot(x, x))
    dot = float(np.vdot(reference[:n], x[:n]))
    if energy == 0 or dot == 0:
        return 0.0, 0
    return abs(dot) / energy, (dot > 0) - (dot < 0)


def pan(x: np.ndarray, position: float) -> np.ndarray:
    """A copy of stereo `x` panned to `position`, from −1 (hard left) through 0 (as it is) to 1 (hard right).

    The channel on the side panned to is left as it is and the other is turned down, by tan((1 − |position|)·π/4):
    the same ratio between the channels as the constant-power pan law, so a mono sound lands where that law would put
    it, but nothing gets louder. Hard left or right silences the other channel."""
    y = x.copy()
    if position:
        y[:, 1 if position < 0 else 0] *= math.tan((1 - abs(position)) * math.pi / 4)
    return y


def mix(tracks: list[np.ndarray], subtracted: list[bool]) -> np.ndarray:
    """The sum of the tracks, with the subtracted ones taken away instead. Shorter tracks are padded with silence
    at the end, so the result is as long as the longest."""
    y = np.zeros((max(len(track) for track in tracks), CHANNELS))
    for track, minus in zip(tracks, subtracted, strict=True):
        if minus:
            y[:len(track)] -= track
        else:
            y[:len(track)] += track
    return y


def longest_aligned(frames: int, reference_frames: int) -> int:
    """The longest `shift`'s output can be for `frames` frames moved by a lag find_offset finds against a reference
    of `reference_frames`: its lags all overlap the reference, so x moves at most reference_frames − 1 later."""
    return frames + max(reference_frames - 1, 0)


def peak_dbfs(samples: np.ndarray) -> float:
    """The highest absolute sample value in dBFS (−inf for silence)."""
    peak = float(np.max(np.abs(samples))) if samples.size else 0.0
    return 20 * math.log10(peak) if peak > 0 else -math.inf


# --- Writing ---


def to_float32(x: np.ndarray) -> np.ndarray:
    """Round audio to float32, as it will be written."""
    return np.ascontiguousarray(x, dtype="<f4")


def write_wav(path: str, samples: np.ndarray, rate: int = RATE) -> None:
    """Write float32 (frames × channels) audio as a 32-bit float WAV with no metadata.

    The file holds only the chunks the format needs: "fmt " (IEEE float), "fact" (required for non-PCM WAVs)
    and "data". A plain WAV's sizes are 32-bit, so audio too big for one is written as RF64 (EBU Tech 3306)
    instead: "RF64" in place of "RIFF", the 32-bit sizes set to 0xFFFFFFFF, and a "ds64" chunk first that holds
    the real 64-bit sizes. Raises OSError if the file can't be written.
    """
    samples = to_float32(samples)
    frames, channels = samples.shape
    data_size = samples.nbytes
    block = 4 * channels
    fmt = struct.pack("<HHIIHHH", WAVE_FORMAT_IEEE_FLOAT, channels, rate, rate * block, block, 32, 0)
    ds64_size = 28
    rf64 = data_size > MAX_WAV_DATA
    chunks_size = (8 + len(fmt)) + (8 + 4) + (8 + data_size) + ((8 + ds64_size) if rf64 else 0)
    riff_size = 4 + chunks_size  # "WAVE" and the chunks
    with open(path, "wb") as file:
        if rf64:
            file.write(b"RF64" + struct.pack("<I", NO_SIZE) + b"WAVE")
            # riff size, data size, sample count (frames), then an empty table of other chunks' sizes
            file.write(b"ds64" + struct.pack("<IQQQI", ds64_size, riff_size, data_size, frames, 0))
        else:
            file.write(b"RIFF" + struct.pack("<I", riff_size) + b"WAVE")
        file.write(b"fmt " + struct.pack("<I", len(fmt)) + fmt)
        file.write(b"fact" + struct.pack("<II", 4, min(frames, NO_SIZE)))
        file.write(b"data" + struct.pack("<I", NO_SIZE if rf64 else data_size))
        samples.tofile(file)

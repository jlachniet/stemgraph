"""Stems as the separation store keeps them: 24-bit FLAC with a gain. No Qt.

MVSEP sends 32-bit float, which may go far past ±1 and which FLAC can't hold: each stem is scaled so that its loudest
sample is the largest 24-bit value, by a gain the separation's manifest keeps. That's within about −144 dB of the
loudest sample, and builds only ever read the stored stems, never what MVSEP sent, so a build gets exactly the same
audio whether the separation was just made or made long ago.
"""

import numpy as np
import soundfile

FULL_SCALE = 1 << 23          # what a 24-bit sample's value is divided by
LARGEST = FULL_SCALE - 1      # the largest 24-bit sample
FLAC_LEVEL = 5                # FLAC's compression level, 0 to 8: libFLAC's default
BLOCK = 1 << 18               # frames encoded or decoded at a time


def encode(source, target: str) -> tuple[float, bool]:
    """Write the audio file `source` (a path, or a file opened in binary) as a 24-bit FLAC at `target`, scaled so
    that its loudest sample is the largest 24-bit value. Returns (gain, whether any samples weren't finite numbers,
    which are written as silence). `decode` with that gain gives the audio back.

    Raises soundfile.LibsndfileError (or RuntimeError) if `source` isn't audio, and OSError if `target` can't be
    written.
    """
    with soundfile.SoundFile(source) as file:
        peak = 0.0
        bad = False
        for block in file.blocks(BLOCK, dtype="float64", always_2d=True):
            finite = np.isfinite(block)
            if not finite.all():
                bad = True
                block = np.where(finite, block, 0.0)
            if block.size:
                peak = max(peak, float(np.max(np.abs(block))))
        gain = peak * FULL_SCALE / LARGEST if peak > 0 else 1.0
        step = gain / FULL_SCALE
        file.seek(0)
        with soundfile.SoundFile(target, "w", file.samplerate, file.channels, "PCM_24", format="FLAC",
                                 compression_level=FLAC_LEVEL / 8) as out:
            for block in file.blocks(BLOCK, dtype="float64", always_2d=True):
                block = np.where(np.isfinite(block), block, 0.0)
                samples = np.clip(np.rint(block / step), -LARGEST, LARGEST).astype(np.int32)
                # soundfile keeps the top 24 bits of 32-bit integers: as exact as integers get.
                out.write(samples << 8)
    return gain, bad


def decode(source, gain: float) -> tuple[np.ndarray, int]:
    """A stem `encode` wrote, as float64 of shape (frames, channels), and its sample rate. The same file and gain
    always give exactly the same samples. Raises soundfile.LibsndfileError (or RuntimeError) or OSError if it can't
    be read."""
    step = gain / FULL_SCALE
    with soundfile.SoundFile(source) as file:
        samples = np.empty((file.frames, file.channels), np.float64)
        position = 0
        for block in file.blocks(BLOCK, dtype="int32", always_2d=True):
            samples[position:position + len(block)] = (block >> 8) * step
            position += len(block)
        return samples[:position], file.samplerate


class NotAudio(Exception):
    """An output's file isn't audio. Its argument is the output's key."""

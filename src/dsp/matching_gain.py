"""The gain that matches a stem to the mix it's part of, whatever the mix's processing did to its phase."""

from collections.abc import Callable

import numpy as np

from dsp.eq import spectra

# At 44.1 and 48 kHz, scaled for other rates as spectra.analysis_frame scales its frame. Long enough to hold the delays
# a master's filters give its low end (a few hundred samples); short enough that a song gives thousands of frames, as
# the unrelated sound in the mix only averages out over many. Audio too short to give MIN_FRAMES of them gets shorter
# frames, down to SHORTEST: a few hundred frames still average out all but a few hundredths of a dB.
FRAME = 4096
MIN_FRAMES = 256
SHORTEST = 16


def matching_gain(x: np.ndarray, reference: np.ndarray, rate: int,
                  cancelled: Callable[[], bool] | None = None) -> tuple[float, int]:
    """(g, sign): the gain g ≥ 0 that brings (frames, 2) audio `x` to the level it has in `reference`, and the sign
    of their correlation. One gain for both channels. The shorter input is padded with silence at the end (as in
    audio.mix), so the part of x past the reference's end counts toward x's level. (0, 0) if x is silent or has
    nothing in common with the reference.

    g is the sum over frequency of how much of x the reference holds, over x's power: the magnitude of their cross
    spectrum, summed over every frame before taking it, so that sound in the reference unrelated to x averages out.
    Its phase may differ from frequency to frequency, as mastering's filters make it: unlike the least-squares gain,
    which counts the parts of x out of phase with the reference against it, that doesn't pull g down. For a scaled
    copy of the reference, the two agree. The sign is that of their plain correlation, as it says whether the
    reference holds x or its inverse at the lag they're at. Raises audio.Cancelled if `cancelled` returns True."""
    if len(reference) < len(x):
        reference = np.pad(reference, ((0, len(x) - len(reference)), (0, 0)))
    frame = FRAME * spectra.analysis_frame(rate) // spectra.FRAME
    while frame > SHORTEST and len(x) < MIN_FRAMES * frame // 2:
        frame //= 2
    found = spectra.cross_spectra(x, reference, frame, True, cancelled)
    power = float(found.target.sum())
    held = float(np.abs(found.cross).sum())
    if power == 0 or held == 0:
        return 0.0, 0
    correlation = float(found.cross.real.sum())
    return held / power, (correlation > 0) - (correlation < 0)

"""Audio processing: reading files, resampling (exact or by soxr), the mid/side splits, alignment and writing WAVs.
No Qt.

Audio is handled as float64 arrays of shape (frames, 2) at the project's sample rate (RATE unless the project chooses
another; see graph.SETTINGS). It is rounded to float32 only once, when written.
"""

import math
import os
import struct
import threading
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor, wait
from pathlib import Path

import numpy as np
import soundfile
import soxr

import strings

RATE = 44100  # the default project sample rate
CHANNELS = 2

# Resampling: input samples within NEAR of an output time are summed directly; the rest through TERMS terms of a
# series whose ratio is below 1/NEAR, so the series is truncated at under NEAR**-TERMS (about 1e-18) relative.
NEAR = 32
TERMS = 12
NEAR_BLOCK = 8192  # output frames per block of the direct sum

# Center extraction, with the settings of Paulus & Torcoli (EUSIPCO 2022): 1024-sample sine windows at 48 kHz (see
# _split_frame for other rates) at 50% overlap, zero-padded 2×; covariances averaged over 5 frames and the resulting
# gains over 3.
FRAME = 1024
SPLIT_RATE = 48000  # the rate FRAME is for
COVARIANCE_FRAMES = 5
GAIN_FRAMES = 3
SPLIT_BLOCK = 512  # STFT frames of FRAME samples per block, which bounds the memory the spectra take

# Sub-sample alignment (see find_offset).
ALIGN_CELLS = 8      # grid passes go on while more one-sample cells than this could still hold the maximum
ALIGN_FINEST = 6     # the finest grid pass puts points 2**−6 of a sample apart
ALIGN_START = 64     # a local search first splits its sample into this many pieces
ALIGN_ROUNDS = 60    # and halves them at most this often, which is past float64 resolution
PHAT_TERMS = 26      # Taylor terms of a GCC-PHAT local model; the rest is below (π/2)**26/26! ≈ 3e-22, relative
SINC_TERMS = 15      # Taylor terms of sinc near 0; the rest is below (π/2)**30/31! ≈ 1e-28
FAR_BLOCK = 1 << 20  # lags per block when a cross-correlation local model sums its far terms
PAIRWISE_LEAF = 1 << 16  # longest piece _far_sums sums at once: numpy sums one this long in a single call
PAIRWISE_GROUP = 8  # pieces per task when _power_sums spreads them over the workers
KERNEL_CACHE = 1 << 27  # bytes of grid kernels a search level keeps for reuse (see _sinc_kernel)

ROUNDING = 64 * np.finfo(np.float64).eps

WAVE_FORMAT_IEEE_FLOAT = 3
NO_SIZE = 0xFFFFFFFF  # the largest 32-bit size; RF64 files put it where the real size is too big
MAX_WAV_DATA = NO_SIZE - 50  # the most audio a plain WAV holds: its RIFF size also counts 50 bytes of header


class AudioError(Exception):
    """A file that can't be read or written. The message is shown to the user."""


class Cancelled(Exception):
    """Raised by long operations when their `cancelled` callback returns True."""


# --- Threads ---

# Half the logical CPUs: the work is memory-bound, and two threads sharing a core's cache (SMT) were slower than one.
WORKERS = max(1, (os.cpu_count() or 1) // 2)
PIECES_PER_WORKER = 4  # pieces a long loop is split into per worker, so that uneven pieces still keep every one busy
ELEMENTWISE_PIECE = 1 << 16  # elements per piece when an element-wise function is spread over the workers
_pool: ThreadPoolExecutor | None = None
_pool_lock = threading.Lock()
_worker = threading.local()  # .active is True on the pool's threads


def _mark_worker() -> None:
    _worker.active = True


def _parallel(function: Callable, items: Iterable) -> list:
    """[function(item) for item in items], run on worker threads. numpy lets go of the GIL in the work that
    matters here (FFTs, einsum, gathers, element-wise maths), so this uses every core.

    Each item is worked out exactly as it would be on its own, so results never depend on the number of threads:
    callers split work only where the pieces are independent and combine them in a fixed order. Called from a worker
    thread, it works through the items there, as waiting on the others from inside could leave none to run them.
    If an item raises, the rest are waited for (or dropped, if not started) and the first error is raised.
    """
    items = list(items)
    if WORKERS == 1 or len(items) <= 1 or getattr(_worker, "active", False):
        return [function(item) for item in items]
    global _pool
    with _pool_lock:
        if _pool is None:
            _pool = ThreadPoolExecutor(WORKERS, thread_name_prefix="stemgraph", initializer=_mark_worker)
    futures = [_pool.submit(function, item) for item in items]
    try:
        return [future.result() for future in futures]
    except BaseException:
        for future in futures:
            future.cancel()
        wait(futures)
        raise


def _elementwise(function: Callable, values: np.ndarray) -> np.ndarray:
    """function(values) for a ufunc such as np.cos that works out each element on its own (the same bits in any
    piece, which holds for numpy's float64 cos and sin), in pieces side by side."""
    values = np.ascontiguousarray(values)
    out = np.empty_like(values, dtype=np.float64)
    flat, flat_out = values.reshape(-1), out.reshape(-1)
    _parallel(lambda bounds: function(flat[bounds[0]:bounds[1]], out=flat_out[bounds[0]:bounds[1]]),
              _ranges(flat.size, ELEMENTWISE_PIECE))
    return out


def _ranges(count: int, unit: int, least: int = 1) -> list[tuple[int, int]]:
    """0 … count split into (start, stop) pieces for _parallel, every start a multiple of `unit`, so that work done
    in blocks of `unit` from 0 keeps the same blocks. Each piece but the last has at least `least` blocks, so that
    short work isn't spread so thin that handing it out costs more than it saves."""
    blocks = -(-count // unit)
    per_piece = max(least, -(-blocks // (WORKERS * PIECES_PER_WORKER)))
    return [(start, min(start + per_piece * unit, count)) for start in range(0, count, per_piece * unit)]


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
        raise AudioError(strings.AUDIO_UNREADABLE.format(file=Path(path).name))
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
        raise AudioError(strings.AUDIO_UNREADABLE.format(file=name))
    return stereo(data, name), rate, data.shape[1]


def stereo(data: np.ndarray, name: str) -> np.ndarray:
    """Audio of shape (frames, channels) as stereo: mono is copied to both channels. Raises AudioError, naming the
    file `name`, for more than 2 channels."""
    channels = data.shape[1]
    if channels == 1:
        data = np.repeat(data, 2, axis=1)
    elif channels != 2:
        raise AudioError(strings.AUDIO_TOO_MANY_CHANNELS.format(file=name, channels=channels))
    return np.ascontiguousarray(data)


# --- Resampling ---

def _cos_sin_pi(numerator: np.ndarray, denominator: int) -> tuple[np.ndarray, np.ndarray]:
    """cos and sin of π·numerator/denominator for integer numerators, reduced exactly before the float maths.

    Multiples of a quarter turn come out exact (0 and ±1). When there are fewer distinct angles than numerators, each
    is worked out once, the same way, and looked up.
    """
    turns = np.mod(numerator, 2 * denominator)  # angle = π·turns/denominator, in [0, 2π)
    if np.size(turns) > 2 * denominator:
        cos, sin = _cos_sin_pi(np.arange(2 * denominator, dtype=np.int64), denominator)
        return cos[turns], sin[turns]
    angle = np.pi * turns / denominator
    cos, sin = _elementwise(np.cos, angle), _elementwise(np.sin, angle)
    quarter = (2 * turns) % denominator == 0
    index = (2 * turns[quarter]) // denominator  # 0..3
    cos[quarter] = np.array([1.0, 0.0, -1.0, 0.0])[index]
    sin[quarter] = np.array([0.0, 1.0, 0.0, -1.0])[index]
    return cos, sin


def _fast_length(n: int) -> int:
    """The smallest number ≥ n with no prime factor above 5, which FFTs handle quickly."""
    best = 1 << max(0, (n - 1).bit_length())
    five = 1
    while five < best:
        three = five
        while three < best:
            length = three
            while length < n:
                length *= 2
            best = min(best, length)
            three *= 3
        five *= 5
    return best


def resampled_length(frames: int, rate_in: int, rate_out: int) -> int:
    """Output frames covering the same duration: every output time n/rate_out before frames/rate_in."""
    return -(-frames * rate_out // rate_in)


def resample(x: np.ndarray, rate_in: int, rate_out: int, cancelled: Callable[[], bool] | None = None) -> np.ndarray:
    """Resample (frames × channels) audio by ideal band-limited interpolation.

    This evaluates the Whittaker–Shannon sum over every input sample, with no windowing or periodic wrap-around:

        y(t) = Σ_k x[k] · sin(π·fc·(t − k)) / (π·(t − k))      t in input samples

    where fc = min(1, rate_out / rate_in): a brick-wall low-pass at the lower of the two Nyquist frequencies,
    which also removes anything that would alias when going down. Samples outside the file count as silence.

    Computing it directly takes frames² operations, so it's rearranged without approximation. Splitting the sine,
    sin(π·fc·(t − k)) = sin(π·fc·t)·cos(π·fc·k) − cos(π·fc·t)·sin(π·fc·k), leaves two sums of the form
    Σ_k b[k] / (t − k). With t − k = j + φ (j whole, 0 ≤ φ < 1), terms with |j| < NEAR are added directly; for
    the rest 1/(j + φ) = Σ_r (−φ)^r / j^(r+1), and each power is an exact linear convolution done by FFT. The
    result matches the direct sum to float64 rounding.

    Raises Cancelled if `cancelled` returns True while it runs.
    """
    if rate_in == rate_out:
        return x.copy()
    frames, channels = x.shape
    g = math.gcd(rate_in, rate_out)
    up, down = rate_out // g, rate_in // g
    fc_num, fc_den = (up, down) if up < down else (1, 1)
    fc = fc_num / fc_den

    m = resampled_length(frames, rate_in, rate_out)
    position = np.arange(m, dtype=np.int64) * down  # output time × up, in input samples
    q = position // up                               # whole part of each output time
    phi = (position % up) / up                       # fractional part
    cos_t, sin_t = _cos_sin_pi(position * fc_num, fc_den * up)
    cos_k, sin_k = _cos_sin_pi(np.arange(frames, dtype=np.int64) * fc_num, fc_den)

    # Rows: x·cos(π·fc·k) and x·sin(π·fc·k) for each channel (rows keep each FFT on contiguous memory).
    b = np.empty((2 * channels, frames))
    b[0::2] = x.T * cos_k
    b[1::2] = x.T * sin_k

    # Near: j = q − k in (−NEAR, NEAR), in blocks of outputs. Padding with NEAR zeros each side keeps every k in
    # range; window i of `windows` holds padded[i : i + 2·NEAR − 1], which is k = q + NEAR − 1 down to q − NEAR + 1
    # for i = q + 1, i.e. j = −NEAR + 1 up to NEAR − 1 after reversing.
    padded = np.zeros((2 * channels, frames + 2 * NEAR))
    padded[:, NEAR:NEAR + frames] = b
    windows = np.lib.stride_tricks.sliding_window_view(padded, 2 * NEAR - 1, axis=1)[:, :, ::-1]
    js = np.arange(-NEAR + 1, NEAR)
    total = np.empty((2 * channels, m))

    def near_part(bounds: tuple[int, int]) -> None:
        for start in range(*bounds, NEAR_BLOCK):
            if cancelled and cancelled():
                raise Cancelled
            block = slice(start, min(start + NEAR_BLOCK, bounds[1]))
            offsets = js + phi[block, None]
            offsets[offsets == 0] = np.inf  # t = k exactly: that term is added at the end
            total[:, block] = np.einsum("cbj,bj->cb", windows[:, q[block] + 1], 1 / offsets)

    _parallel(near_part, _ranges(m, NEAR_BLOCK))

    # Far: |j| ≥ NEAR, as circular convolutions long enough (≥ 2·frames − 1) that nothing wraps around. Each row
    # is its own convolution, so the rows run side by side, along with the next term's kernel. Each row keeps its
    # buffers from one term to the next, which saves the system handing out fresh memory each time.
    if frames > NEAR:
        size = _fast_length(2 * frames - 1)
        offsets = np.arange(NEAR, frames, dtype=np.float64)
        horner = np.zeros((2 * channels, m))
        minus_phi = -phi
        products = np.empty((2 * channels, size // 2 + 1), dtype=np.complex128)
        convolved = np.empty((2 * channels, size))

        def powers(r: int) -> np.ndarray:  # offsets ** −(r + 1), in pieces side by side
            exponent = -(r + 1)

            def piece(values: np.ndarray, out: np.ndarray) -> None:
                out[...] = values ** exponent  # as `**` does it on the whole, which treats −1 specially

            return _elementwise(piece, offsets)

        def far_task(task: tuple) -> np.ndarray | None:
            kind, value = task
            if kind == "kernel":
                r, power = value
                kernel = np.zeros(size)
                kernel[NEAR:frames] = power
                kernel[size - frames + 1:size - NEAR + 1] = ((-1) ** (r + 1) * power)[::-1]
                return np.fft.rfft(kernel)
            if kind == "spectrum":
                return np.fft.rfft(value, size)
            row, transform = value
            horner[row] *= minus_phi
            np.multiply(spectrum[row], transform, out=products[row])
            np.fft.irfft(products[row], size, out=convolved[row])
            horner[row] += convolved[row][q]
            return None

        *spectrum, transform = _parallel(far_task, [*(("spectrum", row) for row in b),
                                                    ("kernel", (TERMS - 1, powers(TERMS - 1)))])
        for r in reversed(range(TERMS)):
            if cancelled and cancelled():
                raise Cancelled
            tasks = [("row", (row, transform)) for row in range(2 * channels)]
            if r > 0:
                tasks.append(("kernel", (r - 1, powers(r - 1))))
            transform = _parallel(far_task, tasks)[-1]
        del spectrum, transform, products, convolved
        total += horner

    y = ((sin_t * total[0::2] - cos_t * total[1::2]) / np.pi).T
    exact = phi == 0  # output times that fall on an input sample: the k = t term is fc·x[k]
    y[exact] += fc * x[q[exact]]
    return np.ascontiguousarray(y)


SOXR_QUALITIES = ("VHQ", "HQ", "MQ", "LQ", "QQ")  # soxr's presets, best first


def resample_soxr(x: np.ndarray, rate_in: int, rate_out: int, quality: str,
                  cancelled: Callable[[], bool] | None = None) -> np.ndarray:
    """Resample (frames × channels) audio with soxr (libsoxr), at one of SOXR_QUALITIES: much faster than
    `resample`, but not exact.

    soxr's filters are linear-phase, so nothing moves in time, but they roll off before the lower Nyquist frequency
    rather than at it. Against `resample`, 96 kHz music taken to 44.1 kHz differs by about −145 dB (VHQ),
    −127 dB (HQ) or −78 dB (MQ) of its energy below 16 kHz, and LQ and QQ by more; at every preset the top kHz
    below Nyquist, which soxr leaves out, differs by about −55 dB.

    The output has exactly as many frames as `resample` gives (see resampled_length). soxr rounds its length to
    the nearest frame rather than up, so the input is padded with silence first, as `resample` counts samples
    outside the file. Raises Cancelled if `cancelled` returns True before or after the conversion, which can't be
    stopped part way (it takes about a second for a long song).
    """
    if quality not in SOXR_QUALITIES:
        raise ValueError(f"unknown soxr quality {quality!r}")
    if rate_in == rate_out:
        return x.copy()
    if cancelled and cancelled():
        raise Cancelled
    frames, channels = x.shape
    padded = np.zeros((frames + math.ceil(2 * rate_in / rate_out), channels))
    padded[:frames] = x
    y = soxr.resample(padded, rate_in, rate_out, quality)
    if cancelled and cancelled():
        raise Cancelled
    return np.ascontiguousarray(y[:resampled_length(frames, rate_in, rate_out)], dtype=np.float64)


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


def split_mid_side(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The classic split: mid (M, M) and side (S, −S), where M = (L + R)/2 and S = (L − R)/2.

    Side is mono, inverted on the right. Mid + side gives back L and R to float64 rounding.
    """
    left, right = x[:, 0], x[:, 1]
    mid = (left + right) / 2
    side = (left - right) / 2
    return np.column_stack((mid, mid)), np.column_stack((side, -side))


def _centered_mean(values: np.ndarray, first: int, total: int, radius: int, start: int, stop: int) -> np.ndarray:
    """Mean over frames f − radius … f + radius, for each frame f in [start, stop), of (…, frames, bins) values.

    `values` holds frames first, first + 1, … of `total`; frames outside 0 … total − 1 don't exist and are left out
    of the mean. The terms are always added in the same order, so a frame's mean doesn't depend on the block.
    """
    wanted = np.arange(start, stop)
    total_values = np.zeros(values.shape[:-2] + (len(wanted), values.shape[-1]))
    counts = np.zeros(len(wanted))
    for offset in range(-radius, radius + 1):
        frame = wanted + offset
        valid = (frame >= 0) & (frame < total)
        total_values[..., valid, :] += values[..., frame[valid] - first, :]
        counts += valid
    return total_values / counts[:, None]


def _split_frame(rate: int) -> int:
    """The window length of the center extraction at `rate`: FRAME scaled by the power of two nearest
    rate/SPLIT_RATE, so that a window lasts about as long as the paper's. That's FRAME at 44.1 and 48 kHz, twice it
    at 88.2 and 96 kHz, and four times it at 176.4 and 192 kHz."""
    return FRAME * 2 ** max(0, round(math.log2(rate / SPLIT_RATE)))


def split_paulus_torcoli(x: np.ndarray, cancelled: Callable[[], bool] | None = None,
                         rate: int = RATE) -> tuple[np.ndarray, np.ndarray]:
    """Split stereo audio into mid, the center-panned part (C, C), and side, the stereo rest (L − C, R − C).

    Each STFT bin is modelled as L = l + c and R = r + c with l, r and c uncorrelated, and c is given its
    minimum-mean-square-error (Wiener / least-squares) estimate from the observation covariances cLL = E|L|²,
    cRR = E|R|², cLR = E Re(L·R̄):

        ĉ = gL·L + gR·R,    gL = (cRR·cLR − cLR²)/det,    gR = (cLL·cLR − cLR²)/det,    det = cLL·cRR − cLR²

    This is the least-squares estimator of C. Faller, "Multiple-Loudspeaker Playback of Stereo Signals" (JAES
    2006), with the source fixed in the center and the two side powers allowed to differ; it is derived explicitly
    as eq. 15 of J. Paulus and M. Torcoli, "Geometrically-Motivated Primary-Ambient Decomposition With
    Center-Channel Extraction", EUSIPCO 2022 (arXiv:2206.02125), section III.

    Settings are the paper's, which it used at 48 kHz: 1024-sample sine windows, hop 512, 2× zero padding,
    covariances averaged over 5 frames. At `rate`, the audio's sample rate, the windows are scaled to last about as
    long (see _split_frame). The paper smooths its primary/ambient matrices over 3 frames; here the
    center gains are smoothed over 3 instead. Averages are centered, since the whole file is available.
    Additions the paper doesn't specify, which keep the estimate exact and defined:

    - cLR is clipped to [0, min(cLL, cRR)], so no component gets a negative power. Without this, eq. 15 is
      singular for fully coherent bins.
    - Where det = 0 the bin is all center (cLL = cRR = cLR, gains ½) or has none (cLR = 0, gains 0).
    - The STFT carries only the residual Δ = (L + R)/2 − ĉ, and mid = (L + R)/2 − Δ. For mono material every gain
      is exactly ½, so Δ is exactly zero: mid is the input and side is silence, bit for bit.
    - Side is the input minus mid, so mid + side gives back the input to float64 rounding.

    Raises Cancelled if `cancelled` returns True while it runs.
    """
    frames = len(x)
    if frames == 0:
        return x.copy(), x.copy()
    frame = _split_frame(rate)
    hop, fft_size = frame // 2, 2 * frame
    block_frames = max(1, SPLIT_BLOCK * FRAME // frame)  # the same memory per block at any rate
    count = -(-frames // hop) + 1  # STFT frames: with a hop of padding in front, every sample is in two of them
    padded = np.zeros((2, (count + 1) * hop))
    padded[:, hop:hop + frames] = x.T
    slices = np.lib.stride_tricks.sliding_window_view(padded, frame, axis=1)[:, ::hop]  # (2, count, frame)
    window = np.sin(np.pi * (np.arange(frame) + 0.5) / frame)
    covariance_radius, gain_radius = COVARIANCE_FRAMES // 2, GAIN_FRAMES // 2
    context = covariance_radius + gain_radius
    residual = np.zeros((count + 1, hop))  # the overlap-added residual, in hops

    for start in range(0, count, block_frames):
        if cancelled and cancelled():
            raise Cancelled
        stop = min(start + block_frames, count)
        first, last = max(start - context, 0), min(stop + context, count)
        left, right = np.fft.rfft(slices[:, first:last] * window, fft_size)
        powers = np.stack((left.real ** 2 + left.imag ** 2,
                           right.real ** 2 + right.imag ** 2,
                           left.real * right.real + left.imag * right.imag))
        gains_start, gains_stop = max(start - gain_radius, 0), min(stop + gain_radius, count)
        cll, crr, clr = _centered_mean(powers, first, count, covariance_radius, gains_start, gains_stop)
        clr = np.clip(clr, 0, np.minimum(cll, crr))
        det = cll * crr - clr ** 2  # ≥ 0 once clr is clipped
        gl = np.where(clr > 0, 0.5, 0.0)
        gr = gl.copy()
        some = det > 0
        gl[some] = (crr * clr - clr ** 2)[some] / det[some]
        gr[some] = (cll * clr - clr ** 2)[some] / det[some]
        gl, gr = _centered_mean(np.stack((gl, gr)), gains_start, count, gain_radius, start, stop)

        block = slice(start - first, stop - first)
        delta = (0.5 - gl) * left[block] + (0.5 - gr) * right[block]
        y = np.fft.irfft(delta, fft_size)[:, :frame] * window
        residual[start:stop] += y[:, :hop]
        residual[start + 1:stop + 1] += y[:, hop:]

    residual /= window[:hop] ** 2 + window[hop:] ** 2  # every sample of the input is covered by two frames
    center = (x[:, 0] + x[:, 1]) / 2 - residual.reshape(-1)[hop:hop + frames]
    mid = np.column_stack((center, center))
    return mid, x - mid


def find_offset(x: np.ndarray, reference: np.ndarray, phat: bool, cancelled: Callable[[], bool] | None = None,
                subsample: bool = True) -> tuple[float, int]:
    """(lag, sign): how many frames later `x` must be moved to line up with `reference`, and the sign of the
    correlation there. With `subsample` the lag can be a fraction of a sample, which `shift` applies; without it,
    only whole lags are searched (r[D] below), and exact ties go to the smallest |D|, then the positive one. A
    negative lag means earlier. A sign of −1 means `x` is inverted relative to the reference; 0 means they have
    nothing in common (the lag is then 0).

    Both channels share the lag, so their correlations are summed. With a = x and b = reference, at whole lags

        r[D] = Σ_c Σ_n b_c[n]·a_c[n − D]    computed as the inverse DFT of G[k] = Σ_c B_c[k]·conj(A_c[k])

    Between whole lags, r(τ) is the same inverse transform evaluated at τ. The lag is the τ with the largest |r(τ)|
    among all lags with any overlap, −(len(a) − 1) ≤ τ ≤ len(b) − 1.

    Without `phat` this is plain cross-correlation. Its inverse transform is the inverse DTFT, so between whole lags
    r is the Whittaker–Shannon interpolation r(τ) = Σ_D r[D]·sinc(τ − D). Any DFT length N ≥ len(a) + len(b) − 1
    gives the same r[D], up to rounding, with no wrap-around; the next fast length is used. Counting audio outside
    the files as silence, an ideal band-limited delay doesn't change a signal's energy, so the largest |r(τ)| is
    exactly the least-squares fit of b ≈ g·a(t − τ) over every lag τ in that range and gain g (of either sign).
    (Further out, a delayed signal's sinc tails still reach b, but such lags have no overlap and aren't searched.)

    With `phat` it is GCC-PHAT, the generalized correlation method with the phase transform weighting of Knapp &
    Carter (IEEE Trans. ASSP, 1976): G[k] is replaced by W[k] = G[k]/|G[k]| (0 where G[k] is exactly 0), so every
    frequency counts equally. Unlike plain correlation, the result depends on N. By convention it is
    N = len(a) + len(b) − 1 exactly: the smallest DFT that holds G without loss, where every index is a real lag.
    Between whole lags, r(τ) = (1/N)·Σ_k W[k]·e^(2πikτ/N), summed over k = −⌈N/2⌉ + 1 … ⌊N/2⌋ with an even N's
    Nyquist term taken as W[N/2]·cos(πτ), so r stays real. Near-silent frequencies get full weight too, which
    makes PHAT noisy where the inputs barely share any content.

    The maximum between whole lags isn't always next to the best whole lag: an apex half-way between two samples
    can beat one that falls on a sample while both its neighbouring samples lose. So the search is global, after
    Breiman & Cutler, "A deterministic algorithm for global optimization" (Math. Programming, 1993), using a bound
    K ≥ |r″(τ)| for every τ:

    - PHAT: K = (1/N)·Σ_k |W[k]|·ω_k², with ω_k = 2πk/N over the whole spectrum, by the triangle inequality.
    - Cross-correlation: r″(τ) = −Σ_c ⟨b_c′, a_c′ delayed by τ⟩, so by Cauchy–Schwarz K = Σ_c ‖a_c′‖·‖b_c′‖, the
      energies of the band-limited signals' derivatives (see _slope_norms).

    Over an interval of length h, |r| is then at most the larger of its ends' |r| plus K·h²/8. First the whole lags
    are checked this way, and while more than ALIGN_CELLS one-sample cells could hold a larger value, grid passes
    halve h for every cell at once. Each cell that's left gets a local model of r (see _SincCurve and _PhatCurve)
    that gives r and r′ anywhere in it, to rounding, and within it Breiman & Cutler's envelope,
    min over the ends u of |r(u)| + r′(u)·(τ − u) + K(τ − u)²/2, splits the pieces that could still hold more.
    The best point is then refined by bisecting r′. The result is the global maximum up to rounding: no lag in the
    range has |r| more than a small multiple of the rounding error above it, for the r[D] (or W) that the FFTs
    computed.

    A whole lag whose |r| is that close to the maximum is preferred (so audio that lines up exactly gives a whole
    lag); among the rest, ties go to the smallest |lag|, then to the positive one. If G is exactly 0 everywhere
    (either input silent, or stereo that cancels exactly, like (S, −S) against a mono reference), the result is
    (0, 0).

    Raises Cancelled if `cancelled` returns True while it runs.
    """
    lag, value = best_lag(x, reference, phat, cancelled, subsample)
    return lag, (value > 0) - (value < 0)


def best_lag(x: np.ndarray, reference: np.ndarray, phat: bool, cancelled: Callable[[], bool] | None = None,
             subsample: bool = True) -> tuple[float, float]:
    """(lag, r there): find_offset's lag and the correlation there, rather than only its sign."""
    frames, reference_frames = len(x), len(reference)
    full = frames + reference_frames - 1
    size = full if phat else _fast_length(full)
    spectrum = np.zeros(size // 2 + 1, dtype=np.complex128)
    for channel in range(CHANNELS):  # one channel at a time, which bounds the memory the spectra take
        if cancelled and cancelled():
            raise Cancelled
        b_k, a_k = _parallel(lambda column: np.fft.rfft(column, size), (reference[:, channel], x[:, channel]))
        spectrum += b_k * np.conj(a_k)
        del b_k, a_k
    if not spectrum.any():
        return 0, 0.0
    if phat:
        magnitude = np.abs(spectrum)
        spectrum = np.divide(spectrum, magnitude, out=np.zeros_like(spectrum), where=magnitude > 0)
    if cancelled and cancelled():
        raise Cancelled
    r = np.fft.irfft(spectrum, size)
    # Index D holds lag D ≥ 0 and index size + D lag D < 0; any indices in between come from padding. In lag order:
    values = np.concatenate((r[size - frames + 1:], r[:reference_frames]))
    del r
    magnitudes = np.abs(values)
    peak = magnitudes.max()
    if not peak > 0:
        return 0, 0.0
    first = -(frames - 1)
    if not subsample:
        lag = min(first + np.flatnonzero(magnitudes == peak), key=lambda d: (abs(d), -d))
        return float(lag), float(values[lag - first])
    if phat:
        curve = _PhatCurve(spectrum, size, first, len(values))
    else:
        del spectrum
        energies = float(np.sum(x * x)) * float(np.sum(reference * reference))
        curvature = float(_slope_norms(x, cancelled) @ _slope_norms(reference, cancelled))
        curve = _SincCurve(values, first, curvature, energies, cancelled)
    return _global_maximum(values, first, curve, cancelled)


def _global_maximum(values: np.ndarray, first: int, curve, cancelled) -> tuple[float, float]:
    """(lag, r there) with the largest |r| over lags first … first + len(values) − 1, given r at those whole lags
    and `curve` for r between them (see find_offset)."""
    tolerance = 4 * curve.error
    magnitudes = np.abs(values)
    best = float(magnitudes.max())
    found = []  # (lag, r) at the best points of the local searches
    if len(values) > 1:
        # Cell D is first + D … first + D + 1; it holds at most its largest |r| at grid points h apart, + K·h²/8.
        cell_max = np.maximum(magnitudes[:-1], magnitudes[1:])
        best_cell = int(np.argmax(cell_max))
        level = 0
        while True:
            bound = cell_max + curve.curvature / (8 * 4.0 ** level)
            if np.count_nonzero(bound > best + tolerance) <= ALIGN_CELLS or level == ALIGN_FINEST:
                break
            level += 1
            for numerator in range(1, 1 << level, 2):  # the new points, at odd multiples of 2**−level
                if cancelled and cancelled():
                    raise Cancelled
                grid = np.abs(curve.grid(numerator, 1 << level))
                np.maximum(cell_max, grid, out=cell_max)
                if grid.max() > best:  # only prunes: the answer comes from a local search
                    best, best_cell = float(grid.max()), int(np.argmax(grid))
        # Local models are centred on whole lags and reach half a sample either side, so cell D needs the models at
        # both its ends. The cell with the best grid point is always searched, so a local search finds it again.
        centres = {}
        for cell in {*np.flatnonzero(bound > best + tolerance).tolist(), best_cell}:
            for centre in (cell, cell + 1):
                centres[centre] = max(centres.get(centre, -math.inf), bound[cell])
        forced = {best_cell, best_cell + 1}
        for centre in sorted(centres, key=lambda c: -centres[c]):
            if centres[centre] <= best + tolerance and centre not in forced:
                continue
            if cancelled and cancelled():
                raise Cancelled
            model = curve.model(first + centre)
            low, high = max(-0.5, -centre), min(0.5, len(values) - 1 - centre)
            fraction, value = _local_maximum(model, low, high, curve.curvature, best, tolerance)
            found.append((first + centre + fraction, value))
            best = max(best, abs(value))
    # Prefer a whole lag that's as good to within rounding, then the smallest |lag|, then the positive one.
    candidates = [(first + int(i), float(values[i])) for i in np.flatnonzero(magnitudes >= best - tolerance)]
    candidates += [(lag, value) for lag, value in found if abs(value) >= best - tolerance]
    lag, value = min(candidates, key=lambda c: (c[0] != round(c[0]), abs(c[0]), -c[0]))
    return float(lag), value


def _local_maximum(model, low: float, high: float, curvature: float, best: float,
                   tolerance: float) -> tuple[float, float]:
    """(φ, r there) with the largest |r| for low ≤ φ ≤ high, where model(φ) gives r and r′ and |r″| ≤ curvature.

    Branch and bound with Breiman & Cutler's envelope: a piece [u, v] is split while the most |r| could reach in it,
    max over t of min over the ends e of ±(r(e) + r′(e)·(t − e)) + curvature·(t − e)²/2, is more than `tolerance`
    above the best |r| found anywhere so far (`best`, which includes other cells).
    """
    if high <= low:
        r, _ = model(np.array([low]))
        return low, float(r[0])
    u = np.linspace(low, high, ALIGN_START + 1)
    r, slope = model(u)
    i = int(np.argmax(np.abs(r)))
    best_fraction, best_value = float(u[i]), float(r[i])
    best = max(best, abs(best_value))
    v, rv, slope_v = u[1:], r[1:], slope[1:]
    u, ru, slope_u = u[:-1], r[:-1], slope[:-1]
    width = (high - low) / ALIGN_START
    for _ in range(ALIGN_ROUNDS):
        keep = _envelope(u, v, ru, rv, slope_u, slope_v, curvature) > best + tolerance
        if not keep.any():
            break
        u, v, ru, rv, slope_u, slope_v = u[keep], v[keep], ru[keep], rv[keep], slope_u[keep], slope_v[keep]
        middle = (u + v) / 2
        rm, slope_m = model(middle)
        i = int(np.argmax(np.abs(rm)))
        if abs(rm[i]) > abs(best_value):
            best_fraction, best_value = float(middle[i]), float(rm[i])
            best = max(best, abs(best_value))
        u, v = np.concatenate((u, middle)), np.concatenate((middle, v))
        ru, rv = np.concatenate((ru, rm)), np.concatenate((rm, rv))
        slope_u, slope_v = np.concatenate((slope_u, slope_m)), np.concatenate((slope_m, slope_v))
        width /= 2
    # The bound pins down the value; the place is where r′ crosses zero, found by bisection. The bracket widens
    # until ±r′ goes from rising to falling across it (or it reaches the ends, where the maximum is then an end).
    sign = 1.0 if best_value > 0 else -1.0
    step = 2 * width
    while True:
        left, right = max(low, best_fraction - step), min(high, best_fraction + step)
        _, slopes = model(np.array([left, right]))
        bracketed = sign * slopes[0] > 0 > sign * slopes[1]
        if bracketed or (left == low and right == high):
            break
        step *= 2
    if bracketed:
        for _ in range(ALIGN_ROUNDS):
            middle = (left + right) / 2
            if middle in (left, right):
                break
            _, slope = model(np.array([middle]))
            if sign * slope[0] > 0:
                left = middle
            else:
                right = middle
        fraction = (left + right) / 2
        r, _ = model(np.array([fraction]))
        if abs(r[0]) >= abs(best_value) - tolerance:
            best_fraction, best_value = fraction, float(r[0])
    return best_fraction, best_value


def _envelope(u, v, ru, rv, slope_u, slope_v, curvature) -> np.ndarray:
    """The most |r| can reach on each piece [u, v], by Breiman & Cutler's envelope (see _local_maximum)."""
    most = np.maximum(np.abs(ru), np.abs(rv))
    for sign in (1.0, -1.0):
        fu, fv, du, dv = sign * ru, sign * rv, sign * slope_u, sign * slope_v
        # The two parabolas differ by a straight line in t, which crosses zero at t = u + s.
        h = v - u
        rise = du - dv + curvature * h
        with np.errstate(divide="ignore", invalid="ignore"):
            s = (fv - fu - dv * h + curvature * h * h / 2) / rise
        inside = (rise != 0) & (s > 0) & (s < h)
        crossing = fu + du * s + curvature * s * s / 2
        most = np.where(inside, np.maximum(most, crossing), most)
    return most


def _sinc_kernel(count: int, size: int, numerator: int, denominator: int, kernels: dict | None) -> np.ndarray:
    """The rfft of length `size` of sinc(j + numerator/denominator) for j = −(count − 1) … count − 1, placed
    circularly: what _SincCurve.grid convolves with. It depends only on these, so curves of the same length can
    share it through `kernels`, if given, which keeps them while they add up to at most KERNEL_CACHE bytes."""
    key = (count, size, numerator, denominator)
    if kernels is not None and key in kernels:
        return kernels[key]
    j = np.arange(-(count - 1), count)
    _, sin = _cos_sin_pi(j * denominator + numerator, denominator)  # sin(π(j + φ)), reduced exactly
    kernel = np.zeros(size)
    kernel[j % size] = sin / (np.pi * (j + numerator / denominator))
    found = np.fft.rfft(kernel)
    if kernels is not None and found.nbytes + sum(value.nbytes for value in kernels.values()) <= KERNEL_CACHE:
        kernels[key] = found
    return found


class _SincCurve:
    """Plain cross-correlation between whole lags: r(τ) = Σ_D r[D]·sinc(τ − D)."""

    def __init__(self, values: np.ndarray, first: int, curvature: float, energies: float, cancelled,
                 kernels: dict | None = None):
        """`curvature` ≥ |r″| everywhere; `energies` is the product of the two signals' energies, which bounds r².
        `kernels` keeps grid kernels for other curves of the same length (see _sinc_kernel)."""
        self.values, self.first, self.cancelled, self.kernels = values, first, cancelled, kernels
        count = len(values)
        self.size = _fast_length(2 * count - 1)  # circular convolutions of this length don't wrap for any lag
        self.spectrum = None
        scale = max(math.sqrt(float(values @ values)), math.sqrt(energies))
        self.error = ROUNDING * math.log2(self.size) * scale
        self.curvature = curvature

    def grid(self, numerator: int, denominator: int) -> np.ndarray:
        """r(D + φ) for every cell D, with φ = numerator/denominator in (0, 1), as one circular convolution of r
        with sinc(j + φ), j = −(count − 1) … count − 1."""
        count = len(self.values)
        if self.spectrum is None:
            self.spectrum = np.fft.rfft(self.values, self.size)
        return np.fft.irfft(self.spectrum * _sinc_kernel(count, self.size, numerator, denominator, self.kernels),
                            self.size)[:count - 1]

    def model(self, centre: int):
        """r(centre + φ) and r′ for |φ| ≤ ½. Lags within NEAR of the centre are summed directly; for the rest, as in
        `resample`, sinc(j + φ) = (−1)^j·sin(πφ)/(π(j + φ)) and 1/(j + φ) = Σ_s (−φ)^s / j^(s+1), so they reduce to
        TERMS sums worked out once, F_s = Σ r[m]·(−1)^j / j^(s+1) over j = centre − m with |j| ≥ NEAR. With
        |φ| ≤ ½ the series is cut off below (1/64)^TERMS relative."""
        values, count = self.values, len(self.values)
        offset = centre - self.first  # the centre's index in values
        near = np.arange(-NEAR + 1, NEAR)  # j = centre − m
        index = offset - near
        near_values = np.where((index >= 0) & (index < count), values[np.clip(index, 0, count - 1)], 0.0)
        far = _far_sums(values, offset, NEAR, TERMS, self.cancelled)
        near_sign = np.where(near % 2, -1.0, 1.0)
        zero = NEAR - 1  # the column of j = 0
        powers = np.arange(TERMS)

        def evaluate(phi: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            phi = np.asarray(phi, dtype=np.float64)
            cos, sin = np.cos(np.pi * phi), np.sin(np.pi * phi)
            t = near[None, :] + phi[:, None]
            with np.errstate(divide="ignore", invalid="ignore"):
                kernel = near_sign * sin[:, None] / (np.pi * t)
                slope = (near_sign * cos[:, None] - kernel) / t  # sinc′(t) = (cos πt − sinc t)/t
            kernel[:, zero], slope[:, zero] = _sinc_series(phi)
            r, dr = kernel @ near_values, slope @ near_values
            # Far: sin(πφ)/π · P(φ), P(φ) = Σ_s (−φ)^s·F_s
            minus = -phi[:, None]
            poly = (minus ** powers) @ far
            dpoly = -((powers[1:] * minus ** (powers[1:] - 1)) @ far[1:])
            return r + sin / np.pi * poly, dr + cos * poly + sin / np.pi * dpoly

        return evaluate


def _pairwise_leaves(count: int) -> list[tuple[int, int]]:
    """The pieces, in order, at most PAIRWISE_LEAF long, that numpy's pairwise summation of `count` contiguous
    float64 values splits them into: halves, each rounded down to a multiple of 8 for the first, until short enough.
    Summing each with .sum() and adding the sums as _pairwise_join does gives exactly the whole's .sum()."""
    leaves = []

    def split(low: int, high: int) -> None:
        if high - low <= PAIRWISE_LEAF:
            leaves.append((low, high))
            return
        half = (high - low) // 2
        half -= half % 8
        split(low, low + half)
        split(low + half, high)

    split(0, count)
    return leaves


def _pairwise_join(sums: Iterable, count: int):
    """The sum of `count` values from the sums of their _pairwise_leaves, added in numpy's order."""
    sums = iter(sums)

    def join(low: int, high: int):
        if high - low <= PAIRWISE_LEAF:
            return next(sums)
        half = (high - low) // 2
        half -= half % 8
        left = join(low, low + half)
        return left + join(low + half, high)

    return join(0, count)


def _power_sums(term: np.ndarray, ratio: np.ndarray, count: int) -> list:
    """The sums of term, term·ratio, term·ratio·ratio, … (`count` of them, each product formed from the last, as
    `term *= ratio` would), each exactly as .sum() would add it up, but worked out a piece at a time (see
    _pairwise_leaves), every power of a piece while it's in the cache, side by side. `term` is left as it is."""
    length = len(term)
    leaves = _pairwise_leaves(length)
    groups = [leaves[i:i + PAIRWISE_GROUP] for i in range(0, len(leaves), PAIRWISE_GROUP)]

    def group_sums(group: list) -> list:
        found = []
        for low, high in group:
            piece = term[low:high].copy()
            sums = []
            for k in range(count):
                sums.append(piece.sum())
                if k + 1 < count:
                    piece *= ratio[low:high]
            found.append(sums)
        return found

    sums = [leaf for found in _parallel(group_sums, groups) for leaf in found]
    return [_pairwise_join((leaf[k] for leaf in sums), length) for k in range(count)]


def _far_sums(values: np.ndarray, offset: int, nearest: int, terms: int, cancelled) -> np.ndarray:
    """F_s = Σ values[m]·(−1)^j / j^(s+1) over j = offset − m with |j| ≥ nearest, for s = 0 … terms − 1: the far
    sums of a local model. Blocks of FAR_BLOCK lags are summed side by side, then added up in order.

    Each block's sums are those of numpy's .sum() over the whole block, but worked out a piece at a time (see
    _pairwise_leaves), every power of a piece while it's in the cache, rather than a pass over the block per power.
    """
    count = len(values)

    def block(start: int) -> list:
        if cancelled and cancelled():
            raise Cancelled
        length = min(FAR_BLOCK, count - start)
        leaves = _pairwise_leaves(length)
        sums = np.empty((terms, len(leaves)))
        for i, (low, high) in enumerate(leaves):
            j = offset - np.arange(start + low, start + high)
            inverse = np.zeros(len(j))
            keep = np.abs(j) >= nearest
            inverse[keep] = 1 / j[keep]
            term = np.where(j % 2, -1.0, 1.0) * values[start + low:start + high] * inverse
            for s in range(terms):
                sums[s, i] = term.sum()
                term *= inverse
        return [_pairwise_join(sums[s], length) for s in range(terms)]

    far = np.zeros(terms)
    for sums in _parallel(block, range(0, count, FAR_BLOCK)):
        for s in range(terms):
            far[s] += sums[s]
    return far


class _PhatCurve:
    """GCC-PHAT between whole lags: r(τ) = (1/N)·Σ_k c_k·Re(W[k]·e^(iω_kτ)) over the stored half spectrum, with
    c_k = 2 except 1 for DC and an even N's Nyquist bin."""

    def __init__(self, spectrum: np.ndarray, size: int, first: int, count: int):
        self.spectrum, self.size, self.first, self.count = spectrum, size, first, count
        k = np.arange(len(spectrum))
        self.weight = np.full(len(spectrum), 2.0)
        self.weight[0] = 1
        if size % 2 == 0:
            self.weight[-1] = 1
        self.omega = 2 * np.pi * k / size
        self.curvature = float(np.sum(self.weight * np.abs(spectrum) * self.omega ** 2)) / size * (1 + 1e-9)
        self.error = ROUNDING * math.log2(max(size, 2))  # |W| ≤ 1, so r and its rounding are at most of order 1

    def grid(self, numerator: int, denominator: int) -> np.ndarray:
        """r(D + φ) for every cell D, with φ = numerator/denominator in (0, 1): W·e^(iω_kφ) transformed back."""
        k = np.arange(len(self.spectrum))
        cos, sin = _cos_sin_pi(2 * k * numerator, self.size * denominator)  # ω_k·φ = π·2kφ/N, reduced exactly
        r = np.fft.irfft(self.spectrum * (cos + 1j * sin), self.size)
        return r[np.arange(self.first, self.first + self.count - 1) % self.size]

    def model(self, centre: int):
        """r(centre + φ) and r′ for |φ| ≤ ½, as the Taylor polynomial Σ_s μ_s·φ^s with
        μ_s = (1/N)·Σ_k c_k·Re(W[k]·e^(iω_k·centre)·(iω_k)^s)/s!. As |ω_k·φ| ≤ π/2, the terms left out add up to
        below (π/2)^PHAT_TERMS/PHAT_TERMS! relative."""
        k = np.arange(len(self.spectrum))
        cos, sin = _cos_sin_pi(2 * ((k * centre) % self.size), self.size)  # ω_k·centre, reduced exactly
        z = self.weight * self.spectrum * (cos + 1j * sin) / self.size
        # Re(z·(iω)^s) is (−1)^q·ω^2q·Re z for s = 2q and −(−1)^q·ω^(2q+1)·Im z for s = 2q + 1.
        even, odd = z.real.copy(), z.imag * self.omega
        del z
        square = self.omega ** 2
        even_sums = _power_sums(even, square, (PHAT_TERMS + 1) // 2)
        odd_sums = _power_sums(odd, square, PHAT_TERMS // 2)
        del even, odd, square
        coefficients = np.empty(PHAT_TERMS)
        for s in range(0, PHAT_TERMS, 2):
            sign = -1.0 if s % 4 else 1.0
            coefficients[s] = sign * even_sums[s // 2] / math.factorial(s)
            if s + 1 < PHAT_TERMS:
                coefficients[s + 1] = -sign * odd_sums[s // 2] / math.factorial(s + 1)
        derivative = coefficients[1:] * np.arange(1, PHAT_TERMS)

        def evaluate(phi: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
            phi = np.asarray(phi, dtype=np.float64)
            return (np.polynomial.polynomial.polyval(phi, coefficients),
                    np.polynomial.polynomial.polyval(phi, derivative))

        return evaluate


def _sinc_series(phi: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """sinc(φ) and sinc′(φ) for |φ| ≤ ½, from their Taylor series, which (unlike sin(πφ)/(πφ)) don't cancel as
    φ → 0: sinc(φ) = Σ_n (−u)^n/(2n + 1)! and sinc′(φ) = π²φ·Σ_{n≥1} (−1)^n·2n·u^(n−1)/(2n + 1)!, u = (πφ)²."""
    u = (np.pi * phi) ** 2
    value, slope = np.zeros_like(phi), np.zeros_like(phi)
    for n in reversed(range(SINC_TERMS)):
        value = value * u + (-1) ** n / math.factorial(2 * n + 1)
        if n > 0:
            slope = slope * u + (-1) ** n * 2 * n / math.factorial(2 * n + 1)
    return value, np.pi ** 2 * phi * slope


def _slope_norms(a: np.ndarray, cancelled) -> np.ndarray:
    """‖a_c′‖ for each channel: the energy of the band-limited signal's derivative, (1/2π)·∫|A(ω)|²·ω² dω over
    [−π, π], rounded up.

    That's Σ_m R[m]·c[m] over the autocorrelation R (from an FFT long enough not to wrap), where c[0] = π²/3 and
    c[m] = 2(−1)^m/m² are the Fourier coefficients of ω². R is symmetric, so the sum is R[0]·π²/3 + 2·Σ_{m>0}.
    Rounding in R is at most of order R[0] times the FFT's relative error, and Σ|c[m]| = π², hence the margin.
    """
    frames = len(a)
    size = _fast_length(2 * frames - 1)
    m = np.arange(1, frames)
    c = np.where(m % 2, -2.0, 2.0) / m.astype(np.float64) ** 2
    norms = np.empty(a.shape[1])
    for channel in range(a.shape[1]):
        if cancelled and cancelled():
            raise Cancelled
        spectrum = np.fft.rfft(a[:, channel], size)
        autocorrelation = np.fft.irfft(spectrum.real ** 2 + spectrum.imag ** 2, size)[:frames]
        energy = float(a[:, channel] @ a[:, channel])
        slope_energy = autocorrelation[0] * np.pi ** 2 / 3 + 2 * float(autocorrelation[1:] @ c)
        margin = ROUNDING * math.log2(max(size, 2)) * np.pi ** 2 * energy
        norms[channel] = math.sqrt(max(slope_energy, 0.0) + margin)
    return norms


def longest_aligned(frames: int, reference_frames: int) -> int:
    """The longest `shift`'s output can be for `frames` frames moved by a lag find_offset finds against a reference
    of `reference_frames`: its lags all overlap the reference, so x moves at most reference_frames − 1 later."""
    return frames + max(reference_frames - 1, 0)


def shift(x: np.ndarray, lag: float, cancelled: Callable[[], bool] | None = None) -> np.ndarray:
    """`x` moved `lag` frames later (earlier if negative).

    A whole lag adds silence at the start, or drops the frames that would come before it; nothing else changes.
    Otherwise it's an ideal band-limited delay, the Whittaker–Shannon sum over every sample with no windowing,
    counting samples outside the file as silence, like `resample`:

        y[n] = Σ_k x[k]·sinc(n − lag − k)    for n = 0 … ⌈len(x) + lag⌉ − 1

    The delay is the same for every n, so this is one linear convolution, done by FFT, with sinc(i − φ) =
    −(−1)^i·sin(πφ)/(π(i − φ)), where lag = L + φ with L whole and |φ| ≤ ½. What the sinc spreads before n = 0
    or past the end is dropped, as a whole-sample shift drops what falls before the start.

    Raises Cancelled if `cancelled` returns True while it runs.
    """
    whole = round(float(lag))
    if lag == whole:
        if whole >= 0:
            return np.concatenate((np.zeros((whole, x.shape[1])), x))
        return x[-whole:].copy()
    phi = lag - whole  # exact
    frames, channels = x.shape
    length = math.ceil(frames + lag)
    if length <= 0:
        return np.zeros((0, channels))
    # y[n] = Σ_k x[k]·kernel[i] with i = n − L − k, which runs from −L − (frames − 1) to length − 1 − L.
    i = np.arange(-whole - (frames - 1), length - whole)
    kernel = -np.where(i % 2, -1.0, 1.0) * math.sin(math.pi * phi) / (np.pi * (i - phi))
    size = _fast_length(frames + len(i) - 1)
    # The kernel's transform and the first channel's are both needed at once anyway, so they run side by side.
    kernel_spectrum, first_spectrum = _parallel(lambda signal: np.fft.rfft(signal, size), (kernel, x[:, 0]))
    y = np.empty((length, channels))
    for channel in range(channels):  # one channel at a time, which bounds the memory the spectra take
        if cancelled and cancelled():
            raise Cancelled
        spectrum = first_spectrum if channel == 0 else np.fft.rfft(x[:, channel], size)
        first_spectrum = None
        product = np.fft.irfft(spectrum * kernel_spectrum, size)
        del spectrum
        y[:, channel] = product[frames - 1:frames - 1 + length]  # entry n + frames − 1 holds y[n]
    return y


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

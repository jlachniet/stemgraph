import io

import numpy as np
import pytest
import soundfile

from separation.store import stems
from separation.store.stems import FULL_SCALE, LARGEST, decode, encode
from store_helpers import RATE, float_wav, network_like


@pytest.mark.parametrize("peak", [1e-3, 0.7, 1.0, 37.5])
@pytest.mark.parametrize("channels", [1, 2])
def test_stems_round_trip_within_half_a_24_bit_step_of_their_peak(tmp_path, peak, channels):
    y = network_like(peak, channels)
    gain, bad = encode(float_wav(tmp_path / "in.wav", y), str(tmp_path / "out.flac"))
    assert not bad
    assert soundfile.info(str(tmp_path / "out.flac")).subtype == "PCM_24"
    back, rate = decode(str(tmp_path / "out.flac"), gain)
    assert rate == RATE and back.shape == (len(y), channels) and back.dtype == np.float64
    step = gain / FULL_SCALE
    assert np.max(np.abs(back - y.astype(np.float64))) <= step / 2 * (1 + 1e-9)
    assert np.isclose(np.max(np.abs(back)), peak, rtol=1e-6)  # the loudest sample is the largest 24-bit value


def test_decoding_always_gives_the_same_samples_and_encoding_them_again_changes_nothing(tmp_path):
    y = network_like(2.3)
    gain, _ = encode(float_wav(tmp_path / "in.wav", y), str(tmp_path / "a.flac"))
    first, _ = decode(str(tmp_path / "a.flac"), gain)
    assert np.array_equal(first, decode(str(tmp_path / "a.flac"), gain)[0])
    again, _ = encode(float_wav(tmp_path / "again.wav", first.astype(np.float32)), str(tmp_path / "b.flac"))
    second, _ = decode(str(tmp_path / "b.flac"), again)
    assert np.max(np.abs(second - first)) <= again / FULL_SCALE  # within a step


def test_silence_and_samples_that_are_not_numbers(tmp_path):
    gain, bad = encode(float_wav(tmp_path / "silent.wav", np.zeros((100, 2), np.float32)), str(tmp_path / "s.flac"))
    assert gain == 1.0 and not bad
    assert np.array_equal(decode(str(tmp_path / "s.flac"), gain)[0], np.zeros((100, 2)))
    y = network_like(0.5, frames=100)
    y[10, 0], y[20, 1], y[30, 0] = np.nan, np.inf, -np.inf
    gain, bad = encode(float_wav(tmp_path / "bad.wav", y), str(tmp_path / "b.flac"))
    back, _ = decode(str(tmp_path / "b.flac"), gain)
    assert bad and back[10, 0] == back[20, 1] == back[30, 0] == 0
    assert np.isclose(np.max(np.abs(back)), np.max(np.abs(np.nan_to_num(y, posinf=0, neginf=0))), rtol=1e-6)


def test_the_largest_sample_is_the_largest_24_bit_value(tmp_path):
    y = network_like(5.0)
    encode(float_wav(tmp_path / "in.wav", y), str(tmp_path / "out.flac"))
    raw, _ = soundfile.read(str(tmp_path / "out.flac"), dtype="int32")
    assert np.max(np.abs(raw >> 8)) == LARGEST


def test_compression_level_5_is_libflacs_default(tmp_path):
    """libsndfile turns compression_level × 8 into FLAC's level; its default is level 5."""
    y = (network_like(1.0) * 1e6).astype(np.int32) << 8

    def flac(**options) -> bytes:
        out = io.BytesIO()
        soundfile.write(out, y, RATE, format="FLAC", subtype="PCM_24", **options)
        return out.getvalue()

    assert flac(compression_level=stems.FLAC_LEVEL / 8) == flac()

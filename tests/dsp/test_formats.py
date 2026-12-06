"""Export formats: their options, sample rates, and the files they write."""

import os

import numpy as np
import pytest
import soundfile

from dsp import formats
from dsp.formats import Export

SECONDS = 4
FLOAT = Export(formats.WAV, {"wav_depth": formats.DEPTH_FLOAT})


def noise(rate: int, seconds: float = SECONDS, level: float = 0.3) -> np.ndarray:
    return np.random.default_rng(0).uniform(-level, level, (int(rate * seconds), 2))


@pytest.mark.parametrize("export, extension, file_format, subtype", [
    (Export(formats.WAV, {"wav_depth": formats.DEPTH_16}), ".wav", "WAV", "PCM_16"),
    (Export(formats.WAV, {"wav_depth": formats.DEPTH_24}), ".wav", "WAV", "PCM_24"),
    (Export(formats.WAV), ".wav", "WAV", "PCM_16"),
    (FLOAT, ".wav", "WAV", "FLOAT"),
    (Export(formats.FLAC, {"flac_depth": formats.DEPTH_16, "flac_level": "8"}), ".flac", "FLAC", "PCM_16"),
    (Export(formats.FLAC), ".flac", "FLAC", "PCM_16"),
    (Export(formats.FLAC, {"flac_depth": formats.DEPTH_24}), ".flac", "FLAC", "PCM_24"),
    (Export(formats.MP3), ".mp3", "MP3", "MPEG_LAYER_III"),
    (Export(formats.MP3, {"mp3_mode": formats.VARIABLE, "mp3_quality": "2"}), ".mp3", "MP3", "MPEG_LAYER_III"),
    (Export(formats.VORBIS), ".ogg", "OGG", "VORBIS"),
    (Export(formats.OPUS), ".opus", "OGG", "OPUS"),
])
def test_each_format_writes_files_that_read_back(tmp_path, export, extension, file_format, subtype):
    rate = export.file_rate(44100)
    path = str(tmp_path / f"out{export.extension}")
    formats.write(path, noise(rate), rate, export)
    info = soundfile.info(path)
    assert export.extension == extension
    assert (info.format, info.subtype, info.samplerate, info.channels) == (file_format, subtype, rate, 2)
    assert abs(info.frames / rate - SECONDS) < 0.1


def test_lossless_formats_keep_the_audio(tmp_path):
    x = noise(44100)
    for export, tolerance in ((Export(formats.FLAC, {"flac_depth": formats.DEPTH_24}), 2 ** -22), (FLOAT, 0)):
        path = str(tmp_path / f"out{export.extension}")
        formats.write(path, x, 44100, export)
        assert np.abs(soundfile.read(path)[0] - x).max() <= tolerance + 1e-7


@pytest.mark.parametrize("export, kbps", [
    (Export(formats.MP3, {"mp3_mode": formats.CONSTANT, "mp3_bitrate": "128"}), 128),
    (Export(formats.MP3, {"mp3_mode": formats.CONSTANT, "mp3_bitrate": "192"}), 192),
    (Export(formats.MP3, {"mp3_mode": formats.CONSTANT, "mp3_bitrate": "320"}), 320),
    (Export(formats.OPUS, {"opus_bitrate": "96"}), 96),
    (Export(formats.OPUS, {"opus_bitrate": "192"}), 192),
])
def test_lossy_files_have_the_bitrate_chosen(tmp_path, export, kbps):
    rate = export.file_rate(44100)
    path = tmp_path / f"out{export.extension}"
    formats.write(str(path), noise(rate, seconds=10), rate, export)
    measured = os.path.getsize(path) * 8 / 10 / 1000
    assert abs(measured - kbps) / kbps < 0.1


def test_mp3_bitrates_turn_into_libsndfiles_levels():
    # libsndfile takes 320 − level × 288 kbps, truncated, so each must land on (or just above) its bitrate.
    for kbps in (128, 160, 192, 256, 320):
        level = formats.mp3_constant_level(kbps)
        assert 0 <= level < 1 and int(320 - level * 288) == kbps


def test_opus_bitrates_turn_into_libsndfiles_levels():
    for kbps in (64, 96, 128, 160, 192, 256):
        per_channel = int((1 - formats.opus_level(kbps, 2)) * 250000 + 6000)
        assert abs(per_channel * 2 - kbps * 1000) <= 2


def test_samples_past_full_scale_clip_rather_than_wrap(tmp_path):
    x = np.full((1000, 2), 1.5)
    x[:, 1] = -1.5
    path = str(tmp_path / "out.wav")
    formats.write(path, x, 44100, Export(formats.WAV, {"wav_depth": formats.DEPTH_16}))
    data = soundfile.read(path, dtype="int16")[0]
    assert np.all(data[:, 0] == 32767) and np.all(data[:, 1] <= -32767)


def test_float_files_keep_samples_past_full_scale(tmp_path):
    path = str(tmp_path / "out.wav")
    formats.write(path, np.full((100, 2), 2.0), 44100, FLOAT)
    assert np.all(soundfile.read(path)[0] == 2.0)


@pytest.mark.parametrize("rate, mp3, opus", [
    (44100, 44100, 48000), (48000, 48000, 48000), (88200, 44100, 48000), (96000, 48000, 48000),
    (176400, 44100, 48000), (192000, 48000, 48000),
])
def test_formats_that_cant_hold_the_project_rate_are_resampled(rate, mp3, opus):
    assert Export(formats.MP3).file_rate(rate) == mp3
    assert Export(formats.OPUS).file_rate(rate) == opus
    for key in (formats.WAV, formats.FLAC, formats.VORBIS):
        assert Export(key).file_rate(rate) == rate


def test_mp3_shows_bitrate_or_quality_by_its_mode():
    assert Export(formats.MP3).shown_options() == ("mp3_mode", "mp3_quality")
    assert Export(formats.MP3, {"mp3_mode": formats.CONSTANT}).shown_options() == ("mp3_mode", "mp3_bitrate")
    assert Export(formats.FLAC).shown_options() == ("flac_depth", "flac_level")


def test_only_32_bit_float_wav_is_floating():
    assert FLOAT.floating
    assert not Export().floating
    assert not Export(formats.WAV, {"wav_depth": formats.DEPTH_24}).floating
    assert not Export(formats.FLAC).floating


def test_saved_choices_round_trip_and_bad_ones_fall_back_to_defaults():
    export = Export(formats.MP3, {"mp3_mode": formats.VARIABLE, "mp3_quality": "3", "flac_level": "8"})
    restored = Export.from_dict(export.to_dict())
    assert restored.format == formats.MP3
    assert all(restored.option(name) == export.option(name) for name in formats.OPTIONS)
    restored = Export.from_dict({"format": "aac", "mp3_bitrate": "999", "flac_level": "8", "wav_depth": 24})
    assert restored.format == formats.FLAC
    assert restored.option("mp3_bitrate") == "320" and restored.option("flac_level") == "8"
    assert restored.option("wav_depth") == formats.DEPTH_16
    assert Export.from_dict(None) == Export.from_dict("nonsense") == Export.from_dict({})


def test_the_defaults_follow_each_codecs_documentation():
    # 16-bit FLAC and WAV; FLAC's own default level; LAME's --preset standard (V2); Xiph's "very-near-CD-quality"
    # Vorbis 6; the 128 kbps Xiph calls "pretty much transparent" for stereo Opus. See formats.OPTIONS.
    export = formats.DEFAULT
    assert (export.format, export.option("wav_depth")) == (formats.FLAC, formats.DEPTH_16)
    assert (export.option("flac_depth"), export.option("flac_level")) == (formats.DEPTH_16, "5")
    assert (export.option("mp3_mode"), export.option("mp3_quality")) == (formats.VARIABLE, "2")
    assert export.option("vorbis_quality") == "6"
    assert export.option("opus_bitrate") == "128"

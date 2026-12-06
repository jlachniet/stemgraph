"""Fixtures for the build tests."""

import pytest

from dsp import formats
from separate_helpers import FakeMvsep
from separation.mvsep import mvsep
from separation.store.store import SeparationStore


@pytest.fixture(autouse=True)
def float_output(monkeypatch):
    """Builds write 32-bit float WAV unless a test chooses otherwise, so the build's audio reads back exactly."""
    monkeypatch.setattr(formats, "DEFAULT", formats.Export(formats.WAV, {"wav_depth": formats.DEPTH_FLOAT}))


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(mvsep, "POLL_INTERVAL", 0.01)
    return FakeMvsep()


@pytest.fixture
def cache(tmp_path):
    return SeparationStore(str(tmp_path / "store"))

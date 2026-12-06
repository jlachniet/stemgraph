import sys
from pathlib import Path

from assets import asset_dir


def test_assets_are_beside_src_when_run_from_source():
    assert (asset_dir() / "logo.svg").is_file()


def test_assets_are_inside_the_bundle_when_frozen(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert asset_dir() == Path(tmp_path) / "assets"

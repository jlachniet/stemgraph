"""Projects saved by 0.1.0, whose Match Level matched levels as Subtract does: they build what they did then."""

import json

import numpy as np
import pytest

from build_helpers import finish, noise, read, run, tone
from building import names
from building.build import make_plan
from building.plan import INFO
from document.project import FORMAT, loads


def old_project(tmp_path, reference: str, source: str, output_name: str = "Out"):
    """A 0.1.0 project: two Inputs, a Match Level matching the second to the first, and an Output."""
    nodes = [
        {"id": 1, "type": "input", "x": 0, "y": 0, "values": {"name": "Loud", "file": reference}},
        {"id": 2, "type": "input", "x": 0, "y": 100, "values": {"name": "Quiet", "file": source}},
        {"id": 3, "type": "match", "x": 250, "y": 0, "values": {}},
        {"id": 4, "type": "output", "x": 500, "y": 0, "values": {"name": output_name} if output_name else {}},
    ]
    ends = [(1, 0, 3, 0), (2, 0, 3, 1), (3, 0, 4, 0)]
    connections = [dict(zip(("src", "src_output", "dst", "dst_input"), e, strict=True)) for e in ends]
    text = json.dumps({"format": FORMAT, "version": 1, "nodes": nodes, "connections": connections})
    graph, _ = loads(text, str(tmp_path / "old.sgp"))
    return graph


@pytest.mark.parametrize("sign", [1, -1])
def test_an_old_match_level_still_scales_the_audio_to_the_reference_keeping_its_polarity(tmp_path, sign):
    out = tmp_path / "out"
    out.mkdir()
    loud = read(tone(tmp_path / "loud.wav")).astype(np.float64)
    quiet = noise(tmp_path / "quiet.wav", 0, data=loud * 0.5 * sign)
    plan = make_plan(old_project(tmp_path, str(tmp_path / "loud.wav"), quiet))
    assert [s.label for s in plan.steps] == [
        "Loading loud.wav", "Loading quiet.wav", "Matching the level of Quiet to Loud", "Preparing Out.wav",
        *finish("Out.wav")]
    ok, _, lines = run(plan, out)
    assert ok and (INFO, "Changed the level of Quiet by +6.02 dB to match Loud.") in lines
    assert ((INFO, "Quiet has the opposite polarity to Loud; left as it is.") in lines) == (sign < 0)
    assert np.allclose(read(out / "Out.wav"), loud * sign, atol=1e-6)


def test_an_old_match_levels_output_keeps_its_name(tmp_path):
    graph = old_project(tmp_path, tone(tmp_path / "loud.wav"), tone(tmp_path / "quiet.wav"), output_name="")
    assert list(names.output_names(graph).values()) == ["Quiet level matched"]

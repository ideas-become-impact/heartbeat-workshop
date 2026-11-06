from dataclasses import replace
import json

import pytest

from heartbeat.compare import compare
from heartbeat.sources import DEMO_PATH, Frame, read_recording


def save(path, kind, frames):
    with path.open("w") as stream:
        stream.write(json.dumps({"type": "metadata", "source_kind": kind}) + "\n")
        for frame in frames:
            stream.write(json.dumps({"type": "frame", "frame": frame.to_dict()}) + "\n")


def test_comparison_alignment_and_missing_reference(tmp_path):
    _, rows = read_recording(DEMO_PATH)
    optical = [f for f, _ in rows[:1200]]
    reference = [Frame(i, f.t + 3, None, f.bpm, contact=True) for i, f in enumerate(optical[::50])]
    a, b = tmp_path / "optical.jsonl", tmp_path / "reference.jsonl"
    save(a, "ppg", optical)
    save(b, "ble", reference)
    result = compare(a, b, -3)
    assert result["paired_coverage"] == 1
    assert result["median_absolute_bpm_error"] < 3
    save(b, "ble", [replace(f, contact=False) for f in reference])
    result = compare(a, b, -3)
    assert result["median_absolute_bpm_error"] is None
    assert result["optical_coverage"] == 1
    assert result["paired_coverage"] == 0
    with pytest.raises(ValueError):
        compare(a, b, 500)

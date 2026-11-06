"""Generate a reproducible synthetic replay fixture, never human measurements."""
import argparse
import json
from pathlib import Path

import numpy as np

from .sources import DEMO_PATH, Frame
from .lesson import CLASS_LABELS, TASK_ID


def generate(path=DEMO_PATH):
    rng = np.random.default_rng(42)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    seq = 0
    with path.open("w", encoding="utf-8") as stream:
        stream.write(json.dumps({"type": "metadata", "schema": 1, "source_kind": "ppg",
                                 "task_id": TASK_ID, "class_labels": CLASS_LABELS,
                                 "synthetic": True, "description": "Synthetic resting and ongoing-exercise pulse waves; not participant data"}) + "\n")
        for trial in range(8):
            label = trial % 2
            bpm = (73 if label == 0 else 117) + rng.normal(0, 4)
            phase = rng.uniform(0, 1)
            amplitude = rng.uniform(55, 90)
            for i in range(1200):
                local = i / 50
                # Class 1 represents sustained exercise after the initial transition,
                # not a cooling-down trace. This is illustrative, not a physiology model.
                rate = bpm + 1.5 * np.sin(local / 7) + (2 * (1 - np.exp(-local / 10)) if label else 0)
                phase += rate / 60 / 50
                cycle = phase % 1
                pulse = np.exp(-((cycle - .2) / .09)**2)
                raw = 500 + amplitude * pulse + 3 * np.sin(local / 3) + rng.normal(0, 1.2)
                frame = Frame(seq, seq / 50, round(float(raw), 2), round(float(rate), 2), (), None, int(phase))
                stream.write(json.dumps({"type": "frame", "frame": frame.to_dict(),
                                         "recording_id": f"synthetic-{trial}", "label": label,
                                         "condition": "exercising" if label else "resting",
                                         "eligible": i >= 100}, separators=(",", ":")) + "\n")
                seq += 1
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default=str(DEMO_PATH))
    generate(parser.parse_args().output)

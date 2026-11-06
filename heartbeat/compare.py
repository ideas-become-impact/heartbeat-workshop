"""Compare aligned optical BPM windows with a separately recorded reference."""
import argparse
from dataclasses import replace
import json

import numpy as np

from .features import extract
from .sources import read_recording


def compare(optical_path, reference_path, reference_offset=0):
    optical_meta, optical_rows = read_recording(optical_path)
    _, reference_rows = read_recording(reference_path)
    if optical_meta.get("source_kind") != "ppg":
        raise ValueError("The first recording must contain an optical waveform.")
    if not np.isfinite(reference_offset):
        raise ValueError("Reference offset must be finite.")
    optical = [f for f, _ in optical_rows]
    reference = [replace(f, t=f.t + reference_offset) for f, _ in reference_rows]
    start = max(optical[0].t, reference[0].t)
    end = min(optical[-1].t, reference[-1].t)
    errors, accepted, missing_reference, total = [], 0, 0, 0
    for t in np.arange(start, end - 10 + .03, 1):
        total += 1
        candidate = extract([f for f in optical if t <= f.t < t + 10])
        if not candidate["valid"]:
            continue
        accepted += 1
        frames = [f for f in reference if t <= f.t < t + 10]
        if (len(frames) < 8 or frames[-1].t - frames[0].t < 8
                or max(np.diff([f.t for f in frames]), default=0) > 2.5
                or any(f.contact is False or f.bpm is None or not 30 <= f.bpm <= 240 for f in frames)):
            missing_reference += 1
            continue
        errors.append(abs(candidate["bpm"] - float(np.median([f.bpm for f in frames]))))
    if not total:
        raise ValueError("Recordings need at least ten seconds of aligned overlap.")
    return {"reference_offset_seconds": reference_offset, "windows": total,
            "accepted_optical_windows": accepted, "optical_coverage": accepted / total,
            "paired_windows": len(errors), "paired_coverage": len(errors) / total,
            "missing_reference_windows": missing_reference,
            "median_absolute_bpm_error": float(np.median(errors)) if errors else None,
            "p95_absolute_bpm_error": float(np.percentile(errors, 95)) if errors else None,
            "note": "Overlapping 10-second windows evaluated each second; comparison sensor is not clinical ground truth."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("optical")
    parser.add_argument("reference")
    parser.add_argument("--reference-offset", type=float, default=0)
    args = parser.parse_args()
    try:
        print(json.dumps(compare(args.optical, args.reference, args.reference_offset), indent=2))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()

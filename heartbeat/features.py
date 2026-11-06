"""Conservative quality checks and time-based physiological features."""
import numpy as np

WINDOW_SECONDS = 10.0


def extract(frames, kind="ppg", duration=WINDOW_SECONDS):
    def reject(reason):
        return {"valid": False, "reason": reason, "features": None, "bpm": None}

    if len(frames) < (20 if kind == "ppg" else 5):
        return reject("Collecting a complete 10-second window")
    t = np.array([f.t for f in frames])
    if t[-1] - t[0] < duration - (0.1 if kind == "ppg" else 1.1):
        return reject("Collecting a complete 10-second window")
    if (np.diff(t) <= 0).any() or np.max(np.diff(t)) > (0.3 if kind == "ppg" else 2.5):
        return reject("Gap in the signal; check the connection")
    if any(f.contact is False for f in frames):
        return reject("Sensor contact lost")
    if kind == "ppg":
        if len(frames) < duration * 50 * .9:
            return reject("Too many missing samples")
        raw = np.array([f.raw for f in frames], dtype=float)
        if not np.isfinite(raw).all():
            return reject("Missing optical signal")
        if np.mean((raw <= 3) | (raw >= 1020)) > .02:
            return reject("Signal clipped; adjust sensor contact")
        span = np.percentile(raw, 95) - np.percentile(raw, 5)
        if span < 8 or span > 650:
            return reject("Weak or unstable signal; adjust the holder")
        smooth = np.convolve(raw, np.ones(5) / 5, mode="valid")
        times = t[2:-2]
        candidates = np.where((smooth[1:-1] > smooth[:-2]) & (smooth[1:-1] >= smooth[2:]) &
                              (smooth[1:-1] > np.median(smooth) + span * .2))[0] + 1
        peaks = []
        for index in candidates[np.argsort(smooth[candidates])[::-1]]:
            if all(abs(times[index] - times[p]) >= .3 for p in peaks):
                peaks.append(index)
        beat_times = times[sorted(peaks)]
        if len(beat_times) < 5:
            return reject("Not enough clear beats; keep still")
        intervals = np.diff(beat_times)
        if not np.isfinite(intervals).all() or ((intervals < .25) | (intervals > 2)).any():
            return reject("Irregular or missed beats; reacquire a steady signal")
        if np.std(intervals) / np.mean(intervals) > .25:
            return reject("Unstable beat timing; keep still and check contact")
        bpm = 60 / intervals
    else:
        # BLE HR is a reported/smoothed series, not a waveform. RR values are retained
        # in recordings but not fabricated when an optical wearable omits them.
        bpm = np.array([f.bpm for f in frames], dtype=float)
        if len(bpm) < duration * .8 or not np.isfinite(bpm).all() or ((bpm < 30) | (bpm > 240)).any():
            return reject("Waiting for consistent heart-rate reports")
    cv = np.std(bpm) / np.mean(bpm)
    split = max(1, len(bpm) // 2)
    trend = (np.median(bpm[-split:]) - np.median(bpm[:split])) / duration
    values = [float(np.median(bpm)), float(trend), float(cv), float(np.percentile(bpm, 90) - np.percentile(bpm, 10))]
    return {"valid": True, "reason": "Signal ready" if kind == "ppg" else "Reported heart rate ready", "features": values, "bpm": values[0]}


def recording_features(frames, kind="ppg"):
    """Nonoverlapping windows within one already-separated recording."""
    if not frames:
        return [], 0
    features, rejected = [], 0
    start, end = frames[0].t, frames[-1].t
    while start + WINDOW_SECONDS <= end + .03:
        result = extract([f for f in frames if start <= f.t < start + WINDOW_SECONDS], kind)
        if result["valid"]:
            features.append(result["features"])
        else:
            rejected += 1
        start += WINDOW_SECONDS
    return features, rejected

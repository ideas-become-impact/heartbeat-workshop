"""One station, one device owner, versioned recordings and background training."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from pathlib import Path
import threading
import time
from uuid import uuid4

from .features import extract, recording_features
from .lesson import CLASS_LABELS, TASK_ID, require_current_lesson
from .model import ModelBundle, fit_experiment
from .sources import BLESource, BadFrame, DEMO_PATH, read_recording

REST_BREAK_SECONDS = 30


class Workshop:
    def __init__(self, storage, model_path=None):
        self.storage = Path(storage)
        self.storage.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.control_lock = threading.Lock()
        self.stop_event = threading.Event()
        self.worker = None
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="training")
        self.version = 0
        self.job_generation = 0
        self._new_session()
        if model_path:
            self.model = ModelBundle.load(model_path)
            self.kind = self.model.metadata["source_kind"]
            self.synthetic = bool(self.model.metadata.get("synthetic", False))

    def _new_session(self):
        self.session_id = uuid4().hex[:12]
        self.log_path = self.storage / f"{self.session_id}.jsonl"
        self.model_path = self.storage / f"{self.session_id}-model.json"
        self.frames = deque(maxlen=2000)
        self.records = []
        self.active = None
        self.rest_until = None
        self.model = None
        self.kind = None
        self.source_name = None
        self.source_key = None
        self.state = "disconnected"
        self.error = None
        self.last_arrival = None
        self.timeline_last_arrival = None
        self.last_t = 0
        self.cursor = 0
        self.bad_frames, self.dropped = 0, 0
        self.lag = 0
        self.quality = extract([])
        self.prediction = None
        self.prediction_after = 0
        self.last_feature_t = -float("inf")
        self.training = False
        self.synthetic = False
        self.log = None

    def _event(self, record):
        if self.log:
            self.log.write(json.dumps(record, allow_nan=False) + "\n")

    def connect(self, factory, kind, name, synthetic=False, identity=None):
        with self.control_lock:
            with self.lock:
                if self.worker and self.worker.is_alive():
                    raise ValueError("Disconnect the current source before connecting another.")
                if self.training:
                    raise ValueError("Wait for training to finish.")
                if self.kind and self.kind != kind and (self.records or self.model):
                    raise ValueError("Start a new session before changing sensor type.")
                if (self.records or self.model) and self.synthetic != synthetic:
                    raise ValueError("Start a new session before mixing synthetic and physical recordings.")
                identity = identity or name
                if self.source_key and identity != self.source_key and (self.records or self.model):
                    raise ValueError("Start a new session before changing devices or replay files.")
                self.source_key = identity
                self.kind, self.source_name, self.synthetic = kind, name, synthetic
                self.error, self.state = None, "connecting"
                self.frames.clear()
                self.quality, self.prediction = extract([]), None
                self.last_arrival = None
                self.last_feature_t = -float("inf")
                self.stop_event = threading.Event()
                self.worker = threading.Thread(target=self._read, args=(factory, self.stop_event), daemon=True)
                self.worker.start()

    def _read(self, factory, stop):
        source = None
        try:
            source = factory()
            with self.lock:
                self.log = self.log_path.open("a", encoding="utf-8")
                self._event({"type": "metadata", "schema": 1, "session_id": self.session_id,
                             "task_id": TASK_ID, "class_labels": CLASS_LABELS,
                             "source_kind": self.kind, "source": self.source_name, "synthetic": self.synthetic})
                self.state = "checking signal"
                offset = self.last_t + .02
            origin, host_origin, previous = None, None, None
            last_received = time.monotonic()
            idle_timeout = getattr(source, "idle_timeout", 5)
            invalid_streak = 0
            while not stop.is_set():
                try:
                    frame = source.read(.2)
                except BadFrame as exc:
                    with self.lock:
                        self.bad_frames += 1
                        self.error = str(exc)
                    invalid_streak += 1
                    if invalid_streak >= 50:
                        raise RuntimeError(str(exc)) from exc
                    continue
                now = time.monotonic()
                if frame is None:
                    if now - last_received >= idle_timeout:
                        raise TimeoutError(f"No readings for {idle_timeout} seconds. Check the device and reconnect.")
                    continue
                last_received, invalid_streak = now, 0
                if origin is None:
                    origin, host_origin = frame.t, now
                    with self.lock:
                        if self.timeline_last_arrival is not None:
                            # Preserve downtime so exported comparisons cannot bridge a disconnect.
                            offset = self.last_t + max(.02, (now - self.timeline_last_arrival) * source.speed)
                if previous and (frame.t <= previous.t or frame.seq <= previous.seq):
                    raise RuntimeError("Source clock or sequence restarted. Reconnect for a fresh stream.")
                with self.lock:
                    self.dropped += max(0, frame.seq - previous.seq - 1) if previous else 0
                    self.lag = max(0, now - host_origin - (frame.t - origin) / source.speed)
                    self.cursor += 1
                    sample = replace(frame, t=frame.t - origin + offset, seq=self.cursor)
                    self._ingest(sample, now, device_frame=frame)
                previous = frame
        except Exception as exc:
            with self.lock:
                self.error = str(exc) or type(exc).__name__
        finally:
            if source:
                try:
                    source.close()
                except Exception as exc:
                    with self.lock:
                        self.error = str(exc)
            with self.lock:
                self._finish_recording("Source disconnected")
                if self.log:
                    self.log.close()
                    self.log = None
                self.state, self.prediction = "disconnected", None

    def _ingest(self, frame, arrived=None, device_frame=None):
        """Caller holds lock. Also usable by deterministic acquisition fixtures."""
        self.frames.append(frame)
        self.last_t, self.last_arrival = frame.t, arrived if arrived is not None else time.monotonic()
        self.timeline_last_arrival = self.last_arrival
        eligible = False
        if self.active:
            if self.active["start"] is None:
                self.active["start"] = frame.t
            elapsed = frame.t - self.active["start"]
            eligible = elapsed >= 2 and self.lag < 2
            if eligible:
                self.active["frames"].append(frame)
        self._event({"type": "frame", "frame": frame.to_dict(),
                     "device_t": device_frame.t if device_frame else frame.t,
                     "device_seq": device_frame.seq if device_frame else frame.seq,
                     "arrival_monotonic": self.last_arrival,
                     "recording_id": self.active["id"] if self.active else None,
                     "label": self.active["label"] if self.active else None, "eligible": eligible})
        if self.active and frame.t - self.active["start"] >= 22.1 - 1e-6:
            self._finish_recording()
        if frame.t - self.last_feature_t >= 1:
            self.last_feature_t = frame.t
            window = [f for f in self.frames if f.t >= frame.t - 10]
            self.quality = extract(window, self.kind or "ppg")
            if self.lag >= 2:
                self.quality = {"valid": False, "reason": "Acquisition is falling behind; reconnect", "features": None, "bpm": None}
            self.prediction = None
            if self.quality["valid"] and self.model and frame.t >= self.prediction_after:
                started = time.perf_counter()
                scores = {name: float(self.model.scores(self.quality["features"], name)[0])
                          for name in ("mlp", "logistic", "threshold")}
                self.prediction = {"scores": scores, "window_end": frame.t,
                                   "compute_ms": (time.perf_counter() - started) * 1000,
                                   "delta_bpm": self.quality["bpm"] - self.model.metadata["baseline_bpm"]}
            if self.state != "disconnected":
                self.state = "ready" if self.quality["valid"] else "checking signal"
            if self.log:
                self.log.flush()

    def start_recording(self, label):
        if type(label) is not int or label not in (0, 1):
            raise ValueError("Choose resting (0) or exercising (1).")
        with self.lock:
            if self.active or self.training:
                raise ValueError("Finish the current recording or training job first.")
            if self.rest_until is not None and time.monotonic() < self.rest_until:
                raise ValueError("Finish the 30-second rest break before recording another trial.")
            if (self.state in ("disconnected", "connecting") or not self.last_arrival
                    or time.monotonic() - self.last_arrival >= 2 or not self.quality["valid"]):
                raise ValueError("Wait for a fresh, steady signal before recording.")
            self.version += 1
            self.model, self.prediction = None, None
            self.rest_until = None
            self.active = {"id": uuid4().hex[:12], "label": label, "start": None, "frames": []}

    def _finish_recording(self, reason=None):
        if not self.active:
            return
        record = self.active
        features, rejected = recording_features(record["frames"], self.kind)
        self.records.append({"id": record["id"], "label": record["label"], "features": features,
                             "rejected_windows": rejected, "samples": len(record["frames"]),
                             "reason": reason or ("Saved" if features else "No complete, good-quality window; try again")})
        self._event({"type": "recording", **self.records[-1]})
        self.active = None
        if record["label"] == 1:
            self.rest_until = time.monotonic() + REST_BREAK_SECONDS
        if self.log:
            self.log.flush()

    def stop_recording(self):
        with self.lock:
            self._finish_recording("Stopped by participant")

    def disconnect(self):
        with self.control_lock:
            self.stop_event.set()
            if self.worker:
                self.worker.join(timeout=BLESource.connect_timeout + 3 if self.kind == "ble" else 11)
                if self.worker.is_alive():
                    raise ValueError("The connection is still closing. Try again shortly.")

    def reset(self):
        self.disconnect()
        with self.lock:
            self.version += 1
            self.job_generation += 1
            self._new_session()

    def load_demo(self):
        with self.lock:
            if self.records or self.active or self.training or (self.worker and self.worker.is_alive()):
                raise ValueError("Start a new session before loading the sample experiment.")
            metadata, rows = read_recording(DEMO_PATH)
            require_current_lesson(metadata)
            self.model, self.prediction = None, None
            grouped = {}
            for frame, row in rows:
                if row.get("eligible") and row.get("recording_id"):
                    key = row["recording_id"]
                    grouped.setdefault(key, {"label": row["label"], "frames": []})["frames"].append(frame)
            self.kind, self.synthetic = metadata["source_kind"], True
            self.source_name = "Synthetic example"
            self.version += 1
            for key, value in grouped.items():
                features, rejected = recording_features(value["frames"], self.kind)
                self.records.append({"id": key, "label": value["label"], "features": features,
                                     "rejected_windows": rejected, "samples": len(value["frames"]), "reason": "Synthetic example"})
            self.log_path.write_bytes(DEMO_PATH.read_bytes())
            self.last_t = rows[-1][0].t
            self.cursor = rows[-1][0].seq

    def train(self):
        with self.lock:
            if self.training or self.active:
                raise ValueError("Finish the active recording or training job first.")
            if any(sum(r["label"] == label and bool(r["features"]) for r in self.records) < 3 for label in (0, 1)):
                raise ValueError("Record three separate valid trials for each class before training.")
            if self.model and self.model.metadata.get("dataset_version") == self.version:
                return
            version, generation = self.version, self.job_generation
            records = [{**r, "features": [list(x) for x in r["features"]]} for r in self.records]
            kind, synthetic, path = self.kind, self.synthetic, self.model_path
            source_key = self.source_key
            self.training, self.error = True, None

        def work():
            try:
                model = fit_experiment(records, kind, version)
                model.metadata["synthetic"] = synthetic
                model.metadata["source_identity"] = source_key
                model.metadata["quality"] = {"accepted_windows": sum(len(r["features"]) for r in records),
                                             "rejected_windows": sum(r["rejected_windows"] for r in records)}
                with self.lock:
                    if self.version == version and self.job_generation == generation:
                        model.save(path)
                        self.model = model
                        self.prediction_after = self.last_t + 10
                        self.last_feature_t = -float("inf")
            except Exception as exc:
                with self.lock:
                    if self.job_generation == generation:
                        self.error = f"Training failed: {exc}"
            finally:
                with self.lock:
                    if self.job_generation == generation:
                        self.training = False

        self.executor.submit(work)

    def snapshot(self, after=0):
        with self.lock:
            now = time.monotonic()
            age = None if self.last_arrival is None else now - self.last_arrival
            stale = age is None or age >= 2 or self.state == "disconnected"
            active = None
            if self.active:
                elapsed = max(0, self.last_t - self.active["start"]) if self.active["start"] is not None else 0
                active = {"id": self.active["id"], "label": self.active["label"], "elapsed": elapsed,
                          "settling": elapsed < 2, "duration": 22.1}
            counts = [sum(r["label"] == label and bool(r["features"]) for r in self.records) for label in (0, 1)]
            return {"session_id": self.session_id, "task_id": TASK_ID, "class_labels": CLASS_LABELS,
                    "state": "training" if self.training else "recording" if active else self.state,
                    "connected": bool(self.worker and self.worker.is_alive()), "source": self.source_name,
                    "source_kind": self.kind, "synthetic": self.synthetic, "error": self.error,
                    "age_seconds": age, "stale": stale, "lag_seconds": self.lag,
                    "bad_frames": self.bad_frames, "dropped_frames": self.dropped,
                    "cursor": self.cursor, "history_gap": bool(self.frames and after and after < self.frames[0].seq - 1),
                    "frames": [f.to_dict() for f in self.frames if f.seq > after],
                    "quality": {**self.quality, "valid": self.quality["valid"] and not stale,
                                "reason": "Waiting for fresh readings" if stale else self.quality["reason"]},
                    "recording": active, "counts": counts,
                    "rest_break": None if self.rest_until is None else {
                        "remaining_seconds": max(0, self.rest_until - now), "duration": REST_BREAK_SECONDS},
                    "recordings": [{k: v for k, v in r.items() if k != "features"} | {"windows": len(r["features"])} for r in self.records],
                    "can_train": min(counts) >= 3 and not active and not self.training,
                    "model": self.model.metadata if self.model else None,
                    "prediction_wait_seconds": max(0, self.prediction_after - self.last_t) if self.model else 0,
                    "prediction": self.prediction if not stale else None,
                    "dataset_version": self.version}

    def close(self):
        self.disconnect()
        self.executor.shutdown(wait=True, cancel_futures=True)

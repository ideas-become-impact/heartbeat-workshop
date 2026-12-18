from dataclasses import replace
import threading
import time

import pytest

from heartbeat.session import Workshop
from heartbeat.sources import DEMO_PATH, Frame, ReplaySource, read_recording


def wait_for(predicate, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.01)
    raise AssertionError("Timed out waiting for worker")


def test_worker_collects_without_browser_and_exports_replayable_data(tmp_path):
    station = Workshop(tmp_path)
    try:
        station.connect(lambda: ReplaySource(DEMO_PATH, speed=20), "ppg", "test", True)
        wait_for(lambda: len(station.frames) >= 520)
        with station.lock:
            assert station.quality["valid"]
        station.start_recording(0)
        wait_for(lambda: len(station.records) == 1)
        station.disconnect()
        assert len(station.records[0]["features"]) == 2
        metadata, rows = read_recording(station.log_path)
        assert metadata["synthetic"]
        assert len(rows) > 1500
        assert len({f.seq for f, _ in rows}) == len(rows)
        assert all(b.t > a.t for (a, _), (b, _) in zip(rows, rows[1:]))
        recorded = [r for _, r in rows if r["eligible"]]
        assert all(r["label"] == 0 for r in recorded)
        assert station.snapshot()["prediction"] is None
        # A subsequent connection extends the export clock instead of rewinding it.
        station.connect(lambda: ReplaySource(DEMO_PATH, speed=20), "ppg", "test", True)
        wait_for(lambda: station.last_t > rows[-1][0].t + .1)
        station.disconnect()
        ReplaySource(station.log_path).close()
    finally:
        station.close()


def test_recording_counts_complete_windows_without_aliasing(tmp_path):
    station = Workshop(tmp_path)
    station.kind = "ppg"
    station.state = "ready"
    _, rows = read_recording(DEMO_PATH)
    try:
        with station.lock:
            for f, _ in rows[:510]:
                station._ingest(f)
        station.start_recording(0)
        with pytest.raises(ValueError):
            station.start_recording(1)
        with station.lock:
            for f, _ in rows[510:1616]:
                station._ingest(f)
        assert station.active is None
        assert len(station.records) == 1
        assert len(station.records[0]["features"]) == 2
        assert station.records[0]["samples"] > 1000
        assert station.snapshot()["rest_break"] is None
        assert len({id(f) for f in station.frames}) == len(station.frames)
    finally:
        station.close()


@pytest.mark.parametrize("end_early", [False, True])
def test_exercise_break_uses_elapsed_time_and_keeps_recovery_unlabelled(tmp_path, monkeypatch, end_early):
    clock = [1000.0]
    monkeypatch.setattr("heartbeat.session.time.monotonic", lambda: clock[0])
    station = Workshop(tmp_path)
    station.kind, station.state = "ppg", "ready"
    events = []
    monkeypatch.setattr(station, "_event", events.append)
    _, rows = read_recording(DEMO_PATH)
    try:
        for frame, _ in rows[:510]:
            station._ingest(frame)
        station.start_recording(1)
        end = 610 if end_early else 1616
        for frame, _ in rows[510:end]:
            station._ingest(frame)
        if end_early:
            station.stop_recording()
        assert station.active is None
        assert station.snapshot()["rest_break"] == {"remaining_seconds": 30, "duration": 30}

        clock[0] += 15
        station._ingest(rows[end][0])
        assert events[-1]["type"] == "frame"
        assert events[-1]["label"] is None and events[-1]["recording_id"] is None
        assert not events[-1]["eligible"]
        # Repeated stops and state requests must not restart or shorten the break.
        station.stop_recording()
        for _ in range(2):
            assert station.snapshot()["rest_break"]["remaining_seconds"] == 15
        for label in (0, 1):
            with pytest.raises(ValueError, match="30-second rest break"):
                station.start_recording(label)

        clock[0] += 14.9
        station._ingest(rows[end + 1][0])
        assert station.snapshot()["rest_break"]["remaining_seconds"] == pytest.approx(.1)
        with pytest.raises(ValueError, match="30-second rest break"):
            station.start_recording(1)
        clock[0] += .1
        assert station.snapshot()["rest_break"]["remaining_seconds"] == 0
        assert station.active is None  # The next trial always starts explicitly.
        station.start_recording(1)
        assert station.active["label"] == 1
        assert station.snapshot()["rest_break"] is None
        station.stop_recording()
        station.reset()
        assert station.snapshot()["rest_break"] is None
    finally:
        station.close()


def test_disconnect_and_reconnect_preserve_exercise_break(tmp_path):
    station = Workshop(tmp_path)
    try:
        station.connect(lambda: ReplaySource(DEMO_PATH, speed=20), "ppg", "test", True)
        wait_for(lambda: station.quality["valid"])
        station.start_recording(1)
        station.disconnect()
        remaining = station.snapshot()["rest_break"]["remaining_seconds"]
        assert 29 < remaining <= 30
        station.connect(lambda: ReplaySource(DEMO_PATH, speed=20), "ppg", "test", True)
        wait_for(lambda: station.quality["valid"])
        assert 0 < station.snapshot()["rest_break"]["remaining_seconds"] <= remaining
        with pytest.raises(ValueError, match="30-second rest break"):
            station.start_recording(1)
    finally:
        station.close()


def test_reset_cancels_publication_of_inflight_training(tmp_path, monkeypatch):
    station = Workshop(tmp_path)
    entered, release = threading.Event(), threading.Event()
    from heartbeat import session
    original = session.fit_experiment
    def delayed(*args):
        entered.set()
        release.wait(3)
        return original(*args)
    monkeypatch.setattr(session, "fit_experiment", delayed)
    try:
        station.load_demo()
        station.train()
        assert entered.wait(2)
        station.reset()
        release.set()
        station.executor.shutdown(wait=True)
        assert station.model is None
        assert not station.records
    finally:
        release.set()
        station.close()


def test_stale_signal_cannot_predict_and_source_errors_close(tmp_path):
    class BrokenSource:
        kind, speed = "ppg", 1
        closed = False
        def read(self, timeout):
            raise OSError("Unplugged")
        def close(self):
            self.closed = True
    source = BrokenSource()
    station = Workshop(tmp_path)
    try:
        station.connect(lambda: source, "ppg", "test")
        wait_for(lambda: station.state == "disconnected")
        assert source.closed
        state = station.snapshot()
        assert state["stale"] and state["prediction"] is None
        assert "Unplugged" in state["error"]
        with pytest.raises(ValueError):
            station.start_recording(0)
    finally:
        station.close()


@pytest.mark.parametrize("bluetooth, limit", [(True, 30), (False, 5)])
@pytest.mark.parametrize("with_frame", [False, True])
def test_idle_timeout(tmp_path, monkeypatch, bluetooth, limit, with_frame):
    from types import SimpleNamespace
    from heartbeat.sources import BLESource

    clock = SimpleNamespace(now=100)
    clock.monotonic = lambda: clock.now
    monkeypatch.setattr("heartbeat.session.time", clock)

    class Source:
        speed = 1
        if bluetooth:
            idle_timeout = BLESource.idle_timeout

        def read(self, timeout):
            clock.now += 1
            if with_frame and clock.now == 101:
                return Frame(1, 0, None, 70)
            if clock.now > 101 + limit:
                raise AssertionError("Idle timeout missed")

        def close(self):
            pass

    station = Workshop(tmp_path)
    try:
        station.connect(Source, "ble" if bluetooth else "ppg", "test")
        station.worker.join(timeout=2)
        assert station.state == "disconnected"
        assert clock.now == 100 + int(with_frame) + limit
        assert f"No readings for {limit} seconds" in station.error
    finally:
        station.close()

import time

import pytest

from app.app import create_app
from heartbeat.sources import ReplaySource
from heartbeat.lesson import CLASS_LABELS, TASK_ID


@pytest.fixture
def application(tmp_path):
    app = create_app({"TESTING": True, "STORAGE_DIR": str(tmp_path), "REPLAY_SPEED": 20})
    yield app
    app.extensions["workshop"].close()


def test_starts_without_device_and_rejects_invalid_actions(application):
    client = application.test_client()
    assert client.get("/").status_code == 200
    assert client.get("/api/state").json["state"] == "disconnected"
    assert client.post("/api/train", json={}).status_code == 400
    assert client.post("/api/record", json={"label": 0}).status_code == 400
    assert client.post("/api/record", json={"label": True}).status_code == 400
    assert client.post("/api/connect", json=[]).status_code == 400
    assert client.post("/api/connect", json={"source": "unknown"}).status_code == 400
    assert client.post("/api/connect", data="{}").status_code == 415
    assert client.post("/api/reset", json={}, headers={"Origin": "https://unrelated.example"}).status_code == 403
    assert client.get("/api/state", headers={"Host": "unrelated.example"}).status_code == 400


def test_demo_train_predict_export_reset(application, tmp_path):
    client = application.test_client()
    assert client.post("/api/demo", json={}).status_code == 202
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        state = client.get("/api/state").json
        if state["model"] and state["prediction"]:
            break
        time.sleep(.025)
    assert state["counts"] == [4, 4]
    assert state["synthetic"]
    assert state["class_labels"] == ["Resting", "Exercising"]
    assert state["model"]["task_id"] == TASK_ID
    assert state["model"]["evaluation"]["test"]["mlp"]["windows"] == 4
    assert set(state["prediction"]["scores"]) == {"mlp", "logistic", "threshold"}
    export = client.get("/api/export")
    assert export.status_code == 200
    path = tmp_path / "download.jsonl"
    path.write_bytes(export.data)
    ReplaySource(path).close()
    assert client.get("/api/model").json["schema"] == 1
    assert state["prediction_wait_seconds"] == 0
    assert client.post("/api/record", json={"label": 1}).status_code == 202
    assert client.get("/api/state").json["recording"]["label"] == 1
    assert client.get("/api/state").json["model"] is None
    assert client.get("/api/model").status_code == 400
    after = state["cursor"]
    delta = client.get(f"/api/state?after={after}").json
    assert all(f["seq"] > after for f in delta["frames"])
    assert client.post("/api/reset", json={}).status_code == 200
    state = client.get("/api/state").json
    assert state["counts"] == [0, 0] and state["model"] is None
    assert state["state"] == "disconnected"


def test_cannot_record_immediately_after_disconnect(application):
    client = application.test_client()
    assert client.post("/api/demo", json={}).status_code == 202
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if client.get("/api/state").json["quality"]["valid"]:
            break
        time.sleep(.025)
    assert client.post("/api/disconnect", json={}).status_code == 200
    assert client.post("/api/record", json={"label": 0}).status_code == 400


def test_replay_does_not_relabel_old_recovery_data(application, tmp_path):
    import json
    from heartbeat.sources import Frame
    path = tmp_path / "old-recovery.jsonl"
    rows = [{"type": "metadata", "source_kind": "ppg", "class_labels": ["Resting", "Recovery"]},
            {"type": "frame", "frame": Frame(0, 0, 512).to_dict()}]
    path.write_text("\n".join(json.dumps(row) for row in rows))
    application.config["REPLAY_PATH"] = str(path)
    response = application.test_client().post("/api/connect", json={"source": "replay"})
    assert response.status_code == 400
    assert "cannot be relabeled" in response.json["error"]

"""Local workshop application; importing this module never opens a device."""
import asyncio
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_file
from werkzeug.exceptions import BadRequest

from heartbeat.session import Workshop
from heartbeat.lesson import require_current_lesson
from heartbeat.sources import BLESource, DEMO_PATH, ReplaySource, SerialSource, read_recording, serial_ports


def create_app(config=None, workshop=None):
    app = Flask(__name__, template_folder="template")
    app.config.from_mapping(STORAGE_DIR=str(Path(app.instance_path) / "recordings"),
                            REPLAY_PATH=str(DEMO_PATH), REPLAY_SPEED=1.0, MODEL_PATH=None,
                            MAX_CONTENT_LENGTH=1024 * 1024, TRUSTED_HOSTS=["localhost", "127.0.0.1", "[::1]"])
    if config:
        app.config.update(config)
    station = workshop or Workshop(app.config["STORAGE_DIR"], app.config["MODEL_PATH"])
    app.extensions["workshop"] = station

    @app.before_request
    def local_mutations():
        # A local device controller must not accept cross-origin browser commands.
        if request.method == "POST":
            origin = request.headers.get("Origin")
            if origin and origin.rstrip("/") != request.host_url.rstrip("/"):
                return jsonify(error="Use the workshop page to control the device."), 403
            if not request.is_json:
                return jsonify(error="Send a JSON request."), 415

    @app.errorhandler(ValueError)
    @app.errorhandler(BadRequest)
    def invalid(exc):
        return jsonify(error=str(exc)), 400

    def body():
        data = request.get_json()
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object.")
        return data

    @app.get("/")
    @app.get("/home")
    @app.get("/test")
    def home():
        return render_template("index.html")

    @app.get("/api/state")
    def state():
        try:
            after = int(request.args.get("after", 0))
        except ValueError:
            raise ValueError("The chart cursor must be an integer.") from None
        return jsonify(station.snapshot(max(0, after)))

    @app.get("/api/devices")
    def devices():
        return jsonify(serial=serial_ports())

    @app.post("/api/scan-bluetooth")
    def scan_bluetooth():
        try:
            from bleak import BleakScanner
            devices = asyncio.run(BleakScanner.discover(timeout=4))
            return jsonify(devices=[{"name": d.name or "Unnamed sensor", "address": d.address} for d in devices])
        except ImportError:
            raise ValueError("Install the bluetooth extra, then restart the app.") from None
        except Exception as exc:
            raise ValueError(f"Bluetooth scan failed: {exc}") from exc

    def connect_replay():
        path = app.config["REPLAY_PATH"]
        metadata, _ = read_recording(path)
        require_current_lesson(metadata)
        station.connect(lambda: ReplaySource(path, app.config["REPLAY_SPEED"], loop=True),
                        metadata.get("source_kind", "ppg"), "Recorded replay",
                        synthetic=bool(metadata.get("synthetic", False)), identity=str(Path(path).resolve()))

    @app.post("/api/connect")
    def connect():
        data = body()
        source = data.get("source")
        if source == "replay":
            connect_replay()
        elif source == "serial":
            port = data.get("port")
            if not isinstance(port, str) or port not in [p["port"] for p in serial_ports()]:
                raise ValueError("Select an available serial port and close Arduino Serial Monitor.")
            station.connect(lambda: SerialSource(port), "ppg", f"Arduino · {port}")
        elif source == "ble":
            address = data.get("address")
            if not isinstance(address, str) or not address.strip() or len(address) > 100:
                raise ValueError("Scan for and select a Bluetooth heart-rate sensor.")
            station.connect(lambda: BLESource(address.strip()), "ble", "Bluetooth heart-rate sensor", identity=address.strip())
        else:
            raise ValueError("Choose replay, serial, or ble.")
        return jsonify(ok=True), 202

    @app.post("/api/disconnect")
    def disconnect():
        station.disconnect()
        return jsonify(ok=True)

    @app.post("/api/record")
    def record():
        station.start_recording(body().get("label"))
        return jsonify(ok=True), 202

    @app.post("/api/stop")
    def stop():
        station.stop_recording()
        return jsonify(ok=True)

    @app.post("/api/reset")
    def reset():
        station.reset()
        return jsonify(ok=True)

    @app.post("/api/train")
    def train():
        station.train()
        return jsonify(ok=True), 202

    @app.post("/api/demo")
    def demo():
        station.load_demo()
        # The bundled sample experiment and its replay always refer to the same source.
        station.connect(lambda: ReplaySource(DEMO_PATH, app.config["REPLAY_SPEED"], loop=True),
                        "ppg", "Synthetic example", synthetic=True, identity=str(DEMO_PATH.resolve()))
        station.train()
        return jsonify(ok=True), 202

    @app.get("/api/export")
    def export():
        with station.lock:
            if station.log:
                station.log.flush()
            path = station.log_path
            if not path.exists():
                raise ValueError("Connect a source or load the sample experiment first.")
            # Snapshot bytes so a download cannot change while acquisition appends.
            from io import BytesIO
            return send_file(BytesIO(path.read_bytes()), as_attachment=True,
                             download_name=f"heartbeat-{station.session_id}.jsonl", mimetype="application/x-ndjson")

    @app.get("/api/model")
    def model():
        with station.lock:
            if not station.model:
                raise ValueError("Train a model first.")
            response = jsonify(station.model.to_dict())
            response.headers["Content-Disposition"] = 'attachment; filename="heartbeat-model.json"'
            return response

    return app

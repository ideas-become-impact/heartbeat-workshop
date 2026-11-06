import argparse
from .app import create_app


def main():
    parser = argparse.ArgumentParser(description="Local heartbeat workshop")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--replay", help="Exported JSONL recording for replay")
    parser.add_argument("--speed", type=float, default=1, help="Replay speed, 1–20 (1 = real time)")
    parser.add_argument("--model", help="Saved model JSON")
    parser.add_argument("--demo", action="store_true", help="Load and train the synthetic sample experiment")
    args = parser.parse_args()
    if not 0 < args.speed <= 20:
        parser.error("--speed must be greater than zero and at most 20")
    config = {"REPLAY_SPEED": args.speed, "MODEL_PATH": args.model}
    if args.replay:
        config["REPLAY_PATH"] = args.replay
    app = create_app(config)
    station = app.extensions["workshop"]
    if args.demo:
        with app.test_client() as client:
            result = client.post("/api/demo", json={})
            if result.status_code != 202:
                parser.error(result.get_json()["error"])
    try:
        app.run(host="127.0.0.1", port=args.port, debug=False, use_reloader=False, threaded=True)
    finally:
        station.close()


if __name__ == "__main__":
    main()

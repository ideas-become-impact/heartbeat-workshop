**Heartbeat Lab**

A local workshop for collecting a pulse signal, comparing a small neural network with simpler classifiers, and inspecting what the experiment actually learned. The two classes are resting and during exercise. The preferred setup is a fitted Bluetooth armband, connected directly to the laptop without an Arduino. The app runs without a sensor using a clearly marked synthetic sample experiment.

**Run it**

For a Bluetooth armband on Windows or WSL2, follow the [Windows Bluetooth runbook](docs/BLUETOOTH_RUNBOOK.md).

Use Python 3.12 or later. From this directory:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev,bluetooth]'
python -m app
```

On Windows, activate with `.venv\Scripts\activate` instead. Bluetooth support is optional: omit `bluetooth` from the extras if you only need Arduino/replay. With Poetry, use `poetry install --extras 'dev bluetooth'`, then `poetry run python -m app`.

Open [http://127.0.0.1:5000](http://127.0.0.1:5000). Choose **Try the sample experiment** to load eight synthetic trials, train all three models, and start playback. Nothing is sent to a remote service. Fonts, plotting, and scripts are local.

```bash
python -m app --demo                  # Start with the sample experiment loaded
python -m app --port 5001             # Choose another local port
python -m app --replay session.jsonl   # Select an exported recording for playback
python -m app --replay session.jsonl --speed 5
python -m app --model heartbeat-model.json
```

Replay speed affects playback only; time windows retain their recorded duration. Use 1× for a workshop presentation. A saved model contains its lesson ID and class labels as well as its feature schema, fitted scaling, parameters, source kind, seed, and evaluation. Older recovery-lesson models and replay files are rejected by the app: collect new during-exercise recordings or use the regenerated sample experiment. Old raw exports remain readable by the standalone comparison tools. A synthetic model cannot be connected to physical readings in the same session. Start a new session to change source type or participant.

**Run the armband lesson**

1. Fit the armband snugly on the upper arm according to its instructions. Select **Bluetooth armband**, scan, choose the sensor, and connect. Wait for consistent heart-rate reports.
2. **Resting:** stand comfortably and let heart rate settle to its usual resting level. Record three or more separate rest trials.
3. **During exercise:** begin the chosen activity, allow heart rate to respond, and have a partner click **Record exercise** once the activity and readings are steady. Keep moving through the entire trial. After each exercise trial, follow the **30-second rest countdown**. Both recording buttons pause during this recovery break, including after an early stop or disconnection. The countdown survives refreshing the page and reconnecting; starting a new session clears it. Take longer if needed. Once the break ends, begin the same activity again and let heart rate respond before recording the next trial. Recovery readings are not labeled as resting or exercise training data; wait for your usual resting heart rate before recording a resting trial.
4. Each trial excludes a two-second buffer and captures about twenty seconds. The buffer is not a promise that heart rate settles in two seconds. Do not stop exercising until the recording ends; use **Stop recording** when ending a trial early.
5. Train on at least three valid trials per class. Compare fresh resting and exercising intervals. Live predictions use the latest ten seconds, so changes take time to appear.
6. **Recovery check:** after training, stop exercising and observe the prediction as heart rate settles. It may continue to resemble the exercising class. Keep recovery out of both training classes, and let heart rate return to the resting level before another rest trial.

The classifier learns heart-rate patterns associated with the activity. It does not measure movement directly or identify individual jumping jacks. A motion sensor would be a separate extension for immediate activity detection.

**Optional Arduino source**

1. Install PulseSensor Playground through Arduino Library Manager. Select the actual board and port.
2. Open and upload [pulse_sensor_data.ino](heartbeat/pulse_sensor_data/pulse_sensor_data.ino). It expects the Pulse Sensor Amped signal on A0 and a 10-bit ADC. Confirm the board, supply voltage, and wiring against the sensor documentation. The original untimestamped sketch is intentionally rejected.
3. Close Arduino Serial Monitor/Plotter so it releases the port. Choose **Arduino optical sensor**, refresh ports, select the board, and connect. This is an optional source; the fitted armband is preferred for exercise recordings.
4. Wait for **Signal ready**. Follow the resting/during-exercise protocol above, with three or more separate trials per class. Each trial excludes the first two seconds, then collects about twenty seconds. Poor windows are rejected; the counter counts trials with at least one valid window.
5. Train, inspect the held-out results, then predict from a fresh ten-second window. A new recording invalidates the previous model. The download buttons save raw recordings and the fitted model.

The firmware preserves the PulseSensor library's internal sampling and reports the latest sample about every 20 ms:

```text
HB1,sequence,report_millis,raw_adc,bpm,ibi_ms,beat_counter
HB1,12,260,535,75,800,1
```

`report_millis` timestamps the report, not the exact ADC interrupt; it is not suitable for claims of high-precision beat timing. Sequence and millisecond wraparound are handled; an actual board restart requires reconnecting. Do not change the ADC resolution without also updating parser/quality limits. The library must support your board's timer or software sampling mode. Physical board compilation and measurement remain to be checked on your hardware.

**Bluetooth data and compatibility**

Select **Bluetooth armband**, scan, choose the device, and connect. Wear/activate the sensor first. The adapter subscribes to standard Heart Rate Service notifications and decodes all RR intervals and optional contact fields. It does not implement Polar's proprietary raw ECG/acceleration protocol. RR intervals are optional: they are retained when present, while live BLE features consistently use reported BPM. This supports standard heart-rate armbands as well as chest straps.

The standard stream supplies BPM and optional intervals, not a pulse waveform. The Bluetooth display includes a labeled pulse illustration and heart animation paced by the displayed BPM (60 BPM = one cycle per second), above the measured BPM trend. Its pulse shape and beat timing are illustrative; they are never recorded or used for training. The animation stops when readings become stale or invalid, and uses a static illustration when reduced motion is requested. BLE timing uses notification arrival times for window coverage. Features use the reported BPM series, including the device’s smoothing; they differ from waveform-derived optical beat estimates. The adapter does not invent individual beat timestamps. It needs OS Bluetooth support; WSL may need device forwarding or running the app on the Windows host. Validate the adapter on the actual sensor before the workshop.

**How the pipeline works**

`source → acquisition worker → timestamped log + bounded live buffer → quality checks → ten-second features → classifier → browser`

Only one worker owns a device. Browser requests read snapshots and issue explicit commands; they cannot drain the device stream. Read deadlines, invalid-frame counts, sequence-gap counts, stale status, and reconnect controls expose failures. Two seconds without fresh updates suppresses prediction. Live Bluetooth allows 30 seconds for connection and notification setup, then waits up to 30 seconds for the first reading and between readings. Serial and replay streams retain a five-second idle timeout. Reconnect preserves finished trials and starts a fresh live buffer. A new session clears the active experiment while preserving earlier log files.

The feature vector is median BPM, recent BPM trend, BPM coefficient of variation, and BPM range. Optical beats are estimated from the waveform after conservative quality checks for clipping, flat signal, gaps, and unstable intervals. These checks are heuristics, not a validated motion-artifact detector. Filters can reject real variation as well as noise. These short-window features are not clinical HRV measurements.

Three classifiers run on the CPU: a fitted BPM threshold, logistic regression, and a 4 → 8 → 1 tanh/sigmoid MLP. The network uses stable binary cross-entropy from logits, seeded initialization, full-batch Adam, regularization, and validation-loss early stopping. Normalization is fitted on training trials only. The network's learning code remains readable in [heartbeat/model.py](heartbeat/model.py).

Entire recording IDs are split before scaling: one trial per class is reserved for validation, another for testing, and the remainder train the models. Windows never cross recording boundaries. The UI reports balanced accuracy and exposes confusion matrices, split IDs, rejected-window counts, and score-decision coverage. Score cutoffs 0.4/0.6 provide an uncertain state; they are not calibrated confidence limits. A perfect result on the synthetic fixture establishes no physiological accuracy.

This app supports one participant/station per process. Use a new session for each person. A study of unseen participants needs participant-level grouping and a larger independently collected dataset; this workshop currently evaluates within-session trials. Do not run Flask with multiple workers/reloaders sharing a device. The included launcher binds only to localhost and disables the reloader.

**Files and reproducibility**

Recordings live under `instance/recordings/` and are ignored by Git. JSONL exports contain source metadata, each raw frame, original device time/sequence, host monotonic arrival time, label, recording ID, transition eligibility, and completed-recording summaries. The exported frame timeline is continuous across reconnects. Monotonic arrival timestamps are comparable only on the same host/boot. Raw data remain available even if feature extraction rejects a window.

The bundled [demo.jsonl](heartbeat/data/demo.jsonl) illustrates resting and sustained exercise. It is generated, not measured. Its optical waveform is an illustration; the real armband supplies reported BPM. Regenerate it with `python -m heartbeat.example`. [lesson.ipynb](lesson.ipynb) walks through extraction, grouped training, and model persistence without opening a device. The old `demo` modules delegate to the shared implementation; `python -m demo.run --demo` launches the same app.

```bash
python -m pytest -q
python -m heartbeat.compare optical.jsonl reference.jsonl --reference-offset 0
```

The comparison tool measures aligned BPM disagreement and accepted coverage; set the reference offset from a synchronization event, not by optimizing against the test data. See [the physical setup and pilot procedure](docs/HARDWARE.md) before interpreting the numbers.

The regression suite covers single/batched inference, finite losses, finite-difference gradients, train-only preprocessing, held-out groups, saved-model reproducibility, serial wraparound/reset/malformed data, BLE packet decoding, signal rejection, continuous acquisition, reconnect/export timing, dataset invalidation, and the app's sample workflow. Physical serial/BLE measurements and firmware behavior require the equipment.

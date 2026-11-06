**Heartbeat workshop: code and physical setup plan — November 5, 2026**

Current lesson decision: the user selected a fitted armband and requested a return to resting versus during-exercise recording. The app, sample data, notebook, and setup guide now use that task. Recovery is a separate observation check, excluded from both training classes. Saved files carry a lesson ID so the older recovery task cannot be silently reused. The earlier hardware discussion below remains the historical review.

Implementation update: the acquisition worker, versioned recordings, guided local app, timestamped firmware, replay fixture, quality checks, small neural network and baselines, grouped evaluation, persistence, and regression tests are implemented. See [README.md](README.md) for operation and [docs/HARDWARE.md](docs/HARDWARE.md) for the physical pilot. The review below records the original findings. Physical device validation and participant-level studies remain separate from the synthetic/software checks.

The first priority is trustworthy acquisition, followed by model correctness and a clearer workshop flow. Hardware replacement alone will not fix the current collection and prediction errors. For the existing optical sensor, I recommend a stationary rest/recovery experiment. For measurements during jumping, I recommend evaluating a wireless chest sensor, with an armband as the easier participant-facing alternative.

This is a plan, not an implementation. The sensor is provisionally identified as Pulse Sensor Amped from the Arduino sketch; the exact Adafruit product and Arduino board remain unconfirmed. No physical device or recorded workshop dataset was available for this review.

**What the repository establishes**

| Priority | Finding and location | Consequence | Planned correction |
| --- | --- | --- | --- |
| P0 | `heartbeat/model.py:85` accepts a flat list from `app/app.py:203`. | NumPy broadcasts the first layer to 30 columns. One input produces 30 predictions, and the app selects the first incorrect computation. | Convert a single window to `(1, features)`; validate rank, feature count, finite values, and model availability. |
| P0 | `heartbeat/get_heartbeat.py:78–84` shifts the window list in place when its length reaches ten. | Nine completed windows trigger “filled”; a window is duplicated by reference and later mutations can corrupt the dataset. | Separate the in-progress window from immutable completed windows; count completed, accepted windows explicitly. |
| P0 | The sketch reports approximately every 20 ms; `script.js:275` requests one collected line every 100 ms. | Nominal production is about 50 frames/s versus about 10 reads/s. Buffered data becomes stale, or buffers overflow; switching labels can assign earlier activity to a new class. | One continuously running acquisition worker owns the device, independently of browser requests. |
| P0 | Collection timestamps use `time.time()` when a line is read. The legacy chart routes also invent time axes. | Charts describe host consumption rather than acquisition. A 29-frame contiguous sequence spans roughly 0.58 s at 50 Hz, despite taking roughly 2.9 s to consume at 10 reads/s. Buffer loss makes this still less predictable. | Transmit device timestamps and sequence numbers; track arrival time separately. Build windows from elapsed acquisition time. |
| P0 | `get_latest_heartbeat()` loops until enough lines arrive, with no overall deadline. Several routes access the same serial object. | Disconnects can hang requests and spin the CPU. Concurrent requests can divide or interfere with the stream. | Worker deadlines, reconnect states, bounded buffers, and read-only snapshots for routes. |
| P1 | `heartbeat/model.py:5–15,34–40` uses raw ADC values, unit-scale random weights, sigmoid activations, and logarithms of probabilities. | Saturation suppresses learning; exponentials overflow and exact 0/1 probabilities can produce nonfinite loss. | Train-only scaling, suitable initialization, zero biases, stable sigmoid and loss from logits. |
| P1 | Training is 2,000 fixed epochs on approximately ten nominal windows per class, with no held-out data. | Training loss provides no evidence of performance on another recording or participant. | Baselines, grouped evaluation, reproducible seeds, and validation-based stopping when enough independent recordings exist. |
| P1 | `app/app.py:18–20` opens `COM6` at import; datasets and model are global. | Startup depends on one Windows port. Sessions can mix, resets do not invalidate an old model, and multiple workers cannot safely own the device. | App factory, explicit connection lifecycle, device selection, session IDs, dataset/model versions, and one acquisition owner. |
| P2 | `script.js` retransmits/flattens all history, includes the previous last point again, and can overlap requests. Reset/start requests are not awaited. | Repeated points, unnecessary redraws, and races between reset and collection. | Fetch deltas using sequence cursors, bound chart history, and serialize state-changing requests. |
| P2 | Duplicate `demo/` code, missing declared README, and a notebook that only imports the app. | The supported launch path and lesson are unclear. | One shared implementation, documented commands, a replay dataset, and a notebook that explains the pipeline. |

The parser currently retains only the last CSV field. The upstream PulseSensor library's single-sensor `SERIAL_PLOTTER` format is `BPM, IBI, raw_sample`; this app discards the first two. Its per-beat output does not add lines in that mode. Confirm the installed library version before relying on that format. [Upstream serial implementation](https://raw.githubusercontent.com/WorldFamousElectronics/PulseSensorPlayground/master/src/utility/PulseSensorSerialOutput.cpp).

**Checks performed**

I ran the existing Python model and collector with synthetic inputs and a fake serial source; application and firmware source were inspected. These were diagnostic experiments, not hardware validation:

- One flat 29-value input returned shape `(30, 1)`; the same input with a batch dimension returned `(1, 1)`. The first scores differed: approximately 0.192 and 0.291.
- After 261 serial readings, the collector claimed ten completed 29-value windows: 290 stored values, only nine distinct window objects, and 261 timestamps.
- The loss returned a nonfinite result for exact, correctly classified probabilities `[0, 1]`.
- With seeded synthetic values around ADC level 512, all first-layer activations were within `1e-6` of 0 or 1. This illustrates the saturation risk; it does not measure the workshop data.
- The current model has 1,381 parameters. A synthetic 20-example, 2,000-epoch training run took about 0.17 seconds on this environment and emitted overflow warnings. This timing is machine-specific and does not establish prediction quality.

No full application/device run was attempted: this environment has no connected sensor and lacks `pyserial`. No application source was changed.

**Implementation order and completion criteria**

1. **Correct the data path and make it replayable.** Add a `SensorSource` interface with serial and recorded-file implementations. A single worker reads continuously into a bounded buffer and recording sink. HTTP requests control recording and fetch snapshots; they never consume serial bytes. Reject malformed frames, record gaps, and handle device resets and clock wraparound. Add source version, sequence number, device time, arrival time, raw signal, and available beat metadata. Label recording intervals using acquisition time, with an explicit transition interval excluded from training.

   Keep the library's internal sampling cadence intact; its documented beat calculation samples at 500 Hz. Treat the roughly 50 Hz serial waveform as a separate reporting stream. Changing baud rate or browser refresh rate does not fix those timing semantics. When adding timestamps, associate them with acquisition or document the uncertainty if only report time is available. [PulseSensor timing documentation](https://pulsesensor.com/pages/getting-advanced).

   Completion: a paced 50 Hz fixture records identical samples with the browser open, closed, or slow; label boundaries are correct; invalid frames and dropped sequences are observable; unplugging cannot leave a request hanging. Regression cases cover the reproduced aliasing and prediction-shape bugs. Replay supports offline workshop preparation.

2. **Make the app guide the experiment.** Retain Flask and the existing charting approach. Introduce explicit states: disconnected → checking signal → ready → recording → training → predicting. Display signal quality, BPM where valid, sample freshness, accepted recording time, and class counts. Enable training only when both classes have sufficient valid recordings. Show actionable errors and distinguish “poor signal,” “collecting enough data,” and an uncertain prediction.

   Add a connection selector, server-authoritative start/stop/reset, and model invalidation when data changes. Use lightweight incremental polling with one in-flight request, or server-sent events if useful; chart rendering should not determine sampling. Bundle workshop assets locally, add a clean start command, and remove unused GUI/dependency paths after confirming the intended launch experience. For one workshop station, one app process and an acquisition thread are sufficient; multiple stations need isolated sessions and explicit device ownership.

   Completion: replay exercises connect, record, reset, train, predict, and reconnect without a traceback; slow responses and double-clicks do not create competing operations; charts and exported recordings agree.

3. **Improve the learning task and neural-network execution.** Begin with time windows around 8–10 seconds, evaluated every 1–2 seconds, as tunable workshop defaults. Require adequate valid beats and coverage; do not pad absent signals into apparently valid examples. Preserve raw recordings. Compute an initial feature set such as median BPM, change from a separately acquired personal baseline, recent BPM slope, and beat-interval summaries. Use signal quality to accept or reject windows; otherwise the classifier may learn “bad contact means exercise.” Short-window interval statistics should not be presented as validated HRV measures.

   Compare a fitted heart-rate threshold, logistic regression, and a small MLP on identical held-out recordings. An initial MLP can use approximately 4–8 features → 8 hidden units → 1 output. Keep the NumPy implementation for teaching backpropagation if that is part of the lesson. Enforce `(samples, features)` at both APIs, standardize using training data only, use fan-in-aware initialization and zero biases, and calculate binary loss as `mean(logaddexp(0, logits) - y * logits)`. Use stable activation evaluation and fail explicitly on nonfinite values.

   Keep execution on the laptop CPU. The existing network is already small and vectorized; GPU or Arduino inference is not the first performance priority. Train once per dataset version, retain the fitted scaler and weights, and run inference only when a fresh valid window exists. A small training job can run outside the request handler with status reporting; introduce a process pool only if measured latency requires it. Persist model parameters with preprocessing, feature schema, source type, seed, and dataset version. Retrain when switching from raw optical samples to BLE heart-rate features.

   Split by entire recording/session before creating overlapping windows. For a personal model, test on later recordings of that person. For a model intended for unseen people, hold out whole participants. Fit scaling and thresholds only on training groups; use a separate validation group for tuning and stopping, and reserve test groups for final evaluation. If independent groups are insufficient, label the result a demonstration rather than reporting generalization accuracy. [Preprocessing and leakage guidance](https://scikit-learn.org/stable/common_pitfalls.html), [grouped cross-validation](https://scikit-learn.org/stable/modules/cross_validation.html#group-k-fold).

   Completion: finite-difference checks support the teaching model's gradients; single and batched inference agree; saved-model predictions reproduce; held-out results include a confusion matrix, balanced accuracy, uncertainty/rejection coverage, and end-to-end latency. Do not equate a sigmoid score with calibrated confidence. Larger raw-waveform models become a separate experiment only after acquisition and independent evaluation work.

4. **Validate the physical setup against an independent reference.** Run the comparison below before buying a full class set. Keep sensor-measurement error separate from activity-classification error. A correct heart rate cannot uniquely identify jumping: the same rate can occur in different activities, and recovery is a different state from baseline rest. For the existing hardware, name classes “resting baseline” and “post-exercise recovery, measured while still.” If detecting current movement is essential, add an accelerometer and compare heart-only, motion-only, and combined models.

```mermaid
flowchart LR
    S[Serial sensor, BLE sensor, or replay] --> A[One acquisition worker]
    A --> R[Timestamped recording and labels]
    A --> B[Bounded live buffer]
    B --> Q[Signal quality and time windows]
    Q --> F[Features and fitted preprocessing]
    F --> M[Baseline or small neural network]
    B --> U[Flask API and live chart]
    M --> U
    R --> T[Grouped training and evaluation]
    T --> M
```

**Physical configurations to evaluate**

| Use | Configuration | Why I would choose it | Main tradeoff |
| --- | --- | --- | --- |
| Reuse workshop equipment | Pulse Sensor Amped in a stable finger holder or ear clip → existing Arduino → battery-powered laptop | Keeps the electronics lesson and minimizes new purchases; suitable for stationary rest/recovery recordings. | Requires careful mounting and signal checks; validate before using during movement. |
| Live exercise, accuracy prioritized | Polar H10 chest strap → laptop Bluetooth → acquisition adapter | My first candidate for a reliable exercise demonstration and an independent comparison sensor. | Chest fitting is less convenient when passing equipment between participants. |
| Faster participant setup | Polar Verity Sense in its upper-arm holder → laptop Bluetooth → acquisition adapter | Easier workshop fitting than a chest strap and removes the loose sensor cable. | Still optical; movement performance needs comparison on the actual exercise. |

The H10 supports heart rate and RR intervals, plus ECG and acceleration via Polar's additional streaming interfaces. Start with standard BLE heart-rate notifications; raw ECG is unnecessary for the initial classifier. Polar's official SDK targets Android/iOS, so it should not be described as a drop-in Python dependency. A desktop Python adapter can use Bleak for standard GATT notifications; raw Polar streaming needs additional protocol integration or a mobile bridge. [H10 supported data](https://github.com/polarofficial/polar-ble-sdk/blob/master/documentation/products/PolarH10.md), [Polar SDK platforms](https://github.com/polarofficial/polar-ble-sdk), [Bleak](https://bleak.readthedocs.io/en/latest/usage.html).

A BLE notification can contain multiple RR intervals, and optional fields depend on flag bits. Decode the standard format and convert RR units of 1/1024 second; do not treat packet arrival as the time of each heartbeat. Also, standard heart-rate notifications do not contain the raw pulse waveform, so the app must label its chart accordingly. [Bluetooth Heart Rate Service](https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/HRS_v1.0/out/en/index-en.html), [GATT field definitions](https://btprodspecificationrefs.blob.core.windows.net/gatt-specification-supplement/GATT_Specification_Supplement.pdf).

Fit the H10 directly against the skin with moistened electrode areas. For Verity Sense, use the supplied holder on the upper arm or forearm, snug against skin; the manufacturer does not recommend the wrist for this placement. These are candidates based on the documented sensing methods and mounting, not devices tested in this review. [H10 fitting](https://www.polar.com/us-en/sensors/h10-heart-rate-sensor), [Verity fitting](https://support.polar.com/e_manuals/verity-sense/polar-verity-sense-user-manual-english/wearing-your-verity-sense.htm).

For the existing Pulse Sensor, use consistent gentle pressure, insulate its exposed circuitry as instructed, and add strain relief. Keep its optical face against the fingertip or earlobe. Use battery power for the body-connected Arduino/laptop setup, following the manufacturer's guidance. [Pulse Sensor preparation guide](https://cdn-shop.adafruit.com/product-files/1093/PulseSensorAmpedGettingStartedGuide.pdf).

My proposed station adds a hand/forearm rest, a holder that prevents lateral slipping, an opaque surround that leaves the optical face unobstructed, a cable loop anchored to the hand or clothing, and an Arduino enclosure with secure connectors. Keep the same mounting for baseline and recovery. Settle the signal before recording; exercise between recordings and return to the same supported position. These mounting refinements should be tested individually so their benefit is measurable. A different optical breakout without a better fixture would still need this work.

**A practical pilot before committing to hardware**

Use one comparison sensor and the existing optical kit simultaneously. Across several willing participants, record separate trials of stationary baseline, modest hand/cable movement without exercise, the intended exercise if evaluating a wearable configuration, and stationary recovery. Repeat sensor placement to expose fitting sensitivity. Use the same posture for baseline and recovery so posture is not another class cue. Include several independent recordings per class; a few dozen neighboring windows from one run are not equivalent.

Log raw optical samples, available BPM/IBI, reference readings, placement, recording labels, and timing metadata. Align streams and account for device smoothing delay. Evaluate BPM agreement only over aligned valid intervals; report median/95th-percentile absolute error, dropout fraction, accepted coverage, settling time, and the number of participants and trials. Missing signal must count against coverage rather than becoming a zero-BPM estimate. A consumer comparison sensor is a practical reference, not clinical ground truth.

Suggested initial workshop acceptance targets, to revise after the pilot: median absolute BPM disagreement at most 5 BPM on accepted stationary windows, at least 90% accepted stationary coverage, no growing acquisition backlog, and a visible stale-data state within two seconds of lost updates. These are proposed engineering targets, not product accuracy claims. Evaluate movement separately and compare classification performance on held-out runs with the simple baseline before adding model complexity.

My preferred next step is the acquisition/correctness milestone plus a stable fixture for the existing sensor. Then pilot one H10 for the moving exercise option; choose armbands if participant fitting is the larger practical constraint. This makes the purchase decision depend on measured improvement and the intended workshop experience.

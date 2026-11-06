**Heartbeat workshop physical setup and comparison procedure**

The selected workshop direction is a fitted upper-arm sensor, such as Polar Verity Sense, connected to the laptop over Bluetooth. No Arduino is required for this configuration. The lesson compares resting with ongoing exercise; test the chosen armband during the actual activity before the workshop. The older Pulse Sensor Amped/Arduino path remains an optional source.

| Experiment | Candidate configuration | Practical tradeoff |
| --- | --- | --- |
| Preserve the electronics lesson | Existing Pulse Sensor Amped → Arduino → battery-powered laptop; supported hand and secure finger holder, or ear clip | Inexpensive to reuse; fitting and movement need attention. |
| Measure during exercise | Polar H10 chest strap → laptop Bluetooth | ECG-based sensing and a stable chest attachment; slower to fit when sharing. |
| Preferred workshop setup | Polar Verity Sense in its holder on the upper arm → laptop Bluetooth | Easier to put on; optical motion performance still needs testing. |

The H10 supports HR/RR and additional ECG/acceleration streams; this app implements standard HR/RR only. [Polar H10 capabilities](https://github.com/polarofficial/polar-ble-sdk/blob/master/documentation/products/PolarH10.md). Verity Sense is intended to fit snugly on the upper arm or forearm in its holder. [Manufacturer fitting instructions](https://support.polar.com/e_manuals/verity-sense/polar-verity-sense-user-manual-english/wearing-your-verity-sense.htm). The app uses standard reported BPM for Bluetooth features and retains optional RR intervals. Proprietary PPI, raw ECG, and motion access are not implemented.

**Prepare the optical station**

Use the kit's finger strap/holder or ear clip to hold the optical face against skin with gentle, repeatable pressure. Protect exposed circuitry and provide cable strain relief. Follow the maker's battery-power recommendation for a body-connected Arduino/laptop. [Pulse Sensor preparation and mounting](https://cdn-shop.adafruit.com/product-files/1093/PulseSensorAmpedGettingStartedGuide.pdf).

Add a forearm support, an opaque surround that does not cover the optical face, and a slack cable loop anchored to the hand or clothing. Put the Arduino in an enclosure with secure connections. The sensor should not slide sideways when the cable moves. Excess pressure and loose contact both deserve adjustment; inspect the waveform before training. Changing the sensor board alone does not establish better measurement.

Use the fitted armband for the main lesson. Record resting trials after heart rate settles. For exercise trials, begin the selected activity before recording, allow heart rate to respond, and keep moving throughout capture. A partner should operate the laptop. Use the same activity in each exercise trial and allow recovery before collecting rest again.

After training, observe stationary recovery as a separate check, without assigning it to either training class. An exercise-like prediction during recovery demonstrates that heart rate alone does not directly measure movement. An accelerometer would be needed for a separate movement-sensing extension. The finger sensor preparation above is useful for raw optical comparisons; it does not make a loose probe suitable for jumping.

**Pilot one comparison sensor**

Use the existing sensor and a comparison sensor simultaneously. Fit a chest sensor directly against the skin with its electrodes moistened as directed. [H10 fitting](https://www.polar.com/us-en/sensors/h10-heart-rate-sensor).

1. Record several separate stationary baseline trials for each volunteer.
2. Add a trial with hand/cable movement but no exercise; this isolates a common source of optical artifacts.
3. Record the intended exercise while moving, using the fitted armband. Keep stationary recovery as a separate evaluation condition, not a training label.
4. Repeat placement and repeat trials to measure fitting sensitivity. Keep participant, trial, mounting, and condition notes separately from model outputs.
5. Synchronize the two recordings using an identifiable timing event and compare aligned windows. Account for sensor smoothing delay; record any offset chosen before final evaluation.

Run two local processes on separate ports to record the optical and reference devices concurrently. They share the log directory safely through unique session IDs, but each must own a different device. Export both sessions. The comparison command expects the optical export first and the reference export second:

```bash
python -m heartbeat.compare optical.jsonl reference.jsonl --reference-offset 1.2
```

An offset of `+1.2` moves reference timestamps 1.2 seconds later on the optical timeline. Use the full source logs for measurement validation; only completed labelled trials feed model training. The command compares optical estimates with the median reference BPM in each corresponding ten-second interval and evaluates once per second. Adjacent evaluation windows overlap and are not independent observations.

Report median and 95th-percentile absolute BPM disagreement, accepted optical coverage, paired coverage, missing reference windows, participant/trial counts, and settling time. A consumer sensor is a practical comparison reference, not clinical ground truth. Report movement separately from stationary trials. Never replace a missing measurement with zero BPM.

Starting stationary comparison targets are median absolute disagreement ≤5 BPM on accepted windows and ≥90% accepted coverage, plus no increasing acquisition backlog. Also report the same measurements during the intended exercise; stationary results alone do not validate the armband for movement. These are proposed engineering targets, not a device specification. Buy additional hardware only after the pilot shows an improvement for the workshop conditions.

Physical fitting, sensor comparison measurements, board-specific firmware compilation, and live BLE/serial validation remain hands-on steps. No hardware has been purchased, flashed, or measured as part of the software implementation.

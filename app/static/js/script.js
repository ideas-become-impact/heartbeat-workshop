"use strict";
const $ = id => document.getElementById(id);
let cursor = 0, session = null, points = [], current = null, busy = false, modelVersion = null;
const pulse = new PulseIllustration();

function message(text) { $("message").textContent = text || ""; $("message").hidden = !text; }

async function request(path, data) {
  const response = await fetch(path, data === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data)});
  const value = await response.json();
  if (!response.ok) throw new Error(value.error || `Request failed (${response.status})`);
  return value;
}

async function action(path, data = {}) {
  if (busy) return;
  busy = true; message(null);
  if (current) renderControls(current);
  try { await request(path, data); await refresh(); }
  catch (error) { message(error.message); }
  finally { busy = false; if (current) renderControls(current); }
}

function draw(id, values, color = "#3f7959") {
  const canvas = $(id), rect = canvas.getBoundingClientRect();
  if (!rect.width || !rect.height) return;
  const scale = window.devicePixelRatio || 1;
  canvas.width = Math.round(rect.width * scale); canvas.height = Math.round(rect.height * scale);
  const ctx = canvas.getContext("2d"); ctx.scale(scale, scale);
  const w = rect.width, h = rect.height;
  ctx.strokeStyle = "#e4e8df"; ctx.lineWidth = 1;
  for (let i = 1; i < 5; i++) { ctx.beginPath(); ctx.moveTo(0, h * i / 5); ctx.lineTo(w, h * i / 5); ctx.stroke(); }
  if (values.length < 2) return;
  const ys = values.map(p => p.y), low = Math.min(...ys), high = Math.max(...ys);
  const span = Math.max(high - low, id === "loss" ? .01 : 10), start = values[0].x, duration = Math.max(values.at(-1).x - start, .01);
  ctx.strokeStyle = color; ctx.lineWidth = 1.8; ctx.beginPath();
  values.forEach((p, i) => { const x = (p.x - start) / duration * w, y = h - 10 - ((p.y - low) / span) * (h - 20);
    // Do not draw a misleading bridge across dropped data.
    if (!i || p.x - values[i - 1].x > (current?.source_kind === "ble" ? 2.5 : .3) && id === "signal") ctx.moveTo(x, y); else ctx.lineTo(x, y);
  });
  ctx.stroke();
}

function renderControls(s) {
  const recording = Boolean(s.recording), training = s.state === "training", resting = s.rest_break?.remaining_seconds > 0;
  $("connect").disabled = busy || s.connected || training;
  $("disconnect").disabled = busy || !s.connected;
  $("source").disabled = busy || s.connected;
  $("demo").disabled = busy || s.connected || s.recordings.length > 0 || training;
  for (const id of ["record-rest", "record-exercise"]) $(id).disabled = busy || recording || resting || training || !s.connected || !s.quality.valid;
  $("train").disabled = busy || !s.can_train;
  $("train").textContent = training ? "Training…" : s.model ? "Models trained" : "Train models";
  $("stop").disabled = busy;
  $("reset").disabled = busy;
}

function renderRestBreak(s) {
  const rest = s.rest_break;
  $("rest-break").hidden = !rest;
  if (!rest) return;
  const seconds = Math.ceil(rest.remaining_seconds), resting = seconds > 0;
  const title = resting ? "Stop exercising. Time to rest." : "Rest break complete";
  if ($("rest-break-title").textContent !== title) $("rest-break-title").textContent = title;
  $("rest-break").classList.toggle("complete", !resting);
  $("rest-break-time").textContent = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
  $("rest-break-progress").max = rest.duration;
  $("rest-break-progress").value = rest.duration - rest.remaining_seconds;
  $("rest-break-instruction").textContent = resting
    ? "Rest comfortably for 30 seconds. Recording is paused during this break. Take longer if you need."
    : s.can_train || s.model
      ? "You have enough trials to train your models. You can also take more time to rest or collect another trial."
      : "When you're ready, begin the same exercise again. Let your heart rate respond, then have your partner click Record exercise. Keep moving until the trial ends.";
}

function renderPrediction(s) {
  const selected = $("algorithm").value;
  if (!s.model) { $("prediction").textContent = "Your model is waiting."; $("prediction-detail").textContent = "Train a model, then try new resting and exercising intervals."; return; }
  if (!s.stale && s.prediction_wait_seconds > 0) { $("prediction").textContent = "Collecting a fresh window."; $("prediction-detail").textContent = `${Math.ceil(s.prediction_wait_seconds)} seconds of signal remaining after training`; return; }
  if (!s.prediction || !s.quality.valid) { $("prediction").textContent = s.stale ? "Waiting for a fresh signal." : "Checking the signal."; $("prediction-detail").textContent = s.quality.reason; return; }
  const score = s.prediction.scores[selected];
  $("prediction").textContent = score > .6 ? "Pattern matches exercising." : score < .4 ? "Pattern matches resting." : "Between the two classes.";
  const scoreText = selected === "threshold" ? "Threshold comparison" : `Exercise score ${score.toFixed(2)}`;
  $("prediction-detail").textContent = `${scoreText} · ${s.prediction.delta_bpm >= 0 ? "+" : ""}${Math.round(s.prediction.delta_bpm)} BPM from training baseline · latest 10 seconds`;
}

function render(s) {
  if (session !== s.session_id) { session = s.session_id; points = []; cursor = 0; modelVersion = null; pulse.reset(); $("source").value = "ble"; sourceControls(); }
  if (s.connected) { $("source").value = s.synthetic || s.source === "Recorded replay" ? "replay" : s.source_kind === "ble" ? "ble" : "serial"; sourceControls(); }
  if (s.history_gap) points = [];
  for (const frame of s.frames) {
    const y = s.source_kind === "ble" ? frame.bpm : frame.raw;
    if (typeof y === "number" && Number.isFinite(y)) points.push({x: frame.t, y});
  }
  if (points.length) points = points.filter(p => p.x >= points.at(-1).x - 20).slice(-1100);
  cursor = s.cursor; current = s;
  $("demo-banner").hidden = !s.synthetic;
  $("connection-state").textContent = s.state;
  $("connection-dot").classList.toggle("live", s.connected && !s.stale);
  $("freshness").textContent = s.age_seconds === null ? "Waiting for a source" : s.stale ? "Signal stale" : `${s.source} · live`;
  const bluetooth = s.source_kind === "ble" || (!s.source_kind && $("source").value === "ble");
  $("pulse-view").hidden = !bluetooth;
  $("signal").classList.toggle("rate-trend", bluetooth);
  $("chart-kind").textContent = bluetooth ? "Measured heart rate · BPM" : "Optical signal · ADC";
  $("bpm").textContent = s.quality.valid ? Math.round(s.quality.bpm) : "—";
  pulse.setBpm(bluetooth && s.connected && !s.stale && s.quality.valid ? Math.round(s.quality.bpm) : null, s.age_seconds);
  $("quality").textContent = s.quality.reason;
  $("diagnostics").textContent = `${s.dropped_frames} missing · ${s.bad_frames} invalid frames`;
  $("rest-count").textContent = `${s.counts[0]} / 3 trials`;
  $("exercise-count").textContent = `${s.counts[1]} / 3 trials`;
  $("recording-progress").hidden = !s.recording;
  if (s.recording) {
    $("progress").value = s.recording.elapsed;
    $("recording-label").textContent = s.recording.settling ? "Starting trial — keep your current activity…" : s.recording.label === 0 ? "Recording rest" : "Recording exercise";
    $("recording-time").textContent = `${Math.floor(s.recording.elapsed)} / 22 seconds`;
  }
  $("trial-total").textContent = `(${s.recordings.length})`;
  $("trial-list").replaceChildren(...s.recordings.map(r => {
    const li = document.createElement("li"); li.textContent = `${r.label === 0 ? "Resting" : "Exercising"}: ${r.windows} accepted windows, ${r.rejected_windows} rejected · ${r.reason}`; return li;
  }));
  $("model-results").hidden = !s.model;
  $("download-model").hidden = !s.model;
  $("training-hint").textContent = s.model ? s.synthetic ? "Synthetic demonstration. Whole trials were held out; scores here do not measure real-world accuracy." : "Whole trials were held out. Compare the network with the simpler models below." : "Collect three valid trials per class to keep whole trials separate for training, validation, and testing.";
  if (s.model && modelVersion !== `${session}:${s.model.dataset_version}`) {
    modelVersion = `${session}:${s.model.dataset_version}`;
    const names = {threshold: "Heart-rate threshold", logistic: "Logistic regression", mlp: "Neural network"};
    $("metrics").replaceChildren(...Object.entries(s.model.evaluation.test).map(([name, result]) => {
      const tr = document.createElement("tr");
      for (const value of [names[name], `${Math.round(result.balanced_accuracy * 100)}%`]) { const td = document.createElement("td"); td.textContent = value; tr.append(td); }
      return tr;
    }));
    $("training-details").textContent = `${s.model.epochs} epochs · 4 inputs → 8 hidden units → 1 output · CPU`;
    $("evaluation").textContent = JSON.stringify({scope: s.model.scope, split: s.model.split, quality: s.model.quality, evaluation: s.model.evaluation}, null, 2);
  }
  if (!s.model) modelVersion = null;
  draw("signal", points);
  if (s.model) draw("loss", s.model.loss.map((y, x) => ({x, y})), "#b76c43");
  renderControls(s); renderPrediction(s); renderRestBreak(s);
  if (s.error) message(s.error);
}

let refreshPromise = null;
function refresh() {
  if (!refreshPromise) refreshPromise = request(`/api/state?after=${cursor}`).then(render).finally(() => { refreshPromise = null; });
  return refreshPromise;
}

async function poll() {
  try { await refresh(); } catch (error) { pulse.reset(); message(`Connection to the app lost: ${error.message}`); }
  setTimeout(poll, 250);
}

async function ports() {
  try { const data = await request("/api/devices"); $("port").replaceChildren(...data.serial.map(p => new Option(`${p.port} — ${p.description}`, p.port))); }
  catch (error) { message(error.message); }
}

function sourceControls() {
  const serial = $("source").value === "serial", ble = $("source").value === "ble";
  for (const id of ["serial-control", "refresh-ports"]) $(id).hidden = !serial;
  for (const id of ["ble-control", "scan"]) $(id).hidden = !ble;
}
$("source").addEventListener("change", () => { sourceControls(); if ($("source").value === "serial") ports(); });
$("connect").addEventListener("click", () => action("/api/connect", {source: $("source").value, port: $("port").value, address: $("address").value}));
$("disconnect").addEventListener("click", () => action("/api/disconnect"));
$("record-rest").addEventListener("click", () => action("/api/record", {label: 0}));
$("record-exercise").addEventListener("click", () => action("/api/record", {label: 1}));
$("stop").addEventListener("click", () => action("/api/stop"));
$("train").addEventListener("click", () => action("/api/train"));
$("demo").addEventListener("click", () => action("/api/demo"));
$("reset").addEventListener("click", () => action("/api/reset"));
$("refresh-ports").addEventListener("click", ports);
$("algorithm").addEventListener("change", () => { if (current) renderPrediction(current); });
$("scan").addEventListener("click", async () => {
  $("scan").disabled = true; $("scan").textContent = "Scanning…"; message(null);
  try { const data = await request("/api/scan-bluetooth", {}); $("address").replaceChildren(...data.devices.map(d => new Option(`${d.name} · ${d.address}`, d.address))); if (!data.devices.length) message("No Bluetooth sensors found. Wear or turn on the sensor and try again."); }
  catch (error) { message(error.message); }
  finally { $("scan").disabled = false; $("scan").textContent = "Scan Bluetooth"; }
});
window.addEventListener("resize", () => { draw("signal", points); if (current?.model) draw("loss", current.model.loss.map((y, x) => ({x, y})), "#b76c43"); });
poll();

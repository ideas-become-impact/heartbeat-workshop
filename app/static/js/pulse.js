"use strict";

// A rate-driven illustration only. These points never enter the recorded data.
class PulseIllustration {
  constructor() {
    this.canvas = document.getElementById("pulse");
    this.heart = document.getElementById("pulse-heart");
    this.timing = document.getElementById("pulse-timing");
    this.motion = window.matchMedia("(prefers-reduced-motion: reduce)");
    this.bpm = null;
    this.phase = 0;
    this.points = [];
    this.lastTime = null;
    this.frame = null;
    this.motion.addEventListener("change", () => this.reset());
    window.addEventListener("resize", () => this.draw());
    this.draw();
  }

  reset() {
    this.setBpm(null);
  }

  setBpm(bpm, ageSeconds = 0) {
    if (!Number.isFinite(bpm) || bpm < 30 || bpm > 240 ||
        !Number.isFinite(ageSeconds) || ageSeconds < 0 || ageSeconds >= 2) {
      this.bpm = null;
      this.phase = 0;
      this.points = [];
      this.lastTime = null;
      cancelAnimationFrame(this.frame);
      this.frame = null;
      this.heart.style.transform = "";
      this.heart.classList.remove("active");
      this.timing.textContent = "Waiting for a fresh BPM";
      this.canvas.setAttribute("aria-label", "Heartbeat illustration waiting for a fresh BPM");
      this.draw();
      return;
    }
    // Polling may succeed without a new sensor report. Expire from its age,
    // including when a later HTTP request stalls instead of returning an error.
    this.expiresAt = performance.now() + (2 - ageSeconds) * 1000;
    this.bpm = bpm;
    this.heart.classList.add("active");
    this.timing.textContent = `${(60 / bpm).toFixed(2)} s per beat${this.motion.matches ? " · motion reduced" : ""}`;
    this.canvas.setAttribute("aria-label", `Illustrated heartbeat at ${bpm} beats per minute; timing estimated from BPM`);
    if (this.motion.matches) {
      this.heart.style.transform = "";
      this.draw();
    }
    if (this.frame === null) this.frame = requestAnimationFrame(time => this.tick(time));
  }

  // One rounded pulse per cycle, deliberately not an ECG trace.
  amplitude(phase) {
    return phase < .55 ? Math.sin(Math.PI * phase / .55) ** 3 : 0;
  }

  tick(time) {
    this.frame = null;
    if (time >= this.expiresAt) { this.reset(); return; }
    if (!this.motion.matches) {
      const elapsed = this.lastTime === null ? 0 : time - this.lastTime;
      // Start a fresh illustration after a suspended tab; do not fill the gap.
      if (elapsed > 250) { this.points = []; this.phase = 0; }
      else this.phase = (this.phase + elapsed * this.bpm / 60000) % 1;
      this.lastTime = time;
      const amplitude = this.amplitude(this.phase);
      this.points.push({time, amplitude});
      this.points = this.points.filter(point => point.time >= time - 5000);
      this.heart.style.transform = `scale(${1 + amplitude * .24})`;
      this.draw(time);
    }
    this.frame = requestAnimationFrame(next => this.tick(next));
  }

  draw(time = performance.now()) {
    const rect = this.canvas.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const scale = window.devicePixelRatio || 1;
    const width = Math.round(rect.width * scale), height = Math.round(rect.height * scale);
    if (this.canvas.width !== width || this.canvas.height !== height) {
      this.canvas.width = width; this.canvas.height = height;
    }
    const ctx = this.canvas.getContext("2d");
    ctx.setTransform(scale, 0, 0, scale, 0, 0);
    const w = rect.width, h = rect.height, baseline = h - 16;
    ctx.clearRect(0, 0, w, h);
    ctx.strokeStyle = "#dce2d7"; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(0, baseline); ctx.lineTo(w, baseline); ctx.stroke();
    if (this.bpm === null) return;
    let points = this.points;
    if (this.motion.matches) {
      // A static five-second illustration still communicates the rate.
      points = Array.from({length: 301}, (_, i) => ({
        time: time - 5000 + i * 5000 / 300,
        amplitude: this.amplitude((i * 5 / 300 * this.bpm / 60) % 1)
      }));
    }
    ctx.strokeStyle = "#b76c43"; ctx.lineWidth = 2.5; ctx.lineJoin = "round";
    ctx.beginPath();
    points.forEach((point, i) => {
      const x = (point.time - time + 5000) / 5000 * (w - 6) + 3;
      const y = baseline - point.amplitude * (h - 30);
      if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    });
    ctx.stroke();
  }
}

/* Standalone design prototypes. No requests, device access, or model training. */
(() => {
  'use strict';
  const styles = {
    'field-notes': '01 / Field notes',
    instrument: '02 / Instrument',
    studio: '03 / Studio',
    'instrument-v2': 'Instrument / 02',
  };
  const requested = new URLSearchParams(location.search).get('style');
  const style = Object.hasOwn(styles, requested) ? requested : document.documentElement.dataset.style;
  document.documentElement.dataset.style = style;
  document.title = `Heartbeat Lab · ${styles[style]}`;
  document.querySelector('#study-name').textContent = styles[style];
  const counts = {rest: 2, exercise: 2};
  let condition = 'rest';
  let recording = null;
  const $ = (selector) => document.querySelector(selector);
  const $$ = (selector) => document.querySelectorAll(selector);
  const classroom = style === 'instrument-v2';
  const trialWord = classroom ? 'recordings' : 'trials';

  // SVG viewBox scaling must not shrink the classroom chart's labels.
  if (classroom) {
    const chart = $('#chart');
    const labels = chart.querySelector('.tick-labels');
    new ResizeObserver(() => {
      const width = chart.getBoundingClientRect().width;
      if (width) labels.style.fontSize = `${14 * 680 / width}px`;
    }).observe(chart);
  }

  function showCondition(next) {
    condition = next;
    document.documentElement.dataset.condition = next;
    const exercise = next === 'exercise';
    const values = Array.from({length: 41}, (_, i) => exercise
      ? 109 + i * .25 + Math.sin(i * .5) * 2.5 + Math.cos(i * 1.6) * .6
      : 72 + Math.sin(i * .49) * 1.8 + Math.cos(i * 1.8) * .65);
    const points = values.map((v, i) => [36 + i * 15.7, 156 - (v - 60) * 44 / 30]);
    $('#chart-line').setAttribute('d', points.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(2)} ${y.toFixed(2)}`).join(' '));
    $('#chart-end').setAttribute('cy', points.at(-1)[1]);
    $('#bpm').textContent = Math.round(values.at(-1));
    $('#signal-condition').textContent = exercise ? 'Exercise example' : 'Resting example';
    $('#prediction').textContent = exercise ? 'Exercising' : 'Resting';
    $('#chart-description').textContent = exercise
      ? 'Illustrative exercise heart rate rising from 109 to about 120 beats per minute over 20 seconds. Not a raw pulse waveform.'
      : 'Illustrative resting heart rate near 72 beats per minute over 20 seconds. Not a raw pulse waveform.';
    $$('button[data-condition]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.condition === next)));
  }

  function showStage(stage) {
    if (recording) stopRecording('Preview recording cancelled.');
    $$('[data-stage]').forEach(button => {
      if (button.dataset.stage === stage) button.setAttribute('aria-current', 'step');
      else button.removeAttribute('aria-current');
    });
    ['collect', 'compare', 'test'].forEach(name => { $(`#${name}-panel`).hidden = name !== stage; });
  }

  function refreshCounts() {
    for (const name of ['rest', 'exercise']) {
      $(`#${name}-count`).textContent = `${counts[name]} / 3`;
      const ticks = $(`[data-trial-ticks="${name}"]`);
      if (ticks) ticks.dataset.complete = String(counts[name] >= 3);
      const button = $(`[data-record="${name}"]`);
      button.disabled = recording !== null || counts[name] >= 3;
      if (counts[name] >= 3) button.textContent = 'Complete ✓';
      else button.textContent = `Record ${name} ↗`;
    }
  }

  function stopRecording(message) {
    clearInterval(recording);
    recording = null;
    $('#record-progress').hidden = true;
    $('#record-status').textContent = message;
    refreshCounts();
    $$('button[data-condition]').forEach(button => { button.disabled = false; });
  }

  $$('[data-stage]').forEach(button => button.addEventListener('click', () => showStage(button.dataset.stage)));
  $$('[data-go]').forEach(button => button.addEventListener('click', () => showStage(button.dataset.go)));
  $$('button[data-condition]').forEach(button => button.addEventListener('click', () => showCondition(button.dataset.condition)));
  $$('[data-record]').forEach(button => button.addEventListener('click', () => {
    if (recording !== null) return;
    const name = button.dataset.record;
    showCondition(name);
    const started = performance.now();
    $('#record-progress').value = 0;
    $('#record-progress').hidden = false;
    $('#record-status').textContent = classroom ? 'Trying a recording · 2-second preview' : 'Simulating a trial · 2-second preview';
    $$('button[data-condition]').forEach(item => { item.disabled = true; });
    recording = setInterval(() => {
      const progress = Math.min(100, (performance.now() - started) / 20);
      $('#record-progress').value = progress;
      if (progress >= 100) {
        counts[name] += 1;
        stopRecording(`${counts.rest + counts.exercise} example ${trialWord} ready. Recording simulated.`);
      }
    }, 50);
    refreshCounts();
  }));
  $('#reset-preview').addEventListener('click', () => {
    counts.rest = counts.exercise = 2;
    stopRecording(`4 example ${trialWord} ready.`);
    showCondition('rest');
    showStage('collect');
  });
  showCondition(condition);
})();

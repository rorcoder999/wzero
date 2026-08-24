/* W-ZERO web layer.
 *
 * This file marshals inputs and renders outputs. It contains NO engineering:
 * every number displayed, every equation shown in a traceability drawer, and
 * every warning comes out of `core/` through `core.api.size()`. Search this
 * file for a physical constant and you should find none.
 *
 * The one thing that looks like maths here is the plot's data-to-pixel
 * mapping, which is rendering rather than engineering -- the curve *values*
 * arrive already computed.
 */

'use strict';

const CORE_MODULES = [
  '__init__', 'exceptions', 'constants', 'units', 'validity', 'atmosphere',
  'mission', 'weights', 'aero', 'constraints', 'geometry', 'threeview',
  'database', 'api',
];

const CURVE_STYLES = [
  { stroke: 'var(--curve-1)', dash: '' },
  { stroke: 'var(--curve-2)', dash: '7 3' },
  { stroke: 'var(--curve-3)', dash: '12 3 2 3' },
  { stroke: 'var(--curve-4)', dash: '2 3' },
  { stroke: 'var(--curve-5)', dash: '14 4 2 4 2 4' },
  { stroke: 'var(--curve-6)', dash: '5 3 1 3' },
];

const SEGMENT_FIELDS = {
  warmup:  [['fraction', 'weight fraction', 0.001]],
  takeoff: [['fraction', 'weight fraction', 0.001]],
  climb:   [['fraction', 'weight fraction', 0.001]],
  descent: [['fraction', 'weight fraction', 0.001]],
  land:    [['fraction', 'weight fraction', 0.001]],
  cruise:  [['range_m', 'range', 1000, 'range'], ['mach', 'Mach', 0.01],
            ['altitude_m', 'altitude', 100, 'length'], ['lift_to_drag', 'L/D', 0.5]],
  dash:    [['range_m', 'range', 1000, 'range'], ['mach', 'Mach', 0.01],
            ['altitude_m', 'altitude', 100, 'length'], ['lift_to_drag', 'L/D', 0.5]],
  loiter:  [['endurance_s', 'endurance (s)', 60], ['lift_to_drag', 'L/D', 0.5]],
  reserve: [['endurance_s', 'endurance (s)', 60], ['lift_to_drag', 'L/D', 0.5]],
  payload_drop: [['weight_n', 'weight dropped', 100, 'force']],
};

const SEGMENT_DEFAULTS = {
  warmup:  { kind: 'warmup', fraction: 0.98 },
  takeoff: { kind: 'takeoff', fraction: 0.99 },
  climb:   { kind: 'climb', fraction: 0.98 },
  descent: { kind: 'descent', fraction: 0.99 },
  land:    { kind: 'land', fraction: 0.995 },
  cruise:  { kind: 'cruise', range_m: 1.0e6, mach: 0.7, altitude_m: 10000, lift_to_drag: 15 },
  dash:    { kind: 'dash', range_m: 3.0e5, mach: 0.85, altitude_m: 6000, lift_to_drag: 9 },
  loiter:  { kind: 'loiter', endurance_s: 1800, lift_to_drag: 17 },
  reserve: { kind: 'reserve', endurance_s: 2700, lift_to_drag: 18 },
  payload_drop: { kind: 'payload_drop', weight_n: 5000 },
};

const state = {
  pyodide: null,
  spec: null,
  result: null,
  units: 'SI',
  unitTable: null,
  openTrace: null,
  pending: false,
  running: false,
};

const $ = (id) => document.getElementById(id);

/* ================= boot ================= */

const STAGES = [
  ['runtime', 'fetching python runtime', '~10 MB'],
  ['numpy', 'loading numpy', ''],
  ['core', 'mounting core/', `${CORE_MODULES.length} modules`],
  ['check', 'self-check: ISA sea level, tropopause', ''],
];

function paintStages(active, failed) {
  $('stages').innerHTML = STAGES.map(([id, label, note], i) => {
    let st = 'idle';
    if (failed === id) st = 'failed';
    else if (i < active) st = 'done';
    else if (i === active) st = 'active';
    const mark = st === 'done' ? '✓' : st === 'active' ? '▸'
      : st === 'failed' ? '✕' : '·';
    return `<div class="stage" data-state="${st}"><span>${mark}</span>` +
      `<span>${label}</span><span class="note">${note}</span></div>`;
  }).join('');
  $('bootbar').style.width = `${(active / STAGES.length) * 100}%`;
}

async function locateCore() {
  // Dev serves the repo root (core/ is a sibling of web/); the deployed build
  // copies core/ next to index.html. Probe rather than hardcode either.
  for (const base of ['core/', '../core/']) {
    try {
      const probe = await fetch(`${base}__init__.py`, { cache: 'no-store' });
      if (probe.ok) return base;
    } catch (_) { /* try the next one */ }
  }
  throw new Error(
    'Could not find core/. Serve the repository root, or copy core/ next to ' +
    'index.html as the deploy workflow does.');
}

async function boot() {
  try {
    paintStages(0);
    state.pyodide = await loadPyodide({
      indexURL: 'https://cdn.jsdelivr.net/pyodide/v0.26.4/full/',
    });

    paintStages(1);
    await state.pyodide.loadPackage('numpy');

    paintStages(2);
    const base = await locateCore();
    const sources = await Promise.all(CORE_MODULES.map(async (name) => {
      const response = await fetch(`${base}${name}.py`, { cache: 'no-store' });
      if (!response.ok) throw new Error(`core/${name}.py -> HTTP ${response.status}`);
      return [name, await response.text()];
    }));
    state.pyodide.FS.mkdirTree('/wz/core');
    for (const [name, text] of sources) {
      state.pyodide.FS.writeFile(`/wz/core/${name}.py`, text);
    }
    state.pyodide.runPython('import sys; sys.path.insert(0, "/wz")');

    paintStages(3);
    // The check itself lives in core.api.self_check: it compares against two
    // published ISA values, and those constants belong in Python, not here.
    const check = JSON.parse(state.pyodide.runPython(
      'import json; from core.api import self_check; json.dumps(self_check())'));
    if (!check.ok) throw new Error(check.detail);

    paintStages(4);
    state.unitTable = JSON.parse(state.pyodide.runPython(
      'import json; from core.api import unit_table; json.dumps(unit_table())'));
    state.spec = JSON.parse(state.pyodide.runPython(
      'import json; from core.api import default_spec; json.dumps(default_spec())'));

    $('boot').hidden = true;
    $('app').hidden = false;
    wireControls();
    fillInputs();
    run();
  } catch (error) {
    const failed = STAGES[Math.min(currentStage(), STAGES.length - 1)][0];
    paintStages(currentStage(), failed);
    $('stages').insertAdjacentHTML('beforeend',
      `<div class="stage" data-state="failed"><span></span><span>${escapeHtml(
        String(error.message || error))}</span><span></span></div>`);
  }
}

let _stage = 0;
function currentStage() { return _stage; }
const _paint = paintStages;
paintStages = (active, failed) => { _stage = active; _paint(active, failed); };

/* ================= running the pipeline ================= */

function run() {
  if (state.running) { state.pending = true; return; }
  state.running = true;
  const started = performance.now();

  try {
    state.pyodide.globals.set('_spec_json', JSON.stringify(state.spec));
    const out = state.pyodide.runPython(`
import json
from core.api import size
json.dumps(size(json.loads(_spec_json)))`);
    state.result = JSON.parse(out);
  } catch (error) {
    state.result = {
      ok: false,
      error: { kind: 'RuntimeError', message: String(error.message || error) },
    };
  }

  $('foottime').textContent = `${Math.round(performance.now() - started)} ms`;
  render();
  state.running = false;
  if (state.pending) { state.pending = false; requestAnimationFrame(run); }
}

/* ================= units ================= */

function unitName(quantity) {
  return state.unitTable ? state.unitTable[state.units][quantity] : '';
}

/* Conversion factors are asked of core.units once per unit system and cached,
 * so no factor is ever written down in JavaScript. */
const factorCache = new Map();
function factor(quantity) {
  const key = `${state.units}:${quantity}`;
  if (!factorCache.has(key)) {
    state.pyodide.globals.set('_q', quantity);
    state.pyodide.globals.set('_sys', state.units);
    factorCache.set(key, Number(state.pyodide.runPython(
      'from core.api import to_display; to_display(1.0, _q, _sys)')));
  }
  return factorCache.get(key);
}

const show = (siValue, quantity) => siValue * factor(quantity);
const toSi = (displayValue, quantity) => displayValue / factor(quantity);

function num(value, digits = 0) {
  return value.toLocaleString('en-US', {
    minimumFractionDigits: digits, maximumFractionDigits: digits,
  });
}

function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (c) => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

/* ================= render ================= */

function render() {
  const result = state.result;
  $('designname').textContent = state.spec.name;
  renderErrors(result);
  renderMission();
  renderSources(result);
  if (!result.ok) { renderWarnings({ warnings: [] }); return; }
  renderHeadline(result);
  renderResults(result);
  renderWarnings(result);
  renderDiagram(result);
  renderThreeView(result);
  renderMissionTable(result);
}

function renderErrors(result) {
  if (result.ok) { $('errbox').innerHTML = ''; return; }
  $('errbox').innerHTML =
    `<div class="banner"><div class="tag">${escapeHtml(result.error.kind)}</div>` +
    `<div class="msg">${escapeHtml(result.error.message)}</div></div>`;
  $('plotwrap').innerHTML = '';
  $('legend').innerHTML = '';
  $('readout').innerHTML = '';
  $('threeview').innerHTML = '';
  $('missiontable').innerHTML = '';
  $('headline').innerHTML = '';
  $('results').innerHTML = '';
}

function traceButton(key, text, unit) {
  const u = unit ? ` <span class="u">${escapeHtml(unit)}</span>` : '';
  return `<button class="trace" data-trace="${key}">${text}${u}</button>`;
}

function renderHeadline(result) {
  const w0 = show(result.weights.w0_n, 'force');
  $('headline').innerHTML =
    `<div class="k">Takeoff gross weight</div>` +
    traceButton('w0_n', num(w0, 0), unitName('force')) +
    `<div id="drawer-w0_n"></div>`;
  $('fuelhint').textContent =
    `Wf/W0 ${(result.weights.fuel_fraction * 100).toFixed(1)}%`;
}

function renderResults(result) {
  const g = result.geometry;
  const w = result.weights;
  const d = result.design_point;
  const rows = [
    ['empty_n', 'We', num(show(w.empty_n, 'force'), 0), unitName('force')],
    ['fuel_n', 'Wf', num(show(w.fuel_n, 'force'), 0), unitName('force')],
    ['wing_loading_pa', 'W/S', num(show(d.wing_loading_pa, 'pressure'), 0), unitName('pressure')],
    ['thrust_loading', 'T/W', d.thrust_loading.toFixed(3), ''],
    ['wing_loading_pa', 'S', num(show(g.wing_area_m2, 'area'), 1), unitName('area')],
    ['span_m', 'b', num(show(g.span_m, 'length'), 2), unitName('length')],
    ['mac_m', 'MAC', num(show(g.mac_m, 'length'), 2), unitName('length')],
    ['sweep_quarter_chord_deg', 'Λ c/4', g.sweep_quarter_chord_deg.toFixed(1), '°'],
    ['polar', '(L/D)max', (1 / (2 * Math.sqrt(1))).toFixed(0) === '0' ? '' : '', ''],
    ['horizontal_tail_area_m2', 'S_HT', num(show(g.horizontal_tail_area_m2, 'area'), 2), unitName('area')],
    ['vertical_tail_area_m2', 'S_VT', num(show(g.vertical_tail_area_m2, 'area'), 2), unitName('area')],
  ].filter((row) => row[2] !== '');

  $('results').innerHTML = rows.map(([key, label, value, unit], i) =>
    `<div class="row"><span class="k">${escapeHtml(label)}</span>` +
    traceButton(`${key}|${i}`, value, unit) +
    `</div><div id="drawer-${key}|${i}"></div>`).join('');
}

function renderWarnings(result) {
  const list = result.warnings || [];
  $('warncount').textContent = list.length ? `${list.length}` : '';
  if (!list.length) {
    $('warnings').innerHTML = '<p class="empty">No validity warnings.</p>';
    return;
  }
  const rank = { severe: 0, caution: 1, info: 2 };
  $('warnings').innerHTML = [...list]
    .sort((a, b) => rank[a.severity] - rank[b.severity])
    .map((w) =>
      `<div class="warn" data-sev="${escapeHtml(w.severity)}"><div class="hatch"></div>` +
      `<div class="wb"><div class="tag">${w.severity.toUpperCase()} &middot; ` +
      `${escapeHtml(w.code)}</div>` +
      `<div class="msg">${escapeHtml(w.message)}</div></div></div>`).join('');
}

function renderSources(result) {
  const tables = (result.ok && result.missing_tables) || {};
  const entries = Object.entries(tables);
  if (!entries.length) {
    $('sources').innerHTML = '<p class="empty">Every table entered.</p>';
    return;
  }
  $('sources').innerHTML = entries.map(([table, rows]) =>
    `<div class="source-row"><span>${escapeHtml(table.replace(/ \(.*/, ''))}</span>` +
    `<span class="n">${rows.length} unentered</span></div>`).join('') +
    '<p class="empty" style="margin-top:6px">Stubbed tables raise rather than ' +
    'returning a plausible value. See tests/TODO_SOURCES.md.</p>';
}

/* --- constraint diagram --- */

function renderDiagram(result) {
  const d = result.diagram;
  const dp = result.design_point;
  const W = 760, H = 430;
  const pad = { l: 62, r: 16, t: 14, b: 46 };
  const xs = d.wing_loadings_pa.map((v) => show(v, 'pressure'));
  const isPower = false;

  const yMax = Math.min(
    Math.max(dp.thrust_loading * 2.2, ...d.boundary.filter((v) => v < 5)), 5);
  const xLo = xs[0], xHi = xs[xs.length - 1];
  const px = (x) => pad.l + ((x - xLo) / (xHi - xLo)) * (W - pad.l - pad.r);
  const py = (y) => H - pad.b - (y / yMax) * (H - pad.t - pad.b);
  const invx = (p) => xLo + ((p - pad.l) / (W - pad.l - pad.r)) * (xHi - xLo);

  const path = (values) => values.map((v, i) =>
    `${i ? 'L' : 'M'} ${px(xs[i]).toFixed(1)} ${py(v).toFixed(1)}`).join(' ');

  const parts = [];
  const xTicks = niceTicks(xLo, xHi, 6);
  const yTicks = niceTicks(0, yMax, 5);
  for (const t of xTicks) {
    parts.push(`<line class="gridline" x1="${px(t)}" y1="${pad.t}" x2="${px(t)}" y2="${H - pad.b}"/>`);
    parts.push(`<text class="tick" x="${px(t)}" y="${H - pad.b + 14}" text-anchor="middle">${num(t, t < 10 ? 1 : 0)}</text>`);
  }
  for (const t of yTicks) {
    parts.push(`<line class="gridline" x1="${pad.l}" y1="${py(t)}" x2="${W - pad.r}" y2="${py(t)}"/>`);
    parts.push(`<text class="tick" x="${pad.l - 7}" y="${py(t) + 3}" text-anchor="end">${t.toFixed(2)}</text>`);
  }

  // Feasible region: above the envelope, inside the vertical limits.
  const lo = show(Math.max(d.feasible_low_pa, d.wing_loadings_pa[0]), 'pressure');
  const hi = show(d.feasible_high_pa === null
    ? d.wing_loadings_pa[d.wing_loadings_pa.length - 1]
    : d.feasible_high_pa, 'pressure');
  const inside = [];
  for (let i = 0; i < xs.length; i += 1) {
    if (xs[i] >= lo && xs[i] <= hi) inside.push(i);
  }
  if (inside.length) {
    const top = inside.map((i) => `${px(xs[i]).toFixed(1)} ${py(Math.min(d.boundary[i], yMax)).toFixed(1)}`);
    parts.push(`<path class="envelope" d="M ${top.join(' L ')} L ${px(xs[inside[inside.length - 1]]).toFixed(1)} ${py(yMax)} L ${px(xs[inside[0]]).toFixed(1)} ${py(yMax)} Z"/>`);
  }

  d.curves.forEach((curve, i) => {
    const style = CURVE_STYLES[i % CURVE_STYLES.length];
    parts.push(`<path class="curve" d="${path(curve.values.map((v) => Math.min(v, yMax * 1.4)))}" stroke="${style.stroke}"${style.dash ? ` stroke-dasharray="${style.dash}"` : ''}/>`);
  });
  parts.push(`<path class="boundary" d="${path(d.boundary.map((v) => Math.min(v, yMax * 1.4)))}"/>`);

  for (const limit of d.limits) {
    const x = px(show(limit.wing_loading_pa, 'pressure'));
    parts.push(`<line class="limit" x1="${x}" y1="${pad.t}" x2="${x}" y2="${H - pad.b}"/>`);
  }

  parts.push(`<path class="axis" d="M ${pad.l} ${pad.t} L ${pad.l} ${H - pad.b} L ${W - pad.r} ${H - pad.b}"/>`);
  parts.push(`<text class="axlabel" x="${(pad.l + W - pad.r) / 2}" y="${H - 10}" text-anchor="middle">W/S at takeoff [${escapeHtml(unitName('pressure'))}]</text>`);
  parts.push(`<text class="axlabel" transform="translate(14 ${(pad.t + H - pad.b) / 2}) rotate(-90)" text-anchor="middle">${isPower ? 'W/P' : 'sea-level static T/W'}</text>`);

  const hx = px(show(dp.wing_loading_pa, 'pressure'));
  const hy = py(Math.min(dp.thrust_loading, yMax));
  parts.push(`<line class="limit" x1="${hx}" y1="${pad.t}" x2="${hx}" y2="${H - pad.b}" stroke="var(--accent)" stroke-width="0.8" stroke-dasharray="3 3"/>`);
  parts.push(`<circle class="handle" cx="${hx}" cy="${hy}" r="6"/>`);
  parts.push(`<rect class="handle-hit" id="grab" x="${hx - 18}" y="${pad.t}" width="36" height="${H - pad.t - pad.b}"/>`);

  $('plotwrap').innerHTML =
    `<svg class="plot" viewBox="0 0 ${W} ${H}" role="img" aria-label="Constraint diagram">${parts.join('')}</svg>`;

  $('legend').innerHTML = d.curves.map((curve, i) => {
    const style = CURVE_STYLES[i % CURVE_STYLES.length];
    const bound = dp.binding.includes(curve.name);
    return `<span class="item${bound ? ' bind' : ''}">` +
      `<svg width="26" height="8" aria-hidden="true"><line x1="0" y1="4" x2="26" y2="4" stroke="${style.stroke}" stroke-width="1.6"${style.dash ? ` stroke-dasharray="${style.dash}"` : ''}/></svg>` +
      `${escapeHtml(curve.name)}</span>`;
  }).join('') + d.limits.map((limit) =>
    `<span class="item"><svg width="26" height="8" aria-hidden="true"><line x1="0" y1="4" x2="26" y2="4" stroke="var(--ink)" stroke-width="1.4" stroke-dasharray="7 3"/></svg>${escapeHtml(limit.name)}</span>`).join('');

  $('readout').innerHTML =
    `<span>W/S <b>${num(show(dp.wing_loading_pa, 'pressure'), 0)}</b> ${escapeHtml(unitName('pressure'))}</span>` +
    `<span>T/W <b>${dp.thrust_loading.toFixed(3)}</b></span>` +
    `<span>binding <b>${escapeHtml(dp.binding.join(', '))}</b></span>` +
    `<span>placement <b>${escapeHtml(dp.placement)}</b></span>`;
  $('dphint').textContent = dp.placement === 'manual' ? 'manual — drag to move' : dp.placement;

  wireDrag(px, invx, W);
}

function niceTicks(lo, hi, count) {
  const raw = (hi - lo) / count;
  const magnitude = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * magnitude)
    .find((s) => s >= raw) || magnitude * 10;
  const out = [];
  for (let t = Math.ceil(lo / step) * step; t <= hi + 1e-9; t += step) out.push(t);
  return out;
}

function wireDrag(px, invx, W) {
  const svg = document.querySelector('svg.plot');
  const grab = $('grab');
  if (!svg || !grab) return;
  let dragging = false;

  const move = (event) => {
    if (!dragging) return;
    const box = svg.getBoundingClientRect();
    const local = ((event.clientX - box.left) / box.width) * W;
    state.spec.design_point.wing_loading_pa = toSi(invx(local), 'pressure');
    run();
  };

  grab.addEventListener('pointerdown', (event) => {
    dragging = true;
    grab.setPointerCapture(event.pointerId);
    event.preventDefault();
  });
  grab.addEventListener('pointermove', move);
  grab.addEventListener('pointerup', () => { dragging = false; });
  grab.addEventListener('pointercancel', () => { dragging = false; });
  svg.addEventListener('dblclick', () => {
    state.spec.design_point.wing_loading_pa = null;
    run();
  });
}

function renderThreeView(result) {
  $('threeview').innerHTML = result.geometry.threeview_svg;
  const svg = $('threeview').querySelector('svg');
  if (!svg) return;
  // The drawing ships its own stylesheet; swap it for the interface tokens so
  // it follows the theme. core.threeview was built for exactly this.
  const style = svg.querySelector('style');
  if (style) {
    style.textContent = `
      .wz-line{fill:none;stroke:var(--ink);stroke-width:1.1}
      .wz-thin{fill:none;stroke:var(--ink);stroke-width:.6}
      .wz-fill{fill:var(--sheet);fill-opacity:.5;stroke:var(--ink);stroke-width:1.1}
      .wz-centre{fill:none;stroke:var(--ink-3);stroke-width:.5;stroke-dasharray:14 3 2 3}
      .wz-dim{fill:none;stroke:var(--curve-1);stroke-width:.5}
      .wz-dim-text{fill:var(--curve-1);font-family:var(--mono);font-size:9px}
      .wz-label{fill:var(--ink);font-family:var(--mono);font-size:10px;letter-spacing:.08em}
      .wz-accent{fill:none;stroke:var(--accent);stroke-width:1.4}
      .wz-accent-t{fill:var(--accent);font-family:var(--mono);font-size:9px}
      .wz-paper{fill:transparent}`;
  }
  svg.removeAttribute('width');
  svg.removeAttribute('height');
}

function renderMissionTable(result) {
  const rows = result.mission.segments;
  const unit = unitName('force');
  $('missiontable').innerHTML =
    `<tr><th>segment</th><th>W_out/W_in</th><th>fuel [${escapeHtml(unit)}]</th>` +
    `<th>weight out [${escapeHtml(unit)}]</th></tr>` +
    rows.map((r) =>
      `<tr class="${r.is_reserve ? 'reserve' : ''}"><td>${escapeHtml(r.label)}</td>` +
      `<td>${r.weight_fraction.toFixed(4)}</td>` +
      `<td>${num(show(r.fuel_burned_n, 'force'), 0)}</td>` +
      `<td>${num(show(r.weight_out_n, 'force'), 0)}</td></tr>`).join('') +
    `<tr><td>trip / reserve</td><td></td>` +
    `<td>${num(show(result.mission.trip_fuel_n, 'force'), 0)}</td>` +
    `<td>${num(show(result.mission.reserve_fuel_n, 'force'), 0)}</td></tr>`;
}

/* --- mission editor --- */

function renderMission() {
  $('segments').innerHTML = state.spec.mission.map((segment, index) => {
    const fields = SEGMENT_FIELDS[segment.kind] || [];
    const summary = segment.fraction !== undefined
      ? segment.fraction.toFixed(3)
      : (segment.range_m !== undefined
        ? `${num(show(segment.range_m, 'range'), 0)} ${unitName('range')}`
        : (segment.endurance_s !== undefined ? `${(segment.endurance_s / 60).toFixed(0)} min` : ''));
    return `<div class="segment" data-index="${index}" draggable="true">
      <div class="seg-head">
        <span class="seg-grip" aria-hidden="true">☰</span>
        <button class="seg-name" data-toggle="${index}">${escapeHtml(segment.kind)}</button>
        <span class="seg-frac">${escapeHtml(summary)}</span>
        <button class="seg-del" data-del="${index}" aria-label="Remove segment">×</button>
      </div>
      <div class="seg-body">${fields.map(([key, label, step, quantity]) => {
        const raw = segment[key];
        const value = quantity ? show(raw, quantity) : raw;
        const unit = quantity ? ` <span class="u">${escapeHtml(unitName(quantity))}</span>` : '';
        return `<div class="field"><label for="s${index}-${key}">${escapeHtml(label)}${unit}</label>
          <input type="number" id="s${index}-${key}" step="${step}" value="${value}"
                 data-seg="${index}" data-key="${key}" data-q="${quantity || ''}"></div>`;
      }).join('')}</div>
    </div>`;
  }).join('');
}

/* ================= inputs ================= */

const INPUT_MAP = [
  ['ew-a', (s) => s.empty_weight, 'a', null],
  ['ew-c', (s) => s.empty_weight, 'c', null],
  ['ar', (s) => s.aero, 'aspect_ratio', null],
  ['cd0', (s) => s.aero, 'cd0', null],
  ['cd0to', (s) => s.aero, 'cd0_takeoff_config', null],
  ['osw', (s) => s.aero, 'oswald', null],
  ['payload', (s) => s, 'crew_and_payload_n', 'force'],
  ['tsfc', (s) => s, 'tsfc_1_per_s', null],
  ['taper', (s) => s.geometry, 'taper_ratio', null],
  ['tc', (s) => s.geometry, 'thickness_ratio', null],
  ['mdd', (s) => s.geometry, 'target_drag_divergence_mach', null],
  ['fuslen', (s) => s.geometry, 'fuselage_length_m', 'length'],
  ['fine', (s) => s.geometry, 'fineness_ratio', null],
  ['cht', (s) => s.geometry, 'horizontal_tail_volume', null],
  ['cvt', (s) => s.geometry, 'vertical_tail_volume', null],
];

function fillInputs() {
  for (const [id, pick, key, quantity] of INPUT_MAP) {
    const raw = pick(state.spec)[key];
    $(id).value = quantity ? Number(show(raw, quantity).toFixed(4)) : raw;
  }
  $('ew-u').value = state.spec.empty_weight.reference_unit;
  document.querySelectorAll('[data-u]').forEach((element) => {
    element.textContent = unitName(element.dataset.u);
  });
  renderMission();
}

function wireControls() {
  for (const [id, pick, key, quantity] of INPUT_MAP) {
    $(id).addEventListener('change', () => {
      const value = Number($(id).value);
      if (!Number.isFinite(value)) return;
      pick(state.spec)[key] = quantity ? toSi(value, quantity) : value;
      run();
    });
  }
  $('ew-u').addEventListener('change', () => {
    state.spec.empty_weight.reference_unit = $('ew-u').value;
    run();
  });

  $('units-si').addEventListener('click', () => setUnits('SI'));
  $('units-imp').addEventListener('click', () => setUnits('Imperial'));
  $('dp-auto').addEventListener('click', () => setStrategy('max_wing_loading'));
  $('dp-minthrust').addEventListener('click', () => setStrategy('min_thrust'));

  $('theme').addEventListener('click', () => {
    const root = document.documentElement;
    const current = root.getAttribute('data-theme');
    const next = current === 'dark' ? 'light' : current === 'light' ? '' : 'dark';
    root.setAttribute('data-theme', next);
  });

  $('export').addEventListener('click', exportDesign);
  $('importfile').addEventListener('change', importDesign);

  $('addseg').addEventListener('click', () => {
    state.spec.mission.push({ ...SEGMENT_DEFAULTS[$('addkind').value] });
    state.spec.design_point.wing_loading_pa = null;
    run();
  });

  $('segments').addEventListener('click', (event) => {
    const toggle = event.target.closest('[data-toggle]');
    if (toggle) {
      const segment = toggle.closest('.segment');
      segment.dataset.open = segment.dataset.open === 'true' ? 'false' : 'true';
      return;
    }
    const del = event.target.closest('[data-del]');
    if (del) {
      state.spec.mission.splice(Number(del.dataset.del), 1);
      run();
    }
  });

  $('segments').addEventListener('change', (event) => {
    const input = event.target.closest('[data-seg]');
    if (!input) return;
    const value = Number(input.value);
    if (!Number.isFinite(value)) return;
    const segment = state.spec.mission[Number(input.dataset.seg)];
    segment[input.dataset.key] = input.dataset.q ? toSi(value, input.dataset.q) : value;
    run();
  });

  wireReorder();

  document.addEventListener('click', (event) => {
    const trace = event.target.closest('[data-trace]');
    if (!trace) return;
    toggleTrace(trace.dataset.trace);
  });
}

function wireReorder() {
  const list = $('segments');
  let source = null;
  list.addEventListener('dragstart', (event) => {
    source = event.target.closest('.segment');
    if (!source) return;
    source.classList.add('dragging');
    event.dataTransfer.effectAllowed = 'move';
  });
  list.addEventListener('dragover', (event) => {
    event.preventDefault();
    const target = event.target.closest('.segment');
    list.querySelectorAll('.over').forEach((n) => n.classList.remove('over'));
    if (target && target !== source) target.classList.add('over');
  });
  list.addEventListener('drop', (event) => {
    event.preventDefault();
    const target = event.target.closest('.segment');
    list.querySelectorAll('.over').forEach((n) => n.classList.remove('over'));
    if (!source || !target || source === target) return;
    const from = Number(source.dataset.index);
    const to = Number(target.dataset.index);
    const [moved] = state.spec.mission.splice(from, 1);
    state.spec.mission.splice(to, 0, moved);
    run();
  });
  list.addEventListener('dragend', () => {
    list.querySelectorAll('.dragging').forEach((n) => n.classList.remove('dragging'));
    source = null;
  });
}

function setUnits(system) {
  state.units = system;
  $('units-si').setAttribute('aria-pressed', String(system === 'SI'));
  $('units-imp').setAttribute('aria-pressed', String(system === 'Imperial'));
  fillInputs();
  render();
}

function setStrategy(strategy) {
  state.spec.design_point.strategy = strategy;
  state.spec.design_point.wing_loading_pa = null;
  $('dp-auto').setAttribute('aria-pressed', String(strategy === 'max_wing_loading'));
  $('dp-minthrust').setAttribute('aria-pressed', String(strategy === 'min_thrust'));
  run();
}

function toggleTrace(key) {
  const base = key.split('|')[0];
  const host = $(`drawer-${key}`);
  if (!host) return;
  if (state.openTrace === key) {
    host.innerHTML = '';
    state.openTrace = null;
    return;
  }
  document.querySelectorAll('[id^="drawer-"]').forEach((n) => { n.innerHTML = ''; });
  const entry = state.result.provenance[base];
  if (!entry) return;
  host.innerHTML = `<div class="drawer"><span class="eq">${escapeHtml(entry.equation)}</span>\n` +
    `${escapeHtml(entry.substitution)}\n<span class="src">${escapeHtml(entry.source)}</span></div>`;
  state.openTrace = key;
}

/* ================= export / import ================= */

function exportDesign() {
  const payload = { spec: state.spec, exported_by: 'W-ZERO', units: state.units };
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = `${state.spec.name.replace(/[^\w-]+/g, '_')}.wzero.json`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

async function importDesign(event) {
  const file = event.target.files && event.target.files[0];
  if (!file) return;
  try {
    const payload = JSON.parse(await file.text());
    const spec = payload.spec || payload;
    if (!spec.mission || !spec.aero) throw new Error('not a W-ZERO design file');
    state.spec = spec;
    if (payload.units) setUnits(payload.units);
    factorCache.clear();
    fillInputs();
    run();
  } catch (error) {
    state.result = {
      ok: false,
      error: {
        kind: 'ImportError',
        message: `Could not read that file: ${error.message}. Expected JSON ` +
          'exported from W-ZERO.',
      },
    };
    render();
  } finally {
    event.target.value = '';
  }
}

boot();

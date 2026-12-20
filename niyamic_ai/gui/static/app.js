// SPDX-License-Identifier: Apache-2.0
// Niyamic-ai GUI. Copyright 2026 DTInfinityAI and the Niyamic-ai contributors.
//
// Everything shown here comes from uploaded files and reports, so it is rendered as text
// (textContent / text nodes) and never parsed as HTML.

const $ = (sel) => document.querySelector(sel);

// --- DOM helpers ------------------------------------------------------------------------

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'class') node.className = v;
    else if (k === 'text') node.textContent = String(v);
    else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? '' : String(v));
  }
  append(node, children);
  return node;
}

function append(node, children) {
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}

function clear(node) { node.replaceChildren(); return node; }

const SVG = 'http://www.w3.org/2000/svg';
function svg(tag, attrs = {}) {
  const node = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, String(v));
  return node;
}

function fmtP(x) {
  if (x === null || x === undefined || Number.isNaN(x)) return '—';
  if (x === 0) return '0';
  return x < 0.001 ? x.toExponential(2) : x.toPrecision(3);
}
function fmtNum(x, digits = 3) {
  if (x === null || x === undefined || Number.isNaN(Number(x))) return '—';
  const n = Number(x);
  return Math.abs(n) >= 1000 || (Math.abs(n) < 0.001 && n !== 0) ? n.toExponential(2) : String(+n.toFixed(digits));
}
function fmtTime(t) {
  if (!t) return '—';
  const d = typeof t === 'number' ? new Date(t * 1000) : new Date(t);
  return Number.isNaN(d.getTime()) ? String(t) : d.toLocaleString();
}
function short(hash, n = 12) { return hash ? String(hash).slice(0, n) : '—'; }

function status(word) {
  const w = String(word || '').toUpperCase();
  const cls = { PASS: 'pass', FAIL: 'fail', INCONCLUSIVE: 'inconclusive' }[w] || 'neutral';
  return el('span', { class: `status ${cls}`, text: w || '—' });
}

function toast(message, kind = 'info') {
  const t = el('div', { class: `toast ${kind}`, role: kind === 'error' ? 'alert' : 'status', text: message });
  $('#toasts').append(t);
  setTimeout(() => t.remove(), kind === 'error' ? 9000 : 4500);
}

function table(target, columns, rows, { empty = 'Nothing here yet.', onRow = null } = {}) {
  clear(target);
  if (!rows.length) {
    target.append(el('caption', { class: 'empty', text: empty }));
    return;
  }
  target.append(el('thead', {}, el('tr', {}, columns.map((c) =>
    el('th', { class: c.num ? 'num' : null, scope: 'col', text: c.label })))));
  const body = el('tbody');
  for (const row of rows) {
    const tr = el('tr', { class: onRow ? 'clickable' : null, tabindex: onRow ? 0 : null });
    for (const c of columns) {
      const value = c.render ? c.render(row) : row[c.key];
      tr.append(el('td', { class: c.num ? 'num' : null }, value ?? '—'));
    }
    if (onRow) {
      tr.addEventListener('click', () => onRow(row));
      tr.addEventListener('keydown', (e) => { if (e.key === 'Enter') onRow(row); });
    }
    body.append(tr);
  }
  target.append(body);
}

// --- API --------------------------------------------------------------------------------

let token = null;
try { token = sessionStorage.getItem('niyamic-ai-token'); } catch { /* storage unavailable */ }

async function api(path, { method = 'GET', json = undefined, form = undefined, raw = false } = {}) {
  for (let attempt = 0; attempt < 2; attempt++) {
    const headers = {};
    if (token) headers.Authorization = `Bearer ${token}`;
    let body;
    if (json !== undefined) { headers['Content-Type'] = 'application/json'; body = JSON.stringify(json); }
    if (form !== undefined) body = form;
    const res = await fetch(path, { method, headers, body, credentials: 'same-origin' });
    if (res.status === 401 && attempt === 0) {
      const entered = window.prompt('This Niyamic-ai server needs its access token (NIYAMIC_AI_GUI_TOKEN):');
      if (!entered) throw new Error('unauthorized');
      token = entered.trim();
      try { sessionStorage.setItem('niyamic-ai-token', token); } catch { /* ignore */ }
      continue;
    }
    if (raw) {
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return res;
    }
    let data = null;
    try { data = await res.json(); } catch { /* non-JSON */ }
    if (!res.ok) throw new Error((data && data.error) || `HTTP ${res.status}`);
    return data;
  }
  throw new Error('unauthorized');
}

// --- navigation -------------------------------------------------------------------------

const VIEWS = ['reports', 'report', 'upload', 'documents', 'domains', 'run', 'jobs'];
let pollTimer = null;

function route() {
  const hash = location.hash.replace(/^#\/?/, '');
  const [view, arg] = hash.split('/');
  const name = VIEWS.includes(view) ? view : 'reports';
  for (const v of VIEWS) $(`#view-${v}`).hidden = v !== name;
  for (const b of document.querySelectorAll('nav.tabs button')) {
    const active = b.dataset.view === name || (name === 'report' && b.dataset.view === 'reports');
    if (active) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
  }
  clearInterval(pollTimer);
  ({ reports: loadReports, report: () => loadReport(arg), upload: () => {}, documents: loadDocuments, domains: loadDomains,
     run: loadRunForm, jobs: loadJobs })[name]();
}

function go(view, arg) { location.hash = arg ? `#/${view}/${arg}` : `#/${view}`; }

// --- reports ----------------------------------------------------------------------------

async function loadReports() {
  const target = $('#reports-table');
  try {
    const rows = await api('/api/reports');
    table(target, [
      { label: 'Verdict', render: (r) => status(r.verdict) },
      { label: 'Policy', render: (r) => [r.policy || '—', r.policy_version ? el('span', { class: 'muted', text: ` ${r.policy_version}` }) : null] },
      { label: 'Domain', key: 'odd' },
      { label: 'Runs', key: 'n_runs', num: true },
      { label: 'Failure prob. (upper)', render: (r) => fmtP(r.failure_upper), num: true },
      { label: 'Signed', render: (r) => (r.signed ? 'yes' : 'no') },
      { label: 'Source', render: (r) => el('span', { class: 'pill', text: r.source }) },
      { label: 'Created', render: (r) => fmtTime(r.created_at || r.when) },
      { label: 'Digest', render: (r) => el('code', { text: short(r.report_digest) }) },
    ], rows, { empty: 'No reports yet. Upload one, or queue a run.', onRow: (r) => go('report', r.report_digest) });
  } catch (e) { toast(`Could not load reports: ${e.message}`, 'error'); }
}

async function loadReport(digest) {
  const body = clear($('#report-body'));
  if (!digest) return go('reports');
  body.append(el('p', { class: 'muted', text: 'Loading report…' }));
  let data;
  try { data = await api(`/api/reports/${encodeURIComponent(digest)}`); } catch (e) {
    clear(body).append(el('p', { class: 'empty', text: `Could not load report: ${e.message}` }));
    return;
  }
  clear(body);
  const { report, verification } = data;
  const res = report.results;
  const inputs = report.inputs;
  const verdict = res.verdict.status;
  const cls = { PASS: 'pass', FAIL: 'fail', INCONCLUSIVE: 'inconclusive' }[verdict] || '';
  const vc = inputs.verdict_config || {};
  const fp = res.failure_probability;

  // Verdict banner.
  body.append(el('div', { class: `card verdict-banner ${cls}` },
    el('div', {},
      el('div', { class: `verdict-word status ${cls || 'neutral'}`, text: verdict }),
      el('div', { class: 'small muted', text: `${inputs.policy_name || inputs.policy || ''} ${inputs.policy_version || ''}`.trim() })),
    el('div', { style: null },
      el('ul', { class: 'verdict-reasons' }, res.verdict.reasons.map((r) => el('li', { text: r }))),
      el('p', { class: 'small muted', text: `Holds within ODD ${inputs.odd?.name ?? ''} ${inputs.odd?.version ?? ''} only.` }))));

  // Headline numbers.
  body.append(el('div', { class: 'card' }, el('div', { class: 'stats' },
    stat('Runs', `${res.n_runs}${res.n_errors ? ` (${res.n_errors} errors)` : ''}`),
    stat('Failure probability', `${fmtP(fp.estimate)}  [${fmtP(fp.lower)}, ${fmtP(fp.upper)}]`),
    stat('Target', `≤ ${fmtP(vc.max_failure_prob)} at ${Math.round((vc.confidence ?? fp.confidence) * 100)}%`),
    stat('Bound method', fp.method),
    stat('ODD coverage', res.coverage?.overall !== undefined ? `${Math.round(res.coverage.overall * 100)}%` : '—'),
    stat('Pairwise coverage', res.coverage?.pairwise !== undefined ? `${Math.round(res.coverage.pairwise * 100)}%` : '—'))));

  // Integrity.
  body.append(el('div', { class: 'card' },
    el('h3', { text: 'Integrity' }),
    el('dl', { class: 'kv' },
      el('dt', { text: 'Digest' }), el('dd', {}, el('code', { text: report.integrity.body_sha256 }),
        ' ', el('span', { class: `pill ${verification.digest_ok ? 'ok' : 'bad'}`, text: verification.digest_ok ? 'matches contents' : 'DOES NOT MATCH' })),
      el('dt', { text: 'Signature' }), el('dd', { text: verification.signature }),
      el('dt', { text: 'Created' }), el('dd', { text: fmtTime(report.created_at) }),
      el('dt', { text: 'Niyamic-ai version' }), el('dd', { text: report.niyamic_ai_version })),
    el('p', { class: 'row', style: null },
      el('button', { class: 'btn', type: 'button', text: 'Download report (JSON)', onclick: () => download(digest, 'json') }),
      el('button', { class: 'btn', type: 'button', text: 'Download JUnit XML', onclick: () => download(digest, 'junit') }))));

  // Per-spec chart and table.
  const specs = inputs.specs || [];
  const fail_on = new Set(vc.fail_on || []);
  const pmax = vc.max_failure_prob;
  const chartCard = el('div', { class: 'card' }, el('h3', { text: 'Violation probability by spec' }));
  chartCard.append(specChart(specs, res.per_spec, pmax, fail_on));
  chartCard.append(el('div', { class: 'legend' },
    el('span', {}, el('span', { class: 'sw' }), 'confidence interval and estimate'),
    el('span', {}, el('span', { class: 'dash' }), `target ${fmtP(pmax)}`)));
  const specRows = specs.map((s) => ({ ...s, est: res.per_spec[s.name] }));
  const specTable = el('table', { class: 'data' });
  table(specTable, [
    { label: 'Spec', render: (s) => el('strong', { text: s.name }) },
    { label: 'Severity', render: (s) => [s.severity, fail_on.has(s.severity) ? '' : el('span', { class: 'muted', text: ' (informational)' })] },
    { label: 'Formula', render: (s) => el('code', { text: s.formula }) },
    { label: 'Violations', render: (s) => `${s.est.failures} / ${s.est.n}`, num: true },
    { label: 'Estimate', render: (s) => fmtP(s.est.estimate), num: true },
    { label: 'Interval', render: (s) => `[${fmtP(s.est.lower)}, ${fmtP(s.est.upper)}]`, num: true },
    { label: 'Result', render: (s) => (fail_on.has(s.severity) ? status(specStatus(s.est, pmax)) : el('span', { class: 'muted', text: 'reported only' })) },
  ], specRows);
  chartCard.append(el('div', { class: 'table-wrap' }, specTable));
  body.append(chartCard);

  // Runs.
  body.append(runsCard(report.runs, specs));

  // Inputs.
  const odd = inputs.odd || {};
  const params = el('table', { class: 'data' });
  table(params, [
    { label: 'Parameter', render: (p) => el('strong', { text: p.name }) },
    { label: 'Category', key: 'category' },
    { label: 'Type', key: 'type' },
    { label: 'Domain', render: (p) => (p.range ? `[${p.range.join(', ')}]${p.unit ? ` ${p.unit}` : ''}` : (p.values || []).join(', ')) },
    { label: 'Ontology', render: (p) => p.ontology_ref || '—' },
    { label: 'Coverage', render: (p) => (res.coverage?.per_parameter?.[p.name] !== undefined ? `${Math.round(res.coverage.per_parameter[p.name] * 100)}%` : '—'), num: true },
  ], odd.parameters || []);
  const backend = inputs.backend_config || {};
  body.append(el('div', { class: 'card' },
    el('h3', { text: 'What was tested' }),
    el('dl', { class: 'kv' },
      el('dt', { text: 'Domain (ODD)' }), el('dd', { text: `${odd.name ?? ''} ${odd.version ?? ''}  ·  ${short(inputs.odd_sha256, 16)}` }),
      el('dt', { text: 'Policy' }), el('dd', {}, `${inputs.policy_name || inputs.policy}${inputs.policy_version ? ` ${inputs.policy_version}` : ''}`,
        inputs.policy_name ? el('span', { class: 'muted small', text: `  ·  ${inputs.policy}` }) : null),
      el('dt', { text: 'Backend' }), el('dd', { text: inputs.backend }),
      backend.environment ? [el('dt', { text: 'Environment' }), el('dd', { text: `${backend.environment.hash} (${backend.environment.builder}, templates v${backend.environment.template_version})` })] : null,
      backend.matlab?.detected ? [el('dt', { text: 'MATLAB' }), el('dd', { text: backend.matlab.detected.split('\n')[0] })] : null,
      backend.model_tests?.run ? [el('dt', { text: 'Model tests' }), el('dd', {}, el('span', { class: `pill ${backend.model_tests.passed ? 'ok' : 'bad'}`, text: backend.model_tests.passed ? 'passed' : 'failed' }))] : null,
      el('dt', { text: 'Sampler' }), el('dd', { text: samplerText(inputs.sampler) })),
    el('h3', { text: 'Operating domain', style: null }),
    el('div', { class: 'table-wrap' }, params),
    el('details', {}, el('summary', { text: 'Full report JSON' }), el('pre', { class: 'json', text: JSON.stringify(report, null, 2).slice(0, 200000) }))));
}

function samplerText(s) {
  if (!s || typeof s !== 'object') return String(s ?? '—');
  const name = s.type || s.sampler || 'sampler';
  const rest = Object.entries(s).filter(([k]) => !['type', 'sampler'].includes(k)).map(([k, v]) => `${k} ${typeof v === 'object' ? JSON.stringify(v) : v}`);
  return rest.length ? `${name} (${rest.join(', ')})` : name;
}

function stat(k, v) { return el('div', { class: 'stat' }, el('div', { class: 'k', text: k }), el('div', { class: 'v', text: v })); }

function specStatus(est, pmax) {
  if (est.upper <= pmax) return 'PASS';
  if (est.lower > pmax) return 'FAIL';
  return 'INCONCLUSIVE';
}

function specChart(specs, perSpec, pmax, failOn) {
  // One series (the interval per spec) on a shared probability axis with the target line.
  const rowH = 34; const left = 170; const right = 24; const top = 22; const width = 760;
  const height = top + specs.length * rowH + 28;
  const step = niceStep(Math.min(1, Math.max(pmax * 1.5, ...specs.map((s) => perSpec[s.name].upper))) / 4);
  const maxX = Math.min(1, step * Math.ceil(Math.max(pmax * 1.5, ...specs.map((s) => perSpec[s.name].upper)) / step)) || 1;
  const x = (p) => left + (p / maxX) * (width - left - right);
  const root = svg('svg', { class: 'chart', viewBox: `0 0 ${width} ${height}`, role: 'img',
    'aria-label': 'Violation probability by spec with confidence intervals and the target' });
  for (let i = 0; i * step <= maxX + 1e-12; i++) {
    const p = i * step;
    root.append(svg('line', { class: 'grid', x1: x(p), x2: x(p), y1: top - 6, y2: height - 24 }));
    const t = svg('text', { x: x(p), y: height - 8, 'text-anchor': 'middle' }); t.textContent = String(+p.toPrecision(3)); root.append(t);
  }
  if (pmax <= maxX) {
    root.append(svg('line', { class: 'threshold', x1: x(pmax), x2: x(pmax), y1: top - 10, y2: height - 24 }));
    const t = svg('text', { x: x(pmax) + 4, y: top - 8 }); t.textContent = `target ${fmtP(pmax)}`; root.append(t);
  }
  specs.forEach((s, i) => {
    const est = perSpec[s.name]; const y = top + i * rowH + rowH / 2;
    const g = svg('g', { class: 'spec' });
    const label = svg('text', { class: 'label', x: left - 10, y: y + 4, 'text-anchor': 'end' });
    label.textContent = s.name + (failOn.has(s.severity) ? '' : ' (info)');
    const hit = svg('rect', { class: 'hit', x: 0, y: y - rowH / 2, width, height: rowH });
    const lo = x(est.lower); const hi = Math.max(x(est.upper), lo + 0.5);
    g.append(label, hit, svg('line', { class: 'ci', x1: lo, x2: hi, y1: y, y2: y }),
      svg('circle', { class: 'est', cx: x(est.estimate), cy: y, r: 5 }));
    const tip = `${s.name} (${s.severity})\n${est.failures} of ${est.n} runs violated\nestimate ${fmtP(est.estimate)}, interval [${fmtP(est.lower)}, ${fmtP(est.upper)}]`;
    g.addEventListener('mousemove', (e) => showTip(e, tip));
    g.addEventListener('mouseleave', hideTip);
    root.append(g);
  });
  return root;
}

function niceStep(raw) {
  // 1, 2, 2.5 or 5 times a power of ten, so axis ticks land on round numbers.
  if (!(raw > 0)) return 0.25;
  const pow = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 2.5, 5, 10].map((m) => m * pow).find((s) => s >= raw);
}

function showTip(e, text) {
  const t = $('#tooltip');
  t.replaceChildren(...text.split('\n').flatMap((line, i) => (i ? [el('br'), line] : [el('strong', { text: line })])));
  t.hidden = false;
  t.style.left = `${Math.min(e.clientX + 14, window.innerWidth - 330)}px`;
  const h = t.offsetHeight || 60;
  t.style.top = `${e.clientY - h - 12 < 8 ? e.clientY + 16 : e.clientY - h - 12}px`;
}
function hideTip() { $('#tooltip').hidden = true; }

function runsCard(runs, specs) {
  const card = el('div', { class: 'card' }, el('h3', { text: 'Runs' }));
  const failed = runs.filter((r) => r.failed || r.error);
  let filter = failed.length ? 'failed' : 'all';
  let page = 0; const per = 50;
  const controls = el('div', { class: 'row small' });
  const wrap = el('div', { class: 'table-wrap' });
  const tbl = el('table', { class: 'data' });
  wrap.append(tbl);
  const pager = el('div', { class: 'row small' });
  const names = specs.map((s) => s.name);

  function render() {
    const rows = (filter === 'failed' ? failed : runs).slice().sort((a, b) => Number(b.failed) - Number(a.failed));
    const pages = Math.max(1, Math.ceil(rows.length / per));
    page = Math.min(page, pages - 1);
    clear(controls).append(
      el('label', {}, el('input', { type: 'radio', name: 'runfilter', checked: filter === 'failed', onchange: () => { filter = 'failed'; page = 0; render(); } }), ` failed or errored (${failed.length})`),
      el('label', {}, el('input', { type: 'radio', name: 'runfilter', checked: filter === 'all', onchange: () => { filter = 'all'; page = 0; render(); } }), ` all (${runs.length})`));
    table(tbl, [
      { label: 'Run', render: (r) => el('code', { text: r.id }) },
      { label: 'Result', render: (r) => (r.error ? el('span', { class: 'status fail', text: 'ERROR' }) : status(r.failed ? 'FAIL' : 'PASS')) },
      { label: 'Violated', render: (r) => (r.error ? r.error : (r.violated || []).join(', ') || '—') },
      ...names.map((n) => ({ label: `ρ ${n}`, num: true, render: (r) => fmtNum(r.robustness?.[n]) })),
      { label: 'Parameters', render: (r) => el('details', {}, el('summary', { text: 'show' }),
        el('dl', { class: 'kv small' }, Object.entries(r.params || {}).flatMap(([k, v]) => [el('dt', { text: k }), el('dd', { text: typeof v === 'number' ? fmtNum(v, 4) : v })]))) },
    ], rows.slice(page * per, (page + 1) * per), { empty: filter === 'failed' ? 'No run failed.' : 'No runs.' });
    clear(pager).append(
      el('button', { class: 'btn', type: 'button', disabled: page === 0, text: 'Previous', onclick: () => { page--; render(); } }),
      el('span', { class: 'muted', text: `page ${page + 1} of ${pages}` }),
      el('button', { class: 'btn', type: 'button', disabled: page >= pages - 1, text: 'Next', onclick: () => { page++; render(); } }));
  }
  card.append(el('p', { class: 'small muted', text: 'ρ is STL robustness: positive means the spec held with that margin, negative means it was violated.' }), controls, wrap, pager);
  render();
  return card;
}

async function download(digest, format) {
  try {
    const res = await api(`/api/reports/${encodeURIComponent(digest)}/download?format=${format}`, { raw: true });
    const blob = await res.blob();
    const name = (res.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/)?.[1] || `report.${format}`;
    const url = URL.createObjectURL(blob);
    const a = el('a', { href: url, download: name });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  } catch (e) { toast(`Download failed: ${e.message}`, 'error'); }
}

// --- upload -----------------------------------------------------------------------------

const uploads = [];

async function uploadFiles(files) {
  for (const file of files) {
    const form = new FormData();
    form.append('file', file);
    form.append('kind', 'auto');
    const row = { file: file.name, kind: '…', result: 'uploading' };
    uploads.unshift(row); renderUploads();
    try {
      const out = await api('/api/upload', { method: 'POST', form });
      row.kind = out.kind;
      if (out.kind === 'report') {
        row.result = el('a', { href: `#/report/${out.report_digest}`, text: `open report ${short(out.report_digest)}` });
        row.detail = `signature: ${out.verification.signature}`;
      } else if (out.errors && out.errors.length) {
        row.result = el('span', { class: 'status fail', text: 'invalid' });
        row.detail = out.errors.join('; ');
      } else {
        const id = out.odd_id || out.specs_id;
        row.result = el('span', { class: 'status pass', text: 'valid' });
        row.detail = `${out.kind === 'odd' ? 'ODD' : 'specs'} id ${id}${out.kind === 'odd' && !out.approved ? ' (needs approval)' : ''}${out.warnings && out.warnings.length ? ` · ${out.warnings.length} warning(s)` : ''}`;
      }
      toast(`${file.name}: ${out.kind} stored`, 'ok');
    } catch (e) {
      row.kind = '—'; row.result = el('span', { class: 'status fail', text: 'rejected' }); row.detail = e.message;
      toast(`${file.name}: ${e.message}`, 'error');
    }
    renderUploads();
  }
}

function renderUploads() {
  table($('#upload-results'), [
    { label: 'File', key: 'file' }, { label: 'Type', key: 'kind' },
    { label: 'Result', render: (r) => r.result }, { label: 'Details', render: (r) => r.detail || '' },
  ], uploads, { empty: 'No uploads in this session yet.' });
}

function setupUpload() {
  const drop = $('#drop'); const input = $('#file-input');
  drop.addEventListener('click', () => input.click());
  drop.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });
  input.addEventListener('change', () => { uploadFiles([...input.files]); input.value = ''; });
  drop.addEventListener('dragover', (e) => { e.preventDefault(); drop.classList.add('over'); });
  drop.addEventListener('dragleave', () => drop.classList.remove('over'));
  drop.addEventListener('drop', (e) => { e.preventDefault(); drop.classList.remove('over'); uploadFiles([...e.dataTransfer.files]); });
  renderUploads();
}

// --- domains & specs --------------------------------------------------------------------

async function loadDomains() {
  try {
    const [odds, specs] = await Promise.all([api('/api/odds'), api('/api/specs')]);
    table($('#odds-table'), [
      { label: 'Name', render: (o) => el('strong', { text: o.name }) }, { label: 'Version', key: 'version' },
      { label: 'Params', key: 'parameters', num: true },
      { label: 'Status', render: (o) => (o.approved ? el('span', { class: 'status pass', text: 'approved' }) : el('span', { class: 'status inconclusive', text: 'needs approval' })) },
      { label: 'Id', render: (o) => el('code', { text: o.odd_id }) },
    ], odds, { empty: 'No ODDs yet. Upload one.', onRow: (o) => showOdd(o.odd_id) });
    table($('#specs-table'), [
      { label: 'Name', render: (s) => el('strong', { text: s.name }) }, { label: 'Version', key: 'version' },
      { label: 'Specs', key: 'specs', num: true }, { label: 'Id', render: (s) => el('code', { text: s.specs_id }) },
    ], specs, { empty: 'No specs yet. Upload some.', onRow: (s) => showSpecs(s.specs_id) });
  } catch (e) { toast(`Could not load domains: ${e.message}`, 'error'); }
}

async function showOdd(id) {
  const card = $('#detail-card'); const body = clear($('#detail-body')); card.hidden = false;
  const d = await api(`/api/odds/${id}`);
  const odd = d.odd;
  body.append(el('h3', { text: `ODD ${odd.name} ${odd.version}` }),
    el('p', { class: 'small muted' }, 'Id ', el('code', { text: id }), odd.ontology ? ` · ontology ${odd.ontology}` : ''));
  if (odd.description) body.append(el('p', { text: odd.description }));
  for (const err of d.errors) body.append(el('p', { class: 'status fail', text: err }));
  for (const w of d.warnings) body.append(el('p', { class: 'small muted', text: `warning: ${w}` }));
  const t = el('table', { class: 'data' });
  table(t, [
    { label: 'Parameter', render: (p) => el('strong', { text: p.name }) }, { label: 'Category', key: 'category' },
    { label: 'Type', key: 'type' },
    { label: 'Domain', render: (p) => (p.range ? `[${p.range.join(', ')}]${p.unit ? ` ${p.unit}` : ''}` : (p.values || []).join(', ')) },
    { label: 'Ontology', render: (p) => p.ontology_ref || '—' },
    { label: 'Source', render: (p) => `${p.provenance?.source ?? 'human'}${p.provenance?.approved === false ? ' (unapproved)' : ''}` },
  ], odd.parameters || []);
  body.append(el('div', { class: 'table-wrap' }, t));
  if (d.approved) {
    body.append(el('p', { class: 'status pass', text: `Approved ${d.approval?.approved_at ?? ''}` }));
  } else {
    const input = el('input', { placeholder: 'va1-…', 'aria-label': 'Approval token', size: 48 });
    body.append(el('div', { class: 'note' },
      el('p', {}, 'To approve, a reviewer runs ', el('code', { text: `niyamic-ai approve ${id}` }), ' on a machine with NIYAMIC_AI_APPROVAL_KEY and pastes the token:'),
      el('form', { class: 'row', onsubmit: async (e) => {
        e.preventDefault();
        try { await api(`/api/odds/${id}/approve`, { method: 'POST', json: { approval_token: input.value } }); toast('ODD approved', 'ok'); loadDomains(); showOdd(id); } catch (err) { toast(err.message, 'error'); }
      } }, input, el('button', { class: 'btn primary', type: 'submit', text: 'Approve' }))));
  }
  card.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

async function showSpecs(id) {
  const card = $('#detail-card'); const body = clear($('#detail-body')); card.hidden = false;
  const d = await api(`/api/specs/${id}`);
  body.append(el('h3', { text: `Specs ${d.specs.name ?? ''} ${d.specs.version ?? ''}` }),
    el('p', { class: 'small muted' }, 'Id ', el('code', { text: id })));
  const t = el('table', { class: 'data' });
  table(t, [
    { label: 'Spec', render: (s) => el('strong', { text: s.name }) }, { label: 'Severity', key: 'severity' },
    { label: 'Formula', render: (s) => el('code', { text: s.formula }) }, { label: 'Description', key: 'description' },
  ], d.specs.specs || []);
  body.append(el('div', { class: 'table-wrap' }, t));
  card.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

// --- run --------------------------------------------------------------------------------

async function loadRunForm() {
  try {
    const [odds, specs, info] = await Promise.all([api('/api/odds'), api('/api/specs'), api('/api/info')]);
    const approved = odds.filter((o) => o.approved);
    const fill = (sel, items, label, value, empty) => {
      clear(sel);
      if (!items.length) sel.append(el('option', { value: '', text: empty }));
      for (const it of items) sel.append(el('option', { value: value(it), text: label(it) }));
    };
    fill($('#run-odd'), approved, (o) => `${o.name} ${o.version} (${o.odd_id.slice(0, 8)})`, (o) => o.odd_id, 'no approved ODD yet');
    fill($('#env-odd'), approved, (o) => `${o.name} ${o.version} (${o.odd_id.slice(0, 8)})`, (o) => o.odd_id, 'no approved ODD yet');
    fill($('#run-specs'), specs, (s) => `${s.name} ${s.version} (${s.specs_id.slice(0, 8)})`, (s) => s.specs_id, 'no specs yet');
    const policies = Object.entries(info.policies || {});
    fill($('#run-policy'), policies, ([n, p]) => `${n}${p.version ? ` ${p.version}` : ''}`, ([n]) => n, 'no policies registered');
    updatePlan();
  } catch (e) { toast(`Could not load the run form: ${e.message}`, 'error'); }
}

async function updatePlan() {
  const p = $('#run-pmax').value; const c = $('#run-conf').value;
  try {
    const plan = await api(`/api/plan?max_failure_prob=${encodeURIComponent(p)}&confidence=${encodeURIComponent(c)}`);
    $('#run-plan').textContent = `Plan: ${plan.explanation}`;
  } catch { $('#run-plan').textContent = ''; }
}

function setupRun() {
  $('#run-pmax').addEventListener('change', updatePlan);
  $('#run-conf').addEventListener('change', updatePlan);
  $('#run-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const backend = $('#run-backend').value;
    const options = {};
    if (backend === 'matlab_mcp') {
      const env = $('#run-env').value.trim();
      if (!/^[0-9a-f]{24}$/.test(env)) { toast('matlab_mcp runs need the 24-character environment hash from Build', 'error'); return; }
      options.env_hash = env;
    }
    const body = {
      odd_id: $('#run-odd').value, specs_id: $('#run-specs').value, policy: $('#run-policy').value,
      config: {
        backend: { type: backend, options }, sampler: { type: $('#run-sampler').value, options: {} },
        runs: Number($('#run-runs').value), seed: Number($('#run-seed').value),
        verdict: { max_failure_prob: Number($('#run-pmax').value), confidence: Number($('#run-conf').value) },
      },
    };
    try { const job = await api('/api/runs', { method: 'POST', json: body }); toast(`Queued job ${job.job_id}`, 'ok'); go('jobs'); } catch (err) { toast(err.message, 'error'); }
  });
  $('#env-form').addEventListener('submit', async (e) => {
    e.preventDefault();
    const form = new FormData();
    form.append('odd_id', $('#env-odd').value); form.append('model', $('#env-model').value);
    form.append('dt_s', $('#env-dt').value); form.append('horizon_s', $('#env-horizon').value);
    const file = $('#env-cell').files[0];
    if (!file) { toast('Choose a cell constants file', 'error'); return; }
    form.append('cell', file);
    try {
      const out = await api('/api/environments', { method: 'POST', form });
      $('#run-env').value = out.env_hash; $('#run-backend').value = 'matlab_mcp';
      $('#env-result').replaceChildren('Environment ', el('code', { text: out.env_hash }), ` built (${out.files.length} files). ${out.note}`);
      toast('Environment built', 'ok');
    } catch (err) { toast(err.message, 'error'); }
  });
}

// --- jobs -------------------------------------------------------------------------------

async function loadJobs() {
  try {
    const jobs = await api('/api/jobs');
    table($('#jobs-table'), [
      { label: 'State', render: (j) => el('span', { class: 'pill', text: j.state }) },
      { label: 'Verdict', render: (j) => (j.verdict ? status(j.verdict) : '—') },
      { label: 'Policy', key: 'policy' }, { label: 'Backend', key: 'backend' },
      { label: 'Progress', render: (j) => {
        const pct = j.progress.total ? Math.round((100 * j.progress.done) / j.progress.total) : 0;
        return el('div', { class: 'row' }, el('div', { class: 'progress', role: 'progressbar', 'aria-valuenow': pct, 'aria-valuemin': 0, 'aria-valuemax': 100 }, el('div', { style: null })), `${j.progress.done}/${j.progress.total}`);
      } },
      { label: 'Created', render: (j) => fmtTime(j.created) },
      { label: 'Error', render: (j) => j.error || '' },
      { label: 'Job', render: (j) => el('code', { text: j.job_id }) },
    ], jobs, { empty: 'No jobs yet.', onRow: (j) => { if (j.report_digest) go('report', j.report_digest); } });
    // Progress widths are set as properties (no inline style attributes under the CSP).
    const bars = document.querySelectorAll('#jobs-table .progress > div');
    jobs.forEach((j, i) => { if (bars[i]) bars[i].style.width = `${j.progress.total ? (100 * j.progress.done) / j.progress.total : 0}%`; });
    if (jobs.some((j) => j.state === 'queued' || j.state === 'running')) {
      clearInterval(pollTimer);
      pollTimer = setInterval(() => { if (!$('#view-jobs').hidden) loadJobs(); }, 2000);
    }
  } catch (e) { toast(`Could not load jobs: ${e.message}`, 'error'); }
}

// --- documents --------------------------------------------------------------------------

const docs = { folder: '', tree: null, queue: [], active: 0 };

function fmtBytes(n) {
  if (n === null || n === undefined) return '—';
  const u = ['B', 'KB', 'MB', 'GB', 'TB']; let i = 0; let x = n;
  while (x >= 1024 && i < u.length - 1) { x /= 1024; i++; }
  return `${x >= 10 || i === 0 ? Math.round(x) : x.toFixed(1)} ${u[i]}`;
}

function docFlags(d) {
  const flags = [];
  const kind = {
    text: ['Text PDF', 'ok'], scanned: ['Scanned — no text layer', 'warn'],
    encrypted: ['Password protected', 'warn'], unreadable: ['Damaged / unreadable', 'bad'],
    empty: ['No pages', 'warn'], unindexed: ['Not inspected', 'warn'],
  };
  if (d.category === 'pdf' && kind[d.kind]) flags.push(el('span', { class: `flag ${kind[d.kind][1]}`, text: kind[d.kind][0] }));
  if (d.category === 'pdf' && d.encrypted && d.kind !== 'encrypted') flags.push(el('span', { class: 'flag', text: 'owner-locked' }));
  if (d.forms) flags.push(el('span', { class: 'flag', text: 'form fields' }));
  if (d.javascript) flags.push(el('span', { class: 'flag warn', text: 'contains JavaScript (not run)' }));
  if (d.category !== 'pdf') flags.push(el('span', { class: 'flag', text: d.category }));
  return flags;
}

async function loadDocuments() {
  try {
    docs.tree = await api('/api/docs');
  } catch (e) { toast(`Could not load documents: ${e.message}`, 'error'); return; }
  if (!docs.tree.folders.some((f) => f.path === docs.folder)) docs.folder = '';
  $('#doc-usage').textContent = `${docs.tree.files.length} files · ${fmtBytes(docs.tree.used)} of ${fmtBytes(docs.tree.limit)}`;
  renderDocTree(); renderDocFolder();
}

function renderDocTree() {
  const ul = clear($('#doc-tree'));
  for (const f of docs.tree.folders) {
    const depth = f.path ? f.path.split('/').length : 0;
    const name = f.path ? f.path.split('/').pop() : 'All documents';
    const b = el('button', { type: 'button', 'aria-current': f.path === docs.folder ? 'true' : null,
      onclick: () => { docs.folder = f.path; $('#doc-search').value = ''; renderDocTree(); renderDocFolder(); } },
    el('span', { text: name }), el('span', { class: 'count', text: f.files }));
    b.style.paddingLeft = `${6 + depth * 14}px`;
    ul.append(el('li', {}, b));
  }
}

function crumbs() {
  const box = clear($('#doc-crumbs'));
  const parts = docs.folder ? docs.folder.split('/') : [];
  box.append(el('button', { type: 'button', text: 'All documents', onclick: () => openFolder('') }));
  parts.forEach((p, i) => {
    box.append(el('span', { class: 'sep', text: '/' }), el('button', { type: 'button', text: p, onclick: () => openFolder(parts.slice(0, i + 1).join('/')) }));
  });
  if (docs.folder) {
    box.append(el('span', { class: 'grow' }), el('button', { type: 'button', class: 'btn', text: 'Delete this folder',
      onclick: () => deleteDoc(docs.folder, true) }));
  }
}

function openFolder(path) { docs.folder = path; renderDocTree(); renderDocFolder(); }

function renderDocFolder() {
  crumbs();
  const prefix = docs.folder ? `${docs.folder}/` : '';
  const subfolders = docs.tree.folders.filter((f) => f.path && f.path.startsWith(prefix) && !f.path.slice(prefix.length).includes('/') && f.path !== docs.folder);
  const files = docs.tree.files.filter((d) => d.folder === docs.folder);
  const rows = [...subfolders.map((f) => ({ isFolder: true, ...f })), ...files];
  renderDocRows(rows, { empty: docs.tree.files.length ? 'This folder is empty.' : 'No documents yet. Upload files or a whole folder.' });
}

function docRowName(d) {
  if (d.isFolder) {
    return el('span', { class: 'doc-name' }, el('span', { class: 'doc-icon', text: 'DIR' }),
      el('strong', { text: d.path.split('/').pop() }));
  }
  return el('span', { class: 'doc-name' }, el('span', { class: 'doc-icon', text: d.ext.replace('.', '').toUpperCase() }),
    el('span', {}, el('strong', { text: d.name }), d.title ? el('div', { class: 'small muted', text: d.title }) : null));
}

function renderDocRows(rows, { empty, showPath = false } = {}) {
  table($('#doc-table'), [
    { label: 'Name', render: (d) => [docRowName(d), showPath && !d.isFolder && d.folder ? el('div', { class: 'small muted', text: d.folder }) : null,
      d.snippet ? el('div', { class: 'small' }, snippet(d.snippet)) : null] },
    { label: 'Details', render: (d) => (d.isFolder ? el('span', { class: 'muted', text: `${d.files} files` }) : [docFlags(d), d.note ? el('div', { class: 'small muted', text: d.note }) : null]) },
    { label: 'Pages', num: true, render: (d) => (d.isFolder ? '' : (d.pages ?? '—')) },
    { label: 'Size', num: true, render: (d) => fmtBytes(d.size) },
    { label: 'Uploaded', render: (d) => (d.isFolder ? '' : fmtTime(d.uploaded)) },
    { label: '', render: (d) => (d.isFolder
      ? el('div', { class: 'doc-actions' }, el('button', { class: 'btn', type: 'button', text: 'Open', onclick: (e) => { e.stopPropagation(); openFolder(d.path); } }))
      : el('div', { class: 'doc-actions' },
        d.preview && d.kind !== 'unreadable' && d.kind !== 'encrypted' ? el('button', { class: 'btn', type: 'button', text: 'Preview', onclick: (e) => { e.stopPropagation(); previewDoc(d); } }) : null,
        el('button', { class: 'btn', type: 'button', text: 'Download', onclick: (e) => { e.stopPropagation(); downloadDoc(d); } }),
        el('button', { class: 'btn', type: 'button', text: 'Delete', onclick: (e) => { e.stopPropagation(); deleteDoc(d.path, false); } }))) },
  ], rows, { empty, onRow: (d) => (d.isFolder ? openFolder(d.path) : (d.preview && d.kind !== 'unreadable' && d.kind !== 'encrypted' ? previewDoc(d) : null)) });
}

function snippet(text) {
  // The index marks hits with ‹ › ; split on them and wrap hits in <mark> as text nodes.
  const out = [];
  String(text).split(/(‹[^›]*›)/).forEach((part) => {
    if (part.startsWith('‹') && part.endsWith('›')) out.push(el('mark', { class: 'hit', text: part.slice(1, -1) }));
    else if (part) out.push(part);
  });
  return out;
}

async function previewDoc(d) {
  const card = $('#doc-preview-card'); const box = clear($('#doc-preview'));
  card.hidden = false;
  $('#doc-preview-title').textContent = d.path;
  try {
    const link = await api(`/api/docs/link?path=${encodeURIComponent(d.path)}`);
    if (link.kind === 'pdf') {
      box.append(el('iframe', { class: 'doc-frame', src: link.url, title: `PDF preview of ${d.name}`, referrerpolicy: 'no-referrer' }));
      if (d.javascript) box.prepend(el('p', { class: 'note', text: 'This PDF contains JavaScript. It is shown in the browser\'s own PDF viewer, which does not give PDF scripts access to this page.' }));
    } else if (link.kind === 'image') {
      box.append(el('img', { class: 'doc-image', src: link.url, alt: d.name }));
    } else {
      const res = await fetch(link.url, { credentials: 'same-origin' });
      const text = await res.text();
      box.append(el('pre', { class: 'json', text: text.slice(0, 500000) }));
    }
    card.scrollIntoView({ block: 'start' });  // instant: the PDF viewer is its own frame
  } catch (e) { box.append(el('p', { class: 'empty', text: `Cannot preview: ${e.message}` })); }
}

async function downloadDoc(d) {
  try {
    const res = await api(`/api/docs/download?path=${encodeURIComponent(d.path)}`, { raw: true });
    const url = URL.createObjectURL(await res.blob());
    const a = el('a', { href: url, download: d.name });
    document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 5000);
  } catch (e) { toast(`Download failed: ${e.message}`, 'error'); }
}

async function deleteDoc(path, isFolder) {
  const what = isFolder ? `the folder "${path}" and everything in it` : `"${path}"`;
  if (!window.confirm(`Delete ${what}? This cannot be undone.`)) return;
  try {
    const out = await api(`/api/docs?path=${encodeURIComponent(path)}`, { method: 'DELETE' });
    toast(`Deleted ${out.removed} file(s)`, 'ok');
    if (isFolder) docs.folder = path.split('/').slice(0, -1).join('/');
    $('#doc-preview-card').hidden = true;
    loadDocuments();
  } catch (e) { toast(e.message, 'error'); }
}

// Uploads: one request per file, three at a time, with progress (XHR reports upload progress).
function queueUploads(items) {
  const base = docs.folder ? `${docs.folder}/` : '';
  for (const { file, path } of items) docs.queue.push({ file, path: base + path, state: 'waiting', pct: 0, msg: '' });
  renderQueue(); pumpQueue();
}

function pumpQueue() {
  while (docs.active < 3) {
    const job = docs.queue.find((j) => j.state === 'waiting');
    if (!job) break;
    docs.active++; job.state = 'uploading';
    uploadOne(job).finally(() => { docs.active--; renderQueue(); pumpQueue(); maybeDone(); });
  }
}

function uploadOne(job) {
  return new Promise((resolve) => {
    const send = (attempt) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', '/api/docs/upload');
      if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`);
      xhr.upload.onprogress = (e) => { if (e.lengthComputable) { job.pct = Math.round((100 * e.loaded) / e.total); renderQueue(); } };
      xhr.onload = () => {
        if (xhr.status === 401 && attempt === 0) {
          const entered = window.prompt('This Niyamic-ai server needs its access token (NIYAMIC_AI_GUI_TOKEN):');
          if (entered) { token = entered.trim(); try { sessionStorage.setItem('niyamic-ai-token', token); } catch { /* ignore */ } send(1); return; }
        }
        let data = null; try { data = JSON.parse(xhr.responseText); } catch { /* ignore */ }
        if (xhr.status === 200) {
          job.state = 'done'; job.pct = 100;
          job.msg = data && data.category === 'pdf' ? `${data.pages ?? '?'} page${data.pages === 1 ? '' : 's'} · ${({ text: 'text', scanned: 'scanned, no text', encrypted: 'password protected', unreadable: 'damaged' })[data.kind] || data.kind}` : 'stored';
        } else { job.state = 'failed'; job.msg = (data && data.error) || `HTTP ${xhr.status}`; }
        resolve();
      };
      xhr.onerror = () => { job.state = 'failed'; job.msg = 'network error'; resolve(); };
      const form = new FormData();
      form.append('path', job.path); form.append('file', job.file, job.file.name);
      xhr.send(form);
    };
    send(0);
  });
}

function renderQueue() {
  const box = clear($('#doc-queue'));
  if (!docs.queue.length) return;
  const done = docs.queue.filter((j) => j.state === 'done').length;
  const failed = docs.queue.filter((j) => j.state === 'failed').length;
  box.append(el('p', { class: 'small', text: `${done} of ${docs.queue.length} uploaded${failed ? `, ${failed} refused` : ''}` }));
  const shown = [...docs.queue.filter((j) => j.state !== 'done'), ...docs.queue.filter((j) => j.state === 'done').slice(-20)];
  for (const j of shown.slice(0, 60)) {
    const bar = el('div', { class: 'progress' }, el('div'));
    bar.firstChild.style.width = `${j.pct}%`;
    box.append(el('div', { class: 'doc-queue-row' }, el('span', { text: j.path }), bar,
      el('span', { class: j.state === 'failed' ? 'status fail' : 'small muted', text: j.state === 'failed' ? `refused: ${j.msg}` : (j.msg || j.state) })));
  }
}

function maybeDone() {
  if (docs.active === 0 && !docs.queue.some((j) => j.state === 'waiting')) {
    const failed = docs.queue.filter((j) => j.state === 'failed').length;
    toast(failed ? `Upload finished: ${failed} file(s) refused` : 'Upload finished', failed ? 'error' : 'ok');
    loadDocuments();
  }
}

async function readEntries(entry, prefix, out) {
  if (entry.isFile) {
    await new Promise((resolve) => entry.file((f) => { out.push({ file: f, path: prefix + f.name }); resolve(); }, resolve));
  } else if (entry.isDirectory) {
    const reader = entry.createReader();
    for (;;) {
      const batch = await new Promise((resolve) => reader.readEntries(resolve, () => resolve([])));
      if (!batch.length) break;
      for (const child of batch) await readEntries(child, `${prefix}${entry.name}/`, out);
    }
  }
}

function setupDocuments() {
  $('#doc-pick-files').addEventListener('click', () => $('#doc-files').click());
  $('#doc-pick-folder').addEventListener('click', () => $('#doc-folder').click());
  $('#doc-files').addEventListener('change', (e) => { queueUploads([...e.target.files].map((f) => ({ file: f, path: f.name }))); e.target.value = ''; });
  $('#doc-folder').addEventListener('change', (e) => { queueUploads([...e.target.files].map((f) => ({ file: f, path: f.webkitRelativePath || f.name }))); e.target.value = ''; });
  const drop = $('#doc-drop');
  drop.addEventListener('click', () => $('#doc-files').click());
  drop.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); $('#doc-files').click(); } });
  drop.addEventListener('dragover', (e) => { e.preventDefault(); drop.classList.add('over'); });
  drop.addEventListener('dragleave', () => drop.classList.remove('over'));
  drop.addEventListener('drop', async (e) => {
    e.preventDefault(); drop.classList.remove('over');
    const out = [];
    const entries = [...e.dataTransfer.items].map((i) => (i.webkitGetAsEntry ? i.webkitGetAsEntry() : null));
    if (entries.some(Boolean)) { for (const entry of entries) if (entry) await readEntries(entry, '', out); } else {
      for (const f of e.dataTransfer.files) out.push({ file: f, path: f.name });
    }
    queueUploads(out);
  });
  $('#doc-preview-close').addEventListener('click', () => { $('#doc-preview-card').hidden = true; clear($('#doc-preview')); });
  let timer = null;
  $('#doc-search').addEventListener('input', (e) => {
    clearTimeout(timer);
    const q = e.target.value.trim();
    timer = setTimeout(async () => {
      if (!q) { renderDocFolder(); return; }
      try {
        const hits = await api(`/api/docs/search?q=${encodeURIComponent(q)}`);
        clear($('#doc-crumbs')).append(el('span', { class: 'muted', text: `${hits.length} result(s) for "${q}"` }));
        renderDocRows(hits, { empty: 'No document matches.', showPath: true });
      } catch (err) { toast(err.message, 'error'); }
    }, 250);
  });
}

// --- theme ------------------------------------------------------------------------------

function setupTheme() {
  const order = ['system', 'dark', 'light'];
  let mode = 'system';
  try { mode = localStorage.getItem('niyamic-ai-theme') || 'system'; } catch { /* ignore */ }
  const apply = () => {
    if (mode === 'system') document.documentElement.removeAttribute('data-theme');
    else document.documentElement.setAttribute('data-theme', mode);
    $('#theme-toggle').textContent = `Theme: ${mode}`;
  };
  $('#theme-toggle').addEventListener('click', () => {
    mode = order[(order.indexOf(mode) + 1) % order.length];
    try { localStorage.setItem('niyamic-ai-theme', mode); } catch { /* ignore */ }
    apply();
  });
  apply();
}

// --- start ------------------------------------------------------------------------------

document.addEventListener('DOMContentLoaded', () => {
  for (const b of document.querySelectorAll('nav.tabs button')) b.addEventListener('click', () => go(b.dataset.view));
  $('#back-to-reports').addEventListener('click', () => go('reports'));
  setupTheme(); setupUpload(); setupRun(); setupDocuments();
  window.addEventListener('hashchange', route);
  route();
});

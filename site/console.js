// Incident console: draws the CI-captured timeline, keeps the cursor, logs and readout in step,
// and runs the "diagnose it" mode. No dependencies; type-checked with tsc --checkJs --strict.

/**
 * @typedef {{name: string, start_s: number, end_s: number}} Phase
 * @typedef {{t: number, kind: string, detail: string}} LabEvent
 * @typedef {{t: number, src: string, level: string, text: string, phase: string, plugin?: string|null}} LogLine
 * @typedef {{
 *   t0_ms: number, end_s: number, phases: Phase[], events: LabEvent[], kinds: string[], uris: string[],
 *   requests: {t: number[], ms: number[], status: number[], kind: number[], uri: number[], phase: number[],
 *              php_wait_ms: (number|null)[], php_ms: (number|null)[], mem_kb: (number|null)[]},
 *   fpm: {t: number[], active: (number|null)[], idle: (number|null)[], queue: (number|null)[], total: (number|null)[]},
 *   db: {t: number[], lock_waits: (number|null)[], queries: (number|null)[], oldest_trx_s: (number|null)[]},
 *   logs: LogLine[], logs_omitted: number
 * }} Timeline
 */

const SVG = 'http://www.w3.org/2000/svg';
const NGINX_TIMEOUT_MS = 10000; // fastcgi_read_timeout in the lab's nginx template

/** @param {string} id */
function byId(id) {
  const el = document.getElementById(id);
  if (!el) throw new Error(`missing #${id}`);
  return el;
}

/**
 * @param {string} tag
 * @param {Record<string, string|number>} attrs
 * @param {Element} [parent]
 */
function svg(tag, attrs, parent) {
  const el = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, String(v));
  if (parent) parent.appendChild(el);
  return el;
}

/** @param {number} n */
const int = (n) => Math.round(n).toLocaleString('en-US');

/** @param {number[]} values @param {number} x */
function nearestIndex(values, x) {
  let best = -1;
  let bestD = Infinity;
  for (let i = 0; i < values.length; i++) {
    const d = Math.abs(values[i] - x);
    if (d < bestD) { bestD = d; best = i; }
  }
  return best;
}

/** @param {(number|null)[]} values */
const maxOf = (values) => values.reduce((/** @type {number} */ m, v) => (v != null && v > m ? v : m), 0);

// ------------------------------------------------------------------ tabs (WAI-ARIA tabs pattern)
function initTabs() {
  const list = document.getElementById('tabs');
  if (!list) return;
  const tabs = /** @type {HTMLButtonElement[]} */ (Array.from(list.querySelectorAll('[role="tab"]')));
  /** @param {HTMLButtonElement} tab @param {boolean} focus */
  function select(tab, focus) {
    for (const t of tabs) {
      const on = t === tab;
      t.setAttribute('aria-selected', String(on));
      t.tabIndex = on ? 0 : -1;
      const panel = byId(/** @type {string} */ (t.getAttribute('aria-controls')));
      panel.hidden = !on;
    }
    if (focus) tab.focus();
    history.replaceState(null, '', `#${tab.id.replace('tab-', '')}`);
    document.dispatchEvent(new CustomEvent('tabchange', { detail: tab.id }));
  }
  tabs.forEach((tab, i) => {
    tab.addEventListener('click', () => select(tab, false));
    tab.addEventListener('keydown', (e) => {
      const keys = { ArrowRight: i + 1, ArrowLeft: i - 1, Home: 0, End: tabs.length - 1 };
      if (!(e.key in keys)) return;
      e.preventDefault();
      const next = (keys[/** @type {keyof typeof keys} */ (e.key)] + tabs.length) % tabs.length;
      select(tabs[next], true);
    });
  });
  const fromHash = tabs.find((t) => `#${t.id.replace('tab-', '')}` === location.hash);
  select(fromHash || tabs[0], false);
}

// ------------------------------------------------------------------ diagnose mode
function initDiagnose() {
  const buttons = /** @type {HTMLButtonElement[]} */ (Array.from(document.querySelectorAll('[data-check]')));
  if (!buttons.length) return;
  const outputs = /** @type {HTMLElement[]} */ (Array.from(document.querySelectorAll('#outputs .output')));
  const empty = byId('diag-empty');
  const path = byId('path');
  /** @type {string[]} */
  const seen = [];
  outputs.forEach((o) => { o.hidden = true; });
  empty.hidden = false;

  for (const b of buttons) {
    b.addEventListener('click', () => {
      const id = /** @type {string} */ (b.dataset.check);
      for (const other of buttons) other.setAttribute('aria-pressed', String(other === b));
      for (const o of outputs) o.hidden = o.id !== `out-${id}`;
      empty.hidden = true;
      if (!seen.includes(id)) {
        seen.push(id);
        const seenTag = b.querySelector('.seen');
        if (seenTag instanceof HTMLElement) seenTag.hidden = false;
        const li = document.createElement('li');
        li.textContent = b.querySelector('span')?.firstChild?.textContent || id;
        path.appendChild(li);
        path.hidden = false;
      }
      if (window.matchMedia('(max-width: 960px)').matches) {
        byId(`out-${id}`).scrollIntoView({ block: 'start' });
      }
    });
  }

  const form = /** @type {HTMLFormElement} */ (byId('answer'));
  const result = byId('result');
  const key = JSON.parse(byId('answer-key').textContent || '{}');
  const explain = /** @type {HTMLTemplateElement} */ (byId('explain'));
  form.addEventListener('submit', (e) => {
    e.preventDefault();
    const choice = /** @type {HTMLInputElement|null} */ (form.querySelector('input[name="cause"]:checked'));
    result.replaceChildren();
    const box = document.createElement('div');
    if (!choice) {
      box.className = 'result result-wrong';
      box.textContent = 'Pick one of the causes above first.';
      result.appendChild(box);
      return;
    }
    const right = choice.value === key.answer;
    box.className = `result ${right ? 'result-right' : 'result-wrong'}`;
    const h = document.createElement('h3');
    h.textContent = right
      ? `Right, after ${seen.length} check${seen.length === 1 ? '' : 's'}.`
      : 'Not this one. The evidence points elsewhere:';
    const p = document.createElement('p');
    p.append(explain.content.cloneNode(true));
    box.append(h, p);
    result.appendChild(box);
  });
}

// ------------------------------------------------------------------ timeline
/** @param {Timeline} data */
function initConsole(data) {
  const chartBox = byId('chart');
  const cursor = /** @type {HTMLInputElement} */ (byId('cursor'));
  const cursorOut = byId('cursor-out');
  const logsList = byId('logs');
  const logsNote = byId('logs-note');
  let cursorT = 0;
  /** @type {SVGElement|null} */
  let cursorLayer = null;
  /** @type {(t: number) => number} */
  let xOf = (t) => t;
  /** @type {(px: number) => number} */
  let tOf = (px) => px;
  let geom = { top: 0, bottom: 0 };

  // ---- logs list (built once; filters hide rows)
  logsList.replaceChildren();
  /** @type {HTMLLIElement[]} */
  const logRows = data.logs.map((line) => {
    const li = document.createElement('li');
    li.className = `level-${line.level}`;
    li.dataset.src = line.src;
    li.dataset.t = String(line.t);
    const b = document.createElement('button');
    b.type = 'button';
    const t = document.createElement('span');
    t.className = 't';
    t.textContent = `t=${line.t.toFixed(1)}`;
    const src = document.createElement('span');
    src.className = 'src';
    src.textContent = line.plugin ? `${line.src} (${line.plugin})` : line.src;
    const text = document.createElement('span');
    text.className = 'text';
    text.textContent = line.text;
    b.append(t, src, text);
    b.addEventListener('click', () => setCursor(line.t, false));
    li.appendChild(b);
    logsList.appendChild(li);
    return li;
  });
  if (!logRows.length) {
    const li = document.createElement('li');
    li.className = 'logs-empty';
    li.textContent = 'No lines in the nginx error log, PHP-FPM log or slowlog during this run.';
    logsList.appendChild(li);
  }
  logsNote.textContent = data.logs_omitted
    ? `${int(data.logs.length)} lines shown, ${int(data.logs_omitted)} more evenly thinned out; the full logs are under Evidence files.`
    : `${int(data.logs.length)} lines: every line these three logs wrote during the run.`;
  const filters = /** @type {HTMLInputElement[]} */ (Array.from(document.querySelectorAll('#log-filters input')));
  for (const f of filters) {
    f.addEventListener('change', () => {
      const on = new Set(filters.filter((x) => x.checked).map((x) => x.value));
      for (const li of logRows) li.hidden = !on.has(li.dataset.src || '');
    });
  }

  // ---- chart
  function draw() {
    const W = Math.max(320, chartBox.clientWidth);
    const narrow = W < 560;
    const L = narrow ? 64 : 112;
    const R = 10;
    const lanes = [
      { id: 'req', label: 'Requests', sub: 'response time, log', h: narrow ? 120 : 150 },
      { id: 'fpm', label: 'PHP-FPM', sub: 'busy, queued', h: narrow ? 64 : 76 },
      { id: 'db', label: 'InnoDB', sub: 'lock waits, queries', h: narrow ? 48 : 56 },
      { id: 'mem', label: 'PHP memory', sub: 'peak per request', h: narrow ? 56 : 66 },
    ];
    const top = 30;
    const gap = 10;
    let y = top;
    /** @type {Record<string, {y: number, h: number}>} */
    const box = {};
    for (const lane of lanes) { box[lane.id] = { y, h: lane.h }; y += lane.h + gap; }
    const H = y - gap + 24;
    geom = { top: top - 6, bottom: y - gap };
    xOf = (t) => L + (t / data.end_s) * (W - L - R);
    tOf = (px) => Math.min(data.end_s, Math.max(0, ((px - L) / (W - L - R)) * data.end_s));

    const root = svg('svg', { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: 'img',
      'aria-label': `Timeline of ${data.end_s.toFixed(0)} seconds: requests, PHP-FPM workers, InnoDB lock waits and PHP memory` });

    // phase bands and labels
    for (const p of data.phases) {
      if (p.name !== 'baseline') {
        svg('rect', { class: `band-${p.name}`, x: xOf(p.start_s), y: top - 6, width: xOf(p.end_s) - xOf(p.start_s), height: y - gap - top + 6 }, root);
      }
      const label = svg('text', { class: `band-label ${p.name}`, x: xOf(p.start_s) + 4, y: 12 }, root);
      label.textContent = p.name === 'verify' ? 'after the fix' : p.name;
    }

    // calibrated grid: minor every 1 s (or 5 s when crowded), major every 5 s (or 10 s)
    const pxPerS = (W - L - R) / data.end_s;
    const minor = pxPerS >= 6 ? 1 : 5;
    const major = pxPerS >= 6 ? 5 : 10;
    for (const lane of lanes) {
      const b = box[lane.id];
      for (let t = 0; t <= data.end_s; t += minor) {
        const isMajor = Math.abs(t % major) < 1e-9;
        svg('line', { class: isMajor ? 'grid-major' : 'grid-minor', x1: xOf(t), x2: xOf(t), y1: b.y, y2: b.y + b.h }, root);
      }
      for (let k = 0; k <= 4; k++) {
        const gy = b.y + (b.h * k) / 4;
        svg('line', { class: k === 0 || k === 4 ? 'grid-major' : 'grid-minor', x1: L, x2: W - R, y1: gy, y2: gy }, root);
      }
      const lt = svg('text', { class: 'lane-label', x: 0, y: b.y + 12 }, root);
      lt.textContent = lane.label;
      if (!narrow) {
        const st = svg('text', { class: 'lane-sub', x: 0, y: b.y + 27 }, root);
        st.textContent = lane.sub;
      }
    }
    for (let t = 0; t <= data.end_s; t += major) {
      const tt = svg('text', { class: 'axis-t', x: xOf(t), y: H - 6, 'text-anchor': 'middle' }, root);
      tt.textContent = `${t}s`;
    }

    // lane 1: every request as its own mark
    {
      const b = box.req;
      const lo = Math.log10(5);
      const hi = Math.log10(30000);
      /** @param {number} ms */
      const yOf = (ms) => b.y + b.h - ((Math.log10(Math.max(5, Math.min(30000, ms))) - lo) / (hi - lo)) * b.h;
      for (const [ms, lab] of [[10, '10ms'], [100, '100ms'], [1000, '1s'], [10000, '10s']]) {
        const tl = svg('text', { x: L - 4, y: yOf(/** @type {number} */ (ms)) + 4, 'text-anchor': 'end' }, root);
        tl.textContent = String(lab);
      }
      svg('line', { class: 'timeout', x1: L, x2: W - R, y1: yOf(NGINX_TIMEOUT_MS), y2: yOf(NGINX_TIMEOUT_MS) }, root);
      const r = data.requests;
      const ok = svg('g', { 'aria-hidden': 'true' }, root);
      const bad = svg('g', { 'aria-hidden': 'true' }, root);
      for (let i = 0; i < r.t.length; i++) {
        const fail = r.status[i] >= 500;
        svg('circle', { class: fail ? 'req-fail' : 'req-ok', cx: xOf(r.t[i]), cy: yOf(r.ms[i]), r: fail ? 2.8 : 2.4 }, fail ? bad : ok);
      }
    }

    // lane 2: busy workers (line, left scale) and listen queue (area, own scale)
    {
      const b = box.fpm;
      const f = data.fpm;
      const maxWorkers = Math.max(1, maxOf(f.total), maxOf(f.active));
      const maxQueue = Math.max(1, maxOf(f.queue));
      /** @param {number} v @param {number} m */
      const yv = (v, m) => b.y + b.h - (v / m) * (b.h - 4);
      let area = '';
      let line = '';
      let open = false;
      for (let i = 0; i < f.t.length; i++) {
        const a = f.active[i];
        if (a == null) { open = false; continue; }
        line += `${open ? 'L' : 'M'}${xOf(f.t[i]).toFixed(1)},${yv(a, maxWorkers).toFixed(1)}`;
        open = true;
      }
      const qPts = f.t.map((t, i) => [xOf(t), yv(f.queue[i] ?? 0, maxQueue)]);
      if (qPts.length) {
        area = `M${qPts[0][0].toFixed(1)},${b.y + b.h}` + qPts.map(([px, py]) => `L${px.toFixed(1)},${py.toFixed(1)}`).join('') +
          `L${qPts[qPts.length - 1][0].toFixed(1)},${b.y + b.h}Z`;
        svg('path', { class: 'area-queue', d: area }, root);
      }
      if (line) svg('path', { class: 'trace', d: line }, root);
      const t1 = svg('text', { x: L - 4, y: b.y + 10, 'text-anchor': 'end' }, root);
      t1.textContent = `${maxWorkers} w`;
      const t2 = svg('text', { x: W - R - 2, y: b.y + 12, 'text-anchor': 'end' }, root);
      t2.textContent = maxOf(f.queue) ? `queue max ${int(maxOf(f.queue))}` : 'queue 0';
    }

    // lane 3: InnoDB lock waits (area) and running queries (dashed)
    {
      const b = box.db;
      const d = data.db;
      const m = Math.max(1, maxOf(d.lock_waits), maxOf(d.queries));
      /** @param {number} v */
      const yv = (v) => b.y + b.h - (v / m) * (b.h - 4);
      if (d.t.length) {
        const pts = d.t.map((t, i) => [xOf(t), yv(d.lock_waits[i] ?? 0)]);
        svg('path', { class: 'area-lock', d: `M${pts[0][0]},${b.y + b.h}` + pts.map(([px, py]) => `L${px.toFixed(1)},${py.toFixed(1)}`).join('') + `L${pts[pts.length - 1][0]},${b.y + b.h}Z` }, root);
        svg('path', { class: 'trace-2', d: d.t.map((t, i) => `${i ? 'L' : 'M'}${xOf(t).toFixed(1)},${yv(d.queries[i] ?? 0).toFixed(1)}`).join('') }, root);
      }
      const t1 = svg('text', { x: L - 4, y: b.y + 10, 'text-anchor': 'end' }, root);
      t1.textContent = String(m);
      if (!maxOf(d.lock_waits)) {
        const e = svg('text', { class: 'empty', x: W - R - 2, y: b.y + b.h - 6, 'text-anchor': 'end' }, root);
        e.textContent = 'no lock waits in this run';
      }
    }

    // lane 4: PHP peak memory per request (from the FPM access log, joined by request id)
    {
      const b = box.mem;
      const r = data.requests;
      const m = Math.max(1024, maxOf(r.mem_kb));
      for (let i = 0; i < r.t.length; i++) {
        const kb = r.mem_kb[i];
        if (kb == null) continue;
        svg('circle', { class: r.status[i] >= 500 ? 'req-fail' : 'req-ok', cx: xOf(r.t[i]), cy: b.y + b.h - (kb / m) * (b.h - 4), r: 2.2 }, root);
      }
      const t1 = svg('text', { x: L - 4, y: b.y + 10, 'text-anchor': 'end' }, root);
      t1.textContent = `${(m / 1024).toFixed(0)} MB`;
    }

    // numbered events
    data.events.forEach((e, i) => {
      const x = xOf(e.t);
      svg('line', { class: 'event-line', x1: x, x2: x, y1: 20, y2: y - gap }, root);
      svg('circle', { class: 'event-tag', cx: x, cy: 22, r: 8 }, root);
      const nt = svg('text', { class: 'event-num', x, y: 26, 'text-anchor': 'middle' }, root);
      nt.textContent = String(i + 1);
    });

    cursorLayer = svg('g', { 'aria-hidden': 'true' }, root);
    root.addEventListener('pointerdown', (ev) => {
      const pt = root.getBoundingClientRect();
      setCursor(tOf(((ev.clientX - pt.left) / pt.width) * W), true);
    });
    chartBox.replaceChildren(root);
    drawCursor();
  }

  function drawCursor() {
    if (!cursorLayer) return;
    cursorLayer.replaceChildren();
    const x = xOf(cursorT);
    svg('line', { class: 'cursor', x1: x, x2: x, y1: geom.top, y2: geom.bottom }, cursorLayer);
  }

  /** @param {number} t */
  function phaseAt(t) {
    const p = data.phases.find((ph) => t >= ph.start_s && t <= ph.end_s);
    if (p) return p.name === 'verify' ? 'after the fix' : p.name;
    const last = [...data.events].reverse().find((e) => e.t <= t);
    return last ? `between phases (after: ${last.kind})` : 'setup';
  }

  /** @param {number} t @param {boolean} scrollLogs */
  function setCursor(t, scrollLogs) {
    cursorT = Math.round(t * 2) / 2;
    cursor.value = String(cursorT);
    const text = `t=${cursorT.toFixed(1)} s`;
    cursorOut.textContent = text;
    cursor.setAttribute('aria-valuetext', `${text}, ${phaseAt(cursorT)}`);
    drawCursor();

    const r = data.requests;
    /** @type {Record<string, number>} */
    const counts = {};
    let total = 0;
    for (let i = 0; i < r.t.length; i++) {
      if (Math.abs(r.t[i] - cursorT) <= 1) { counts[r.status[i]] = (counts[r.status[i]] || 0) + 1; total++; }
    }
    byId('ro-req').textContent = total
      ? `${total}: ${Object.entries(counts).map(([s, c]) => `${s} x${c}`).join(', ')}`
      : 'none';
    const fi = nearestIndex(data.fpm.t, cursorT);
    const fa = fi >= 0 ? data.fpm.active[fi] : null;
    byId('ro-fpm').textContent = fa == null ? 'no status sample' : `${fa} busy / ${data.fpm.queue[fi] ?? 0} queued`;
    const di = nearestIndex(data.db.t, cursorT);
    byId('ro-db').textContent = di >= 0 ? `${data.db.lock_waits[di] ?? 0} / ${data.db.queries[di] ?? 0}` : 'no sample';
    byId('ro-phase').textContent = phaseAt(cursorT);

    let first = /** @type {HTMLLIElement|null} */ (null);
    for (const li of logRows) {
      const near = Math.abs(Number(li.dataset.t) - cursorT) <= 1;
      li.classList.toggle('near', near);
      if (near && !first && !li.hidden) first = li;
    }
    if (scrollLogs && !byId('p-logs').hidden) {
      const target = first || logRows.find((li) => Number(li.dataset.t) >= cursorT && !li.hidden);
      if (target) logsList.scrollTop = target.offsetTop - logsList.offsetTop;
    }
  }

  cursor.disabled = false;
  cursor.max = String(data.end_s);
  cursor.addEventListener('input', () => setCursor(Number(cursor.value), true));
  for (const b of /** @type {HTMLButtonElement[]} */ (Array.from(document.querySelectorAll('.events button')))) {
    b.addEventListener('click', () => setCursor(Number(b.dataset.t), true));
  }
  document.addEventListener('tabchange', () => setCursor(cursorT, true));

  draw();
  let raf = 0;
  new ResizeObserver(() => { cancelAnimationFrame(raf); raf = requestAnimationFrame(draw); }).observe(chartBox);
  const incident = data.phases.find((p) => p.name === 'incident');
  setCursor(incident ? incident.start_s + (incident.end_s - incident.start_s) / 2 : 0, false);
}

async function main() {
  initTabs();
  initDiagnose();
  const chartBox = document.getElementById('chart');
  if (!chartBox) return;
  const state = byId('chart-state');
  try {
    const res = await fetch(chartBox.dataset.src || 'data.json');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    initConsole(/** @type {Timeline} */ (await res.json()));
  } catch (err) {
    state.textContent = `The timeline could not load (${err instanceof Error ? err.message : String(err)}). ` +
      'The Numbers tab and the evidence files carry the same data.';
  }
}

main();

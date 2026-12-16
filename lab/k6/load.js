// Open-model load for every scenario: a constant arrival rate that keeps arriving when the
// site slows down, like real visitors. The request mix is deterministic (round-robin by
// weight), so two runs of the same phase send the same sequence of paths.
//
// Env: PHASE, RATE (req/s), DURATION (e.g. 30s), MIX (JSON [{"path","kind","weight"}]), BASE_URL,
// SITE_HOST (the Host header WordPress expects; without it WordPress answers every request with a
// canonical 301 to its own URL before any plugin runs).
import http from 'k6/http';
import exec from 'k6/execution';

const PHASE = __ENV.PHASE || 'unknown';
const RATE = Number(__ENV.RATE || 5);
const DURATION = __ENV.DURATION || '30s';
const BASE_URL = __ENV.BASE_URL || 'http://nginx';
const SITE_HOST = __ENV.SITE_HOST || '';
const MIX = JSON.parse(__ENV.MIX || '[{"path":"/","kind":"home","weight":1}]');

const SLOTS = [];
for (const m of MIX) for (let i = 0; i < m.weight; i++) SLOTS.push(m);

export const options = {
  discardResponseBodies: true,
  summaryTrendStats: ['min', 'med', 'avg', 'p(90)', 'p(95)', 'p(99)', 'max'],
  scenarios: {
    load: {
      executor: 'constant-arrival-rate',
      rate: RATE,
      timeUnit: '1s',
      duration: DURATION,
      preAllocatedVUs: Math.min(50, RATE * 4),
      maxVUs: 400,
    },
  },
};

export default function () {
  const slot = SLOTS[exec.scenario.iterationInTest % SLOTS.length];
  http.get(BASE_URL + slot.path, {
    headers: Object.assign({ 'X-Lab-Phase': PHASE, 'X-Lab-Kind': slot.kind }, SITE_HOST ? { Host: SITE_HOST } : {}),
    redirects: 0, // a redirect is a finding, not something to follow
    tags: { kind: slot.kind },
    timeout: '30s',
  });
}

export function handleSummary(data) {
  const m = data.metrics;
  const line = `k6 ${PHASE}: ${m.http_reqs ? m.http_reqs.values.count : 0} requests, ` +
    `p95 ${m.http_req_duration ? m.http_req_duration.values['p(95)'].toFixed(0) : '?'} ms, ` +
    `failed ${m.http_req_failed ? (m.http_req_failed.values.rate * 100).toFixed(1) : '?'}%\n`;
  return { [`/out/k6-${PHASE}.json`]: JSON.stringify(data, null, 1), stdout: line };
}

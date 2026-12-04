/*
 * LexAmplify load test (k6) — measures the real concurrency ceiling per box.
 *
 * ⚠️  RUN AGAINST A DEDICATED OR STAGING INSTANCE — NEVER the shared prod box.
 *     This drives real traffic (logins, reads) and WILL contend for CPU, DB
 *     connections and the shared Supabase pooler. Pointing it at
 *     app.lexamplify.com would hamper the live app and the other tenants on
 *     that EC2 box. Stand up a separate instance, point BASE_URL at it, and
 *     measure there (SCALE_READINESS.md step 7).
 *
 * Install k6:  https://k6.io/docs/get-started/installation/
 *
 * Run (health-only, safe smoke):
 *     k6 run -e BASE_URL=https://staging.example.com deploy/aws/loadtest/loadtest.js
 *
 * Run (authenticated browse — needs a seeded test user on that instance):
 *     k6 run \
 *       -e BASE_URL=https://staging.example.com \
 *       -e TEST_EMAIL=loadtest@example.com -e TEST_PASSWORD=... \
 *       -e VUS=200 -e DURATION=3m \
 *       deploy/aws/loadtest/loadtest.js
 *
 * Read the summary: look at http_req_duration p95 and http_req_failed. The VU
 * level where p95 crosses ~1s or errors climb is this box's practical ceiling;
 * divide 10,000 by that to size the fleet behind the load balancer.
 *
 * ── Concurrent-SSE proof (the 25+ concurrent target) ────────────────────────
 * The true near-term ceiling is NOT request throughput — it is the number of
 * open Server-Sent-Event streams. The notification bell holds one SSE stream
 * per signed-in user; on the sync gthread worker (6 threads) each stream PINS
 * one thread for its whole life, so ~6 users with the app open wedges the box
 * (SCALE_READINESS §1 blocker #1; GEVENT_ROLLOUT §1). The `streams` scenario
 * opens STREAMS concurrent SSE connections and HOLDS them while `health` keeps
 * pinging. Pass = health stays green (p95<1s, <2% fail) with 25+ streams held.
 *
 *     # Prove 25+ concurrent streams survive (point at a gevent-worker box):
 *     k6 run \
 *       -e BASE_URL=https://staging.example.com \
 *       -e TEST_EMAIL=loadtest@example.com -e TEST_PASSWORD=... \
 *       -e STREAMS=30 -e HOLD=40 -e DURATION=1m \
 *       deploy/aws/loadtest/loadtest.js
 *
 * Run the SAME command against a gthread box first: with STREAMS=30 and only 6
 * threads, health pings start timing out — that is the ceiling the gevent flip
 * removes. (Set STREAMS=0 to skip the SSE scenario entirely.)
 */
import http from 'k6/http';
import { check, sleep, group } from 'k6';
import { Rate, Trend, Counter } from 'k6/metrics';

const BASE = (__ENV.BASE_URL || 'http://localhost:8000').replace(/\/$/, '');
const EMAIL = __ENV.TEST_EMAIL || '';
const PASSWORD = __ENV.TEST_PASSWORD || '';
const VUS = parseInt(__ENV.VUS || '50', 10);
const DURATION = __ENV.DURATION || '1m';
// Concurrent-SSE proof knobs.
const STREAMS = parseInt(__ENV.STREAMS || '0', 10);          // concurrent held-open SSE streams (0 = skip)
const HOLD = parseInt(__ENV.HOLD || '30', 10);               // seconds to hold each stream open
const SSE_PATH = __ENV.SSE_PATH || '/api/collab/stream/notifications';

// Guard: refuse to point at the known shared prod host unless explicitly forced.
if (BASE.includes('app.lexamplify.com') && __ENV.I_UNDERSTAND_THIS_IS_PROD !== 'yes') {
  throw new Error(
    'Refusing to load-test the shared prod box (app.lexamplify.com). Point BASE_URL ' +
    'at a dedicated/staging instance. To override (do NOT), set I_UNDERSTAND_THIS_IS_PROD=yes.'
  );
}

const errorRate = new Rate('app_errors');
const readTrend = new Trend('authed_read_ms', true);
const streamsHeld = new Counter('sse_streams_held');     // how many SSE opens completed their full hold
const healthUnderLoad = new Trend('health_ms_under_load', true);

const scenarios = {
  health: {
    executor: 'constant-vus',
    vus: Math.max(5, Math.floor(VUS * 0.2)),
    duration: DURATION,
    exec: 'health',
  },
  browse: {
    executor: 'ramping-vus',
    startVUs: 0,
    stages: [
      { duration: '20s', target: VUS },
      { duration: DURATION, target: VUS },
      { duration: '15s', target: 0 },
    ],
    exec: 'browse',
    gracefulRampDown: '10s',
  },
};

// The concurrent-SSE proof: STREAMS long-lived VUs, each holding one SSE
// connection open for HOLD seconds, for the whole test. Only runs when
// STREAMS>0 AND credentials are present (the stream requires auth).
if (STREAMS > 0 && EMAIL && PASSWORD) {
  scenarios.streams = {
    executor: 'constant-vus',
    vus: STREAMS,
    duration: DURATION,
    exec: 'streams',
    gracefulStop: `${HOLD + 5}s`,
  };
}

export const options = {
  scenarios,
  thresholds: {
    http_req_failed: ['rate<0.02'],          // <2% failures
    // Health must stay fast EVEN WITH the SSE streams held open — this is the
    // real 25+ pass/fail signal. A gthread box wedges here; a gevent box holds.
    'health_ms_under_load': ['p(95)<1000'],
    app_errors: ['rate<0.02'],
  },
};

// Public health endpoint — no auth, cheapest possible probe.
export function health() {
  const r = http.get(`${BASE}/api/ping`, { tags: { name: 'ping' }, timeout: '10s' });
  check(r, { 'ping 200': (res) => res.status === 200 });
  errorRate.add(r.status >= 500 || r.status === 0);   // status 0 = timed out = wedged
  healthUnderLoad.add(r.timings.duration);
  sleep(1);
}

// Hold one SSE stream open for HOLD seconds, then reopen — mirrors a user who
// keeps the app open. Each held stream occupies one server worker-slot for its
// lifetime; STREAMS of them run at once. On gthread this starves the 6 threads
// and `health` wedges; on gevent the greenlets hold cheaply and health stays
// green. k6 has no EventSource, so we GET the SSE endpoint with a read timeout
// equal to the hold: the request occupies the server slot for that whole time,
// which is exactly the load we want to apply.
export function streams() {
  const jar = http.cookieJar();
  const login = http.post(`${BASE}/api/auth/login`,
    JSON.stringify({ email: EMAIL, password: PASSWORD }),
    { headers: { 'Content-Type': 'application/json' }, tags: { name: 'login' } });
  if (login.status !== 200) { errorRate.add(true); sleep(1); return; }

  // Hold the stream open. The server streams for the whole HOLD window; k6
  // returns when its own read timeout fires (status 0) or the server closes.
  const r = http.get(`${BASE}${SSE_PATH}`, {
    headers: { Accept: 'text/event-stream' },
    tags: { name: 'sse' },
    timeout: `${HOLD}s`,
  });
  // status 0 here is EXPECTED (we cut the long poll at the timeout); what we are
  // proving is that holding it did not wedge the health scenario.
  if (r.status === 200 || r.status === 0) streamsHeld.add(1);
  else errorRate.add(r.status >= 500);
}

// Authenticated read path — mirrors what the product hub actually loads.
// Skips itself (no-op) if no test credentials were provided, so the health
// scenario can still run as a safe smoke test on its own.
export function browse() {
  if (!EMAIL || !PASSWORD) { sleep(1); return; }

  const jar = http.cookieJar();
  group('login', () => {
    const r = http.post(`${BASE}/api/auth/login`,
      JSON.stringify({ email: EMAIL, password: PASSWORD }),
      { headers: { 'Content-Type': 'application/json' }, tags: { name: 'login' } });
    check(r, { 'login ok': (res) => res.status === 200 });
    errorRate.add(r.status >= 500);
  });

  // The hub's real fan-out of reads.
  const headers = { 'Content-Type': 'application/json' };
  const endpoints = [
    '/api/practice/cases?per_page=100&sort=next_hearing',
    '/api/drafts/sessions',
    '/api/matters',
    '/api/practice/notifications',
  ];
  for (const ep of endpoints) {
    const r = http.get(`${BASE}${ep}`, { headers, tags: { name: ep.split('?')[0] } });
    readTrend.add(r.timings.duration);
    check(r, { [`read ${ep} <500`]: (res) => res.status < 500 });
    errorRate.add(r.status >= 500);
  }
  sleep(Math.random() * 2 + 1);   // think-time 1–3s
}

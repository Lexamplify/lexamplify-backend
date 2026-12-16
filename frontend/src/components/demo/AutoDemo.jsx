// LexAmplify — in-app self-driving demo.
//
// Replays the founder walkthrough LIVE in the real browser (the same journey the
// Playwright recorder in /demo performs): a top caption bar, a moving cursor,
// smooth scrolling, real navigation, and live AI — it types the prompts, submits
// them, waits for the real streamed answers, and shows them.
//
// Gated to the demo account (VITE_DEMO_EMAILS, default founder.e2e.2026@gmail.com).
// Also force-startable for anyone with ?demo=1 in the URL (handy for testing).
// Auto-starts once per session for the demo account when it lands on /start.
// Stop any time with the Stop button or the Esc key.

import { useEffect, useRef, useState, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../../context/AuthContext.jsx';

const DEMO_EMAILS = (import.meta.env.VITE_DEMO_EMAILS || 'founder.e2e.2026@gmail.com')
  .split(',').map((s) => s.trim().toLowerCase()).filter(Boolean);
const DRAFT_ID = import.meta.env.VITE_DEMO_DRAFT_ID || '12';
const SESSION_KEY = 'lx:autodemo:ran';

const SAMPLE_CONTRACT = `MASTER SERVICES AGREEMENT
1. Term. This Agreement continues until terminated. Either party may terminate for convenience on 7 days notice.
2. Payment. Fees are due within 90 days of invoice. Late payments carry no interest.
3. Liability. The Service Provider's total liability shall not exceed INR 1,000. The Client indemnifies the Provider against all claims.
4. IP. All intellectual property created under this Agreement vests solely in the Service Provider.
5. Confidentiality. Obligations survive for 6 months after termination.
6. Governing Law. This Agreement is governed by the laws of Singapore; disputes resolved by arbitration in Singapore.`;

/* ------------------------------ cancellation ------------------------------ */
class Cancelled extends Error {}

/* ------------------------------ DOM overlay ------------------------------- */
function injectOverlay(onStop) {
  if (document.getElementById('lxdemo-style')) return;
  const st = document.createElement('style');
  st.id = 'lxdemo-style';
  st.textContent = `
    #lxdemo-cap{position:fixed;left:50%;top:22px;transform:translateX(-50%);z-index:2147483647;
      min-width:min(520px,92vw);max-width:1120px;padding:12px 26px;border-radius:13px;text-align:left;
      background:rgba(15,27,45,.94);box-shadow:0 12px 44px rgba(0,0,0,.4);
      border:1px solid rgba(255,255,255,.08);color:#fff;pointer-events:none;
      font-family:'Source Serif 4',Georgia,serif;opacity:0;transition:opacity .4s ease}
    #lxdemo-cap .step{font-family:'IBM Plex Sans',system-ui,sans-serif;font-size:11px;letter-spacing:2.5px;
      text-transform:uppercase;color:#34b233;font-weight:600;margin-bottom:3px}
    #lxdemo-cap .ttl{font-size:21px;font-weight:600;line-height:1.25}
    #lxdemo-cap .sub{font-family:'IBM Plex Sans',system-ui,sans-serif;font-size:13px;color:#aebccf;margin-top:2px}
    #lxdemo-cur{position:fixed;z-index:2147483646;width:22px;height:22px;border-radius:50%;
      background:rgba(52,178,51,.30);border:2px solid #34b233;pointer-events:none;left:60px;top:300px;
      transform:translate(-50%,-50%);box-shadow:0 0 0 5px rgba(52,178,51,.10);
      transition:left .55s cubic-bezier(.22,.61,.36,1),top .55s cubic-bezier(.22,.61,.36,1)}
    #lxdemo-stop{position:fixed;right:22px;top:22px;z-index:2147483647;pointer-events:auto;cursor:pointer;
      font-family:'IBM Plex Sans',system-ui,sans-serif;font-size:12.5px;font-weight:600;color:#fff;
      background:rgba(15,27,45,.94);border:1px solid rgba(255,255,255,.14);border-radius:10px;
      padding:9px 14px;box-shadow:0 8px 28px rgba(0,0,0,.35)}
    #lxdemo-stop:hover{background:rgba(214,70,95,.95);border-color:transparent}
  `;
  document.head.appendChild(st);
  const cap = document.createElement('div');
  cap.id = 'lxdemo-cap';
  cap.innerHTML = '<div class="step"></div><div class="ttl"></div><div class="sub"></div>';
  document.body.appendChild(cap);
  const cur = document.createElement('div');
  cur.id = 'lxdemo-cur';
  document.body.appendChild(cur);
  const stop = document.createElement('div');
  stop.id = 'lxdemo-stop';
  stop.textContent = 'End demo  ·  Esc';
  stop.onclick = onStop;
  document.body.appendChild(stop);
}

function removeOverlay() {
  ['lxdemo-style', 'lxdemo-cap', 'lxdemo-cur', 'lxdemo-stop'].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.remove();
  });
}

/* ------------------------------- driver ----------------------------------- */
// `ctl` is a ref object { cancelled: bool }. Every wait checks it so Stop/Esc
// aborts immediately instead of finishing the whole script in the background.
function makeDriver(ctl, navigate) {
  const guard = () => { if (ctl.cancelled) throw new Cancelled(); };
  const sleep = (ms) => new Promise((res, rej) => {
    const t = setInterval(() => { if (ctl.cancelled) { clearInterval(t); rej(new Cancelled()); } }, 120);
    setTimeout(() => { clearInterval(t); ctl.cancelled ? rej(new Cancelled()) : res(); }, ms);
  });

  const say = (step, ttl, sub = '') => {
    const c = document.getElementById('lxdemo-cap');
    if (!c) return;
    c.querySelector('.step').textContent = step;
    c.querySelector('.ttl').textContent = ttl;
    c.querySelector('.sub').textContent = sub;
    c.style.opacity = '1';
  };

  const moveCursor = (x, y) => {
    const c = document.getElementById('lxdemo-cur');
    if (c) { c.style.left = x + 'px'; c.style.top = y + 'px'; }
  };
  const cursorTo = async (el) => {
    if (!el) return;
    const r = el.getBoundingClientRect();
    if (!r.width && !r.height) return;
    moveCursor(Math.round(r.left + r.width / 2), Math.round(Math.min(r.top + r.height / 2, window.innerHeight - 40)));
    await sleep(620);
  };

  const smoothScroll = async (dy, steps = 16) => {
    const scroller = document.querySelector('.main__scroll') || document.scrollingElement || window;
    for (let i = 0; i < steps; i++) {
      guard();
      if (scroller === window) window.scrollBy(0, dy / steps);
      else scroller.scrollTop += dy / steps;
      await sleep(34);
    }
  };

  const $ = (sel) => document.querySelector(sel);
  const all = (sel) => Array.from(document.querySelectorAll(sel));
  const visible = (el) => !!el && !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length);

  const waitFor = async (sel, timeout = 15000) => {
    const start = Date.now();
    while (Date.now() - start < timeout) {
      guard();
      const el = all(sel).find(visible);
      if (el) return el;
      await sleep(250);
    }
    return null;
  };
  // last-matching (the recorder used .last() for the assistant box)
  const waitForLast = async (sel, timeout = 15000) => {
    const start = Date.now();
    while (Date.now() - start < timeout) {
      guard();
      const els = all(sel).filter(visible);
      if (els.length) return els[els.length - 1];
      await sleep(250);
    }
    return null;
  };

  const btnByText = (text) => {
    const needle = text.toLowerCase();
    return all('button').find((b) => visible(b) && (b.textContent || '').toLowerCase().includes(needle)) || null;
  };
  const elByText = (rx) => all('a,button,h1,h2,h3,h4,div,span,td,li')
    .find((e) => visible(e) && rx.test(e.textContent || '')) || null;

  const click = async (el) => {
    if (!el) return false;
    await cursorTo(el);
    el.click();
    return true;
  };

  // React controlled inputs ignore a plain `.value =`; set via the native
  // setter and dispatch a bubbling input event so React's onChange fires.
  const setValue = (el, value) => {
    const proto = el.tagName === 'TEXTAREA' ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
    setter.call(el, value);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  };
  const typeInto = async (el, text, delay = 26) => {
    el.focus();
    for (let i = 1; i <= text.length; i++) {
      guard();
      setValue(el, text.slice(0, i));
      await sleep(delay);
    }
  };
  const pressEnter = (el) => {
    const opts = { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true };
    el.dispatchEvent(new KeyboardEvent('keydown', opts));
    el.dispatchEvent(new KeyboardEvent('keyup', opts));
  };

  const bodyText = () => document.body.innerText || '';
  const waitBodyText = async (rx, timeout = 45000) => {
    const start = Date.now();
    while (Date.now() - start < timeout) {
      guard();
      if (rx.test(bodyText())) return true;
      await sleep(600);
    }
    return false;
  };
  // Wait until the page text stops changing for `quietMs` (streaming finished).
  const waitStable = async ({ quietMs = 4000, maxMs = 120000, minLen = 120, minWaitMs = 0 } = {}) => {
    const start = Date.now();
    let last = ''; let lastChange = Date.now();
    while (Date.now() - start < maxMs) {
      guard();
      const t = bodyText();
      if (t !== last) { last = t; lastChange = Date.now(); }
      else if (Date.now() - start >= minWaitMs && t.length >= minLen && Date.now() - lastChange >= quietMs) return true;
      await sleep(600);
    }
    return false;
  };
  const waitEditorReady = async (timeout = 150000) => {
    const start = Date.now();
    while (Date.now() - start < timeout) {
      guard();
      const f = document.querySelector('iframe');
      try {
        const c = f && f.contentDocument && f.contentDocument.querySelector('canvas');
        const overlayGone = !document.querySelector('.wce-overlay');
        if (c && c.width > 100 && overlayGone) return true;
      } catch { /* cross-origin / not ready */ }
      await sleep(1000);
    }
    return false;
  };

  const go = async (path, settle = 2600) => {
    guard();                                   // never navigate a cancelled run
    const link = all(`a[href="#${path}"]`).find(visible);
    if (link) await cursorTo(link);
    guard();                                   // re-check after the cursor delay
    navigate(path);
    await sleep(settle);
  };

  return {
    guard, sleep, say, cursorTo, smoothScroll, $, waitFor, waitForLast,
    btnByText, elByText, click, typeInto, pressEnter, waitBodyText, waitStable,
    waitEditorReady, go, moveCursor,
  };
}

/* ------------------------------- the script ------------------------------- */
async function runScript(d) {
  // Each stage isolated: one failure never aborts the rest (all stages show).
  const seg = async (fn) => { try { await fn(); } catch (e) { if (e instanceof Cancelled) throw e; } };

  await seg(async () => {
    await d.go('/start', 2600);
    d.say('01 · Start', 'Everything your practice runs on, in one place', 'Ask, draft, or open any tool');
    await d.sleep(3000);
    d.say('02 · Daily insights', 'AI reads your matters and flags what’s urgent', 'Hearings, deadlines and next actions, surfaced for you');
    await d.smoothScroll(520); await d.sleep(2600); await d.smoothScroll(-520);
  });

  await seg(async () => {
    await d.go('/assistant', 3000);
    d.say('03 · Assistant', 'Ask in plain words — it plans, runs and verifies', 'Typing: “Summarise my active matters and list this week’s hearings”');
    const box = await d.waitForLast('textarea, input[placeholder*="assistant" i]', 15000);
    if (!box) return;
    await d.cursorTo(box);
    await d.typeInto(box, 'Summarise my active matters and list this week’s hearings', 32);
    await d.sleep(900);
    d.pressEnter(box);
    d.say('03 · Assistant', 'Working across your matters, calendar and vault…', 'Waiting for the full answer');
    await d.waitBodyText(/hearing|matter|Sterling|Verma/i, 45000);
    await d.waitStable({ quietMs: 4500, maxMs: 120000, minLen: 160, minWaitMs: 18000 });
    d.say('03 · Assistant', 'A real answer — grounded in your own matters', 'Not a generic chatbot reply');
    await d.sleep(5000);
  });

  await seg(async () => {
    await d.go('/matters', 3400);
    d.say('04 · Matters', 'Every case, brief and advisory in one place', 'Filter by status, team or hearing date');
    await d.sleep(2400);
    const first = d.elByText(/Specific Perfor|Lease Dispute|v\.\s/i);
    if (first) { await d.click(first); await d.waitBodyText(/Summary|Next hearing|Filed|CS /i, 25000); }
    await d.sleep(1200);
    d.say('05 · The case file', 'The full matter — summary, hearings, citations', 'Grounded in the record, with verified authority');
    await d.sleep(3200);
  });

  await seg(async () => {
    await d.go('/dashboard', 2200);
    d.say('06 · Dashboard', 'Your week at a glance', 'Matters, hearings and deadlines on record');
    await d.sleep(1200); await d.smoothScroll(650, 8); await d.sleep(1200);
  });

  await seg(async () => {
    await d.go('/contract-analyzer', 3000);
    d.say('07 · Contracts', 'Reviewed clause by clause, in minutes', 'Risks surfaced, terms benchmarked against market');
    await d.sleep(1400);
    for (const label of ['Dismiss', 'Try again', 'Start over', 'New analysis']) {
      const b = d.btnByText(label); if (b) { await d.click(b); await d.sleep(600); }
    }
    const open = await d.waitFor('button', 12000) && d.btnByText('Upload or paste a contract');
    if (open) await d.click(open);
    const ta = await d.waitFor('textarea[placeholder*="Paste the full contract" i]', 10000);
    if (!ta) return;
    d.say('07 · Contracts', 'Paste any agreement…', 'A one-sided MSA — let’s see what the AI flags');
    await d.cursorTo(ta); ta.focus();
    // bulk-set the long contract (char-by-char would be slow); one input event
    {
      const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
      setter.call(ta, SAMPLE_CONTRACT);
      ta.dispatchEvent(new Event('input', { bubbles: true }));
    }
    await d.sleep(900);
    const quick = d.btnByText('Quick'); if (quick) await d.click(quick);
    const run = d.btnByText('Analyze contract'); if (run) await d.click(run);
    d.say('07 · Contracts', 'Reading every clause against Indian law…', 'Risk score, missing protections, off-market terms');
    const done = await d.waitBodyText(/risk score|critical|major|missing protection|redline|benchmark|recommend|ran into a problem|Failed|server restarted/i, 160000);
    await d.waitStable({ quietMs: 3500, maxMs: 30000, minLen: 200 });
    await d.sleep(3500);
    if (done) { d.say('07 · Contracts', 'Risks flagged with the reasons', 'Liability cap, 90-day payment, foreign governing law…'); await d.sleep(4500); }
  });

  await seg(async () => {
    await d.go('/auto-draft', 3000);
    d.say('08 · Auto-Draft Studio', 'Court-ready drafts from your matter file', 'Notices, petitions and agreements');
    await d.sleep(2400);
  });

  // THE HERO — the AI agent drafting / editing a live document
  await seg(async () => {
    await d.go(`/draft/${DRAFT_ID}`, 1500);
    d.say('09 · Drafting with AI', 'A full word-processor, right in the browser', 'Opening a live draft…');
    const ready = await d.waitEditorReady(150000);
    d.say('09 · Drafting with AI', 'Tell the AI what you want — it edits the document', 'Typing: “Add a demand clause for Rs 50,00,000 within 15 days”');
    const box = await d.waitFor('[placeholder*="Ask to edit" i], textarea[placeholder*="clause" i], input[placeholder*="clause" i]', 8000);
    if (ready && box) {
      await d.cursorTo(box);
      await d.typeInto(box, 'Add a demand clause requiring payment of Rs 50,00,000 within 15 days, failing which my client will initiate civil and criminal proceedings.', 24);
      await d.sleep(800);
      d.pressEnter(box);
      d.say('09 · Drafting with AI', 'The agent is writing the clause into the document…', 'Watch the word count and the draft change');
      await d.waitBodyText(/Edited with your AI model|placeholder/i, 100000);
      await d.sleep(2500); await d.smoothScroll(500, 12);
      d.say('09 · Drafting with AI', 'Done — the clause is in, placeholders flagged to fill', 'Rewrite, add clauses, fill fields — you keep the final word');
      await d.sleep(5500);
    } else {
      d.say('09 · Drafting with AI', 'The AI assistant drafts and edits the document', 'Rewrite selected text, add clauses, shape the whole draft');
      await d.sleep(4000);
    }
  });

  await seg(async () => {
    await d.go('/research', 3000);
    d.say('10 · Research', 'Answers grounded in verifiable authority', 'Typing: “Twin conditions for anticipatory bail under BNSS”');
    const box = await d.waitFor('input[placeholder*="question of law" i], textarea[placeholder*="question" i]', 12000);
    if (!box) return;
    await d.cursorTo(box);
    await d.typeInto(box, 'Twin conditions for anticipatory bail under BNSS', 32);
    await d.sleep(800);
    const run = d.btnByText('Research'); if (run) await d.click(run); else d.pressEnter(box);
    d.say('10 · Research', 'Searching 50M+ judgments, statutes and rules…', 'Every answer cites its source');
    await d.waitBodyText(/Grounded in|Synthesis|authorities|Section|held/i, 40000);
    await d.waitStable({ quietMs: 4500, maxMs: 90000, minLen: 220, minWaitMs: 15000 });
    d.say('10 · Research', 'A cited synthesis — not a guess', 'Grounded in real authorities');
    await d.sleep(5500);
  });

  await seg(async () => {
    await d.go('/court-resources', 2800);
    d.say('11 · Court resources', 'Courts, judges, cause lists and bare acts', 'The registry, inside your workspace');
    await d.sleep(3000);
  });

  await seg(async () => {
    await d.go('/calendar', 2800);
    d.say('12 · Calendar', 'Hearings and limitation, never missed', 'Synced live across every client');
    await d.sleep(3200);
  });

  await seg(async () => {
    await d.go('/war-room', 2800);
    d.say('13 · Virtual Courtroom', 'Rehearse the hearing before you rise', 'Argue against an AI bench and opposing counsel');
    await d.sleep(3600);
  });

  await seg(async () => {
    await d.go('/start', 2200);
    d.say('Lexamplify', 'The advocate signs. The tool does not.', 'app.lexamplify.com');
    await d.sleep(4600);
  });
}

/* ------------------------------- component -------------------------------- */
export default function AutoDemo() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [running, setRunning] = useState(false);
  const ctlRef = useRef({ cancelled: false });
  const navRef = useRef(navigate);
  navRef.current = navigate;

  const email = (user?.email || '').toLowerCase();
  const isDemoAccount = !!email && DEMO_EMAILS.includes(email);
  const forced = typeof window !== 'undefined' && /[?&]demo=1\b/.test(window.location.href);
  const enabled = isDemoAccount || forced;

  const stop = useCallback(() => {
    ctlRef.current.cancelled = true;
    window.__lxDemoRunning = false;
    removeOverlay();
    setRunning(false);
  }, []);

  const start = useCallback(async () => {
    if (window.__lxDemoRunning) return;
    window.__lxDemoRunning = true;
    ctlRef.current = { cancelled: false };
    setRunning(true);
    injectOverlay(stop);
    const d = makeDriver(ctlRef.current, (p) => navRef.current(p));
    try {
      await runScript(d);
    } catch (e) {
      if (!(e instanceof Cancelled)) console.warn('[autodemo]', e);
    } finally {
      if (!ctlRef.current.cancelled) {
        window.__lxDemoRunning = false;
        removeOverlay();
        setRunning(false);
      }
    }
  }, [stop]);

  // Esc stops.
  useEffect(() => {
    if (!running) return undefined;
    const onKey = (e) => { if (e.key === 'Escape') stop(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [running, stop]);

  // Clean up overlay if the component unmounts mid-run.
  useEffect(() => () => { ctlRef.current.cancelled = true; window.__lxDemoRunning = false; removeOverlay(); }, []);

  // Auto-start ONLY when explicitly forced via ?demo=1 (for recorded/presented
  // walkthroughs). The demo account no longer auto-plays on /start — an
  // unprompted 14-stage tour that navigates the app and types into the
  // assistant hijacks real work and clutters the account. Use the always-on
  // "Play live demo" button to start it on demand instead.
  useEffect(() => {
    if (!enabled || running) return undefined;
    if (forced) {
      const t = setTimeout(() => {
        try { sessionStorage.setItem(SESSION_KEY, '1'); } catch { /* ignore */ }
        start();
      }, 1600);
      return () => clearTimeout(t);
    }
    return undefined;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, forced, isDemoAccount]);

  if (!enabled) return null;

  // Launcher — always available for the demo account to (re)play on demand.
  if (running) return null;
  return (
    <button
      type="button"
      onClick={start}
      title="Play the live product demo"
      style={{
        position: 'fixed', right: 20, bottom: 20, zIndex: 2147483000,
        display: 'inline-flex', alignItems: 'center', gap: 8,
        padding: '11px 16px', borderRadius: 999, cursor: 'pointer',
        background: '#2563c9', color: '#fff', border: 'none',
        fontFamily: "'IBM Plex Sans', system-ui, sans-serif", fontSize: 13.5, fontWeight: 600,
        boxShadow: '0 10px 30px rgba(37,99,201,.38)',
      }}
    >
      <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
        <path d="M8 5v14l11-7z" />
      </svg>
      Play live demo
    </button>
  );
}

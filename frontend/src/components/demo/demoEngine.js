// LexAmplify — shared in-app walkthrough engine.
//
// Powers the per-feature "Play walkthrough" guides (see walkthroughs.js +
// WalkthroughRunner.jsx). Same self-driving primitives the founder AutoDemo
// uses — a caption bar, a moving cursor, real navigation, React-aware typing —
// plus pauseForUser(): the engine fills a form, highlights the Save button, and
// HANDS CONTROL BACK to the user to click it. Nothing is ever saved by the
// engine itself, so a real lawyer's workspace is never polluted by a demo.

/* eslint-disable no-empty */

export class Cancelled extends Error {}

/* ------------------------------ DOM overlay ------------------------------- */
export function injectOverlay(onStop) {
  if (document.getElementById('lxwt-style')) return;
  const st = document.createElement('style');
  st.id = 'lxwt-style';
  st.textContent = `
    #lxwt-cap{position:fixed;left:50%;top:22px;transform:translateX(-50%);z-index:2147483647;
      min-width:min(520px,92vw);max-width:1120px;padding:12px 26px;border-radius:13px;text-align:left;
      background:rgba(15,27,45,.94);box-shadow:0 12px 44px rgba(0,0,0,.4);
      border:1px solid rgba(255,255,255,.08);color:#fff;pointer-events:none;
      font-family:'Source Serif 4',Georgia,serif;opacity:0;transition:opacity .4s ease}
    #lxwt-cap .step{font-family:'IBM Plex Sans',system-ui,sans-serif;font-size:11px;letter-spacing:2.5px;
      text-transform:uppercase;color:#34b233;font-weight:600;margin-bottom:3px}
    #lxwt-cap .ttl{font-size:21px;font-weight:600;line-height:1.25}
    #lxwt-cap .sub{font-family:'IBM Plex Sans',system-ui,sans-serif;font-size:13px;color:#aebccf;margin-top:2px}
    #lxwt-cur{position:fixed;z-index:2147483646;width:22px;height:22px;border-radius:50%;
      background:rgba(52,178,51,.30);border:2px solid #34b233;pointer-events:none;left:60px;top:300px;
      transform:translate(-50%,-50%);box-shadow:0 0 0 5px rgba(52,178,51,.10);
      transition:left .55s cubic-bezier(.22,.61,.36,1),top .55s cubic-bezier(.22,.61,.36,1)}
    #lxwt-stop{position:fixed;right:22px;top:22px;z-index:2147483647;pointer-events:auto;cursor:pointer;
      font-family:'IBM Plex Sans',system-ui,sans-serif;font-size:12.5px;font-weight:600;color:#fff;
      background:rgba(15,27,45,.94);border:1px solid rgba(255,255,255,.14);border-radius:10px;
      padding:9px 14px;box-shadow:0 8px 28px rgba(0,0,0,.35)}
    #lxwt-stop:hover{background:rgba(214,70,95,.95);border-color:transparent}
    .lxwt-pulse{outline:3px solid #34b233 !important;outline-offset:3px !important;border-radius:8px;
      animation:lxwt-pulse 1.25s ease-in-out infinite;position:relative;z-index:2147483000}
    @keyframes lxwt-pulse{0%,100%{box-shadow:0 0 0 0 rgba(52,178,51,.45)}50%{box-shadow:0 0 0 8px rgba(52,178,51,0)}}
  `;
  document.head.appendChild(st);
  const cap = document.createElement('div');
  cap.id = 'lxwt-cap';
  cap.innerHTML = '<div class="step"></div><div class="ttl"></div><div class="sub"></div>';
  document.body.appendChild(cap);
  const cur = document.createElement('div');
  cur.id = 'lxwt-cur';
  document.body.appendChild(cur);
  const stop = document.createElement('div');
  stop.id = 'lxwt-stop';
  stop.textContent = 'End walkthrough  ·  Esc';
  stop.onclick = onStop;
  document.body.appendChild(stop);
}

export function removeOverlay() {
  ['lxwt-style', 'lxwt-cap', 'lxwt-cur', 'lxwt-stop'].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.remove();
  });
  document.querySelectorAll('.lxwt-pulse').forEach((el) => el.classList.remove('lxwt-pulse'));
}

/* ------------------------------- driver ----------------------------------- */
// `ctl` = { cancelled: bool }. Every wait checks it so Stop/Esc aborts at once.
export function makeDriver(ctl, navigate) {
  const guard = () => { if (ctl.cancelled) throw new Cancelled(); };
  const sleep = (ms) => new Promise((res, rej) => {
    const t = setInterval(() => { if (ctl.cancelled) { clearInterval(t); rej(new Cancelled()); } }, 120);
    setTimeout(() => { clearInterval(t); ctl.cancelled ? rej(new Cancelled()) : res(); }, ms);
  });

  const say = (step, ttl, sub = '') => {
    const c = document.getElementById('lxwt-cap');
    if (!c) return;
    c.querySelector('.step').textContent = step;
    c.querySelector('.ttl').textContent = ttl;
    c.querySelector('.sub').textContent = sub;
    c.style.opacity = '1';
  };

  const moveCursor = (x, y) => {
    const c = document.getElementById('lxwt-cur');
    if (c) { c.style.left = x + 'px'; c.style.top = y + 'px'; }
  };
  const cursorTo = async (el) => {
    if (!el) return;
    const r = el.getBoundingClientRect();
    if (!r.width && !r.height) return;
    moveCursor(Math.round(r.left + r.width / 2), Math.round(Math.min(r.top + r.height / 2, window.innerHeight - 40)));
    await sleep(600);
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

  const waitFor = async (sel, timeout = 12000) => {
    const start = Date.now();
    while (Date.now() - start < timeout) {
      guard();
      const el = all(sel).find(visible);
      if (el) return el;
      await sleep(220);
    }
    return null;
  };

  const btnByText = (text) => {
    const needle = text.toLowerCase();
    return all('button,a[role="button"],[type="submit"]')
      .find((b) => visible(b) && (b.textContent || '').toLowerCase().includes(needle)) || null;
  };
  const elByText = (rx) => all('a,button,h1,h2,h3,h4,div,span,td,li')
    .find((e) => visible(e) && rx.test(e.textContent || '')) || null;

  const click = async (el) => {
    if (!el) return false;
    await cursorTo(el);
    el.click();
    return true;
  };

  // React controlled inputs ignore a plain `.value =`; set via the native setter
  // and dispatch a bubbling input event so React's onChange fires.
  const setValue = (el, value) => {
    const proto = el.tagName === 'TEXTAREA' ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value').set;
    setter.call(el, value);
    el.dispatchEvent(new Event('input', { bubbles: true }));
  };
  const typeInto = async (el, text, delay = 24) => {
    if (!el) return;
    await cursorTo(el);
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

  const go = async (path, settle = 2400) => {
    navigate(path);
    await sleep(settle);
  };

  // ── The onboarding-safe pause ──────────────────────────────────────────
  // Highlight `el` (usually a Save/Create button), explain what to do, and
  // WAIT for the user to click it (or Esc). The engine never clicks it itself,
  // so no record is created without the user's own action. Resolves true on
  // click, false if `el` is missing, throws Cancelled on Esc/Stop.
  const pauseForUser = (el, { step = 'Your turn', title = 'Click to continue', sub = '' } = {}) =>
    new Promise((resolve, reject) => {
      if (!el) { resolve(false); return; }
      try { el.scrollIntoView({ block: 'center', behavior: 'smooth' }); } catch {}
      cursorTo(el);
      el.classList.add('lxwt-pulse');
      say(step, title, sub);
      let timer;
      const cleanup = () => {
        clearInterval(timer);
        el.classList.remove('lxwt-pulse');
        el.removeEventListener('click', onClick, true);
      };
      const onClick = () => { cleanup(); resolve(true); };
      el.addEventListener('click', onClick, true);
      timer = setInterval(() => { if (ctl.cancelled) { cleanup(); reject(new Cancelled()); } }, 150);
    });

  return {
    guard, sleep, say, moveCursor, cursorTo, smoothScroll,
    $, all, visible, waitFor, btnByText, elByText,
    click, setValue, typeInto, pressEnter,
    bodyText, waitBodyText, waitStable, go, pauseForUser,
  };
}

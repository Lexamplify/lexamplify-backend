// Rich assistant-message rendering: Markdown (tables, lists, code, headings) +
// LaTeX (KaTeX, loaded from CDN on demand so we add no npm dependency) +
// sanitisation. Used by the Executive Assistant and the document side panels so
// every AI reply formats the same way a modern chat UI does.
import { marked } from 'marked';
import DOMPurify from 'dompurify';

marked.setOptions({ gfm: true, breaks: true });

// Open links in a new tab, safely.
DOMPurify.addHook('afterSanitizeAttributes', (node) => {
  if (node.tagName === 'A') {
    node.setAttribute('target', '_blank');
    node.setAttribute('rel', 'noopener noreferrer nofollow');
  }
});

// Pull $$…$$ and $…$ / \(…\) / \[…\] out before Markdown so the math source
// survives, then restore as placeholders KaTeX renders after insertion.
function protectMath(src) {
  const store = [];
  let s = String(src || '');
  const stash = (tex, display) => {
    const i = store.length;
    store.push({ tex: tex.trim(), display });
    return `\u0000MATH${i}\u0000`;
  };
  s = s.replace(/\$\$([\s\S]+?)\$\$/g, (_, t) => stash(t, true));
  s = s.replace(/\\\[([\s\S]+?)\\\]/g, (_, t) => stash(t, true));
  s = s.replace(/\\\(([\s\S]+?)\\\)/g, (_, t) => stash(t, false));
  // single-$ inline math — avoid matching prices like $5 by requiring a non-space
  // right after the opening $ and a non-digit-only body.
  s = s.replace(/\$(?!\s)([^$\n]+?)(?<!\s)\$/g, (m, t) => (/^[\d.,\s]+$/.test(t) ? m : stash(t, false)));
  return { s, store };
}

export function renderRich(text) {
  const { s, store } = protectMath(text);
  let html = marked.parse(s, { async: false });
  html = html.replace(/\u0000MATH(\d+)\u0000/g, (_, i) => {
    const m = store[Number(i)];
    if (!m) return '';
    const cls = m.display ? 'rx-math rx-math--block' : 'rx-math rx-math--inline';
    // keep the raw TeX in a data attribute; KaTeX renders it after insertion
    const enc = m.tex.replace(/"/g, '&quot;');
    return `<span class="${cls}" data-tex="${enc}" data-display="${m.display ? '1' : '0'}">${enc}</span>`;
  });
  return DOMPurify.sanitize(html, { ADD_ATTR: ['target', 'data-tex', 'data-display'] });
}

// Sanitise ALREADY-rendered HTML (editor/draft/document/preview content) without
// the Markdown pass. Strips <script>, inline event handlers (onerror/onclick…)
// and javascript: URLs while preserving rich formatting — tags, inline styles,
// tables, images, data-attributes. Use for any dangerouslySetInnerHTML whose
// source is user-authored HTML (draft versions, document previews, shared
// library, conflict context) so one user's content can't XSS another.
export function sanitizeHtml(html) {
  return DOMPurify.sanitize(String(html == null ? '' : html), {
    ADD_ATTR: ['target'],
    ALLOW_DATA_ATTR: true,
  });
}

// ── KaTeX from CDN, loaded once ────────────────────────────────────────────
let katexPromise = null;
function loadKatex() {
  if (window.katex) return Promise.resolve(window.katex);
  if (katexPromise) return katexPromise;
  katexPromise = new Promise((resolve) => {
    const css = document.createElement('link');
    css.rel = 'stylesheet';
    css.href = 'https://cdnjs.cloudflare.com/ajax/libs/KaTeX/0.16.11/katex.min.css';
    document.head.appendChild(css);
    const js = document.createElement('script');
    js.src = 'https://cdnjs.cloudflare.com/ajax/libs/KaTeX/0.16.11/katex.min.js';
    js.onload = () => resolve(window.katex);
    js.onerror = () => resolve(null);
    document.head.appendChild(js);
  });
  return katexPromise;
}

// Call after the HTML from renderRich() is in the DOM to typeset any math.
export function typesetMath(container) {
  if (!container) return;
  const nodes = container.querySelectorAll('.rx-math[data-tex]');
  if (!nodes.length) return;
  loadKatex().then((katex) => {
    if (!katex) return;
    nodes.forEach((el) => {
      if (el.dataset.done) return;
      try {
        katex.render(el.getAttribute('data-tex') || '', el, {
          displayMode: el.getAttribute('data-display') === '1',
          throwOnError: false,
        });
        el.dataset.done = '1';
      } catch { /* leave the raw TeX visible */ }
    });
  });
}

// ── Charts ─────────────────────────────────────────────────────────────────
// Render a fenced ```chart block whose body is JSON:
//   { "type":"bar|line|pie", "title":"…", "data":[{"label":"Q1","value":42}, …] }
// into an inline SVG. Call after renderRich()'s HTML is in the DOM.
const CHART_COLORS = ['#2563C9', '#0E7C66', '#B45309', '#8C5BD6', '#C0392B', '#1E88A8', '#6B7A8F'];

function svgEl(tag, attrs, text) {
  const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const k in attrs) el.setAttribute(k, attrs[k]);
  if (text != null) el.textContent = text;
  return el;
}

function buildChart(spec) {
  const type = (spec.type || 'bar').toLowerCase();
  const data = Array.isArray(spec.data) ? spec.data.filter((d) => d && d.label != null) : [];
  if (!data.length) return null;
  const W = 440, H = 240, padL = 40, padB = 34, padT = spec.title ? 28 : 12, padR = 12;
  const iw = W - padL - padR, ih = H - padT - padB;
  const max = Math.max(...data.map((d) => Number(d.value) || 0), 1);
  const svg = svgEl('svg', { viewBox: `0 0 ${W} ${H}`, class: 'rx-chart', width: '100%', role: 'img' });
  if (spec.title) svg.appendChild(svgEl('text', { x: W / 2, y: 18, 'text-anchor': 'middle', class: 'rx-chart-title' }, spec.title));

  if (type === 'pie' || type === 'doughnut') {
    const total = data.reduce((s, d) => s + (Number(d.value) || 0), 0) || 1;
    const cx = padT + ih / 2 + 10, cy = padT + ih / 2, r = Math.min(ih, iw) / 2 - 6;
    let a0 = -Math.PI / 2;
    data.forEach((d, i) => {
      const frac = (Number(d.value) || 0) / total, a1 = a0 + frac * 2 * Math.PI;
      const x0 = cx + r * Math.cos(a0), y0 = cy + r * Math.sin(a0);
      const x1 = cx + r * Math.cos(a1), y1 = cy + r * Math.sin(a1);
      const large = frac > 0.5 ? 1 : 0;
      svg.appendChild(svgEl('path', { d: `M${cx},${cy} L${x0},${y0} A${r},${r} 0 ${large} 1 ${x1},${y1} Z`, fill: CHART_COLORS[i % CHART_COLORS.length] }));
      a0 = a1;
    });
    data.forEach((d, i) => {
      const ly = padT + 6 + i * 18;
      svg.appendChild(svgEl('rect', { x: cx + r + 16, y: ly, width: 11, height: 11, rx: 2, fill: CHART_COLORS[i % CHART_COLORS.length] }));
      svg.appendChild(svgEl('text', { x: cx + r + 32, y: ly + 10, class: 'rx-chart-lbl' }, `${d.label} (${d.value})`));
    });
    return svg;
  }

  // axes
  svg.appendChild(svgEl('line', { x1: padL, y1: padT, x2: padL, y2: padT + ih, class: 'rx-chart-axis' }));
  svg.appendChild(svgEl('line', { x1: padL, y1: padT + ih, x2: padL + iw, y2: padT + ih, class: 'rx-chart-axis' }));
  const n = data.length, step = iw / n;
  if (type === 'line') {
    const pts = data.map((d, i) => [padL + step * (i + 0.5), padT + ih - (ih * (Number(d.value) || 0)) / max]);
    svg.appendChild(svgEl('polyline', { points: pts.map((p) => p.join(',')).join(' '), fill: 'none', stroke: CHART_COLORS[0], 'stroke-width': 2.5, 'stroke-linejoin': 'round' }));
    pts.forEach((p) => svg.appendChild(svgEl('circle', { cx: p[0], cy: p[1], r: 3.5, fill: CHART_COLORS[0] })));
  } else {
    data.forEach((d, i) => {
      const bh = (ih * (Number(d.value) || 0)) / max;
      svg.appendChild(svgEl('rect', { x: padL + step * i + step * 0.18, y: padT + ih - bh, width: step * 0.64, height: Math.max(bh, 0), rx: 3, fill: CHART_COLORS[i % CHART_COLORS.length] }));
    });
  }
  data.forEach((d, i) => svg.appendChild(svgEl('text', { x: padL + step * (i + 0.5), y: padT + ih + 16, 'text-anchor': 'middle', class: 'rx-chart-lbl' }, String(d.label).slice(0, 10))));
  svg.appendChild(svgEl('text', { x: padL - 6, y: padT + 6, 'text-anchor': 'end', class: 'rx-chart-lbl' }, String(max)));
  return svg;
}

export function renderCharts(container) {
  if (!container) return;
  container.querySelectorAll('pre > code.language-chart, pre > code.lang-chart').forEach((code) => {
    const pre = code.parentElement;
    if (!pre || pre.dataset.done) return;
    try {
      const svg = buildChart(JSON.parse(code.textContent || '{}'));
      if (svg) { const wrap = document.createElement('div'); wrap.className = 'rx-chart-wrap'; wrap.appendChild(svg); pre.replaceWith(wrap); }
    } catch { /* leave the code block as-is if the JSON is bad */ }
    if (pre.dataset) pre.dataset.done = '1';
  });
}

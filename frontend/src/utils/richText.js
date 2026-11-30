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

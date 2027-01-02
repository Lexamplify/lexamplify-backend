import { createRoot } from 'react-dom/client';
import './styles/theme.css';
import './styles/themes.css';
import './styles/luxury-system.css';
import './styles/shell.css';
import './styles/product-hub.css';
import './styles/studio.css';
import './styles/pages.css';
import './styles/editor.css';
import './styles/landing.css';
import './styles/feature-showcase.css';
import './styles/landing-polish.css';
import './styles/hero-film.css';
import './styles/showcase-rich.css';
import './styles/landing-motion.css';
import './styles/auth-motion.css';
import './styles/pagehero.css';
import './styles/workspace-switcher.css';
import './styles/workspaces-page.css';
import './styles/assistant.css';
import './styles/bgjobs-chip.css';
import './store/useSettings.js'; // applies saved theme/layout on load
// Install the global fetch patch: attaches cookies + CSRF header for mutating
// methods, injects X-Workspace-Id for every backend call, silently refreshes
// an expired access cookie via /api/auth/refresh. Must be imported BEFORE
// any component kicks off its first network call.
import './utils/authFetch.js';

// A deploy renames every bundle. A tab that has been open since before it keeps
// an old index.html in memory, so the first lazy route it opens afterwards asks
// for a chunk that no longer exists; the SPA fallback answers with index.html,
// the browser refuses it as a module, and the page dies with a MIME error that
// means nothing to the user. Reload once to pick up the new index.html. The
// sessionStorage guard makes sure a genuinely broken build cannot turn this
// into a reload loop.
function recoverFromStaleBundle(event) {
  const KEY = 'lexamplify:chunk-reload';
  try {
    if (sessionStorage.getItem(KEY)) return;   // already tried: let the error show
    sessionStorage.setItem(KEY, String(Date.now()));
  } catch { /* private mode: a single reload is still better than a dead page */ }
  if (event) event.preventDefault();
  window.location.reload();
}
window.addEventListener('vite:preloadError', recoverFromStaleBundle);
window.addEventListener('error', (e) => {
  const msg = String(e?.message || '');
  if (/Failed to fetch dynamically imported module|Importing a module script failed|error loading dynamically imported module/i.test(msg)) {
    recoverFromStaleBundle();
  }
});
// A clean load means the current bundle is fine, so allow a future recovery.
window.addEventListener('load', () => {
  try { sessionStorage.removeItem('lexamplify:chunk-reload'); } catch { /* ignore */ }
});
import App from './App.jsx';


// ── Stale-bundle recovery ───────────────────────────────────────────────────
// After a deploy, an open tab's old index.html references hashed chunks that no
// longer exist on the server; a lazy route import then fails ("Failed to fetch
// dynamically imported module" / a text/html MIME error) and the page can't
// render — the user sees a blank/stuck screen. Reload ONCE (rate-limited, so no
// loop) to pull the fresh bundle.
function _recoverFromStaleChunk(msg) {
  const s = String(msg || '');
  if (!/dynamically imported module|Importing a module script failed|error loading dynamically imported|Failed to fetch dynamically/i.test(s)) return;
  try {
    const KEY = 'lx-chunk-reload-ts';
    const last = Number(sessionStorage.getItem(KEY) || 0);
    if (Date.now() - last > 15000) {
      sessionStorage.setItem(KEY, String(Date.now()));
      window.location.reload();
    }
  } catch { /* storage blocked — skip */ }
}
window.addEventListener('vite:preloadError', (e) => { try { e.preventDefault(); } catch { /* noop */ } _recoverFromStaleChunk(e?.payload?.message || e?.message); });
window.addEventListener('unhandledrejection', (e) => _recoverFromStaleChunk(e?.reason?.message || e?.reason));

// ── Password-reset link normalization ───────────────────────────────────────
// The reset email links to {origin}/?resetToken=... (or the older
// /login?resetToken=...). The app uses HashRouter, so a token in the query with
// no matching hash route lands on the dashboard/landing and the reset form never
// opens. If a resetToken is present and we're not already on the reset route,
// send the user to #/forgot-password (keeping the token in the query, where
// ForgotPassword reads it from window.location.search).
try {
  const sp = new URLSearchParams(window.location.search);
  if (sp.get('resetToken') && !/^#\/forgot-password/.test(window.location.hash)) {
    window.location.hash = '#/forgot-password';
  }
} catch { /* ignore */ }

// Clerk is optional: only wrap the app when a publishable key is provided at
// build time (VITE_CLERK_PUBLISHABLE_KEY). Without it the app renders exactly
// as before — the existing email/password + backend SSO login stays the default.
const CLERK_PK = import.meta.env.VITE_CLERK_PUBLISHABLE_KEY;

// StrictMode intentionally omitted: its dev double-mount would init/destroy the Yjs
// WebRTC + IndexedDB providers twice per editor mount. Production is unaffected.
const root = createRoot(document.getElementById('root'));

// Load Clerk only when it is actually configured. The import is dynamic so the
// auth widget (~25 KB gz) stays off the critical path of every page when no
// publishable key is set -- which is the case in production today, where the
// backend SSO + email/password login is the default. When a key IS set the
// provider must wrap <App/>, so first render waits on that one import.
if (CLERK_PK) {
  import('@clerk/clerk-react').then(({ ClerkProvider }) => {
    root.render(
      <ClerkProvider publishableKey={CLERK_PK} afterSignOutUrl="/#/login"><App /></ClerkProvider>,
    );
  });
} else {
  root.render(<App />);
}

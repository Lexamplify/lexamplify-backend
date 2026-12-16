// Env-driven Google Analytics 4 / Google Tag Manager loader.
//
// Activates ONLY when a real id is supplied at build time via
//   VITE_GTM_ID            (e.g. GTM-XXXXXXX)  — preferred; manage GA + consent in GTM
//   VITE_GA_MEASUREMENT_ID (e.g. G-XXXXXXXXXX) — direct GA4 fallback
// Safe no-op when neither is set, so the app is unaffected until you flip it on.
//
// trackVisit() in services/subscriptionApi.js already pushes funnel events to
// window.dataLayer / window.gtag, so once this loads they start flowing.
// anonymize_ip is on (DPDP-friendly for a legal product).

function _loadScript(src) {
  const s = document.createElement('script');
  s.async = true;
  s.src = src;
  document.head.appendChild(s);
}

(function initAnalytics() {
  try {
    // Host allowlist — this bundle is served on BOTH the marketing site and the
    // app (app.lexamplify.com), so gate analytics to the landing domain only.
    // app.* is in testing; enabling it there would (a) pollute GA4 with internal
    // test traffic and (b) require re-checking the purchase flow. Override/extend
    // via VITE_ANALYTICS_HOSTS (comma-separated) when the app goes to production.
    const DEFAULT_HOSTS = 'lexamplify.com,www.lexamplify.com';
    const allow = String(import.meta.env.VITE_ANALYTICS_HOSTS || DEFAULT_HOSTS)
      .split(',').map((h) => h.trim().toLowerCase()).filter(Boolean);
    const host = (window.location.hostname || '').toLowerCase();
    if (allow.length && !allow.includes(host)) {
      window.dataLayer = window.dataLayer || []; // keep API shape; just don't load GA/GTM
      return;
    }

    const GTM = import.meta.env.VITE_GTM_ID;
    const GA = import.meta.env.VITE_GA_MEASUREMENT_ID;
    window.dataLayer = window.dataLayer || [];

    if (GTM && /^GTM-/.test(GTM)) {
      window.dataLayer.push({ 'gtm.start': Date.now(), event: 'gtm.js' });
      _loadScript(`https://www.googletagmanager.com/gtm.js?id=${encodeURIComponent(GTM)}`);
      return;
    }

    if (GA && /^G-/.test(GA)) {
      _loadScript(`https://www.googletagmanager.com/gtag/js?id=${encodeURIComponent(GA)}`);
      function gtag() { window.dataLayer.push(arguments); }
      window.gtag = window.gtag || gtag;
      window.gtag('js', new Date());
      window.gtag('config', GA, { anonymize_ip: true });
    }
  } catch {
    /* analytics must never break the app */
  }
})();

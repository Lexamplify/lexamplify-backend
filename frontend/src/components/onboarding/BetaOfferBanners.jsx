// LexAmplify beta-launch banners.
//
//  • OfferMarquee  — slim, dismissible scrolling strip at the top of the app
//    carrying the free-trial offer. Shown until the user closes it (remembered
//    in localStorage).
//  • BetaBadge     — a small "BETA" pill shown next to the chamber brand.
//  • BetaFootNote  — a quiet beta + bug-report line for the sidebar foot.
//
// Copy is intentionally centralised here so the offer wording lives in one place.
import { useState } from 'react';
import '../../styles/beta-offer.css';

export const BETA_CONTACT = 'hello@lexamplify.com';

const OFFER_SEGMENTS = [
  'Free for 14 days',
  'No credit card or debit card required',
  'Start your free trial',
  'Completely free — no payment required',
];
const OFFER_DISMISS_KEY = 'lx:offer-marquee-dismissed';

// One marquee segment group, repeated so the scroll never shows a gap.
function Track() {
  return (
    <div className="lx-offer__track" aria-hidden="false">
      {[0, 1].map((rep) => (
        <span className="lx-offer__group" key={rep}>
          {OFFER_SEGMENTS.map((s, i) => (
            <span className="lx-offer__item" key={`${rep}-${i}`}>
              <span className="lx-offer__dot">•</span>
              {s}
            </span>
          ))}
        </span>
      ))}
    </div>
  );
}

// `storageKey` lets each placement remember its own dismissal — the in-app
// strip and the public landing strip are independent.
export function OfferMarquee({ storageKey = OFFER_DISMISS_KEY }) {
  const [dismissed, setDismissed] = useState(() => {
    try { return localStorage.getItem(storageKey) === '1'; } catch { return false; }
  });
  if (dismissed) return null;
  const close = () => {
    try { localStorage.setItem(storageKey, '1'); } catch { /* ignore */ }
    setDismissed(true);
  };
  return (
    <div className="lx-offer" role="region" aria-label="Free trial offer">
      <span className="lx-offer__tag">OFFER</span>
      <div className="lx-offer__viewport"><Track /></div>
      <button type="button" className="lx-offer__close" onClick={close} aria-label="Dismiss offer">×</button>
    </div>
  );
}

export function BetaBadge() {
  return (
    <span
      className="lx-beta-pill"
      title={`LexAmplify is in beta. Found a bug or have feedback? Email ${BETA_CONTACT}`}
    >
      BETA
    </span>
  );
}

export function BetaFootNote() {
  return (
    <div className="lx-beta-foot">
      <span>In beta — found a bug or have feedback?</span>
      <a href={`mailto:${BETA_CONTACT}?subject=LexAmplify%20beta%20feedback`}>{BETA_CONTACT}</a>
    </div>
  );
}

export default OfferMarquee;

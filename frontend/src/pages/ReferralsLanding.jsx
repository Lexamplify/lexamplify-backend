import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import '../styles/referrals.css';

// Public marketing page for the referral program. Static content — describes the
// program the founder has chosen to run. The CTA sends visitors to sign up (or to
// their own tracker if already signed in).
const BASE = import.meta.env.VITE_API_BASE_URL || '';

export default function ReferralsLanding() {
  const [authed, setAuthed] = useState(false);
  useEffect(() => {
    let alive = true;
    fetch(`${BASE}/api/auth/me`).then((r) => { if (alive) setAuthed(r.ok); }).catch(() => {});
    return () => { alive = false; };
  }, []);

  const cta = authed
    ? { to: '/rewards', label: 'Go to your referral dashboard' }
    : { to: '/signup', label: 'Start free & get your link' };

  return (
    <div className="rfm">
      <div className="rfm__bar">
        <Link to="/" className="rfm__brand">LexAmplify</Link>
        <Link to={cta.to} className="rf-chip">{authed ? 'My referrals' : 'Sign in'}</Link>
      </div>

      <section className="rfm__hero">
        <div className="rfm__eyebrow">Refer &amp; earn</div>
        <h1>Bring a colleague to LexAmplify. You both win.</h1>
        <p>
          Invite fellow advocates to the AI practice platform built for Indian law.
          When they start, you earn free months of LexAmplify — and so do they.
        </p>
        <Link to={cta.to} className="rfm__cta">{cta.label}</Link>
      </section>

      <section className="rfm__section">
        <h2 className="rfm__h2">How it works</h2>
        <div className="rfm__steps">
          <div className="rfm__step">
            <div className="rfm__step__n">1</div>
            <h3>Share your link</h3>
            <p>Every account has a unique referral link. Send it over WhatsApp, email, or LinkedIn.</p>
          </div>
          <div className="rfm__step">
            <div className="rfm__step__n">2</div>
            <h3>They start free</h3>
            <p>Your colleague begins a 14-day trial — no card needed — with your link attached.</p>
          </div>
          <div className="rfm__step">
            <div className="rfm__step__n">3</div>
            <h3>You both get rewarded</h3>
            <p>When they subscribe, your reward unlocks automatically and shows up in your dashboard.</p>
          </div>
        </div>
      </section>

      <section className="rfm__section">
        <h2 className="rfm__h2">The rewards</h2>
        <div className="rfm__tiers">
          <div className="rfm__tier">
            <span className="rfm__tag">Every referral</span>
            <h3>A free month</h3>
            <ul>
              <li>Your colleague gets their first month free</li>
              <li>You get a free month the moment they subscribe</li>
              <li>No cap on how many colleagues you invite</li>
            </ul>
          </div>
          <div className="rfm__tier rfm__tier--feat">
            <span className="rfm__tag">Advocates’ Circle</span>
            <h3>Milestone rewards</h3>
            <ul>
              <li>1 referral — 1 month free</li>
              <li>3 referrals — 3 months + Advocate badge</li>
              <li>5 referrals — a full year, on us</li>
              <li>10+ — lifetime perks &amp; early access</li>
            </ul>
          </div>
          <div className="rfm__tier">
            <span className="rfm__tag">Partners</span>
            <h3>Revenue share</h3>
            <ul>
              <li>For bar associations &amp; legal influencers</li>
              <li>Earn a share of every subscription you bring</li>
              <li>Invite-only — talk to us to join</li>
            </ul>
          </div>
        </div>
        <p className="rfm__note">
          Exact rewards for the current campaign are shown in your in-app dashboard once you sign in.
          Referrals must result in a genuine paid subscription to qualify.
        </p>
      </section>

      <section className="rfm__section rfm__faq">
        <h2 className="rfm__h2">Questions</h2>
        <details>
          <summary>When do I get my reward?</summary>
          <p>The moment the person you referred becomes a paying subscriber. It appears in your dashboard automatically — no claiming needed.</p>
        </details>
        <details>
          <summary>Is there a limit?</summary>
          <p>No. Invite as many colleagues as you like. Milestone rewards keep growing as you bring more advocates on board.</p>
        </details>
        <details>
          <summary>Can I refer my own second account?</summary>
          <p>No — self-referrals don’t qualify. Referrals must be genuine new advocates or firms.</p>
        </details>
        <details>
          <summary>I’m a bar association or legal content creator.</summary>
          <p>We run a separate partner program with revenue share. Reach out and we’ll set you up.</p>
        </details>
      </section>

      <section className="rfm__section" style={{ textAlign: 'center' }}>
        <Link to={cta.to} className="rfm__cta">{cta.label}</Link>
      </section>
    </div>
  );
}

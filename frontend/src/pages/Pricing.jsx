import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import LandingNavbar from '../components/LandingNavbar.jsx';
import { ThemeProvider } from '../context/ThemeContext.jsx';
import { useAuth } from '../context/AuthContext.jsx';
import { getPlans, trackVisit } from '../services/subscriptionApi.js';

const inr = (n) => '₹' + Number(n || 0).toLocaleString('en-IN', { maximumFractionDigits: 0 });

const styles = `
  .lxp { min-height: 100vh; background: #0A0A0C; color: #E7E7EA; padding: 112px 24px 80px;
    font-family: var(--font-sans, 'Inter', system-ui, sans-serif); }
  [data-theme="light"] .lxp { background: #F8FAFC; color: #0F172A; }
  .lxp__wrap { max-width: 1120px; margin: 0 auto; }

  .lxp__head { text-align: center; max-width: 680px; margin: 0 auto 10px; }
  .lxp__eyebrow { font-size: 12.5px; letter-spacing: 2px; text-transform: uppercase;
    color: #8B5CF6; font-weight: 600; margin-bottom: 14px; }
  .lxp__title { font-size: clamp(30px, 5vw, 46px); line-height: 1.08; font-weight: 700;
    letter-spacing: -1px; margin: 0 0 16px;
    font-family: var(--font-serif, 'Fraunces', Georgia, serif); }
  .lxp__sub { font-size: 16.5px; line-height: 1.6; color: rgba(231,231,234,0.66); margin: 0; }
  [data-theme="light"] .lxp__sub { color: rgba(15,23,42,0.6); }

  /* ── period toggle ── */
  .lxp__toggle { display: inline-flex; margin: 30px auto 6px; padding: 4px;
    border-radius: 999px; background: rgba(255,255,255,0.05);
    border: 1px solid rgba(255,255,255,0.08); }
  [data-theme="light"] .lxp__toggle { background: rgba(15,23,42,0.04); border-color: rgba(15,23,42,0.08); }
  .lxp__toggle-btn { border: 0; background: transparent; color: rgba(231,231,234,0.7);
    font-size: 14px; font-weight: 600; padding: 9px 22px; border-radius: 999px; cursor: pointer;
    transition: all .2s ease; }
  [data-theme="light"] .lxp__toggle-btn { color: rgba(15,23,42,0.6); }
  .lxp__toggle-btn.is-on { background: #FFFFFF; color: #0A0A0C; }
  [data-theme="light"] .lxp__toggle-btn.is-on { background: #0F172A; color: #FFFFFF; }
  .lxp__save { display: inline-block; margin-left: 6px; font-size: 11px; font-weight: 700;
    color: #34D399; }

  /* ── cards ── */
  .lxp__grid { display: grid; gap: 20px; margin-top: 40px;
    grid-template-columns: repeat(3, 1fr); align-items: stretch; }
  @media (max-width: 880px) { .lxp__grid { grid-template-columns: 1fr; max-width: 420px; margin-inline: auto; } }

  .lxp__card { position: relative; border-radius: 18px; padding: 30px 26px;
    background: rgba(255,255,255,0.025); border: 1px solid rgba(255,255,255,0.09);
    display: flex; flex-direction: column; transition: transform .25s ease, border-color .25s ease; }
  [data-theme="light"] .lxp__card { background: #FFFFFF; border-color: rgba(15,23,42,0.08);
    box-shadow: 0 1px 2px rgba(15,23,42,0.04); }
  .lxp__card:hover { transform: translateY(-4px); border-color: rgba(139,92,246,0.4); }
  .lxp__card--featured { border-color: #8B5CF6; background: rgba(139,92,246,0.06); }
  [data-theme="light"] .lxp__card--featured { border-color: #8B5CF6; background: #FFFFFF;
    box-shadow: 0 20px 50px -24px rgba(139,92,246,0.5); }
  .lxp__badge { position: absolute; top: -11px; left: 50%; transform: translateX(-50%);
    background: #8B5CF6; color: #fff; font-size: 11px; font-weight: 700; letter-spacing: .6px;
    text-transform: uppercase; padding: 5px 13px; border-radius: 999px; white-space: nowrap; }

  .lxp__pname { font-size: 20px; font-weight: 700; margin: 0; letter-spacing: -.3px; }
  .lxp__ptag { font-size: 13.5px; color: rgba(231,231,234,0.55); margin: 4px 0 20px; }
  [data-theme="light"] .lxp__ptag { color: rgba(15,23,42,0.5); }
  .lxp__price { display: flex; align-items: baseline; gap: 6px; margin-bottom: 4px; }
  .lxp__amt { font-size: 40px; font-weight: 800; letter-spacing: -1.5px;
    font-family: var(--font-serif, 'Fraunces', Georgia, serif); }
  .lxp__per { font-size: 14px; color: rgba(231,231,234,0.5); }
  [data-theme="light"] .lxp__per { color: rgba(15,23,42,0.45); }
  .lxp__annNote { font-size: 12.5px; color: rgba(231,231,234,0.45); min-height: 18px; margin-bottom: 20px; }
  [data-theme="light"] .lxp__annNote { color: rgba(15,23,42,0.42); }

  .lxp__feats { list-style: none; padding: 0; margin: 0 0 26px; display: grid; gap: 11px; }
  .lxp__feat { display: flex; gap: 10px; align-items: flex-start; font-size: 14px; line-height: 1.45;
    color: rgba(231,231,234,0.82); }
  [data-theme="light"] .lxp__feat { color: rgba(15,23,42,0.74); }
  .lxp__check { flex-shrink: 0; margin-top: 1px; color: #34D399; }

  .lxp__cta { margin-top: auto; width: 100%; border: 1px solid rgba(255,255,255,0.18);
    background: transparent; color: #fff; font-size: 14.5px; font-weight: 600; padding: 13px;
    border-radius: 11px; cursor: pointer; transition: all .2s ease; }
  [data-theme="light"] .lxp__cta { color: #0F172A; border-color: rgba(15,23,42,0.18); }
  .lxp__cta:hover { background: rgba(255,255,255,0.06); }
  [data-theme="light"] .lxp__cta:hover { background: rgba(15,23,42,0.04); }
  .lxp__cta--primary { background: #8B5CF6; border-color: #8B5CF6; color: #fff; }
  .lxp__cta--primary:hover { background: #7C3AED; border-color: #7C3AED; }
  .lxp__cta--muted { opacity: .55; cursor: default; }
  .lxp__cta--muted:hover { background: transparent; }

  .lxp__note { text-align: center; margin-top: 34px; font-size: 13px;
    color: rgba(231,231,234,0.5); }
  [data-theme="light"] .lxp__note { color: rgba(15,23,42,0.5); }
  .lxp__note a { color: #8B5CF6; text-decoration: none; }
  .lxp__signin { margin-top: 10px; font-size: 13.5px; color: rgba(231,231,234,0.6); }
  [data-theme="light"] .lxp__signin { color: rgba(15,23,42,0.6); }
  .lxp__signin a { color: #8B5CF6; text-decoration: none; font-weight: 600; cursor: pointer; }

  .lxp__loading, .lxp__err { text-align: center; padding: 60px 0; color: rgba(231,231,234,0.6); }
  [data-theme="light"] .lxp__loading, [data-theme="light"] .lxp__err { color: rgba(15,23,42,0.6); }
`;

export default function Pricing() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [err, setErr] = useState('');
  const [period, setPeriod] = useState('monthly');

  useEffect(() => {
    getPlans().then(setData).catch((e) => setErr(e.message));
    // anonymous pageview capture (server + GA/GTM)
    trackVisit({ event: 'pageview', page: 'pricing' });
  }, []);

  const choose = (plan) => {
    trackVisit({ event: 'plan_click', plan: plan.key, period, authed: !!user });
    if (!plan.purchasable) return;
    if (user) {
      // active session → straight to the billing checkout
      trackVisit({ event: 'checkout_start', plan: plan.key, period });
      navigate('/billing');
    } else {
      // no session → must sign in first, then land on billing
      try { sessionStorage.setItem('lex_postauth', '/billing'); } catch { /* noop */ }
      navigate('/login');
    }
  };

  const plans = (data && data.plans) || [];
  const annual = period === 'annual';

  return (
    <ThemeProvider>
    <div className="lxp">
      <style>{styles}</style>
      <LandingNavbar />
      <div className="lxp__wrap">
        <div className="lxp__head">
          <div className="lxp__eyebrow">Pricing</div>
          <h1 className="lxp__title">Simple plans for every practice</h1>
          <p className="lxp__sub">
            From solo advocates to full firms — AI drafting, research, contract analysis and
            matter management, billed securely over UPI AutoPay. Cancel anytime.
          </p>
        </div>

        {!data && !err && <div className="lxp__loading">Loading plans…</div>}
        {err && <div className="lxp__err">Couldn’t load plans right now. Please try again shortly.</div>}

        {data && (
          <>
            <div style={{ textAlign: 'center' }}>
              <div className="lxp__toggle" role="tablist" aria-label="Billing period">
                <button className={`lxp__toggle-btn ${!annual ? 'is-on' : ''}`}
                  onClick={() => setPeriod('monthly')}>Monthly</button>
                <button className={`lxp__toggle-btn ${annual ? 'is-on' : ''}`}
                  onClick={() => setPeriod('annual')}>Annual <span className="lxp__save">2 months free</span></button>
              </div>
            </div>

            <div className="lxp__grid">
              {plans.map((p) => {
                const amt = annual ? p.annual_inr : p.monthly_inr;
                const free = !p.purchasable || amt === 0;
                const featured = p.key === 'pro';
                const monthlyEquiv = annual && p.annual_inr ? Math.round(p.annual_inr / 12) : null;
                return (
                  <div key={p.key} className={`lxp__card ${featured ? 'lxp__card--featured' : ''}`}>
                    {featured && <div className="lxp__badge">Most popular</div>}
                    <h3 className="lxp__pname">{p.display}</h3>
                    <div className="lxp__ptag">{p.tagline}</div>
                    <div className="lxp__price">
                      <span className="lxp__amt">{free ? 'Free' : inr(amt)}</span>
                      {!free && <span className="lxp__per">/{annual ? 'yr' : 'mo'}</span>}
                    </div>
                    <div className="lxp__annNote">
                      {!free && annual && monthlyEquiv ? `≈ ${inr(monthlyEquiv)}/mo, billed yearly` : ' '}
                    </div>
                    <ul className="lxp__feats">
                      {(p.features || []).map((f, i) => (
                        <li key={i} className="lxp__feat">
                          <svg className="lxp__check" width="16" height="16" viewBox="0 0 24 24" fill="none"
                            stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                            <polyline points="20 6 9 17 4 12" />
                          </svg>
                          <span>{f}</span>
                        </li>
                      ))}
                    </ul>
                    {free ? (
                      <button className="lxp__cta lxp__cta--muted" disabled>Included free</button>
                    ) : (
                      <button
                        className={`lxp__cta ${featured ? 'lxp__cta--primary' : ''}`}
                        onClick={() => choose(p)}>
                        {user ? `Subscribe to ${p.display}` : 'Sign in to subscribe'}
                      </button>
                    )}
                  </div>
                );
              })}
            </div>

            {!user && (
              <div className="lxp__signin">
                Already have an account?{' '}
                <a onClick={() => navigate('/login')}>Log in</a> to subscribe.
              </div>
            )}
            <div className="lxp__note">
              Payments processed securely by PayU. By subscribing with UPI AutoPay you authorise
              recurring debits per your mandate. See our <a href="#/refunds">Refund &amp; Cancellation</a> and{' '}
              <a href="#/terms">Terms</a>.
            </div>
          </>
        )}
      </div>
    </div>
    </ThemeProvider>
  );
}

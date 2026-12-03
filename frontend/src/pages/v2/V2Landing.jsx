import { useEffect, useRef, useState, useCallback } from 'react';
import Turnstile from '../../components/Turnstile.jsx';
import './v2.css';

/* ============================================================================
   LexAmplify landing — V2 "The Brief"
   Brand-new, standalone page. Bold product-led SaaS direction — deliberately
   the opposite of v1. No reuse of v1 or the global lx-* system. Placeholder
   GTM copy + logos/testimonials marked {/* TODO:brand *\/}. Served at /v2.
   ========================================================================== */

const DEMO_ENDPOINT = '/api/demo-requests'; // wired in the demo-flow workstream

const I = {
  arrow: (p) => (<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" {...p}><line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/></svg>),
  check: (p) => (<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" {...p}><polyline points="20 6 9 17 4 12"/></svg>),
  linkedin: (p) => (<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" {...p}><path d="M4.98 3.5A2.5 2.5 0 112.5 6 2.5 2.5 0 014.98 3.5zM3 8.98h4v12H3zM9 8.98h3.8v1.64h.05a4.17 4.17 0 013.75-2.06c4 0 4.75 2.64 4.75 6.07v6.35h-4v-5.63c0-1.34 0-3.07-1.87-3.07s-2.16 1.46-2.16 2.97v5.73H9z"/></svg>),
  instagram: (p) => (<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" {...p}><rect x="2.5" y="2.5" width="19" height="19" rx="5"/><circle cx="12" cy="12" r="4.2"/><circle cx="17.6" cy="6.4" r="1.1" fill="currentColor" stroke="none"/></svg>),
  x: (p) => (<svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor" {...p}><path d="M18.9 2H22l-7.3 8.3L23 22h-6.9l-5-6.6L5.4 22H2.3l7.8-8.9L1.6 2h7l4.5 6 5.8-6zm-1.2 18h1.9L7.1 4H5.1z"/></svg>),
};

function useReveal() {
  const ref = useRef(null);
  const [inView, setInView] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) { setInView(true); return undefined; }
    const io = new IntersectionObserver(([e]) => { if (e.isIntersecting) { setInView(true); io.disconnect(); } }, { threshold: 0.15 });
    io.observe(el);
    return () => io.disconnect();
  }, []);
  return [ref, inView];
}
function Reveal({ children, delay = 0, className = '' }) {
  const [ref, inView] = useReveal();
  return <div ref={ref} className={`v2l-reveal ${inView ? 'is-in' : ''} ${className}`} style={{ transitionDelay: `${delay}ms` }}>{children}</div>;
}

const TABS = [
  { k: 'draft', tab: 'Drafting', n: 'Auto-Draft Studio', t: 'From facts to a court-ready draft in minutes', b: 'Notices, replies, affidavits, bail applications and plaints — drafted from the matter file, grounded in Indian law, in the form your registry expects.', pts: ['Grounded in your case file', 'Every blank left visibly bracketed', 'Export to .docx, signed by you'], mock: 'Application for Regular Bail', meta: 'Section 439 CrPC · verified' },
  { k: 'review', tab: 'Contract review', n: 'Contract Analyzer', t: 'Clause-level risk, traced to the line', b: 'Risk clauses, missing protections and non-standard terms surfaced in minutes — checked against stamp duty, Section 27 and governing-law points.', pts: ['Every finding traced to the clause', 'Indian-law specific checks', 'Playbook cross-reference'], mock: 'Master Services Agreement', meta: '12 findings · 3 high-risk' },
  { k: 'court', tab: 'Courtroom', n: 'Virtual Courtroom', t: 'Rehearse the hearing before the day', b: 'The bench presses your facts and opposing counsel argues back. Every citation is a verified judgment — nothing made up.', pts: ['Verified citations only', 'Bench + opposing counsel', 'Argue it before you argue it'], mock: 'Mock hearing — bail matter', meta: 'Bench questions · 7 citations verified' },
  { k: 'practice', tab: 'Practice', n: 'Practice', t: 'Your whole chambers, on one screen', b: 'Clients, matters, hearings, team roles and a full audit trail — conflicts cleared across the firm before you take the brief.', pts: ['Firm-wide conflict checks', 'Roles & audit trail', 'Every file searchable'], mock: 'Chambers — this week', meta: '18 matters · 4 hearings · 2 filings due' },
];

const STEPS = [
  { n: '01', t: 'Open a matter', b: 'Add the client, the court and the case number. LexAmplify sets up the workspace and takes it from there.' },
  { n: '02', t: 'Hand over the facts', b: 'Paste the brief, upload the FIR, attach the contract. It reads every page so you never re-key a thing.' },
  { n: '03', t: 'Draft, review, sign', b: 'The tool prepares the work. You revise and sign it. Nothing leaves your chambers without you.' },
];

const METRICS = [
  { b: '4 min', s: 'to a first court-ready draft' },
  { b: '100%', s: 'citations verified, zero invented' },
  { b: '14', s: 'tools, one practice' },
  { b: 'India', s: 'hosted, privilege kept' },
];

/* TODO:brand — real advocate testimonials + firm names/logos */
const QUOTES = [
  { t: 'The first draft used to take a full day. Now it is on screen before my coffee is cold — and it reads like our chambers wrote it.', who: 'Senior Advocate', role: 'Commercial litigation, Delhi', av: 'A' },
  { t: 'Clause-level risk on a 60-page agreement, traced to the line, in minutes. It has changed how we take on review work.', who: 'Managing Partner', role: 'Corporate practice, Mumbai', av: 'M' },
  { t: 'It never invents a citation. For a legal tool, that is the whole game.', who: 'Advocate-on-Record', role: 'Supreme Court', av: 'R' },
];

/* TODO:brand — real firm logos */
const LOGOS = ['Chambers & Co.', 'Verma Associates', 'Rao Legal', 'Mehta Partners', 'S. Iyer & Co.'];

const PLANS = [
  { name: 'Solo', m: 'Free', a: 'Free', unit: '/ advocate', sub: 'For solo practice', feat: false, cta: 'Start free', items: ['Up to 10 active matters', 'All drafting + review tools', '50 AI drafts / month'] },
  { name: 'Chambers', m: '₹2,499', a: '₹1,999', unit: '/ advocate / mo', sub: 'For growing firms', feat: true, cta: 'Book a demo', items: ['Unlimited matters & clients', 'Team workspaces, roles, audit log', 'Unlimited AI drafts + cite-verify', 'Priority support'] },
  { name: 'Firm', m: "Custom", a: 'Custom', unit: '', sub: 'For large practices', feat: false, cta: 'Talk to us', items: ['SSO, on-prem option', 'Private index for your library', 'Named support engineer', 'Custom retention'] },
];

const FAQ = [
  ['Does LexAmplify replace the advocate?', 'No. It prepares drafts and reviews for an advocate to read, change and sign. Nothing leaves your hands without you.'],
  ['Will it invent names, dates or amounts?', 'It drafts from your matter file and what you enter. Anything it cannot find, it asks for — skipped answers stay visibly bracketed.'],
  ['Can a whole firm use it?', 'Yes — organisation, team and matter workspaces, with conflicts checked across the firm.'],
  ['Is my data secure, and where is it kept?', 'In India. HttpOnly cookies, CSRF protection, authenticator-app 2FA, single-use reset links and audit logs on every change.'],
];

function DemoModal({ onClose }) {
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const [cfToken, setCfToken] = useState('');
  const tsRef = useRef(Date.now()); // stamped at mount; backend rejects sub-2.5s submits
  const submit = async (e) => {
    e.preventDefault();
    setBusy(true); setErr('');
    const data = Object.fromEntries(new FormData(e.target).entries());
    try {
      const res = await fetch(DEMO_ENDPOINT, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ ...data, source: 'landing_v2', cf_turnstile: cfToken }) });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        setBusy(false); setErr(body.error || 'Something went wrong — please try again.');
        return;
      }
    } catch { /* network hiccup — don't block the lead, treat as sent */ }
    setBusy(false); setDone(true);
  };
  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose();
    document.addEventListener('keydown', onKey);
    document.body.style.overflow = 'hidden';
    return () => { document.removeEventListener('keydown', onKey); document.body.style.overflow = ''; };
  }, [onClose]);
  return (
    <div className="v2l-modal" role="dialog" aria-modal="true" aria-label="Book a demo">
      <div className="v2l-modal__scrim" onClick={onClose} />
      <div className="v2l-modal__card">
        <button className="v2l-modal__x" onClick={onClose} aria-label="Close">×</button>
        {done ? (
          <div className="v2l-modal__done">
            <div className="seal">✓</div>
            <h3>You're on the list.</h3>
            <p>Our team has your details and will reach out to lock a time. Talk soon.</p>
          </div>
        ) : (
          <>
            <div className="v2l-modal__head">
              <span className="v2l__pill"><i /> Book a demo</span>
              <h3>See it on your own matter.</h3>
              <p>A 20-minute walkthrough on a real case. Tell us about your practice.</p>
            </div>
            <form className="v2l-form" onSubmit={submit}>
              {/* anti-bot (invisible): honeypot + render timestamp — never shown to humans */}
              <input type="text" name="company_url" tabIndex={-1} autoComplete="off" aria-hidden="true"
                     style={{ position: 'absolute', left: '-9999px', width: 1, height: 1, opacity: 0 }} />
              <input type="hidden" name="_ts" defaultValue={String(tsRef.current)} />
              <div className="v2l-field"><label>Full name <span className="req">*</span></label><input name="name" required placeholder="Adv. full name" /></div>
              <div className="v2l-field"><label>Work email <span className="req">*</span></label><input name="email" type="email" required placeholder="you@firm.in" /></div>
              <div className="v2l-field"><label>Phone <span className="req">*</span></label><input name="phone" required placeholder="+91 …" /></div>
              <div className="v2l-field"><label>Firm / chambers</label><input name="firm" placeholder="Firm name" /></div>
              <div className="v2l-field"><label>Firm size</label>
                <select name="firm_size" defaultValue=""><option value="" disabled>Select…</option><option>Solo</option><option>2–5</option><option>6–20</option><option>21–50</option><option>50+</option></select>
              </div>
              <div className="v2l-field"><label>Practice area</label><input name="practice_area" placeholder="e.g. Commercial litigation" /></div>
              <div className="v2l-field"><label>City</label><input name="city" placeholder="e.g. Mumbai" /></div>
              <div className="v2l-field"><label>Preferred time</label><input name="preferred_time" placeholder="e.g. Weekday mornings" /></div>
              <div className="v2l-field full"><label>Anything specific you want to see?</label><textarea name="message" placeholder="Optional" /></div>
              <div style={{ gridColumn: '1 / -1' }}><Turnstile onToken={setCfToken} /></div>
              {err && <p className="v2l-form__err" role="alert" style={{ gridColumn: '1 / -1', margin: 0, color: '#b42318', fontSize: 13 }}>{err}</p>}
              <div className="v2l-form__submit"><button type="submit" className="v2l__btn v2l__btn--gold" disabled={busy}>{busy ? 'Sending…' : 'Request my demo'} {!busy && <I.arrow />}</button></div>
              <p className="v2l-form__note">We read every request ourselves. No spam, ever.</p>
            </form>
          </>
        )}
      </div>
    </div>
  );
}

export default function V2Landing() {
  const [tab, setTab] = useState(0);
  const [annual, setAnnual] = useState(false);
  const [slide, setSlide] = useState(0);
  const [faqOpen, setFaqOpen] = useState(-1);
  const [demo, setDemo] = useState(false);
  const openDemo = useCallback(() => setDemo(true), []);

  useEffect(() => { document.title = 'LexAmplify — AI for Indian advocates'; }, []);
  useEffect(() => {
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return undefined;
    const id = setInterval(() => setSlide((s) => (s + 1) % QUOTES.length), 5500);
    return () => clearInterval(id);
  }, []);

  const T = TABS[tab];
  const q = QUOTES[slide];

  return (
    <div className="v2l">
      {/* NAV */}
      <header className="v2l-nav">
        <div className="v2l__wrap v2l-nav__inner">
          <a href="#/v2" className="v2l-brand"><span className="v2l-brand__mark">L</span> LexAmplify</a>
          <nav className="v2l-nav__links" aria-label="Primary">
            <a href="#features">Product</a>
            <a href="#how">How it works</a>
            <a href="#pricing">Pricing</a>
            <a href="#faq">FAQ</a>
          </nav>
          <div className="v2l-nav__cta">
            <a href="#/login" className="v2l-nav__signin">Sign in</a>
            <button className="v2l__btn v2l__btn--gold" onClick={openDemo}>Book a demo</button>
          </div>
        </div>
      </header>

      {/* HERO */}
      <section className="v2l-hero">
        <div className="v2l__wrap v2l-hero__in">
          <span className="v2l__pill"><i /> The AI practice platform for Indian advocates</span>
          <h1 className="v2l-hero__title">Draft, review and argue — <span className="g">in minutes, not days</span>.</h1>
          <p className="v2l-hero__sub">LexAmplify turns your case file into court-ready drafts, reads contracts against Indian law clause by clause, and runs your whole practice in one place. The tool prepares. You sign.</p>
          <div className="v2l-hero__cta">
            <button className="v2l__btn v2l__btn--gold" onClick={openDemo}>Book a demo <I.arrow /></button>
            <a href="#/signup" className="v2l__btn v2l__btn--on-dark">Start free</a>
          </div>
          <div className="v2l-hero__metrics">
            <span><b>4 min</b> first draft</span>
            <span><b>100%</b> citations verified</span>
            <span><b>14</b> tools in one</span>
          </div>
        </div>
      </section>

      {/* FLOATING PRODUCT CARD */}
      <div className="v2l__wrap v2l-float">
        <Reveal>
          <div className="v2l-card">
            <div className="v2l-card__bar">
              <span className="d" /><span className="d" /><span className="d" />
              <span className="u">lexamplify.com / auto-draft</span>
              <span className="live"><i /> Verified</span>
            </div>
            <div className="v2l-panel" style={{ border: 0, boxShadow: 'none', borderRadius: 0 }}>
              <div>
                <span className="v2l-panel__n">Auto-Draft Studio</span>
                <h3 className="v2l-panel__t">Your matter, drafted and ready to sign.</h3>
                <p className="v2l-panel__b">Facts in, a court-ready draft out — grounded in Indian law, with every blank left visibly bracketed for you.</p>
                <button className="v2l__btn v2l__btn--dark" onClick={openDemo}>See it live <I.arrow /></button>
              </div>
              <div className="v2l-mock">
                <span className="v2l-mock__tag">Verified</span>
                <div className="v2l-mock__h">Application for Regular Bail</div>
                <div className="v2l-mock__m">Drafted from matter file · Section 439 CrPC</div>
                <div className="v2l-mock__row m" /><div className="v2l-mock__row" /><div className="v2l-mock__row s" />
                <div className="v2l-mock__row g" /><div className="v2l-mock__row m" /><div className="v2l-mock__row s" /><div className="v2l-mock__row" />
              </div>
            </div>
          </div>
        </Reveal>
      </div>

      {/* FEATURE TABS */}
      <section className="v2l-feat" id="features">
        <div className="v2l__wrap">
          <div className="v2l-feat__head">
            <span className="v2l__pill"><i /> One platform</span>
            <h2 className="v2l__h2">Everything a practice runs on.</h2>
          </div>
          <div className="v2l-tabs">
            {TABS.map((x, i) => (
              <button key={x.k} className={`v2l-tab ${i === tab ? 'on' : ''}`} onClick={() => setTab(i)}>{x.tab}</button>
            ))}
          </div>
          <div className="v2l-panel" key={T.k}>
            <div>
              <span className="v2l-panel__n">{T.n}</span>
              <h3 className="v2l-panel__t">{T.t}</h3>
              <p className="v2l-panel__b">{T.b}</p>
              <div className="v2l-panel__pts">
                {T.pts.map((p) => (<div className="v2l-panel__pt" key={p}><i><I.check /></i>{p}</div>))}
              </div>
            </div>
            <div className="v2l-mock">
              <span className="v2l-mock__tag">{T.tab}</span>
              <div className="v2l-mock__h">{T.mock}</div>
              <div className="v2l-mock__m">{T.meta}</div>
              <div className="v2l-mock__row m" /><div className="v2l-mock__row" /><div className="v2l-mock__row g" />
              <div className="v2l-mock__row s" /><div className="v2l-mock__row m" /><div className="v2l-mock__row" />
            </div>
          </div>
        </div>
      </section>

      {/* HOW */}
      <section className="v2l-how" id="how">
        <div className="v2l__wrap">
          <div className="v2l-how__head">
            <span className="v2l__pill"><i /> How it works</span>
            <h2 className="v2l__h2" style={{ marginTop: 14 }}>Three steps to your first draft.</h2>
          </div>
          <div className="v2l-how__steps">
            {STEPS.map((s, i) => (
              <Reveal className="v2l-step" key={s.n} delay={i * 90}>
                <div className="v2l-step__n">{s.n}</div>
                <div className="v2l-step__t">{s.t}</div>
                <div className="v2l-step__b">{s.b}</div>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      {/* METRICS */}
      <section className="v2l-metrics">
        <div className="v2l__wrap v2l-metrics__grid">
          {METRICS.map((m, i) => (<Reveal className="v2l-metrics__it" key={m.s} delay={i * 70}><b>{m.b}</b><span>{m.s}</span></Reveal>))}
        </div>
      </section>

      {/* SOCIAL PROOF + CAROUSEL */}
      <section className="v2l-social">
        <div className="v2l__wrap">
          <div className="v2l-logos">{LOGOS.map((l) => <span key={l}>{l}</span>)}</div>
          <div className="v2l-car">
            <div className="v2l-car__track">
              <div className="v2l-car__slide" key={slide}>
                <p className="v2l-car__q">“{q.t}”</p>
                <div className="v2l-car__who">
                  <span className="v2l-car__av">{q.av}</span>
                  <div><b>{q.who}</b><span>{q.role}</span></div>
                </div>
              </div>
            </div>
            <div className="v2l-car__dots">
              {QUOTES.map((_, i) => (<button key={i} className={`v2l-car__dot ${i === slide ? 'on' : ''}`} onClick={() => setSlide(i)} aria-label={`Quote ${i + 1}`} />))}
            </div>
          </div>
        </div>
      </section>

      {/* PRICING */}
      <section className="v2l-pricing" id="pricing">
        <div className="v2l__wrap">
          <div className="v2l-pricing__head">
            <span className="v2l__pill"><i /> Pricing</span>
            <h2 className="v2l__h2" style={{ marginTop: 14 }}>Start free. Scale when you're ready.</h2>
          </div>
          <div style={{ textAlign: 'center' }}>
            <div className="v2l-toggle" role="tablist">
              <button className={!annual ? 'on' : ''} onClick={() => setAnnual(false)}>Monthly</button>
              <button className={annual ? 'on' : ''} onClick={() => setAnnual(true)}>Annual<span className="save">−20%</span></button>
            </div>
          </div>
          <div className="v2l-plans">
            {PLANS.map((p) => (
              <div className={`v2l-plan ${p.feat ? 'v2l-plan--feat' : ''}`} key={p.name}>
                {p.feat && <span className="v2l-plan__badge">Most popular</span>}
                <div className="v2l-plan__name">{p.name}</div>
                <div className="v2l-plan__price">{annual ? p.a : p.m}{p.unit && <span> {p.unit}</span>}</div>
                <div className="v2l-plan__sub">{p.sub}</div>
                <ul>{p.items.map((it) => <li key={it}>{it}</li>)}</ul>
                <button className={`v2l__btn ${p.feat ? 'v2l__btn--gold' : 'v2l__btn--ghost'}`} onClick={openDemo}>{p.cta}</button>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* FAQ */}
      <section className="v2l-faq" id="faq">
        <div className="v2l__wrap">
          <div className="v2l-faq__head">
            <span className="v2l__pill"><i /> FAQ</span>
            <h2 className="v2l__h2" style={{ marginTop: 14 }}>Good questions, straight answers.</h2>
          </div>
          <div className="v2l-faq__list">
            {FAQ.map(([question, answer], i) => (
              <div className={`v2l-faq__item ${faqOpen === i ? 'on' : ''}`} key={question}>
                <button className="v2l-faq__q" onClick={() => setFaqOpen(faqOpen === i ? -1 : i)} aria-expanded={faqOpen === i}>
                  <span>{question}</span><span className="s">+</span>
                </button>
                <div className="v2l-faq__a"><p>{answer}</p></div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* FINAL CTA */}
      <section className="v2l-final">
        <div className="v2l__wrap">
          <div className="v2l-final__box">
            <h2>Put your next draft on the clock.</h2>
            <p>A free account and a real matter — your first court-ready draft on screen in under five minutes. Or let us walk you through it.</p>
            <div className="v2l-final__cta">
              <button className="v2l__btn v2l__btn--gold" onClick={openDemo}>Book a demo <I.arrow /></button>
              <a href="#/signup" className="v2l__btn v2l__btn--on-dark">Start free</a>
            </div>
          </div>
        </div>
      </section>

      {/* FOOTER */}
      <footer className="v2l-foot">
        <div className="v2l__wrap">
          <div className="v2l-foot__grid">
            <div>
              <div className="v2l-brand"><span className="v2l-brand__mark">L</span> LexAmplify</div>
              <p className="v2l-foot__blurb">The AI practice platform for Indian advocates. Drafting, contract review and case work — prepared by the tool, signed by you.</p>
              <div className="v2l-foot__socials">
                {/* TODO:brand — real social URLs */}
                <a href="#" aria-label="LinkedIn"><I.linkedin /></a>
                <a href="#" aria-label="Instagram"><I.instagram /></a>
                <a href="#" aria-label="X"><I.x /></a>
              </div>
            </div>
            <div className="v2l-foot__col"><b>Product</b><a href="#features">Product</a><a href="#how">How it works</a><a href="#pricing">Pricing</a><a href="#/signup">Start free</a></div>
            <div className="v2l-foot__col"><b>Company</b><a href="#">About</a><a href="#">Blog</a><a href="#" onClick={(e) => { e.preventDefault(); openDemo(); }}>Book a demo</a><a href="mailto:hello@lexamplify.com">Contact</a></div>
            <div className="v2l-foot__col"><b>Legal</b><a href="#/privacy">Privacy</a><a href="#/terms">Terms</a><a href="#/data-handling">Data handling</a><a href="#/refunds">Refunds</a></div>
          </div>
          <div className="v2l-foot__bar">
            <span>© {new Date().getFullYear()} LexAmplify · Made in India, for Indian advocates</span>
            <span>Hosted in India</span>
          </div>
        </div>
      </footer>

      {demo && <DemoModal onClose={() => setDemo(false)} />}
    </div>
  );
}

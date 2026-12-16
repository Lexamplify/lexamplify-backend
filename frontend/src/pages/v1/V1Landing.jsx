import { useEffect, useRef, useState, useCallback } from 'react';
import Turnstile from '../../components/Turnstile.jsx';
import './v1.css';

/* ============================================================================
   LexAmplify landing — V1 "The Chambers"
   Brand-new, standalone page. No reuse of the current Landing/* components or
   the global lx-* system. Placeholder GTM copy + logos/testimonials marked
   with {/* TODO:brand *\/} are swapped for real assets when they arrive.
   Served at /v1.
   ========================================================================== */

const DEMO_ENDPOINT = '/api/demo-requests'; // wired in the demo-flow workstream

/* — tiny inline icons (keep the page self-contained) — */
const I = {
  arrow: (p) => (<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" {...p}><line x1="5" y1="12" x2="19" y2="12"/><polyline points="12 5 19 12 12 19"/></svg>),
  check: (p) => (<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" {...p}><polyline points="20 6 9 17 4 12"/></svg>),
  linkedin: (p) => (<svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" {...p}><path d="M4.98 3.5A2.5 2.5 0 112.5 6 2.5 2.5 0 014.98 3.5zM3 8.98h4v12H3zM9 8.98h3.8v1.64h.05a4.17 4.17 0 013.75-2.06c4 0 4.75 2.64 4.75 6.07v6.35h-4v-5.63c0-1.34 0-3.07-1.87-3.07s-2.16 1.46-2.16 2.97v5.73H9z"/></svg>),
  instagram: (p) => (<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" {...p}><rect x="2.5" y="2.5" width="19" height="19" rx="5"/><circle cx="12" cy="12" r="4.2"/><circle cx="17.6" cy="6.4" r="1.1" fill="currentColor" stroke="none"/></svg>),
  x: (p) => (<svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor" {...p}><path d="M18.9 2H22l-7.3 8.3L23 22h-6.9l-5-6.6L5.4 22H2.3l7.8-8.9L1.6 2h7l4.5 6 5.8-6zm-1.2 18h1.9L7.1 4H5.1z"/></svg>),
};

const SEAL = 'L';

function useReveal() {
  const ref = useRef(null);
  const [inView, setInView] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) { setInView(true); return undefined; }
    const io = new IntersectionObserver(([e]) => { if (e.isIntersecting) { setInView(true); io.disconnect(); } }, { threshold: 0.18 });
    io.observe(el);
    return () => io.disconnect();
  }, []);
  return [ref, inView];
}

function Reveal({ children, delay = 0, as: Tag = 'div', className = '', ...rest }) {
  const [ref, inView] = useReveal();
  return (
    <Tag ref={ref} className={`v1l-reveal ${inView ? 'is-in' : ''} ${className}`} style={{ transitionDelay: `${delay}ms` }} {...rest}>
      {children}
    </Tag>
  );
}

const BENEFITS = [
  { n: 'i', t: 'Drafting, grounded in your file', b: 'Notices, replies, affidavits, bail applications and plaints — drafted from the matter file, grounded in Indian law, and set in the form your registry expects. You revise and sign; nothing leaves your hands without you.', chip: 'Auto-Draft Studio' },
  { n: 'ii', t: 'Contract review, down to the clause', b: 'Risk clauses, missing protections and non-standard terms surfaced in minutes, every finding traced to the exact line — checked against stamp duty, Section 27 and the governing-law points that actually bite.', chip: 'Contract Analyzer' },
  { n: 'iii', t: 'Rehearse the hearing before the day', b: 'The virtual courtroom lets the bench press your facts and opposing counsel argue back. Every citation is a verified judgment — nothing made up — so nothing catches you cold when it matters.', chip: 'Virtual Courtroom' },
  { n: 'iv', t: 'Your whole chambers, on one screen', b: 'Clients, matters, hearings, team roles and a full audit trail. Conflicts cleared across the firm before you take the brief; every file searchable inside the pages, filed by type.', chip: 'Practice' },
];

const FORUMS = [
  { icon: 'SC', t: 'Supreme Court', s: 'SLP · Writ · Review' },
  { icon: 'HC', t: 'High Courts', s: 'Civil · Criminal · Writ' },
  { icon: 'DC', t: 'District Courts', s: 'Suits · Bail · Appeals' },
  { icon: 'TR', t: 'Tribunals', s: 'NCLT · NCDRC · DRT · ITAT' },
];

/* TODO:brand — swap for real advocate testimonials + firms */
const QUOTES = [
  { t: 'The first draft used to take my juniors a full day. Now it is on screen before my coffee is cold — and it reads like our chambers wrote it.', who: 'Senior Advocate', role: 'Commercial litigation, Delhi', av: 'A' },
  { t: 'Clause-level risk on a 60-page agreement, traced to the line, in minutes. It has changed how we take on review work.', who: 'Managing Partner', role: 'Corporate practice, Mumbai', av: 'M' },
  { t: 'It never invents a citation. For a legal tool, that is the whole game — and it is the reason I trust it in front of the bench.', who: 'Advocate-on-Record', role: 'Supreme Court', av: 'R' },
];

const SECURE = [
  'Hosted in India, with a written data-handling note before you roll out',
  'HttpOnly cookies, CSRF protection and authenticator-app 2FA',
  'Single-use password-reset links and audit logs on every change',
  'Organisation, team and matter workspaces — people see only what they should',
];

const PLANS = [
  { name: 'Solo', price: 'Free', unit: '/ advocate', feat: false, cta: 'Create account', ghost: true, items: ['Up to 10 active matters', 'All drafting + review tools', '50 AI drafts / month'] },
  { name: 'Chambers', price: '₹2,499', unit: '/ advocate / mo', feat: true, cta: 'Start 14-day trial', ghost: false, items: ['Unlimited matters & clients', 'Team workspaces, roles, audit log', 'Unlimited AI drafts, cite-verify, priority support'] },
  { name: 'Firm', price: "Let's talk", unit: '', feat: false, cta: 'Contact sales', ghost: true, items: ['SSO, on-prem option, custom retention', 'Private index for your library', 'Named support engineer'] },
];

const FAQ = [
  ['Does LexAmplify replace the advocate?', 'No. It prepares drafts and reviews for an advocate to read, change and sign. Nothing leaves your hands without you.'],
  ['Will it invent names, dates or amounts?', 'It drafts from your matter file and what you enter. Anything it cannot find, it asks for. Skipped answers stay visibly bracketed so nothing slips through.'],
  ['Can a whole firm use it?', 'Yes — organisation, team and matter workspaces, so people see only what they should and conflicts are checked across the firm.'],
  ['Is my data secure, and where is it kept?', 'In India. HttpOnly cookies, CSRF protection, authenticator-app 2FA, single-use reset links and audit logs on every change. Ask us for the detailed note in writing.'],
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
      const res = await fetch(DEMO_ENDPOINT, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...data, source: 'landing_v1', cf_turnstile: cfToken }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        setBusy(false); setErr(body.error || 'Something went wrong — please try again.');
        return;
      }
    } catch { /* network hiccup — don't block the lead, treat as sent */ }
    setBusy(false);
    setDone(true);
  };
  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose();
    document.addEventListener('keydown', onKey);
    document.body.style.overflow = 'hidden';
    return () => { document.removeEventListener('keydown', onKey); document.body.style.overflow = ''; };
  }, [onClose]);

  return (
    <div className="v1l-modal" role="dialog" aria-modal="true" aria-label="Book a demo">
      <div className="v1l-modal__scrim" onClick={onClose} />
      <div className="v1l-modal__card">
        <button className="v1l-modal__x" onClick={onClose} aria-label="Close">×</button>
        {done ? (
          <div className="v1l-modal__done">
            <div className="seal">✓</div>
            <h3>Your demo is requested.</h3>
            <p>Our team has the details and will reach out to fix a time. You will hear from us shortly.</p>
          </div>
        ) : (
          <>
            <div className="v1l-modal__head">
              <span className="v1l__eyebrow">Book a demo</span>
              <h3>See LexAmplify on your own matter.</h3>
              <p>Tell us a little about your practice and we will arrange a walkthrough.</p>
            </div>
            <form className="v1l-form" onSubmit={submit}>
              {/* anti-bot (invisible): honeypot + render timestamp — never shown to humans */}
              <input type="text" name="company_url" tabIndex={-1} autoComplete="off" aria-hidden="true"
                     style={{ position: 'absolute', left: '-9999px', width: 1, height: 1, opacity: 0 }} />
              <input type="hidden" name="_ts" defaultValue={String(tsRef.current)} />
              <div className="v1l-field"><label>Full name <span className="req">*</span></label><input name="name" required placeholder="Adv. full name" /></div>
              <div className="v1l-field"><label>Work email <span className="req">*</span></label><input name="email" type="email" required placeholder="you@firm.in" /></div>
              <div className="v1l-field"><label>Phone <span className="req">*</span></label><input name="phone" required placeholder="+91 …" /></div>
              <div className="v1l-field"><label>Firm / chambers</label><input name="firm" placeholder="Firm name" /></div>
              <div className="v1l-field"><label>Firm size</label>
                <select name="firm_size" defaultValue=""><option value="" disabled>Select…</option><option>Solo</option><option>2–5</option><option>6–20</option><option>21–50</option><option>50+</option></select>
              </div>
              <div className="v1l-field"><label>Practice area</label><input name="practice_area" placeholder="e.g. Commercial litigation" /></div>
              <div className="v1l-field"><label>City</label><input name="city" placeholder="e.g. Delhi" /></div>
              <div className="v1l-field"><label>Preferred time</label><input name="preferred_time" placeholder="e.g. Weekday mornings" /></div>
              <div className="v1l-field full"><label>Anything specific you want to see?</label><textarea name="message" placeholder="Optional" /></div>
              <div style={{ gridColumn: '1 / -1' }}><Turnstile onToken={setCfToken} /></div>
              {err && <p className="v1l-form__err" role="alert" style={{ gridColumn: '1 / -1', margin: 0, color: '#b42318', fontSize: 13 }}>{err}</p>}
              <div className="v1l-form__submit"><button type="submit" className="v1l__btn v1l__btn--gold" disabled={busy}>{busy ? 'Sending…' : 'Request my demo'} {!busy && <I.arrow />}</button></div>
              <p className="v1l-form__note">We read every request ourselves. No spam, ever.</p>
            </form>
          </>
        )}
      </div>
    </div>
  );
}

export default function V1Landing() {
  const [faqOpen, setFaqOpen] = useState(0);
  const [demo, setDemo] = useState(false);
  const openDemo = useCallback(() => setDemo(true), []);

  useEffect(() => { document.title = 'LexAmplify — The AI chambers for Indian advocates'; }, []);

  return (
    <div className="v1l">
      {/* NAV */}
      <header className="v1l-nav">
        <div className="v1l__wrap v1l-nav__inner">
          <a href="#/v1" className="v1l-brand"><span className="v1l-brand__seal">{SEAL}</span> Lexamplify</a>
          <nav className="v1l-nav__links" aria-label="Primary">
            <a href="#practice">What it does</a>
            <a href="#india">Built for India</a>
            <a href="#pricing">Pricing</a>
            <a href="#faq">FAQ</a>
          </nav>
          <div className="v1l-nav__cta">
            <a href="#/login" className="v1l-nav__signin">Sign in</a>
            <button className="v1l__btn v1l__btn--gold" onClick={openDemo}>Book a demo</button>
          </div>
        </div>
      </header>

      {/* HERO */}
      <section className="v1l-hero">
        <div className="v1l__wrap v1l-hero__grid">
          <div className="v1l-hero__col">
            <div className="v1l-hero__kicker"><span className="v1l__eyebrow">The AI practice platform for Indian advocates</span></div>
            <h1 className="v1l-hero__title">The brief, prepared in minutes.<br />The signature, <em>always yours</em>.</h1>
            <p className="v1l-hero__sub">LexAmplify turns your case file into court-ready drafts, reads a contract against Indian law clause by clause, and keeps every matter, hearing and document in one place. Your chambers moves faster — you stay in control of every word.</p>
            <div className="v1l-hero__cta">
              <button className="v1l__btn v1l__btn--gold" onClick={openDemo}>Book a demo <I.arrow /></button>
              <a href="#/signup" className="v1l__btn v1l__btn--ghost">Start free</a>
            </div>
            <div className="v1l-hero__trust">
              <span>Hosted in India</span><span className="dot" />
              <span>Advocate-signed, not AI-signed</span><span className="dot" />
              <span>Audit trail on every change</span>
            </div>
          </div>
          <div className="v1l-hero__col v1l-hero__col--right">
            <Reveal className="v1l-plate" delay={120}>
              <div className="v1l-plate__bar"><i /><i /><i /><span>lexamplify.com · Bail Application — State v. Kumar</span></div>
              <div className="v1l-plate__body">
                <div className="v1l-plate__rail">
                  <b>Matter</b>
                  <span className="on" /><span /><span /><span className="on" /><span /><span />
                </div>
                <div className="v1l-plate__doc">
                  <div className="v1l-plate__h">Application for Regular Bail</div>
                  <div className="v1l-plate__meta">Drafted from matter file · Section 439 CrPC · verified</div>
                  <div className="v1l-plate__line m" /><div className="v1l-plate__line" /><div className="v1l-plate__line s" />
                  <div className="v1l-plate__line g" /><div className="v1l-plate__line m" /><div className="v1l-plate__line s" />
                  <div className="v1l-plate__line" /><div className="v1l-plate__line m" />
                </div>
              </div>
              <div className="v1l-plate__stamp">Advocate<br />signed</div>
            </Reveal>
          </div>
        </div>
      </section>

      {/* TRUST BAR */}
      <section className="v1l-trust">
        <div className="v1l__wrap v1l-trust__inner">
          <div className="v1l-trust__lead"><b>Trusted by chambers across India</b>Litigation and corporate practices, from solo advocates to firms.{/* TODO:brand — firm logos */}</div>
          <div className="v1l-metric"><b>4 min</b><span>to a first draft</span></div>
          <div className="v1l-metric"><b>100%</b><span>citations verified</span></div>
          <div className="v1l-metric"><b>14</b><span>tools, one practice</span></div>
        </div>
      </section>

      {/* PRINCIPLE */}
      <section className="v1l-principle">
        <div className="v1l__wrap">
          <span className="v1l__eyebrow">The principle</span>
          <h2>The advocate <em>signs</em>.<br />The tool does <span className="mute">not</span>.</h2>
          <p>LexAmplify prepares the brief, finds the citations, flags the risk and keeps the file in order. Everything beyond that is yours — your judgment, your voice, your signature on the page.</p>
        </div>
      </section>

      {/* BENEFITS */}
      <section className="v1l-benefits" id="practice">
        <div className="v1l__wrap">
          <div className="v1l-benefits__head">
            <span className="v1l__eyebrow">What it does</span>
            <h2>Every tool a practice needs, in one chambers.</h2>
          </div>
          {BENEFITS.map((b) => (
            <Reveal className="v1l-row" key={b.n}>
              <div className="v1l-row__text">
                <div className="v1l-row__n">{b.n}.</div>
                <h3 className="v1l-row__t">{b.t}</h3>
                <p className="v1l-row__b">{b.b}</p>
              </div>
              <div className="v1l-row__media">
                <span className="v1l-row__chip">{b.chip}</span>
                <h4>{b.chip}</h4>
                <div className="v1l-row__bar m" /><div className="v1l-row__bar s" /><div className="v1l-row__bar g" />
                <div className="v1l-row__bar m" /><div className="v1l-row__bar s" />
              </div>
            </Reveal>
          ))}
        </div>
      </section>

      {/* INDIA */}
      <section className="v1l-india" id="india">
        <div className="v1l__wrap">
          <span className="v1l__eyebrow">Built for Indian practice</span>
          <h2>IPC, BNS, CrPC, BNSS, Contract Act, Evidence Act, Arbitration Act — <em>cited correctly</em>, in the forms your registry actually accepts.</h2>
          <div className="v1l-forums">
            {FORUMS.map((f, i) => (
              <Reveal className="v1l-forum" key={f.t} delay={i * 80}>
                <div className="v1l-forum__seal">{f.icon}</div>
                <strong>{f.t}</strong>
                <span>{f.s}</span>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      {/* TESTIMONIALS */}
      <section className="v1l-quotes">
        <div className="v1l__wrap">
          <span className="v1l__eyebrow">In their words</span>
          <div className="v1l-quotes__grid">
            {QUOTES.map((q, i) => (
              <Reveal className="v1l-quote" key={i} delay={i * 90}>
                <div className="v1l-quote__mark">“</div>
                <p className="v1l-quote__t">{q.t}</p>
                <div className="v1l-quote__who">
                  <span className="v1l-quote__av">{q.av}</span>
                  <div><b>{q.who}</b><span>{q.role}</span></div>
                </div>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      {/* SECURITY */}
      <section className="v1l-secure">
        <div className="v1l__wrap v1l-secure__grid">
          <div>
            <span className="v1l__eyebrow">Security & data</span>
            <h2>Built like a practice that keeps <em>privilege</em>.</h2>
          </div>
          <div className="v1l-secure__list">
            {SECURE.map((s, i) => (<Reveal className="v1l-secure__item" key={s} delay={i * 70}><i><I.check /></i><span>{s}</span></Reveal>))}
          </div>
        </div>
      </section>

      {/* PRICING */}
      <section className="v1l-pricing" id="pricing">
        <div className="v1l__wrap">
          <div className="v1l-benefits__head"><span className="v1l__eyebrow">Pricing</span><h2>Start free. Scale when you're ready.</h2></div>
          <div className="v1l-pricing__grid">
            {PLANS.map((p, i) => (
              <Reveal className={`v1l-plan ${p.feat ? 'v1l-plan--feat' : ''}`} key={p.name} delay={i * 90}>
                {p.feat && <span className="v1l-plan__badge">Most firms pick this</span>}
                <div className="v1l-plan__name">{p.name}</div>
                <div className="v1l-plan__price">{p.price}{p.unit && <span> {p.unit}</span>}</div>
                <ul>{p.items.map((it) => <li key={it}>{it}</li>)}</ul>
                <button className={`v1l__btn ${p.ghost ? 'v1l__btn--ghost' : 'v1l__btn--gold'}`} onClick={openDemo}>{p.cta}</button>
              </Reveal>
            ))}
          </div>
        </div>
      </section>

      {/* FAQ */}
      <section className="v1l-faq" id="faq">
        <div className="v1l__wrap">
          <div className="v1l-faq__grid">
            <div>
              <span className="v1l__eyebrow">Questions</span>
              <h2 className="v1l-row__t" style={{ fontSize: 34, marginTop: 16 }}>What advocates <em style={{ fontStyle: 'italic', color: 'var(--gold-deep)' }}>ask first</em>.</h2>
            </div>
            <div>
              {FAQ.map(([q, a], i) => (
                <div className={`v1l-faq__item ${faqOpen === i ? 'on' : ''}`} key={q}>
                  <button className="v1l-faq__q" onClick={() => setFaqOpen(faqOpen === i ? -1 : i)} aria-expanded={faqOpen === i}>
                    <span className="n">{String(i + 1).padStart(2, '0')}</span>
                    <span>{q}</span>
                    <span className="s">{faqOpen === i ? '−' : '+'}</span>
                  </button>
                  <div className="v1l-faq__a"><p>{a}</p></div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* FINAL CTA */}
      <section className="v1l-final">
        <div className="v1l__wrap">
          <span className="v1l__eyebrow">Begin</span>
          <h2>Open the chambers.</h2>
          <p>A free account, a real matter, your first court-ready draft on screen in under five minutes — or let us walk you through it.</p>
          <div className="v1l-final__cta">
            <button className="v1l__btn v1l__btn--gold" onClick={openDemo}>Book a demo <I.arrow /></button>
            <a href="#/signup" className="v1l__btn v1l__btn--ghost">Start free</a>
          </div>
        </div>
      </section>

      {/* FOOTER */}
      <footer className="v1l-foot">
        <div className="v1l__wrap">
          <div className="v1l-foot__grid">
            <div>
              <div className="v1l-brand"><span className="v1l-brand__seal">{SEAL}</span> Lexamplify</div>
              <p className="v1l-foot__blurb">The AI practice platform for Indian advocates. Drafting, contract review and case work — prepared by the tool, signed by you.</p>
              <div className="v1l-foot__socials">
                {/* TODO:brand — real social URLs */}
                <a href="#" aria-label="LinkedIn"><I.linkedin /></a>
                <a href="#" aria-label="Instagram"><I.instagram /></a>
                <a href="#" aria-label="X"><I.x /></a>
              </div>
            </div>
            <div className="v1l-foot__col"><b>Product</b><a href="#practice">What it does</a><a href="#india">Built for India</a><a href="#pricing">Pricing</a><a href="#/signup">Start free</a></div>
            <div className="v1l-foot__col"><b>Company</b><a href="#">About</a><a href="#">Blog</a><a href="#" onClick={(e) => { e.preventDefault(); openDemo(); }}>Book a demo</a><a href="mailto:hello@lexamplify.com">Contact</a></div>
            <div className="v1l-foot__col"><b>Legal</b><a href="#/privacy">Privacy</a><a href="#/terms">Terms</a><a href="#/data-handling">Data handling</a><a href="#/refunds">Refunds</a></div>
          </div>
          <div className="v1l-foot__bar">
            <span>© {new Date().getFullYear()} Lexamplify · Made in India, for Indian advocates</span>
            <span>Hosted in India</span>
          </div>
        </div>
      </footer>

      {demo && <DemoModal onClose={() => setDemo(false)} />}
    </div>
  );
}

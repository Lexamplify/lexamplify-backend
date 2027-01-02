import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import * as Ic from '../icons.jsx';
import BrandMark from '../components/BrandMark.jsx';
import DemoModalHost, { openDemo } from '../components/DemoModal.jsx';
import FeatureShowcase from './FeatureShowcase.jsx';
import HeroFilm from './HeroFilm.jsx';
import { OfferMarquee } from '../components/onboarding/BetaOfferBanners.jsx';

/*
 * Public landing page shown to unauthenticated visitors at `/`.
 * Reuses the editorial copy and section structure of the old marketing
 * suite but is rewritten against our luxury-system.css tokens — ink / paper /
 * accent (gold) / rule / --font-serif / lx-* classes. No tailwind, no old
 * marketing/*.jsx components.
 */

const CONTACT_EMAIL = 'hello@lexamplify.in';

const MODULES = [
  { num: '01', title: 'Drafting', body: 'Notices, replies, affidavits, bail applications, plaints — drafted from your matter file, in the form your registry accepts.' },
  { num: '02', title: 'Contract review', body: 'Risk clauses, missing protections and non-standard terms — surfaced in minutes, each traced to the exact line.' },
  { num: '03', title: 'Virtual courtroom', body: 'Rehearse before you walk in. The bench tests your facts and opposing counsel argues back — so nothing catches you cold in court.' },
  { num: '04', title: 'Document hub', body: 'Every document your chambers has handled — searchable in-page, auto-filed by type, shared one person at a time.' },
  { num: '05', title: 'Conflict checks', body: 'Clear the parties before you take the matter. Catch contradictions across the papers before you sign.' },
  { num: '06', title: 'Practice management', body: 'Clients, matters, hearings, team roles and a full audit trail — your whole firm on one screen.' },
];

const STEPS = [
  { num: '01', title: 'Open a matter', body: 'Add the client, court and case number. Lexamplify builds the workspace.' },
  { num: '02', title: 'Hand over the facts', body: 'Paste the brief, upload the FIR, attach the contract. It reads every page — you never re-key.' },
  { num: '03', title: 'Draft, review, sign', body: 'The tool prepares the work. You revise it and sign it. Nothing leaves your chambers without you.' },
];

const FAQ = [
  ['Does LexAmplify replace the advocate?', 'No. It prepares drafts and reviews for an advocate to read, change and sign. Nothing leaves your hands without you.'],
  ['Will it invent names, dates or amounts?', 'It drafts from your matter file and what you enter. Anything it cannot find, it asks you for. Skipped answers stay visibly bracketed in the draft so nothing can slip through.'],
  ['How do we sign in?', 'With email and password, or with Google. Mobile one-time codes are being switched on; authenticator-app two-step sign-in is available today.'],
  ['Can a whole firm use it?', 'Yes. Organisation, team and matter workspaces, so people see only what they should and conflicts are checked across the firm.'],
  ['Is my data secure?', 'HttpOnly cookies, CSRF protection, authenticator-app 2FA, careful password reset with single-use links, and audit logs on every change.'],
  ['Where is our data kept?', 'In India. Ask us for the detailed data-handling note before you roll anything out — we send it in writing.'],
];

function useInView(threshold = 0.2) {
  const ref = useRef(null);
  const [inView, setInView] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const reduce = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches;
    if (reduce) { setInView(true); return undefined; }
    const io = new IntersectionObserver(([e]) => {
      if (e.isIntersecting) { setInView(true); io.disconnect(); }
    }, { threshold });
    io.observe(el);
    return () => io.disconnect();
  }, [threshold]);
  return [ref, inView];
}

export function Navbar() {
  const [menuOpen, setMenuOpen] = useState(false);
  const close = () => setMenuOpen(false);
  return (
    <header className="lx-landing-nav">
      <div className="lx-landing-nav__inner">
        <Link to="/" className="lx-landing-brand" onClick={close}>
          <span className="lx-landing-brand__mark"><BrandMark size={26} /></span>
          <span className="lx-landing-brand__word">Lexamplify</span>
        </Link>
        <nav className="lx-landing-nav__links" aria-label="Primary">
          <Link to="/features">What it does</Link>
          <Link to="/how">How it works</Link>
          <Link to="/faq">FAQ</Link>
        </nav>
        <div className="lx-landing-nav__cta">
          <Link to="/login" className="lx-btn lx-btn--ghost lx-btn--sm">Sign in</Link>
          <button type="button" className="lx-btn lx-btn--ghost lx-btn--sm" onClick={openDemo}>Book a demo</button>
          <Link to="/signup" className="lx-btn lx-btn--gold lx-btn--sm">Start free</Link>
        </div>
        <button
          type="button"
          className="lx-landing-nav__burger"
          aria-label={menuOpen ? 'Close menu' : 'Open menu'}
          aria-expanded={menuOpen}
          onClick={() => setMenuOpen((v) => !v)}
        >
          <span /><span /><span />
        </button>
      </div>
      {menuOpen && (
        <nav className="lx-landing-nav__mobile" aria-label="Mobile" onClick={close}>
          <Link to="/features">What it does</Link>
          <Link to="/how">How it works</Link>
          <Link to="/faq">FAQ</Link>
          <Link to="/login" className="lx-btn lx-btn--ghost">Sign in</Link>
          <button type="button" className="lx-btn lx-btn--ghost" onClick={openDemo}>Book a demo</button>
          <Link to="/signup" className="lx-btn lx-btn--gold">Start free</Link>
        </nav>
      )}
      <DemoModalHost />
    </header>
  );
}

function Hero() {
  return (
    <section className="lx-hero lx-hero--split">
      <div className="lx-hero__grid">
        <div className="lx-hero__col">
          <span className="ph__eyebrow">The AI practice platform for Indian advocates</span>
          <h1 className="lx-hero__title lx-hero__title--l">
            A junior<br />
            who <em>never</em> sleeps.
          </h1>
          <p className="lx-hero__sub lx-hero__sub--l">
            Lexamplify drafts, researches and files alongside you — grounded in
            Indian law, ready any hour. You revise, you sign, you appear. Nothing
            leaves your chambers without you.
          </p>
          <div className="lx-hero__cta lx-hero__cta--l">
            <Link to="/signup" className="lx-btn lx-btn--gold">
              <Ic.Sparkle size={15} /> Start free
            </Link>
            <button type="button" className="lx-btn lx-btn--ghost" onClick={openDemo}>
              Book a demo
            </button>
          </div>
          <p className="lx-hero__signin lx-hero__signin--l">
            Already have an account? <Link to="/login">Sign in</Link>
          </p>
          <div className="lx-hero__trust lx-hero__trust--l">
            <span>Hosted in India</span>
            <span className="dot" />
            <span>Advocate-signed, not AI-signed</span>
            <span className="dot" />
            <span>Audit trail on every change</span>
          </div>
        </div>
        <div className="lx-hero__col lx-hero__col--right">
          <HeroFilm />
        </div>
      </div>
    </section>
  );
}

function ProductTour() {
  const [playing, setPlaying] = useState(false);
  const videoRef = useRef(null);
  const start = () => {
    setPlaying(true);
    requestAnimationFrame(() => {
      const v = videoRef.current;
      if (v) {
        try { v.currentTime = 0; } catch { /* noop */ }
        v.play().catch(() => {});
      }
    });
  };
  return (
    <section id="tour" className="lx-section lx-section--alt lx-tour">
      <div className="lx-section__inner">
        <div className="lx-section__head">
          <span className="ph__eyebrow">The full tour</span>
          <h2 className="lx-section__h">See Lexamplify <em>in action</em>.</h2>
          <p className="lx-section__sub">
            Four minutes, end to end — drafting, legal research, the AI assistant,
            deadlines, contract review and your whole firm in sync. Voiced walkthrough.
          </p>
        </div>
        <div className={`lx-tour__frame${playing ? ' is-playing' : ''}`}>
          <div className="lx-tour__chrome" aria-hidden="true">
            <span className="lx-tour__dot" />
            <span className="lx-tour__dot" />
            <span className="lx-tour__dot" />
            <span className="lx-tour__url">app.lexamplify.com</span>
          </div>
          <div className="lx-tour__stage">
            <video
              ref={videoRef}
              className="lx-tour__video"
              src="/media/product-intro-ryan-125x-16x9.mp4"
              poster="/media/product-intro-poster.jpg"
              controls={playing}
              preload="none"
              playsInline
            />
            {!playing && (
              <button type="button" className="lx-tour__play" onClick={start} aria-label="Play the product tour">
                <span className="lx-tour__playicon" aria-hidden="true">
                  <svg viewBox="0 0 24 24" width="30" height="30" fill="currentColor">
                    <path d="M8 5.5v13l11-6.5-11-6.5z" />
                  </svg>
                </span>
                <span className="lx-tour__playlabel">Watch the tour</span>
                <span className="lx-tour__playmeta">3:24 · voiced walkthrough</span>
              </button>
            )}
          </div>
        </div>
      </div>
    </section>
  );
}

function Manifesto() {
  const [ref, inView] = useInView(0.25);
  return (
    <section ref={ref} className="lx-manifesto">
      <div className="lx-manifesto__inner">
        <span className="ph__eyebrow">§ 01.5 · The principle</span>
        <h2 className={`lx-manifesto__h ${inView ? 'is-in' : ''}`}>
          The advocate <em>signs</em>. The tool does <em className="muted">not</em>.
        </h2>
        <p className="lx-manifesto__sub">
          Lexamplify prepares the brief. Finds the citations. Flags the risk. Keeps the file in order.
          Everything beyond that is yours — your judgment, your voice, your signature on the page.
        </p>
      </div>
    </section>
  );
}

export function Modules() {
  return (
    <section id="modules" className="lx-section">
      <div className="lx-section__inner">
        <div className="lx-section__head">
          <span className="ph__eyebrow">§ 02 · What it does</span>
          <h2 className="lx-section__h">Six tools, one practice.</h2>
        </div>
        <div className="lx-modules">
          {MODULES.map((m) => (
            <article className="lx-module" key={m.num}>
              <div className="lx-module__num">{m.num}</div>
              <div className="lx-module__title">{m.title}</div>
              <p className="lx-module__body">{m.body}</p>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}

/* ── §03 How it works — scrubbed timeline ─────────────────
   Scroll progress through the section drives the gold line that
   connects step 1 → 2 → 3, and each step node fills+scales when
   its scroll point is reached. */
export function HowItWorks() {
  const sectionRef = useRef(null);
  const [progress, setProgress] = useState(0);

  useEffect(() => {
    const onScroll = () => {
      const el = sectionRef.current;
      if (!el) return;
      const rect = el.getBoundingClientRect();
      const vh = window.innerHeight;
      // progress goes 0 → 1 as the section crosses the viewport
      const p = Math.max(0, Math.min(1, 1 - (rect.top - vh * 0.1) / (rect.height + vh * 0.6)));
      setProgress(p);
    };
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  const stepProgress = (i) => Math.max(0, Math.min(1, (progress - i * 0.25) / 0.3));

  return (
    <section ref={sectionRef} id="how" className="lx-section lx-section--alt lx-how">
      <div className="lx-section__inner">
        <div className="lx-section__head">
          <span className="ph__eyebrow">§ 03 · How it works</span>
          <h2 className="lx-section__h">Three steps. Your first draft in <em>minutes</em>.</h2>
        </div>

        {/* Scrubbed timeline — line draws as you scroll */}
        <div className="lx-how__timeline" aria-hidden="true">
          <div className="lx-how__spine" />
          <div className="lx-how__fill" style={{ width: `${Math.min(progress * 110, 100)}%` }} />
          {STEPS.map((_, i) => (
            <div key={i} className={`lx-how__node ${stepProgress(i) > 0.5 ? 'is-on' : ''}`} style={{ left: `${16 + i * 34}%` }}>
              <span>{i + 1}</span>
            </div>
          ))}
        </div>

        <div className="lx-steps lx-steps--motion">
          {STEPS.map((s, i) => {
            const sp = stepProgress(i);
            return (
              <div className="lx-step lx-step--motion" key={s.num}
                   style={{ opacity: 0.3 + sp * 0.7, transform: `translateY(${(1 - sp) * 20}px) scale(${0.98 + sp * 0.02})` }}>
                <div className="lx-step__num">{s.num}</div>
                <div className="lx-step__title">{s.title}</div>
                <p className="lx-step__body">{s.body}</p>
              </div>
            );
          })}
        </div>
      </div>
    </section>
  );
}

/* ── §04 Built for Indian practice — stroke-draw underlines ─ */
export function BuiltForIndia() {
  const [ref, inView] = useInView(0.25);
  const forums = [
    { t: 'Supreme Court', s: 'SLP · Writ · Review', icon: 'SC' },
    { t: 'High Courts', s: 'Civil · Criminal · Writ', icon: 'HC' },
    { t: 'District Courts', s: 'Suits · Bail · Appeals', icon: 'DC' },
    { t: 'Tribunals', s: 'NCLT · NCDRC · DRT · ITAT', icon: 'TR' },
  ];
  return (
    <section ref={ref} className="lx-india">
      <div className="lx-india__inner">
        <span className="ph__eyebrow">§ 04 · Built for Indian practice</span>
        <h2 className="lx-india__h">
          IPC, BNS, CrPC, BNSS, Contract Act, Evidence Act, Arbitration Act —
          <em> cited correctly</em>, in the forms your registry actually accepts.
        </h2>
        <div className="lx-india__grid">
          {forums.map((f, i) => (
            <div className={`lx-forum ${inView ? 'is-in' : ''}`} key={f.t} style={{ transitionDelay: `${i * 140}ms` }}>
              <div className="lx-forum__icon">{f.icon}</div>
              <strong>{f.t}</strong>
              <span>{f.s}</span>
              <svg className="lx-forum__stroke" viewBox="0 0 100 6" preserveAspectRatio="none">
                <path d="M 2 3 Q 50 1, 98 3" fill="none" stroke="var(--accent)" strokeWidth="1.5" strokeLinecap="round" style={{ animationDelay: `${400 + i * 140}ms` }} />
              </svg>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

function PricingTeaser() {
  const [ref, inView] = useInView(0.2);
  return (
    <section ref={ref} className="lx-section lx-pricing-sec">
      <div className="lx-section__inner">
        <div className="lx-section__head">
          <span className="ph__eyebrow">§ 05 · Pricing</span>
          <h2 className="lx-section__h">Start free. Scale when you&apos;re ready.</h2>
        </div>
        {/* The offer belongs where someone is deciding what to pay, not across
            the top of every page. Dismissal is remembered separately from the
            in-app marquee, so closing it here does not hide that one. */}
        <OfferMarquee storageKey="lx:offer-marquee-pricing-dismissed" />
        <div className={`lx-pricing lx-pricing--motion ${inView ? 'is-in' : ''}`}>
          <div className="lx-plan">
            <div className="lx-plan__name">Solo</div>
            <div className="lx-plan__price">Free<span>/ advocate</span></div>
            <ul>
              <li>Up to 10 active matters</li>
              <li>All drafting + review tools</li>
              <li>50 AI drafts / month</li>
            </ul>
            <Link to="/signup" className="lx-btn lx-btn--ghost">Create account</Link>
          </div>
          <div className="lx-plan lx-plan--featured">
            <div className="lx-plan__badge">Most firms pick this</div>
            <div className="lx-plan__name">Chambers</div>
            <div className="lx-plan__price">₹2,499<span>/ advocate / month</span></div>
            <ul>
              <li>Unlimited matters &amp; clients</li>
              <li>Team workspaces, roles, audit log</li>
              <li>Unlimited AI drafts, cite-verify, priority support</li>
            </ul>
            <Link to="/signup" className="lx-btn lx-btn--gold">Start 14-day trial</Link>
          </div>
          <div className="lx-plan">
            <div className="lx-plan__name">Firm</div>
            <div className="lx-plan__price">Let's talk</div>
            <ul>
              <li>SSO, on-prem option, custom retention</li>
              <li>Private vector index for your library</li>
              <li>Named support engineer</li>
            </ul>
            <a href={`mailto:${CONTACT_EMAIL}?subject=LexAmplify%20Firm`} className="lx-btn lx-btn--ghost">Contact sales</a>
          </div>
        </div>
      </div>
    </section>
  );
}

export function FAQSection() {
  const [open, setOpen] = useState(0);
  const [ref, inView] = useInView(0.15);
  return (
    <section ref={ref} id="faq" className="lx-section lx-section--alt lx-faq-sec">
      <div className="lx-section__inner lx-faq">
        <div className="lx-faq__left">
          <span className="ph__eyebrow">§ 06 · Questions</span>
          <h2 className={`lx-section__h ${inView ? 'is-in' : ''}`}>What advocates <em>ask first</em>.</h2>
          <p className="lx-faq__contact">
            Something else?{' '}
            <a href={`mailto:${CONTACT_EMAIL}`}>Write to us</a>
            {' '}— we read every email ourselves.
          </p>
          {/* Little animated stamp — editorial accent */}
          <div className="lx-faq__stamp" aria-hidden="true">
            <svg viewBox="0 0 120 120">
              <circle cx="60" cy="60" r="52" fill="none" stroke="var(--accent)" strokeWidth="1" strokeDasharray="4 4" />
              <circle cx="60" cy="60" r="44" fill="none" stroke="var(--accent)" strokeWidth="0.5" />
              <text x="60" y="56" textAnchor="middle" fontFamily="var(--font-serif)" fontSize="12" fill="var(--accent-ink)" fontWeight="600">LEXAMPLIFY</text>
              <text x="60" y="72" textAnchor="middle" fontFamily="var(--font-mono)" fontSize="7" letterSpacing="2" fill="var(--accent-ink)">· VERIFIED ·</text>
            </svg>
          </div>
        </div>
        <div className="lx-faq__list">
          {FAQ.map(([q, a], i) => (
            <div className={`lx-faq__item ${open === i ? 'is-open' : ''}`} key={q}>
              <button type="button" onClick={() => setOpen(open === i ? -1 : i)} aria-expanded={open === i}>
                <span className="lx-faq__num">{String(i + 1).padStart(2, '0')}</span>
                <span className="lx-faq__q">{q}</span>
                <span className="lx-faq__chev">{open === i ? '−' : '+'}</span>
              </button>
              <div className="lx-faq__a"><p>{a}</p></div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

export function FinalCTA() {
  const [ref, inView] = useInView(0.25);
  return (
    <section ref={ref} className="lx-finalcta">
      <div className="lx-finalcta__inner">
        <span className="ph__eyebrow">§ 07 · Begin</span>
        <h2 className="lx-finalcta__h">Open the workspace.</h2>
        {/* Signature stroke that draws under the headline when in view */}
        <svg className={`lx-finalcta__sig ${inView ? 'is-in' : ''}`} viewBox="0 0 800 60" preserveAspectRatio="none" aria-hidden="true">
          <path d="M 20 40 Q 180 10, 320 36 T 620 32 Q 720 20, 780 36" fill="none" stroke="var(--accent)" strokeWidth="2" strokeLinecap="round" />
          <circle cx="780" cy="36" r="4" fill="var(--accent)" />
        </svg>
        <p className="lx-finalcta__sub">
          A free account, a real matter, your first court-ready draft on screen in under five minutes.
        </p>
        <div className="lx-finalcta__cta">
          <Link to="/signup" className="lx-btn lx-btn--gold">
            Create your account <Ic.Arrow size={14} />
          </Link>
          <button type="button" className="lx-finalcta__link" onClick={openDemo}>
            Book a demo →
          </button>
        </div>
        <p className="lx-finalcta__foot">Made in India · For Indian advocates</p>
      </div>
    </section>
  );
}

/* Ambient background — slow-drifting ink orbs behind a section.
   Pure CSS keyframes, no mouse tracking, no JS updates. */
export function AmbientMotion({ count = 3, seed = 'a' }) {
  return (
    <div className="ambient" aria-hidden="true">
      {Array.from({ length: count }).map((_, i) => (
        <span key={i} className={`ambient__orb ambient__orb--${seed}-${i}`} />
      ))}
    </div>
  );
}

export function Footer() {
  return (
    <footer className="lx-foot">
      <div className="lx-foot__inner">
        <div className="lx-foot__brandcol">
          <div className="lx-landing-brand">
            <span className="lx-landing-brand__mark"><BrandMark size={24} /></span>
            <span className="lx-landing-brand__word">Lexamplify</span>
          </div>
          <p className="lx-foot__blurb">
            The AI practice platform for Indian advocates. Court-ready drafts,
            clause-by-clause contract review, and your whole practice in one place.
            The tool prepares — you sign.
          </p>
          <button type="button" className="lx-btn lx-btn--gold lx-btn--sm" onClick={openDemo}>
            <Ic.Sparkle size={14} /> Book a demo
          </button>
        </div>

        <nav className="lx-foot__cols" aria-label="Footer">
          <div className="lx-foot__col">
            <h4>Product</h4>
            <Link to="/features">What it does</Link>
            <Link to="/how">How it works</Link>
            <Link to="/signup">Start free</Link>
            <button type="button" className="lx-foot__linkbtn" onClick={openDemo}>Book a demo</button>
          </div>
          <div className="lx-foot__col">
            <h4>Company</h4>
            <Link to="/faq">FAQ</Link>
            <a href={`mailto:${CONTACT_EMAIL}`}>Contact</a>
            <a href={`mailto:${CONTACT_EMAIL}?subject=LexAmplify%20Firm`}>Talk to sales</a>
          </div>
          <div className="lx-foot__col">
            <h4>Legal</h4>
            <Link to="/privacy">Privacy</Link>
            <Link to="/terms">Terms</Link>
            <Link to="/data-handling">Data handling</Link>
            <Link to="/refunds">Refunds</Link>
          </div>
        </nav>
      </div>

      <div className="lx-foot__bar">
        <span>© {new Date().getFullYear()} Lexamplify</span>
        <span className="lx-foot__sep" aria-hidden="true">·</span>
        <span>Hosted in India</span>
        <span className="lx-foot__sep" aria-hidden="true">·</span>
        <span>Advocate-signed, not AI-signed</span>
      </div>
    </footer>
  );
}

export default function Landing() {
  useEffect(() => {
    document.title = 'Lexamplify — Drafting, contract review and case work for Indian advocates';
    // Deep-link from the outreach email: ?watch=tour scrolls to the product
    // video. HashRouter owns the URL fragment, so we use a query param here
    // instead of a plain #tour anchor (which the router would treat as a route).
    try {
      if (new URLSearchParams(window.location.search).get('watch') === 'tour') {
        setTimeout(() => {
          document.getElementById('tour')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }, 450);
      }
    } catch { /* ignore */ }
  }, []);
  return (
    <div className="lx-landing">
      <Navbar />
      <main>
        <Hero />
        <Manifesto />
        <ProductTour />
        <FeatureShowcase />
        <HowItWorks />
        <BuiltForIndia />
        <PricingTeaser />
        <FAQSection />
        <FinalCTA />
      </main>
      <Footer />
    </div>
  );
}

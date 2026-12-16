import { useEffect } from 'react';
import { Link, useParams } from 'react-router-dom';
import BrandMark from '../../components/BrandMark.jsx';
import { LEGAL_DOCS, LEGAL_ORDER, LAST_UPDATED, LEGAL_CONTACT } from './legalContent.js';
import './legal.css';

// Renders any of the four legal documents from legalContent.js. Public route —
// no auth. Used for /privacy, /terms, /data-handling, /refunds. Accepts either
// a `slug` prop (explicit route) or the :slug route param.
export default function LegalPage({ slug: slugProp }) {
  const params = useParams();
  const slug = slugProp || params.slug;
  const doc = LEGAL_DOCS[slug];

  useEffect(() => { window.scrollTo(0, 0); }, [slug]);
  useEffect(() => {
    if (doc) document.title = `${doc.title} · LexAmplify`;
  }, [doc]);

  if (!doc) {
    return (
      <div className="lxl">
        <div className="lxl-wrap" style={{ textAlign: 'center', paddingTop: 80 }}>
          <h1>Page not found</h1>
          <p>We couldn't find that page. <Link to="/">Return home</Link>.</p>
        </div>
      </div>
    );
  }

  const others = LEGAL_ORDER.filter((s) => s !== slug);

  return (
    <div className="lxl">
      <header className="lxl-top">
        <Link to="/" className="lxl-top__brand">
          <BrandMark size={22} />
          <span>Lexamplify</span>
        </Link>
        <Link to="/" className="lxl-top__back">← Back to site</Link>
      </header>

      <main className="lxl-wrap">
        <div className="lxl-hd">
          <span className="lxl-kicker">Legal</span>
          <h1>{doc.title}</h1>
          <p className="lxl-updated">Last updated {LAST_UPDATED}</p>
          {doc.intro && <p className="lxl-intro">{doc.intro}</p>}
        </div>

        <nav className="lxl-toc" aria-label="On this page">
          <span className="lxl-toc__label">On this page</span>
          <ol>
            {doc.sections.map((s) => (
              <li key={s.id}><a href={`#${s.id}`}>{s.heading}</a></li>
            ))}
          </ol>
        </nav>

        <article className="lxl-body">
          {doc.sections.map((s) => (
            <section key={s.id} id={s.id} className="lxl-sec">
              <h2>{s.heading}</h2>
              {s.body.map((b, i) =>
                typeof b === 'string'
                  ? <p key={i}>{b}</p>
                  : (
                    <ul key={i}>
                      {b.list.map((li, j) => <li key={j}>{li}</li>)}
                    </ul>
                  )
              )}
            </section>
          ))}
        </article>

        <footer className="lxl-foot">
          <div className="lxl-foot__cross">
            <span>Related</span>
            {others.map((s) => (
              <Link key={s} to={`/${s}`}>{LEGAL_DOCS[s].title}</Link>
            ))}
          </div>
          <p className="lxl-foot__contact">
            Questions? Write to <a href={`mailto:${LEGAL_CONTACT}`}>{LEGAL_CONTACT}</a>.
          </p>
          <p className="lxl-foot__meta">© {new Date().getFullYear()} Lexamplify · Hosted in India</p>
        </footer>
      </main>
    </div>
  );
}

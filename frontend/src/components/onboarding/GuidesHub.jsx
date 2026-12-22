// LexAmplify — Interactive Guides hub.
//
// A modal catalogue of every feature walkthrough. For each one the user can
// either READ the guide (numbered steps) or PLAY the walkthrough (the engine
// drives the real screens and fills a sample, pausing before anything saves).
import { useState } from 'react';
import useOnboardingStore from '../../stores/useOnboardingStore.js';
import { WALKTHROUGH_CATEGORIES } from '../demo/walkthroughs.js';
import '../../styles/guides-hub.css';

function play(id, close) {
  window.dispatchEvent(new CustomEvent('lx:play-walkthrough', { detail: { id } }));
  close();
}

export default function GuidesHub() {
  const { guidesOpen, closeGuides } = useOnboardingStore();
  const [reading, setReading] = useState(null); // a walkthrough object, or null

  if (!guidesOpen) return null;

  const close = () => { setReading(null); closeGuides(); };

  return (
    <div className="lxg-overlay" onMouseDown={(e) => { if (e.target === e.currentTarget) close(); }}>
      <div className="lxg-panel" role="dialog" aria-label="Interactive guides">
        <header className="lxg-head">
          <div>
            <div className="lxg-kicker">Interactive guides</div>
            <h2 className="lxg-title">{reading ? reading.label : 'Learn LexAmplify, step by step'}</h2>
            {!reading && <p className="lxg-sub">Read a guide, or press Play to watch each tool fill itself in — you click Save.</p>}
          </div>
          <button type="button" className="lxg-x" onClick={close} aria-label="Close">×</button>
        </header>

        {!reading ? (
          <div className="lxg-body">
            {WALKTHROUGH_CATEGORIES.map((group) => (
              <section className="lxg-group" key={group.category}>
                <div className="lxg-group-h">{group.category}</div>
                <div className="lxg-grid">
                  {group.items.map((w) => (
                    <div className="lxg-card" key={w.id}>
                      <div className="lxg-card-top">
                        <span className="lxg-icon" aria-hidden="true">{w.icon}</span>
                        <div>
                          <div className="lxg-card-t">{w.label}</div>
                          <div className="lxg-card-b">{w.blurb}</div>
                        </div>
                      </div>
                      <div className="lxg-card-actions">
                        <button type="button" className="lxg-btn lxg-btn--ghost" onClick={() => setReading(w)}>Read guide</button>
                        <button type="button" className="lxg-btn lxg-btn--play" onClick={() => play(w.id, close)}>
                          <svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M8 5v14l11-7z" /></svg>
                          Play walkthrough
                        </button>
                      </div>
                    </div>
                  ))}
                </div>
              </section>
            ))}
          </div>
        ) : (
          <div className="lxg-body">
            <button type="button" className="lxg-back" onClick={() => setReading(null)}>← All guides</button>
            <ol className="lxg-steps">
              {reading.guide.map((s, i) => (
                <li className="lxg-step" key={i}>
                  <span className="lxg-step-n">{i + 1}</span>
                  <div><div className="lxg-step-t">{s.t}</div><div className="lxg-step-b">{s.b}</div></div>
                </li>
              ))}
            </ol>
            <div className="lxg-read-foot">
              <button type="button" className="lxg-btn lxg-btn--play lxg-btn--lg" onClick={() => play(reading.id, close)}>
                <svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M8 5v14l11-7z" /></svg>
                Play this walkthrough
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}

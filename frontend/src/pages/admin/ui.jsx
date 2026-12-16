// Admin design-system primitives — the shared motion + UI vocabulary every
// admin page is built from. One place defines the entrance choreography, the
// count-up, the skeletons and the small animated atoms, so the whole console
// moves as one system. Built on `motion` (motion/react) + lucide-react.
import { useEffect, useRef, useState } from 'react';
import { motion } from 'motion/react';

// ── Motion variants ──────────────────────────────────────────────────────────
// A gentle, confident rise+fade. Used for page sections and list items.
export const EASE = [0.22, 1, 0.36, 1]; // easeOutExpo-ish

export const pageV = {
  hidden: { opacity: 0, y: 8 },
  show: { opacity: 1, y: 0, transition: { duration: 0.35, ease: EASE, when: 'beforeChildren', staggerChildren: 0.05 } },
  exit: { opacity: 0, y: -6, transition: { duration: 0.18, ease: 'easeIn' } },
};

export const riseV = {
  hidden: { opacity: 0, y: 12 },
  show: { opacity: 1, y: 0, transition: { duration: 0.4, ease: EASE } },
};

export const staggerV = {
  hidden: {},
  show: { transition: { staggerChildren: 0.055, delayChildren: 0.04 } },
};

// ── Wrappers ─────────────────────────────────────────────────────────────────
// A page body that fades/rises its children in sequence.
export function Page({ children, className = '' }) {
  return (
    <motion.div variants={pageV} initial="hidden" animate="show" exit="exit" className={className}>
      {children}
    </motion.div>
  );
}

// A single element that rises in. `as` lets it be a section/li/div.
export function Reveal({ children, className = '', style, as = 'div' }) {
  const M = motion[as] || motion.div;
  return <M variants={riseV} className={className} style={style}>{children}</M>;
}

// A grid/list whose direct <Reveal> children stagger in.
export function Stagger({ children, className = '', style }) {
  return (
    <motion.div variants={staggerV} initial="hidden" animate="show" className={className} style={style}>
      {children}
    </motion.div>
  );
}

// ── Count-up number (rAF, respects reduced motion) ──────────────────────────
export function CountUp({ value = 0, duration = 900, className, suffix = '' }) {
  const [n, setN] = useState(0);
  const ref = useRef({ raf: 0, start: 0 });
  useEffect(() => {
    const target = Number(value) || 0;
    const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduce || target === 0) { setN(target); return undefined; }
    const from = 0;
    ref.current.start = performance.now();
    const tick = (now) => {
      const t = Math.min(1, (now - ref.current.start) / duration);
      const eased = 1 - Math.pow(1 - t, 3); // easeOutCubic
      setN(Math.round(from + (target - from) * eased));
      if (t < 1) ref.current.raf = requestAnimationFrame(tick);
    };
    ref.current.raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(ref.current.raf);
  }, [value, duration]);
  return <span className={className}>{n.toLocaleString()}{suffix}</span>;
}

// ── Skeleton loaders ─────────────────────────────────────────────────────────
export function Skeleton({ w = '100%', h = 14, r = 8, style }) {
  return <span className="adm-sk" style={{ width: w, height: h, borderRadius: r, ...style }} />;
}

export function SkeletonKpis({ n = 4 }) {
  return (
    <div className="adm-kpis">
      {Array.from({ length: n }).map((_, i) => (
        <div className="adm-kpi" key={i}>
          <Skeleton w={64} h={30} />
          <div style={{ marginTop: 10 }}><Skeleton w="70%" h={11} /></div>
        </div>
      ))}
    </div>
  );
}

export function SkeletonRows({ n = 6, cols = 6 }) {
  return (
    <div className="adm-card" style={{ padding: 0, overflow: 'hidden' }}>
      {Array.from({ length: n }).map((_, i) => (
        <div key={i} style={{ display: 'flex', gap: 16, padding: '14px 16px', borderBottom: '1px solid var(--rule)' }}>
          {Array.from({ length: cols }).map((__, j) => (
            <Skeleton key={j} w={j === 0 ? 180 : `${50 + (j * 7) % 40}px`} h={12} />
          ))}
        </div>
      ))}
    </div>
  );
}

// ── Animated status dot ──────────────────────────────────────────────────────
export function PulseDot({ tone = 'ok' }) {
  return (
    <span className={`adm-dot adm-dot--${tone}`}>
      {tone === 'ok' && <span className="adm-dot__ping" />}
    </span>
  );
}

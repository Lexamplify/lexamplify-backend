// Lightweight inline-SVG charts for the admin portal — no charting dependency.
// All colours come from CSS tokens so they stay on-brand and theme-correct.

export function LineChart({ data = [], height = 160, stroke = 'var(--accent)' }) {
  // data: [{date, count}]
  const w = 640;
  const h = height;
  const pad = { t: 12, r: 10, b: 20, l: 24 };
  const n = data.length || 1;
  const max = Math.max(1, ...data.map((d) => d.count));
  const ix = (i) => pad.l + (i * (w - pad.l - pad.r)) / Math.max(1, n - 1);
  const iy = (v) => pad.t + (h - pad.t - pad.b) * (1 - v / max);
  const pts = data.map((d, i) => `${ix(i)},${iy(d.count)}`).join(' ');
  const area = data.length
    ? `M ${ix(0)},${iy(0)} L ${data.map((d, i) => `${ix(i)},${iy(d.count)}`).join(' L ')} L ${ix(n - 1)},${iy(0)} Z`
    : '';
  return (
    <svg viewBox={`0 0 ${w} ${h}`} width="100%" height={h} role="img" aria-label="Signups over time" preserveAspectRatio="none">
      {[0, 0.5, 1].map((g) => (
        <line key={g} x1={pad.l} x2={w - pad.r} y1={pad.t + (h - pad.t - pad.b) * g} y2={pad.t + (h - pad.t - pad.b) * g}
          stroke="var(--rule)" strokeWidth="1" />
      ))}
      {area && <path d={area} fill="var(--accent)" opacity="0.08" />}
      {data.length > 1 && <polyline points={pts} fill="none" stroke={stroke} strokeWidth="2.5" strokeLinejoin="round" strokeLinecap="round" />}
      {data.map((d, i) => d.count > 0 && (
        <circle key={i} cx={ix(i)} cy={iy(d.count)} r="2.6" fill={stroke}>
          <title>{d.date}: {d.count}</title>
        </circle>
      ))}
      <text x={pad.l} y={pad.t + 4} fontSize="10" fill="var(--muted)">{max}</text>
      <text x={pad.l} y={h - 6} fontSize="10" fill="var(--muted)">{data[0]?.date?.slice(5) || ''}</text>
      <text x={w - pad.r} y={h - 6} fontSize="10" fill="var(--muted)" textAnchor="end">{data[data.length - 1]?.date?.slice(5) || ''}</text>
    </svg>
  );
}

const SWATCH = { free: '#8C9099', pro: 'var(--accent)', firm: 'var(--ink)', trialing: 'var(--warn)', active: 'var(--ok)', past_due: 'var(--warn)', canceled: 'var(--risk)', blocked: 'var(--risk)', suspended: 'var(--warn)', none: '#B8BDC6' };

export function BarRows({ data = {}, order = null }) {
  // data: { label: count }
  const entries = order ? order.filter((k) => k in data).map((k) => [k, data[k]]) : Object.entries(data);
  const max = Math.max(1, ...entries.map(([, v]) => v));
  if (!entries.length) return <div className="lx-empty" style={{ padding: 16 }}>No data yet.</div>;
  return (
    <div className="admin-bars">
      {entries.map(([k, v]) => (
        <div className="admin-bars__row" key={k}>
          <span className="admin-bars__label">{k}</span>
          <span className="admin-bars__track">
            <span className="admin-bars__fill" style={{ width: `${(v / max) * 100}%`, background: SWATCH[k] || 'var(--accent)' }} />
          </span>
          <span className="admin-bars__val">{v}</span>
        </div>
      ))}
    </div>
  );
}

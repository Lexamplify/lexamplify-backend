import { useNavigate } from 'react-router-dom';
import * as Ic from '../icons.jsx';

/* Shown for any unknown route (the Shell catch-all). Previously an unknown URL
   silently rendered the Today page, which hid broken links and made typos look
   like a working-but-empty screen. A clear 404 with a way back is honest. */
export default function NotFound() {
  const navigate = useNavigate();
  return (
    <div className="lx-page" style={{ maxWidth: 560, margin: '0 auto' }}>
      <div className="lx-card lx-card--pad" style={{ textAlign: 'center', padding: '56px 28px' }}>
        <div style={{ fontFamily: 'var(--font-serif)', fontSize: 52, fontWeight: 600, color: 'var(--accent)', lineHeight: 1 }}>404</div>
        <h2 style={{ fontFamily: 'var(--font-serif)', fontWeight: 500, fontSize: 24, margin: '14px 0 8px' }}>This page could not be found</h2>
        <p className="lx-muted" style={{ margin: '0 0 24px', fontSize: 14.5, lineHeight: 1.6 }}>
          The page you are looking for doesn’t exist or may have moved. Check the address, or head back to your workspace.
        </p>
        <div style={{ display: 'flex', gap: 10, justifyContent: 'center', flexWrap: 'wrap' }}>
          <button className="lx-btn lx-btn--primary lx-btn--sm" onClick={() => navigate('/start')}><Ic.Today size={14} /> Go to workspace</button>
          <button className="lx-btn lx-btn--ghost lx-btn--sm" onClick={() => navigate(-1)}>← Go back</button>
        </div>
      </div>
    </div>
  );
}

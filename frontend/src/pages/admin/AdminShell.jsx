import { Suspense } from 'react';
import { NavLink, Outlet, Link } from 'react-router-dom';
import * as Ic from '../../icons.jsx';
import { useAuth } from '../../context/AuthContext.jsx';
import ImpersonationBanner from '../../components/ImpersonationBanner.jsx';
import './admin.css';

const NAV = [
  { to: '/admin', label: 'Dashboard', Icon: Ic.Today, end: true },
  { to: '/admin/users', label: 'Users', Icon: Ic.Users },
  { to: '/admin/analytics', label: 'Analytics', Icon: Ic.Sparkle },
  { to: '/admin/system', label: 'System', Icon: Ic.Scale },
  { to: '/admin/audit', label: 'Audit log', Icon: Ic.Doc },
];

export default function AdminShell() {
  const { user } = useAuth();
  return (
    <div className="adm">
      <aside className="adm-rail">
        <div className="adm-rail__brand">
          <div className="adm-rail__badge">L</div>
          <div><b>LexAmplify</b><span>Admin</span></div>
        </div>
        <nav className="adm-rail__nav">
          {NAV.map(({ to, label, Icon, end }) => (
            <NavLink key={to} to={to} end={end} className={({ isActive }) => `adm-rail__link ${isActive ? 'is-active' : ''}`}>
              <Icon /><span>{label}</span>
            </NavLink>
          ))}
        </nav>
        <div className="adm-rail__foot">
          <div className="adm-rail__me"><b>{user?.name || 'Admin'}</b>{user?.email}</div>
          <Link to="/start" className="adm-rail__back">
            <Ic.Undo /><span>Back to app</span>
          </Link>
        </div>
      </aside>

      <div className="adm-main">
        <ImpersonationBanner />
        <div className="adm-scroll">
          <Suspense fallback={<div className="adm-loading">Loading…</div>}>
            <Outlet />
          </Suspense>
        </div>
      </div>
    </div>
  );
}

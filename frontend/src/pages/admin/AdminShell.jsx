import { Suspense } from 'react';
import { NavLink, Outlet, Link, useLocation } from 'react-router-dom';
import { motion, AnimatePresence } from 'motion/react';
import {
  LayoutDashboard, Users, BarChart3, Activity, ScrollText,
  ArrowLeft, Scale, Cpu, CreditCard, Megaphone, Gift,
} from 'lucide-react';
import { useAuth } from '../../context/AuthContext.jsx';
import ImpersonationBanner from '../../components/ImpersonationBanner.jsx';
import { EASE } from './ui.jsx';
import './admin.css';

const NAV = [
  { to: '/admin', label: 'Dashboard', Icon: LayoutDashboard, end: true },
  { to: '/admin/users', label: 'Users', Icon: Users },
  { to: '/admin/analytics', label: 'Analytics', Icon: BarChart3 },
  { to: '/admin/ai-usage', label: 'AI usage', Icon: Cpu },
  { to: '/admin/referrals', label: 'Referrals', Icon: Gift },
  { to: '/admin/billing', label: 'Billing', Icon: CreditCard },
  { to: '/admin/outreach', label: 'Outreach', Icon: Megaphone },
  { to: '/admin/system', label: 'System', Icon: Activity },
  { to: '/admin/audit', label: 'Audit log', Icon: ScrollText },
];

function RailLink({ to, label, Icon, end }) {
  return (
    <NavLink to={to} end={end} className={({ isActive }) => `adm-rail__link ${isActive ? 'is-active' : ''}`}>
      {({ isActive }) => (
        <>
          {isActive && (
            <motion.span
              layoutId="adm-rail-active"
              className="adm-rail__active"
              transition={{ type: 'spring', stiffness: 520, damping: 42 }}
            />
          )}
          <Icon size={18} strokeWidth={2} />
          <span>{label}</span>
        </>
      )}
    </NavLink>
  );
}

export default function AdminShell() {
  const { user } = useAuth();
  const location = useLocation();
  return (
    <div className="adm">
      <motion.aside
        className="adm-rail"
        initial={{ x: -24, opacity: 0 }}
        animate={{ x: 0, opacity: 1 }}
        transition={{ duration: 0.4, ease: EASE }}
      >
        <div className="adm-rail__brand">
          <div className="adm-rail__badge"><Scale size={17} strokeWidth={2.4} /></div>
          <div><b>LexAmplify</b><span>Admin</span></div>
        </div>
        <nav className="adm-rail__nav">
          {NAV.map((item) => <RailLink key={item.to} {...item} />)}
        </nav>
        <div className="adm-rail__foot">
          <div className="adm-rail__me"><b>{user?.name || 'Admin'}</b>{user?.email}</div>
          <Link to="/start" className="adm-rail__back">
            <ArrowLeft size={16} /><span>Back to app</span>
          </Link>
        </div>
      </motion.aside>

      <div className="adm-main">
        <ImpersonationBanner />
        <div className="adm-scroll">
          <Suspense fallback={<div className="adm-loading">Loading…</div>}>
            <AnimatePresence mode="wait">
              <div key={location.pathname} style={{ minHeight: '60vh' }}>
                <Outlet />
              </div>
            </AnimatePresence>
          </Suspense>
        </div>
      </div>
    </div>
  );
}

import { useState } from 'react';
import { useAuth } from '../context/AuthContext.jsx';
import { stopImpersonation } from '../services/adminApi.js';

/**
 * Sticky banner shown whenever the current session was minted by an admin via
 * "log in as user" (GET /api/auth/me returns user.impersonated_by). It renders
 * inside both the normal app Shell and the AdminShell, so an admin always has a
 * one-click way back to their own account from anywhere.
 */
export default function ImpersonationBanner() {
  const { user, refreshSession } = useAuth();
  const [busy, setBusy] = useState(false);
  if (!user?.impersonated_by) return null;

  const stop = async () => {
    setBusy(true);
    try {
      await stopImpersonation();
      await refreshSession();
      window.location.hash = '#/admin/users';
    } catch (e) {
      alert(e.message || 'Could not stop impersonation.');
      setBusy(false);
    }
  };

  return (
    <div className="imp-banner">
      <span>
        Viewing as <b>{user.name || user.email}</b> &nbsp;·&nbsp; impersonated by {user.impersonated_by}
      </span>
      <button type="button" onClick={stop} disabled={busy}>
        {busy ? 'Returning…' : 'Stop & return to admin'}
      </button>
    </div>
  );
}

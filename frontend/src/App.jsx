import { useState, useEffect } from 'react';
import { HashRouter, Routes, Route, Navigate } from 'react-router-dom';
import { AuthProvider, useAuth } from './context/AuthContext.jsx';
import ErrorBoundary from './components/ErrorBoundary.jsx';
import ConnectionBanner from './components/ConnectionBanner.jsx';
import CookieConsent from './components/CookieConsent.jsx';

// Shared splash that stops staring blankly after 8 seconds and offers a
// retry — otherwise a backend-down local-dev scenario pins the UI on
// "Opening your chambers…" forever while AuthContext retries.
function OpeningSplash({ onRetry }) {
  const [stalled, setStalled] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setStalled(true), 6000);
    return () => clearTimeout(t);
  }, []);
  return (
    <div style={{ minHeight: '100vh', display: 'grid', placeItems: 'center', background: 'var(--bg)', color: 'var(--muted)', fontFamily: 'var(--font-serif)', fontSize: 16, padding: 24 }}>
      <div style={{ textAlign: 'center', maxWidth: 420 }}>
        <div>Opening your chambers…</div>
        {stalled && (
          <div style={{ marginTop: 22, fontSize: 13, lineHeight: 1.6 }}>
            <div style={{ color: 'var(--ink)', fontWeight: 500, marginBottom: 6 }}>
              This is taking a little longer than usual.
            </div>
            <div>
              We’re still waiting for the server. You are not signed out — this
              keeps retrying on its own, and your workspace will appear as soon
              as it answers.
            </div>
            <button
              type="button"
              onClick={() => { if (onRetry) onRetry(); else window.location.reload(); }}
              style={{
                marginTop: 14, padding: '8px 18px', border: '1px solid var(--rule)',
                borderRadius: 8, background: 'var(--accent)', color: 'var(--on-accent)',
                cursor: 'pointer', fontSize: 13,
              }}
            >
              Retry
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
import { lazy, Suspense } from 'react';
// Eager: the layout, the hub (first logged-in paint), and the logged-out
// landing/auth pages — these must never flash a Suspense fallback.
import Shell from './shell/Shell.jsx';
import Home from './pages/Home.jsx';
import Today from './pages/Today.jsx';
import Login from './pages/Login.jsx';
import ForgotPassword from './pages/ForgotPassword.jsx';

import Soon from './pages/Soon.jsx';
import Landing from './pages/Landing.jsx';
import Signup from './pages/Signup.jsx';
import FeaturesPage from './pages/FeaturesPage.jsx';
import HowPage from './pages/HowPage.jsx';
import FaqPage from './pages/FaqPage.jsx';
// Brand-new GTM landing variations, served standalone at /v1 and /v2.
const V1Landing = lazy(() => import('./pages/v1/V1Landing.jsx'));
const V2Landing = lazy(() => import('./pages/v2/V2Landing.jsx'));
// Legal pages — public, one component renders all four docs from content data.
const LegalPage = lazy(() => import('./pages/legal/LegalPage.jsx'));
// Clerk ships ~25 KB gzipped and is reachable only from this one route (and
// only when VITE_CLERK_PUBLISHABLE_KEY is set at build time). Imported
// statically it rode the critical path of every page, login included.
const ClerkLogin = lazy(() => import('./pages/ClerkLogin.jsx'));

// Lazy: heavy, behind-auth screens — each its own chunk, fetched on first
// navigation (Shell's <Suspense> shows a brief "Loading…"), so the initial
// bundle every visitor downloads is much smaller. DraftEditor pulls in the
// WordCraft WASM bridge — the biggest single win to split out.
const Assistant = lazy(() => import('./pages/Assistant.jsx'));
const Matters = lazy(() => import('./pages/Matters.jsx'));
const MatterDetail = lazy(() => import('./pages/MatterDetail.jsx'));
const Draft = lazy(() => import('./pages/Draft.jsx'));
const DraftEditor = lazy(() => import('./pages/DraftEditor.jsx'));
const CollabDraft = lazy(() => import('./pages/CollabDraft.jsx'));
const UnifiedEditor = lazy(() => import('./pages/UnifiedEditor.jsx'));
const StudioHome = lazy(() => import('./pages/StudioHome.jsx'));
const Research = lazy(() => import('./pages/Research.jsx'));
const Contracts = lazy(() => import('./pages/Contracts.jsx'));
const ContractDetail = lazy(() => import('./pages/ContractDetail.jsx'));
const Calendar = lazy(() => import('./pages/Calendar.jsx'));
const Library = lazy(() => import('./pages/Library.jsx'));
const Settings = lazy(() => import('./pages/Settings.jsx'));
const Dashboard = lazy(() => import('./pages/Dashboard.jsx'));
const CourtResources = lazy(() => import('./pages/CourtResources.jsx'));
const ConflictEngine = lazy(() => import('./pages/ConflictEngine.jsx'));
const LegalForms = lazy(() => import('./pages/LegalForms.jsx'));
const CaseVault = lazy(() => import('./pages/CaseVault.jsx'));
const DocumentHub = lazy(() => import('./pages/DocumentHub.jsx'));
const Practice = lazy(() => import('./pages/Practice.jsx'));
const Audit = lazy(() => import('./pages/Audit.jsx'));
const Clients = lazy(() => import('./pages/Clients.jsx'));
const ClientDetail = lazy(() => import('./pages/ClientDetail.jsx'));
const WarRoom = lazy(() => import('./pages/WarRoom.jsx'));
const Courtroom = lazy(() => import('./pages/Courtroom.jsx'));
const WorkspacesPage = lazy(() => import('./pages/WorkspacesPage.jsx'));
const TeamActivity = lazy(() => import('./pages/TeamActivity.jsx'));
const NotFound = lazy(() => import('./pages/NotFound.jsx'));

// Operator console — own guarded layout (AdminShell), never inside the advocate Shell.
const AdminShell = lazy(() => import('./pages/admin/AdminShell.jsx'));
const AdminDashboard = lazy(() => import('./pages/admin/AdminDashboard.jsx'));
const AdminUsers = lazy(() => import('./pages/admin/AdminUsers.jsx'));
const AdminUserDetail = lazy(() => import('./pages/admin/AdminUserDetail.jsx'));
const AdminAnalytics = lazy(() => import('./pages/admin/AdminAnalytics.jsx'));
const AdminSystem = lazy(() => import('./pages/admin/AdminSystem.jsx'));
const AdminAudit = lazy(() => import('./pages/admin/AdminAudit.jsx'));
const AdminAIUsage = lazy(() => import('./pages/admin/AdminAIUsage.jsx'));
const AdminBilling = lazy(() => import('./pages/admin/AdminBilling.jsx'));
const Billing = lazy(() => import('./pages/Billing.jsx'));

// Gate the whole shell behind a real session. While the cookie is being verified
// (GET /api/auth/me) we show a calm splash; a verified-logged-out user goes to /login.
function Protected({ children }) {
  const { user, isInitializing, authUnknown, refreshSession } = useAuth();
  if (isInitializing) return <OpeningSplash onRetry={refreshSession} />;
  // The server never answered, so we do not know whether this person is signed
  // in. Sending them to /login would be a guess, and during a deploy it is the
  // wrong one — hold the splash and let the background retry settle it.
  if (!user && authUnknown) return <OpeningSplash onRetry={refreshSession} />;
  if (!user) return <Navigate to="/login" replace />;
  return children;
}

// Gate the admin console: a real session AND an allowlisted account (user.is_admin
// comes from GET /api/auth/me). A signed-in non-admin is bounced to the app, not
// shown a login page. The backend enforces the same check — this is just UX.
function AdminProtected({ children }) {
  const { user, isInitializing, authUnknown, refreshSession } = useAuth();
  if (isInitializing) return <OpeningSplash onRetry={refreshSession} />;
  if (!user && authUnknown) return <OpeningSplash onRetry={refreshSession} />;
  if (!user) return <Navigate to="/login" replace />;
  if (!user.is_admin) return <Navigate to="/start" replace />;
  return children;
}

// Root route: signed-in users go to Today; signed-out visitors see the Landing page.
function Root() {
  const { user, isInitializing, refreshSession } = useAuth();
  if (isInitializing) return <OpeningSplash onRetry={refreshSession} />;
  // Deliberately NOT gated on authUnknown: the landing page is public and must
  // still render when the backend is down.
  if (!user) return <Landing />;
  return <Navigate to="/start" replace />;
}

export default function App() {
  return (
    <AuthProvider>
      <HashRouter>
        {/* Offline/reconnecting indicator (navigator.onLine) and a top-level
            crash boundary so a render error shows a calm recovery screen, never
            a blank white page. Both components existed but were only wired into
            the dead AppRouter — the live app had neither. */}
        <ConnectionBanner />
        <ErrorBoundary>
        <Routes>
          <Route path="/" element={<Root />} />
          <Route path="/login" element={<Login />} />
          <Route path="/forgot-password" element={<ForgotPassword />} />
          <Route path="/clerk-login" element={<Suspense fallback={null}><ClerkLogin /></Suspense>} />
          <Route path="/signup" element={<Signup />} />
          <Route path="/features" element={<FeaturesPage />} />
          <Route path="/how" element={<HowPage />} />
          <Route path="/faq" element={<FaqPage />} />
          <Route path="/v1" element={<Suspense fallback={null}><V1Landing /></Suspense>} />
          <Route path="/v2" element={<Suspense fallback={null}><V2Landing /></Suspense>} />
          {/* Legal (public) */}
          <Route path="/privacy" element={<Suspense fallback={null}><LegalPage slug="privacy" /></Suspense>} />
          <Route path="/terms" element={<Suspense fallback={null}><LegalPage slug="terms" /></Suspense>} />
          <Route path="/data-handling" element={<Suspense fallback={null}><LegalPage slug="data-handling" /></Suspense>} />
          <Route path="/refunds" element={<Suspense fallback={null}><LegalPage slug="refunds" /></Suspense>} />
          <Route element={<AdminProtected><AdminShell /></AdminProtected>}>
            <Route path="/admin" element={<AdminDashboard />} />
            <Route path="/admin/users" element={<AdminUsers />} />
            <Route path="/admin/users/:id" element={<AdminUserDetail />} />
            <Route path="/admin/analytics" element={<AdminAnalytics />} />
            <Route path="/admin/ai-usage" element={<AdminAIUsage />} />
            <Route path="/admin/billing" element={<AdminBilling />} />
            <Route path="/admin/system" element={<AdminSystem />} />
            <Route path="/admin/audit" element={<AdminAudit />} />
          </Route>
          <Route element={<Protected><Shell /></Protected>}>
            {/* Built from scratch in the luxury design */}
            <Route path="/assistant" element={<Assistant />} />
            <Route path="/matters" element={<Matters />} />
            <Route path="/matters/:id" element={<MatterDetail />} />
            <Route path="/draft" element={<Draft />} />
            <Route path="/draft/:id" element={<DraftEditor />} />
            <Route path="/draft/:id/collab" element={<CollabDraft />} />
            <Route path="/editor" element={<UnifiedEditor />} />
            <Route path="/research" element={<Research />} />
            <Route path="/contracts" element={<Contracts />} />
            <Route path="/contracts/:id" element={<ContractDetail />} />
            <Route path="/calendar" element={<Calendar />} />
            <Route path="/library" element={<Library />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="/billing" element={<Billing />} />
            {/* Nav aliases to the luxury equivalents */}
            <Route path="/start" element={<Home />} />
            <Route path="/today" element={<Today />} />
            <Route path="/auto-draft" element={<StudioHome />} />
            <Route path="/auto-draft/legacy" element={<Draft />} />
            <Route path="/contract-analyzer" element={<Contracts />} />
            <Route path="/firm-library" element={<Library />} />
            {/* All rebuilt from scratch in the luxury design */}
            <Route path="/dashboard" element={<Dashboard />} />
            <Route path="/court-resources" element={<CourtResources />} />
            <Route path="/conflict-engine" element={<ConflictEngine />} />
            <Route path="/legal-forms" element={<LegalForms />} />
            <Route path="/war-room" element={<Courtroom />} />
            <Route path="/war-room/classic" element={<WarRoom />} />
            <Route path="/practice" element={<Practice />} />
            <Route path="/practice/audit" element={<Audit />} />
            <Route path="/practice/activity" element={<TeamActivity />} />
            <Route path="/practice/clients" element={<Clients />} />
            <Route path="/practice/clients/:id" element={<ClientDetail />} />
            <Route path="/clients" element={<Clients />} />
            <Route path="/clients/:id" element={<ClientDetail />} />
            <Route path="/audit" element={<Audit />} />
            <Route path="/practice/*" element={<Practice />} />
            <Route path="/vault" element={<CaseVault />} />
            <Route path="/document-hub" element={<DocumentHub />} />
            <Route path="/workspaces" element={<WorkspacesPage />} />
            <Route path="*" element={<NotFound />} />
          </Route>
        </Routes>
        </ErrorBoundary>
        {/* DPDP cookie consent — mounted once at the root so it shows across
            public pages and the signed-in app. Re-openable from Settings via
            the OPEN_EVENT it listens for. */}
        <CookieConsent />
      </HashRouter>
    </AuthProvider>
  );
}

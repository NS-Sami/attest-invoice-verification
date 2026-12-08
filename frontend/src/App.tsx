import { Navigate, NavLink, Route, Routes, useLocation } from "react-router-dom";
import type { ReactNode } from "react";

import { useAuth } from "./lib/auth";
import { Loading } from "./components/primitives";
import DashboardPage from "./pages/DashboardPage";
import DocumentDetailPage from "./pages/DocumentDetailPage";
import LoginPage from "./pages/LoginPage";
import ReviewPage from "./pages/ReviewPage";
import UploadPage from "./pages/UploadPage";
import "./app.css";

function RequireAuth({ children }: { children: ReactNode }) {
  const { user, ready } = useAuth();
  const location = useLocation();

  if (!ready) return <Loading label="Signing in" />;
  if (!user) return <Navigate to="/login" state={{ from: location }} replace />;
  return <>{children}</>;
}

/**
 * Navigation is three ink links in the top rule, with a weight change for the
 * active one. No sidebar: there are four screens, and 200px of permanent
 * chrome would be the generic dashboard shell the brief rules out.
 */
function TopRule() {
  const { user, organization, logout } = useAuth();
  if (!user) return null;

  return (
    <header className="top-rule">
      <div className="top-rule__brand">
        <span className="top-rule__mark">Attest</span>
        <span className="top-rule__org">{organization?.name}</span>
      </div>

      <nav className="top-rule__nav" aria-label="Main">
        <NavLink to="/documents" className="top-rule__link">
          Documents
        </NavLink>
        <NavLink to="/upload" className="top-rule__link">
          Upload
        </NavLink>
      </nav>

      <div className="top-rule__account">
        <span className="micro">{user.email}</span>
        <button type="button" className="top-rule__signout" onClick={logout}>
          Sign out
        </button>
      </div>
    </header>
  );
}

export default function App() {
  const location = useLocation();
  // The review screen owns the whole viewport — fixed document pane, sticky
  // header and footer — so the shell chrome steps out of its way.
  const isReview = /^\/documents\/[^/]+\/review$/.test(location.pathname);

  return (
    <div className={`shell ${isReview ? "shell--full" : ""}`}>
      {!isReview ? <TopRule /> : null}
      <main className="shell__main">
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route
            path="/upload"
            element={
              <RequireAuth>
                <UploadPage />
              </RequireAuth>
            }
          />
          <Route
            path="/documents"
            element={
              <RequireAuth>
                <DashboardPage />
              </RequireAuth>
            }
          />
          <Route
            path="/documents/:id/review"
            element={
              <RequireAuth>
                <ReviewPage />
              </RequireAuth>
            }
          />
          <Route
            path="/documents/:id"
            element={
              <RequireAuth>
                <DocumentDetailPage />
              </RequireAuth>
            }
          />
          <Route path="/" element={<Navigate to="/documents" replace />} />
          <Route path="*" element={<Navigate to="/documents" replace />} />
        </Routes>
      </main>
    </div>
  );
}

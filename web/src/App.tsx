import React, { useEffect, useState } from "react";
import { api, ApiError } from "./api/client";
import { AuthProvider, useAuth } from "./auth/AuthContext";
import { AccessPanel } from "./features/access/AccessPanel";
import { ChatPanel } from "./features/chat/ChatPanel";
import { DocumentsPanel } from "./features/documents/DocumentsPanel";
import { EvaluationsPanel } from "./features/evaluations/EvaluationsPanel";
import { WorkspaceSelector } from "./features/tenants/WorkspaceSelector";

function LoginScreen() {
  const { login, register, sessionNotice, restoring } = useAuth();
  const [authMode, setAuthMode] = useState<"signin" | "register">("signin");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [tenantName, setTenantName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (authMode === "signin") {
        await login(email, password);
      } else {
        await register({ email, displayName, password, tenantName });
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Authentication failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="auth-shell">
      <div className="card auth-card">
        <div className="brand-wrap" style={{ marginBottom: "1rem" }}>
          <div className="brand-logo" aria-hidden="true">
            EK
          </div>
          <div>
            <h1 style={{ margin: 0, fontSize: "1.25rem", lineHeight: 1.25 }}>
              Enterprise Knowledge Platform
            </h1>
            <div className="brand-sub">Permission-Aware Grounded RAG</div>
          </div>
        </div>

        <p className="muted" style={{ marginTop: 0 }}>
          {authMode === "signin"
            ? "Sign in to access your authorized workspaces and documents."
            : "Create a private organization workspace with your real credentials."}
        </p>

        <div className="segmented-control" role="group" aria-label="Authentication mode">
          <button
            type="button"
            className={`segmented-btn ${authMode === "signin" ? "active" : ""}`}
            onClick={() => {
              setAuthMode("signin");
              setError(null);
            }}
          >
            Existing Account
          </button>
          <button
            type="button"
            className={`segmented-btn ${authMode === "register" ? "active" : ""}`}
            onClick={() => {
              setAuthMode("register");
              setError(null);
            }}
          >
            Create Workspace
          </button>
        </div>

        {restoring && <div className="muted" style={{ marginBottom: "0.75rem" }}>Checking active session…</div>}
        {sessionNotice && <div className="alert-abstain">{sessionNotice}</div>}
        {error && <div className="alert-error">{error}</div>}

        <form onSubmit={handleSubmit}>
          {authMode === "register" && (
            <>
              <div className="field">
                <label htmlFor="register-org">Workspace / Organization Name</label>
                <input
                  id="register-org"
                  type="text"
                  className="input"
                  value={tenantName}
                  onChange={(e) => setTenantName(e.target.value)}
                  placeholder="Acme Engineering"
                  minLength={2}
                  required
                />
              </div>
              <div className="field">
                <label htmlFor="register-name">Full Name</label>
                <input
                  id="register-name"
                  type="text"
                  className="input"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="Your Name"
                  required
                />
              </div>
            </>
          )}

          <div className="field">
            <label htmlFor="login-email">Email</label>
            <input
              id="login-email"
              type="email"
              className="input"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="you@company.com"
              required
            />
          </div>

          <div className="field">
            <label htmlFor="login-password">Password</label>
            <input
              id="login-password"
              type="password"
              className="input"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              minLength={authMode === "register" ? 8 : 1}
              required
            />
          </div>

          <button type="submit" className="btn" style={{ width: "100%" }} disabled={busy}>
            {busy
              ? authMode === "signin"
                ? "Signing in…"
                : "Creating workspace…"
              : authMode === "signin"
                ? "Sign in"
                : "Create Workspace & Continue"}
          </button>
        </form>

        <div className="trust-pills" aria-label="Security guarantees">
          <span className="trust-pill">PostgreSQL RLS</span>
          <span className="trust-pill">Argon2id + Scoped JWT</span>
          <span className="trust-pill">Hybrid RRF + Abstention</span>
        </div>
      </div>
    </main>
  );
}

type TabKey = "chat" | "documents" | "access" | "evaluations";

function AuthenticatedWorkspace() {
  const { identityToken, user, tenant, role, memberships, chooseTenant, logout } = useAuth();
  const [tab, setTab] = useState<TabKey>("chat");
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const [showPwdModal, setShowPwdModal] = useState(false);
  const [currPwd, setCurrPwd] = useState("");
  const [newPwd, setNewPwd] = useState("");
  const [pwdMsg, setPwdMsg] = useState<string | null>(null);
  const [pwdErr, setPwdErr] = useState<string | null>(null);
  const [pwdBusy, setPwdBusy] = useState(false);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  const isAdmin = role === "tenant_admin";
  const canEval = role === "tenant_admin" || role === "editor";

  const handlePasswordChange = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!identityToken) return;
    setPwdBusy(true);
    setPwdErr(null);
    setPwdMsg(null);
    try {
      await api.changePassword(identityToken, currPwd, newPwd, () =>
        logout("Your session expired. Please sign in again."),
      );
      setCurrPwd("");
      setNewPwd("");
      setPwdMsg("Password updated successfully.");
    } catch (err) {
      setPwdErr(err instanceof ApiError ? err.message : "Failed to update password");
    } finally {
      setPwdBusy(false);
    }
  };

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand-wrap">
          <div className="brand-logo" aria-hidden="true">
            EK
          </div>
          <div>
            <div className="brand">Enterprise Knowledge Platform</div>
            <div className="brand-sub">Workspace: {tenant?.name}</div>
          </div>
        </div>

        <div className="topbar-meta">
          <span className="muted">{user?.email}</span>
          <span className="badge badge-primary">{role}</span>
          <select
            aria-label="Active workspace"
            value={tenant?.slug || ""}
            onChange={(e) => chooseTenant(e.target.value)}
          >
            {memberships.map((m) => (
              <option key={m.tenant_id} value={m.tenant_slug}>
                {m.tenant_name}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setTheme((prev) => (prev === "light" ? "dark" : "light"))}
          >
            {theme === "light" ? "Dark mode" : "Light mode"}
          </button>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => {
              setPwdMsg(null);
              setPwdErr(null);
              setShowPwdModal(true);
            }}
          >
            Password
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => logout()}>
            Sign out
          </button>
        </div>
      </header>

      {showPwdModal && (
        <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Change password">
          <div className="modal-panel" style={{ maxWidth: "420px" }}>
            <h2 style={{ marginTop: 0 }}>Change Password</h2>
            {pwdErr && <div className="alert-error">{pwdErr}</div>}
            {pwdMsg && (
              <div className="badge badge-ok" style={{ marginBottom: "0.75rem" }}>
                {pwdMsg}
              </div>
            )}
            <form onSubmit={handlePasswordChange}>
              <div className="field">
                <label htmlFor="curr-pwd">Current Password</label>
                <input
                  id="curr-pwd"
                  type="password"
                  className="input"
                  value={currPwd}
                  onChange={(e) => setCurrPwd(e.target.value)}
                  required
                />
              </div>
              <div className="field">
                <label htmlFor="new-pwd">New Password (min 8 chars)</label>
                <input
                  id="new-pwd"
                  type="password"
                  className="input"
                  value={newPwd}
                  onChange={(e) => setNewPwd(e.target.value)}
                  minLength={8}
                  required
                />
              </div>
              <div style={{ display: "flex", gap: "0.5rem", justifyContent: "flex-end" }}>
                <button
                  type="button"
                  className="btn btn-secondary"
                  onClick={() => setShowPwdModal(false)}
                >
                  Close
                </button>
                <button type="submit" className="btn" disabled={pwdBusy}>
                  {pwdBusy ? "Saving…" : "Update Password"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      <div className="workspace-body">
        <aside className="sidebar-nav">
          <nav className="nav-tabs" role="tablist" aria-label="Workspace sections">
            <button
              type="button"
              role="tab"
              aria-selected={tab === "chat"}
              className="tab-btn"
              onClick={() => setTab("chat")}
            >
              Chat & Citations
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={tab === "documents"}
              className="tab-btn"
              onClick={() => setTab("documents")}
            >
              Documents
            </button>
            {isAdmin && (
              <button
                type="button"
                role="tab"
                aria-selected={tab === "access"}
                className="tab-btn"
                onClick={() => setTab("access")}
              >
                Access Control
              </button>
            )}
            {canEval && (
              <button
                type="button"
                role="tab"
                aria-selected={tab === "evaluations"}
                className="tab-btn"
                onClick={() => setTab("evaluations")}
              >
                Evaluations
              </button>
            )}
          </nav>

          <div className="sidebar-card">
            <div style={{ fontWeight: 600, color: "var(--text)", marginBottom: "0.25rem" }}>
              Isolation Boundary
            </div>
            <div>
              Tenant: <code className="mono">{tenant?.slug}</code>
            </div>
            <div>
              Role: <code className="mono">{role}</code>
            </div>
          </div>
        </aside>

        <main className="main-container">
          {tab === "chat" && <ChatPanel />}
          {tab === "documents" && <DocumentsPanel />}
          {tab === "access" && isAdmin && <AccessPanel />}
          {tab === "evaluations" && canEval && <EvaluationsPanel />}
        </main>
      </div>
    </div>
  );
}

function AppShell() {
  const { identityToken, tenantToken } = useAuth();
  if (!identityToken) return <LoginScreen />;
  if (!tenantToken) return <WorkspaceSelector />;
  return <AuthenticatedWorkspace />;
}

export function App() {
  return (
    <AuthProvider>
      <AppShell />
    </AuthProvider>
  );
}

export default App;

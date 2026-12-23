import { useState } from "react";
import { ApiError } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";

export function WorkspaceSelector() {
  const { user, memberships, chooseTenant, logout } = useAuth();
  const [busySlug, setBusySlug] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleSelect = async (slug: string) => {
    setError(null);
    setBusySlug(slug);
    try {
      await chooseTenant(slug);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to select workspace");
    } finally {
      setBusySlug(null);
    }
  };

  return (
    <main className="auth-shell">
      <div className="card auth-card">
        <div className="brand-wrap" style={{ marginBottom: "0.85rem" }}>
          <div className="brand-logo" aria-hidden="true">
            EK
          </div>
          <div>
            <h1 style={{ margin: 0, fontSize: "1.25rem" }}>Select Workspace</h1>
            <div className="brand-sub">Scoped tenant session selection</div>
          </div>
        </div>
        <p className="muted">
          Signed in as <strong>{user?.email}</strong>. Choose an authorized tenant workspace to
          continue:
        </p>
        {error && <div className="alert-error">{error}</div>}
        {memberships.length === 0 ? (
          <p className="muted">No active tenant memberships found for this account.</p>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: "0.65rem" }}>
            {memberships.map((m) => (
              <button
                key={m.tenant_id}
                type="button"
                className="btn workspace-option"
                disabled={busySlug !== null}
                onClick={() => handleSelect(m.tenant_slug)}
              >
                <span>
                  {m.tenant_name} ({m.role})
                </span>
                <span className="badge">{busySlug === m.tenant_slug ? "Opening…" : m.tenant_slug}</span>
              </button>
            ))}
          </div>
        )}
        <div style={{ marginTop: "1.15rem" }}>
          <button type="button" className="btn btn-secondary" onClick={() => logout()}>
            Sign out
          </button>
        </div>
      </div>
    </main>
  );
}

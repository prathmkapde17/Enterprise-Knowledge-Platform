import React, { useCallback, useEffect, useState } from "react";
import {
  api,
  ApiError,
  AuditEventItem,
  DocumentDetail,
  DocumentSummary,
  TenantMemberItem,
  TenantRole,
} from "../../api/client";
import { useAuth } from "../../auth/AuthContext";

export function AccessPanel() {
  const { tenantToken, user, logout } = useAuth();
  const [docs, setDocs] = useState<DocumentSummary[]>([]);
  const [members, setMembers] = useState<TenantMemberItem[]>([]);
  const [auditEvents, setAuditEvents] = useState<AuditEventItem[]>([]);
  const [selectedId, setSelectedId] = useState<string>("");
  const [detail, setDetail] = useState<DocumentDetail | null>(null);
  const [visibility, setVisibility] = useState<"tenant" | "restricted">("restricted");
  const [subjectType, setSubjectType] = useState<"role" | "user">("role");
  const [subjectId, setSubjectId] = useState("viewer");
  const [grants, setGrants] = useState<
    Array<{ subject_type: "role" | "user"; subject_id: string; permission: "read" }>
  >([]);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [newEmail, setNewEmail] = useState("");
  const [newName, setNewName] = useState("");
  const [newRole, setNewRole] = useState<TenantRole>("viewer");
  const [newPassword, setNewPassword] = useState("");
  const [memberBusy, setMemberBusy] = useState(false);
  const [memberMsg, setMemberMsg] = useState<string | null>(null);
  const [memberErr, setMemberErr] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    if (!tenantToken) return;
    const [docRes, membRes, auditRes] = await Promise.all([
      api.listDocuments(tenantToken, () => logout("Session expired.")),
      api.listTenantMembers(tenantToken, () => logout("Session expired.")),
      api.listAuditEvents(tenantToken, 25, () => logout("Session expired.")),
    ]);
    setDocs(docRes.items);
    setMembers(membRes.items);
    setAuditEvents(auditRes.items);
    if (!selectedId && docRes.items.length > 0) {
      setSelectedId(docRes.items[0].id);
    }
  }, [tenantToken, selectedId, logout]);

  useEffect(() => {
    loadData().catch((err) =>
      setError(err instanceof ApiError ? err.message : "Failed to load access data"),
    );
  }, [loadData]);

  useEffect(() => {
    if (!tenantToken || !selectedId) return;
    api
      .getDocument(tenantToken, selectedId, () => logout("Session expired."))
      .then((d) => {
        setDetail(d);
        setVisibility(d.visibility);
        setGrants(
          d.grants.map((g) => ({
            subject_type: g.subject_type,
            subject_id: g.subject_id,
            permission: "read",
          })),
        );
      })
      .catch((err) => setError(err instanceof ApiError ? err.message : "Failed to load document"));
  }, [tenantToken, selectedId, logout]);

  const handleAddMember = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!tenantToken) return;
    setMemberBusy(true);
    setMemberErr(null);
    setMemberMsg(null);
    try {
      await api.addTenantMember(
        tenantToken,
        {
          email: newEmail,
          display_name: newName,
          role: newRole,
          password: newPassword.trim() ? newPassword : undefined,
        },
        () => logout("Session expired."),
      );
      setNewEmail("");
      setNewName("");
      setNewPassword("");
      setMemberMsg("Workspace member added.");
      await loadData();
    } catch (err) {
      setMemberErr(err instanceof ApiError ? err.message : "Failed to add member");
    } finally {
      setMemberBusy(false);
    }
  };

  const handleMemberUpdate = async (
    userId: string,
    patch: { role?: TenantRole; status?: "active" | "disabled" },
  ) => {
    if (!tenantToken) return;
    setMemberErr(null);
    setMemberMsg(null);
    try {
      await api.updateTenantMember(tenantToken, userId, patch, () => logout("Session expired."));
      setMemberMsg("Member updated.");
      await loadData();
    } catch (err) {
      setMemberErr(err instanceof ApiError ? err.message : "Failed to update member");
    }
  };

  const handleAddGrant = () => {
    if (!subjectId.trim()) return;
    setGrants((prev) => [
      ...prev.filter((g) => !(g.subject_type === subjectType && g.subject_id === subjectId.trim())),
      { subject_type: subjectType, subject_id: subjectId.trim(), permission: "read" },
    ]);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!tenantToken || !selectedId) return;
    setError(null);
    setMessage(null);
    try {
      const updated = await api.updateDocumentAccess(
        tenantToken,
        selectedId,
        visibility,
        visibility === "restricted" ? grants : [],
        () => logout("Session expired."),
      );
      setDetail(updated);
      setMessage("Access policy updated and audited.");
      await loadData();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update access policy");
    }
  };

  const memberLabel = (id: string) => {
    const found = members.find((m) => m.user_id === id);
    return found ? `${found.email} (${found.user_id})` : id;
  };

  return (
    <>
      <div className="card">
        <h2 style={{ marginTop: 0 }}>Workspace Members (Tenant Admin)</h2>
        {memberErr && <div className="alert-error">{memberErr}</div>}
        {memberMsg && (
          <div className="badge badge-ok" style={{ marginBottom: "0.75rem" }}>
            {memberMsg}
          </div>
        )}
        <form onSubmit={handleAddMember} style={{ marginBottom: "1rem" }}>
          <div style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", alignItems: "flex-end" }}>
            <div className="field" style={{ marginBottom: 0, flex: "1 1 180px" }}>
              <label htmlFor="member-email">Email</label>
              <input
                id="member-email"
                type="email"
                className="input"
                value={newEmail}
                onChange={(e) => setNewEmail(e.target.value)}
                placeholder="colleague@company.com"
                required
              />
            </div>
            <div className="field" style={{ marginBottom: 0, flex: "1 1 150px" }}>
              <label htmlFor="member-name">Display Name</label>
              <input
                id="member-name"
                className="input"
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder="Full Name"
                required
              />
            </div>
            <div className="field" style={{ marginBottom: 0 }}>
              <label htmlFor="member-role">Role</label>
              <select
                id="member-role"
                value={newRole}
                onChange={(e) => setNewRole(e.target.value as TenantRole)}
              >
                <option value="viewer">viewer</option>
                <option value="editor">editor</option>
                <option value="tenant_admin">tenant_admin</option>
              </select>
            </div>
            <div className="field" style={{ marginBottom: 0, flex: "1 1 170px" }}>
              <label htmlFor="member-password">Password (min 8 chars)</label>
              <input
                id="member-password"
                type="password"
                className="input"
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder="Required for new user"
              />
            </div>
            <button type="submit" className="btn" disabled={memberBusy}>
              {memberBusy ? "Adding…" : "Add Member"}
            </button>
          </div>
        </form>

        {members.length > 0 && (
          <table className="table">
            <thead>
              <tr>
                <th>Email</th>
                <th>Name</th>
                <th>Role</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {members.map((m) => (
                <tr key={m.user_id}>
                  <td>{m.email}</td>
                  <td>{m.display_name}</td>
                  <td>
                    <select
                      aria-label={`Role for ${m.email}`}
                      value={m.role}
                      disabled={m.user_id === user?.id}
                      onChange={(e) =>
                        handleMemberUpdate(m.user_id, { role: e.target.value as TenantRole })
                      }
                    >
                      <option value="viewer">viewer</option>
                      <option value="editor">editor</option>
                      <option value="tenant_admin">tenant_admin</option>
                    </select>
                  </td>
                  <td>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={m.user_id === user?.id}
                      onClick={() =>
                        handleMemberUpdate(m.user_id, {
                          status: m.status === "active" ? "disabled" : "active",
                        })
                      }
                    >
                      {m.status === "active" ? "Active (Disable)" : "Disabled (Enable)"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      <div className="card">
        <h2 style={{ marginTop: 0 }}>Document Access Control (Tenant Admin)</h2>
        {error && <div className="alert-error">{error}</div>}
        {message && (
          <div className="badge badge-ok" style={{ marginBottom: "0.75rem" }}>
            {message}
          </div>
        )}
        {docs.length === 0 ? (
          <p className="muted">Upload a document first to manage its access policy.</p>
        ) : (
          <form onSubmit={handleSave}>
            <div className="field">
              <label htmlFor="acl-doc">Document</label>
              <select
                id="acl-doc"
                value={selectedId}
                onChange={(e) => setSelectedId(e.target.value)}
              >
                {docs.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.title} ({d.visibility})
                  </option>
                ))}
              </select>
            </div>

            <div className="field">
              <label htmlFor="acl-vis">Visibility</label>
              <select
                id="acl-vis"
                value={visibility}
                onChange={(e) => setVisibility(e.target.value as "tenant" | "restricted")}
              >
                <option value="tenant">Tenant-wide</option>
                <option value="restricted">Restricted (explicit grants only)</option>
              </select>
            </div>

            {visibility === "restricted" && (
              <div style={{ marginBottom: "1rem" }}>
                <div
                  style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", alignItems: "flex-end" }}
                >
                  <div className="field" style={{ marginBottom: 0 }}>
                    <label htmlFor="acl-subj-type">Subject Type</label>
                    <select
                      id="acl-subj-type"
                      value={subjectType}
                      onChange={(e) => {
                        const next = e.target.value as "role" | "user";
                        setSubjectType(next);
                        if (next === "role") setSubjectId("viewer");
                        else if (members.length > 0) setSubjectId(members[0].user_id);
                        else setSubjectId("");
                      }}
                    >
                      <option value="role">Role</option>
                      <option value="user">Member</option>
                    </select>
                  </div>
                  <div className="field" style={{ marginBottom: 0, flex: 1 }}>
                    <label htmlFor="acl-subj-id">
                      {subjectType === "role" ? "Role Name" : "Workspace Member"}
                    </label>
                    {subjectType === "user" && members.length > 0 ? (
                      <select
                        id="acl-subj-id"
                        value={subjectId}
                        onChange={(e) => setSubjectId(e.target.value)}
                      >
                        {members.map((m) => (
                          <option key={m.user_id} value={m.user_id}>
                            {m.email} ({m.role})
                          </option>
                        ))}
                      </select>
                    ) : (
                      <input
                        id="acl-subj-id"
                        className="input"
                        value={subjectId}
                        onChange={(e) => setSubjectId(e.target.value)}
                      />
                    )}
                  </div>
                  <button type="button" className="btn btn-secondary" onClick={handleAddGrant}>
                    Add Grant
                  </button>
                </div>

                <ul style={{ paddingLeft: "1.2rem" }}>
                  {grants.map((g) => (
                    <li key={`${g.subject_type}:${g.subject_id}`}>
                      {g.subject_type}:{" "}
                      <code>{g.subject_type === "user" ? memberLabel(g.subject_id) : g.subject_id}</code>{" "}
                      <button
                        type="button"
                        className="btn btn-secondary"
                        style={{ padding: "0.15rem 0.45rem", marginLeft: "0.5rem" }}
                        onClick={() =>
                          setGrants((prev) =>
                            prev.filter(
                              (x) =>
                                !(
                                  x.subject_type === g.subject_type &&
                                  x.subject_id === g.subject_id
                                ),
                            ),
                          )
                        }
                      >
                        Revoke
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <button type="submit" className="btn" disabled={!detail}>
              Save Access Policy
            </button>
          </form>
        )}
      </div>

      <div className="card">
        <div className="section-header">
          <div>
            <h2>Recent Audit Events ({auditEvents.length})</h2>
            <div className="muted">Tenant-scoped security and governance log.</div>
          </div>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => void loadData()}
          >
            Refresh
          </button>
        </div>
        {auditEvents.length === 0 ? (
          <p className="muted">No audit events recorded yet.</p>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Action</th>
                  <th>Actor</th>
                  <th>Resource</th>
                  <th>Details</th>
                  <th>Time</th>
                </tr>
              </thead>
              <tbody>
                {auditEvents.map((ev) => (
                  <tr key={ev.id}>
                    <td>
                      <code className="mono">{ev.action}</code>
                    </td>
                    <td>{ev.actor_email || ev.actor_user_id || "system"}</td>
                    <td className="mono">{ev.resource_type}</td>
                    <td className="mono" style={{ fontSize: "0.78rem" }}>
                      {JSON.stringify(ev.details)}
                    </td>
                    <td className="muted">{new Date(ev.created_at).toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </>
  );
}

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError, DocumentSummary, IngestionJobStatus } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import { PagePreviewModal } from "../../components/PagePreviewModal";

export function DocumentsPanel() {
  const { tenantToken, role, logout } = useAuth();
  const [docs, setDocs] = useState<DocumentSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [title, setTitle] = useState("");
  const [visibility, setVisibility] = useState<"tenant" | "restricted">("tenant");
  const [replaceDocId, setReplaceDocId] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [activeJob, setActiveJob] = useState<IngestionJobStatus | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [visFilter, setVisFilter] = useState<"all" | "tenant" | "restricted">("all");
  const [previewTarget, setPreviewTarget] = useState<{
    docId: string;
    versionId: string;
    page: number;
  } | null>(null);

  const canMutate = role === "tenant_admin" || role === "editor";

  const refresh = useCallback(async () => {
    if (!tenantToken) return;
    setLoading(true);
    try {
      const res = await api.listDocuments(tenantToken, () =>
        logout("Your session expired. Please sign in again."),
      );
      setDocs(res.items);
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load documents");
    } finally {
      setLoading(false);
    }
  }, [tenantToken, logout]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  useEffect(() => {
    if (!activeJob || !tenantToken) return;
    if (
      activeJob.status === "succeeded" ||
      activeJob.status === "failed" ||
      activeJob.status === "cancelled"
    ) {
      refresh();
      return;
    }
    const timer = window.setTimeout(async () => {
      try {
        const updated = await api.getJobStatus(tenantToken, activeJob.job_id);
        setActiveJob(updated);
      } catch {
        // Ignore transient poll failure
      }
    }, 1000);
    return () => window.clearTimeout(timer);
  }, [activeJob, tenantToken, refresh]);

  const handleUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!tenantToken || !file) return;
    setUploading(true);
    setError(null);
    try {
      const form = new FormData();
      form.append("file", file);
      if (title.trim()) form.append("title", title.trim());
      form.append("visibility", visibility);
      if (replaceDocId) form.append("document_id", replaceDocId);
      const idem = `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
      const accepted = await api.uploadDocument(tenantToken, form, idem, () =>
        logout("Your session expired. Please sign in again."),
      );
      setTitle("");
      setReplaceDocId("");
      setFile(null);
      setActiveJob({
        job_id: accepted.job_id,
        document_id: accepted.document_id,
        document_version_id: accepted.version_id,
        status: "queued",
        stage: "validation",
        progress: 5,
      });
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  };

  const handleDelete = async (docId: string) => {
    if (!tenantToken) return;
    setError(null);
    try {
      await api.deleteDocument(tenantToken, docId, () =>
        logout("Your session expired. Please sign in again."),
      );
      await refresh();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Delete failed");
    }
  };

  const filteredDocs = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return docs.filter((d) => {
      if (visFilter !== "all" && d.visibility !== visFilter) return false;
      if (!q) return true;
      return (
        d.title.toLowerCase().includes(q) || d.original_filename.toLowerCase().includes(q)
      );
    });
  }, [docs, searchQuery, visFilter]);

  return (
    <div>
      {canMutate && (
        <section className="card" aria-label="Upload document">
          <div className="section-header">
            <div>
              <h2>Upload Document</h2>
              <div className="muted">
                Supported formats: PDF, DOCX, Markdown, TXT, HTML (up to 25 MB / 300 pages).
              </div>
            </div>
          </div>
          <form onSubmit={handleUpload}>
            <div
              className={`dropzone field ${dragOver ? "active" : ""}`}
              onDragOver={(e) => {
                e.preventDefault();
                setDragOver(true);
              }}
              onDragLeave={() => setDragOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragOver(false);
                const dropped = e.dataTransfer.files?.[0];
                if (dropped) setFile(dropped);
              }}
            >
              <label htmlFor="doc-file">File (PDF, DOCX, MD, TXT, HTML)</label>
              <input
                id="doc-file"
                type="file"
                accept=".pdf,.docx,.md,.txt,.html"
                onChange={(e) => setFile(e.target.files?.[0] || null)}
                required
              />
              {file && (
                <div className="muted">
                  Selected: <strong>{file.name}</strong> ({Math.max(1, Math.round(file.size / 1024))}{" "}
                  KB)
                </div>
              )}
            </div>

            <div style={{ display: "flex", gap: "1rem", flexWrap: "wrap" }}>
              <div className="field" style={{ flex: 1, minWidth: 220 }}>
                <label htmlFor="doc-title">Title (optional)</label>
                <input
                  id="doc-title"
                  className="input"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="e.g. Security Policy"
                />
              </div>
              <div className="field" style={{ width: 220 }}>
                <label htmlFor="doc-vis">Visibility</label>
                <select
                  id="doc-vis"
                  value={visibility}
                  onChange={(e) => setVisibility(e.target.value as "tenant" | "restricted")}
                >
                  <option value="tenant">Tenant-wide</option>
                  <option value="restricted">Restricted</option>
                </select>
              </div>
              {docs.length > 0 && (
                <div className="field" style={{ flex: "1 1 220px" }}>
                  <label htmlFor="doc-replace">Version Target (optional)</label>
                  <select
                    id="doc-replace"
                    value={replaceDocId}
                    onChange={(e) => setReplaceDocId(e.target.value)}
                  >
                    <option value="">Create new document</option>
                    {docs.map((d) => (
                      <option key={d.id} value={d.id}>
                        New version of: {d.title} (v{d.current_version_number ?? 0})
                      </option>
                    ))}
                  </select>
                </div>
              )}
            </div>
            <button type="submit" className="btn" disabled={uploading || !file}>
              {uploading ? "Uploading…" : "Upload & Queue Ingestion"}
            </button>
          </form>

          {activeJob && (
            <div className="preview-block" style={{ marginTop: "1rem", marginBottom: 0 }} aria-live="polite">
              <div style={{ display: "flex", justifyContent: "space-between", gap: "0.5rem" }}>
                <span>
                  <strong>Ingestion Job:</strong> {activeJob.status} ({activeJob.stage} ·{" "}
                  {activeJob.progress}%)
                </span>
                <span
                  className={`badge ${
                    activeJob.status === "succeeded"
                      ? "badge-ok"
                      : activeJob.status === "failed"
                        ? "badge-warn"
                        : "badge-primary"
                  }`}
                >
                  {activeJob.status}
                </span>
              </div>
              <div className="progress-track">
                <div className="progress-fill" style={{ width: `${activeJob.progress}%` }} />
              </div>
              {activeJob.error && (
                <div className="alert-error" style={{ marginTop: "0.75rem", marginBottom: 0 }}>
                  {activeJob.error}
                </div>
              )}
            </div>
          )}
        </section>
      )}

      <section className="card" aria-label="Document list">
        <div className="section-header">
          <div>
            <h2>Authorized Documents ({docs.length})</h2>
            <div className="muted">Only documents permitted by your workspace role & ACLs appear here.</div>
          </div>
          <button type="button" className="btn btn-secondary btn-sm" onClick={refresh}>
            Refresh
          </button>
        </div>

        <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", marginBottom: "1rem" }}>
          <input
            type="search"
            className="input"
            aria-label="Filter documents"
            placeholder="Search by title or filename…"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            style={{ flex: "1 1 220px" }}
          />
          <select
            aria-label="Filter by visibility"
            value={visFilter}
            onChange={(e) => setVisFilter(e.target.value as "all" | "tenant" | "restricted")}
          >
            <option value="all">All visibilities</option>
            <option value="tenant">Tenant-wide</option>
            <option value="restricted">Restricted</option>
          </select>
        </div>

        {error && <div className="alert-error">{error}</div>}
        {loading ? (
          <p className="muted">Loading documents…</p>
        ) : filteredDocs.length === 0 ? (
          <p className="muted">
            {docs.length === 0
              ? "No authorized documents in this workspace yet."
              : "No documents match your filter."}
          </p>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Title</th>
                  <th>Visibility</th>
                  <th>Status</th>
                  <th>Version</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {filteredDocs.map((d) => (
                  <tr key={d.id}>
                    <td>
                      <div>
                        <strong>{d.title}</strong>
                      </div>
                      <div className="muted mono" style={{ fontSize: "0.78rem" }}>
                        {d.original_filename}
                      </div>
                    </td>
                    <td>
                      <span className={`badge ${d.visibility === "restricted" ? "badge-warn" : ""}`}>
                        {d.visibility}
                      </span>
                    </td>
                    <td>
                      <span className={`badge ${d.status === "active" ? "badge-ok" : ""}`}>
                        {d.status}
                      </span>
                    </td>
                    <td className="mono">
                      {d.current_version_number ? `v${d.current_version_number}` : "—"}
                    </td>
                    <td style={{ display: "flex", gap: "0.45rem", flexWrap: "wrap" }}>
                      {d.current_version_id && (
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={() =>
                            setPreviewTarget({
                              docId: d.id,
                              versionId: d.current_version_id!,
                              page: 1,
                            })
                          }
                        >
                          Preview p.1
                        </button>
                      )}
                      {canMutate && (
                        <button
                          type="button"
                          className="btn btn-danger btn-sm"
                          onClick={() => handleDelete(d.id)}
                        >
                          Delete
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {previewTarget && (
        <PagePreviewModal
          documentId={previewTarget.docId}
          versionId={previewTarget.versionId}
          pageNumber={previewTarget.page}
          onClose={() => setPreviewTarget(null)}
        />
      )}
    </div>
  );
}

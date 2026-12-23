import { useEffect, useState } from "react";
import { api, ApiError, PagePreviewResponse } from "../api/client";
import { useAuth } from "../auth/AuthContext";

interface Props {
  documentId: string;
  versionId: string;
  pageNumber: number;
  onClose: () => void;
}

export function PagePreviewModal({ documentId, versionId, pageNumber, onClose }: Props) {
  const { tenantToken, logout } = useAuth();
  const [data, setData] = useState<PagePreviewResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  useEffect(() => {
    if (!tenantToken) return;
    let active = true;
    setError(null);
    api
      .getPagePreview(tenantToken, documentId, versionId, pageNumber, () =>
        logout("Session expired. Please log in again."),
      )
      .then((res) => {
        if (active) setData(res);
      })
      .catch((err) => {
        if (active) setError(err instanceof ApiError ? err.message : "Failed to load preview");
      });
    return () => {
      active = false;
    };
  }, [tenantToken, documentId, versionId, pageNumber, logout]);

  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose}>
      <div
        className="modal-panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby="preview-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <h2 id="preview-title" style={{ margin: 0 }}>
            {data
              ? `${data.document_title} (v${data.version_number}) — Page ${data.page_number}`
              : `Source Preview (Page ${pageNumber})`}
          </h2>
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Close
          </button>
        </div>

        {error && <div className="alert-error" style={{ marginTop: "0.75rem" }}>{error}</div>}
        {!data && !error && <p className="muted">Loading authorized page content…</p>}
        {data && data.blocks.length === 0 && (
          <p className="muted">No text blocks recorded for this page.</p>
        )}
        {data &&
          data.blocks.map((b) => (
            <div className="preview-block" key={b.chunk_id}>
              <div className="muted" style={{ marginBottom: "0.35rem" }}>
                <strong>{b.chunk_type}</strong>
                {b.section_path.length > 0 ? ` · ${b.section_path.join(" > ")}` : ""}
              </div>
              <pre style={{ margin: 0, whiteSpace: "pre-wrap", fontFamily: "inherit" }}>
                {b.content}
              </pre>
            </div>
          ))}
      </div>
    </div>
  );
}

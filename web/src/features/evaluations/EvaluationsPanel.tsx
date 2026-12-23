import { useCallback, useEffect, useState } from "react";
import { api, ApiError, EvaluationRunSummary, RetrievalMode } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";

export function EvaluationsPanel() {
  const { tenantToken, logout } = useAuth();
  const [runs, setRuns] = useState<EvaluationRunSummary[]>([]);
  const [splitName, setSplitName] = useState<"dev" | "holdout" | "all">("holdout");
  const [mode, setMode] = useState<RetrievalMode>("hybrid");
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadRuns = useCallback(async () => {
    if (!tenantToken) return;
    try {
      const res = await api.listEvaluationRuns(tenantToken, () => logout("Session expired."));
      setRuns(res.items);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load evaluation runs");
    }
  }, [tenantToken, logout]);

  useEffect(() => {
    loadRuns();
  }, [loadRuns]);

  const handleRun = async () => {
    if (!tenantToken) return;
    setRunning(true);
    setError(null);
    try {
      await api.createEvaluationRun(tenantToken, splitName, mode, () => logout("Session expired."));
      await loadRuns();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Evaluation run failed");
    } finally {
      setRunning(false);
    }
  };

  const latest = runs[0];
  const latestLeaks = latest
    ? (latest.aggregate_metrics.cross_tenant_leaks ?? 0) +
      (latest.aggregate_metrics.acl_leaks ?? 0)
    : null;

  return (
    <div className="card">
      <div className="section-header">
        <div>
          <h2>Evaluation & Regression Gate</h2>
          <div className="muted">
            Benchmark retrieval quality and prove zero cross-tenant or ACL leakage.
          </div>
        </div>
      </div>

      <div
        style={{
          display: "flex",
          gap: "0.75rem",
          alignItems: "center",
          flexWrap: "wrap",
          marginBottom: "1.15rem",
        }}
      >
        <select
          aria-label="Dataset split"
          value={splitName}
          onChange={(e) => setSplitName(e.target.value as "dev" | "holdout" | "all")}
        >
          <option value="holdout">Holdout split</option>
          <option value="dev">Dev split</option>
          <option value="all">All cases</option>
        </select>
        <select
          aria-label="Evaluation retrieval mode"
          value={mode}
          onChange={(e) => setMode(e.target.value as RetrievalMode)}
        >
          <option value="hybrid">Hybrid</option>
          <option value="dense">Dense</option>
          <option value="lexical">Lexical</option>
        </select>
        <button type="button" className="btn" disabled={running} onClick={handleRun}>
          {running ? "Running…" : "Run Benchmark"}
        </button>
      </div>

      {latest && (
        <div className="kpi-grid">
          <div className="kpi-card">
            <div className="kpi-label">Latest Recall@5</div>
            <div className="kpi-value">{latest.aggregate_metrics.recall_at_5 ?? "—"}</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">Latest MRR@10</div>
            <div className="kpi-value">{latest.aggregate_metrics.mrr_at_10 ?? "—"}</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">Latest nDCG@10</div>
            <div className="kpi-value">{latest.aggregate_metrics.ndcg_at_10 ?? "—"}</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">Security Leaks</div>
            <div className="kpi-value">{latestLeaks}</div>
          </div>
        </div>
      )}

      {error && <div className="alert-error">{error}</div>}
      {runs.length === 0 ? (
        <p className="muted">No evaluation runs recorded in this workspace yet.</p>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Dataset / Split</th>
                <th>Recall@5</th>
                <th>MRR@10</th>
                <th>nDCG@10</th>
                <th>Leaks</th>
                <th>Gate</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((r) => (
                <tr key={r.run_id}>
                  <td>
                    <code className="mono">{r.dataset_name}</code> ({r.split_name})
                  </td>
                  <td className="mono">{r.aggregate_metrics.recall_at_5 ?? "—"}</td>
                  <td className="mono">{r.aggregate_metrics.mrr_at_10 ?? "—"}</td>
                  <td className="mono">{r.aggregate_metrics.ndcg_at_10 ?? "—"}</td>
                  <td className="mono">
                    {(r.aggregate_metrics.cross_tenant_leaks ?? 0) +
                      (r.aggregate_metrics.acl_leaks ?? 0)}
                  </td>
                  <td>
                    <span className={`badge ${r.passed_gate ? "badge-ok" : "badge-warn"}`}>
                      {r.passed_gate ? "PASS" : "FAIL"}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

import React, { useRef, useState } from "react";
import { api, ApiError, QueryCitation, QueryResponse, RetrievalMode } from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import { PagePreviewModal } from "../../components/PagePreviewModal";

interface ChatHistoryItem {
  id: string;
  question: string;
  answer: string;
  abstained: boolean;
  abstentionReason?: string | null;
  citations: QueryCitation[];
  mode: RetrievalMode;
  traceId: string;
}

const STARTER_PROMPTS = [
  "Summarize the key rules or policies in my authorized documents.",
  "What procedures or requirements are listed?",
  "Are there any access restrictions or compliance rules?",
];

export function ChatPanel() {
  const { tenantToken, tenant, logout } = useAuth();
  const [question, setQuestion] = useState("");
  const [mode, setMode] = useState<RetrievalMode>("hybrid");
  const [streaming, setStreaming] = useState(false);
  const [askedQuestion, setAskedQuestion] = useState("");
  const [answerText, setAnswerText] = useState("");
  const [citations, setCitations] = useState<QueryCitation[]>([]);
  const [finalMeta, setFinalMeta] = useState<QueryResponse | null>(null);
  const [history, setHistory] = useState<ChatHistoryItem[]>([]);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [previewCit, setPreviewCit] = useState<QueryCitation | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const runQuery = async (rawQuestion: string) => {
    const trimmed = rawQuestion.trim();
    if (!tenantToken || !trimmed) return;

    if (finalMeta && askedQuestion) {
      setHistory((prev) => [
        {
          id: `${Date.now()}-${prev.length}`,
          question: askedQuestion,
          answer: finalMeta.answer || answerText,
          abstained: finalMeta.abstained,
          abstentionReason: finalMeta.abstention_reason,
          citations,
          mode: finalMeta.retrieval.mode,
          traceId: finalMeta.trace_id,
        },
        ...prev.slice(0, 9),
      ]);
    }

    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;

    setAskedQuestion(trimmed);
    setStreaming(true);
    setAnswerText("");
    setCitations([]);
    setFinalMeta(null);
    setCopied(false);
    setError(null);

    try {
      await api.streamQuery(
        tenantToken,
        { question: trimmed, retrieval_mode: mode, top_k: 5 },
        {
          onToken: (tok) => setAnswerText((prev) => prev + tok),
          onCitation: (cit) => setCitations((prev) => [...prev, cit]),
          onFinal: (resp) => {
            setFinalMeta(resp);
            setCitations(resp.citations);
            if (!resp.answer) setAnswerText("");
          },
          onError: (err) => setError(err.message),
        },
        ctrl.signal,
        () => logout("Session expired. Please sign in again."),
      );
    } catch (err) {
      if ((err as Error).name !== "AbortError") {
        setError(err instanceof ApiError ? err.message : "Query failed");
      }
    } finally {
      setStreaming(false);
    }
  };

  const handleAsk = async (e: React.FormEvent) => {
    e.preventDefault();
    await runQuery(question);
  };

  const handleCopy = async () => {
    const text = finalMeta?.answer || answerText;
    if (!text || !navigator.clipboard) return;
    await navigator.clipboard.writeText(text);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div>
      <div className="card">
        <div className="section-header">
          <div>
            <h2>Ask {tenant?.name}</h2>
            <div className="muted">
              Grounded answers with server-verified citations and confidence abstention.
            </div>
          </div>
          <span className="badge badge-primary">Mode: {mode}</span>
        </div>

        <form onSubmit={handleAsk}>
          <div className="field">
            <label htmlFor="chat-question">Question</label>
            <textarea
              id="chat-question"
              rows={3}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={(e) => {
                if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && !streaming && question.trim()) {
                  e.preventDefault();
                  void runQuery(question);
                }
              }}
              placeholder="Ask a question grounded in your authorized workspace documents… (Ctrl+Enter to submit)"
              required
            />
          </div>

          <div style={{ display: "flex", gap: "0.75rem", alignItems: "center", flexWrap: "wrap" }}>
            <label htmlFor="chat-mode" className="muted">
              Retrieval Mode:
            </label>
            <select
              id="chat-mode"
              value={mode}
              onChange={(e) => setMode(e.target.value as RetrievalMode)}
            >
              <option value="hybrid">Hybrid (Vector + FTS + RRF)</option>
              <option value="dense">Dense Vector</option>
              <option value="lexical">Lexical FTS</option>
            </select>
            <button type="submit" className="btn" disabled={streaming || !question.trim()}>
              {streaming ? "Streaming…" : "Ask Question"}
            </button>
            {streaming && (
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => abortRef.current?.abort()}
              >
                Cancel
              </button>
            )}
          </div>
        </form>

        {!answerText && !finalMeta && !streaming && (
          <div className="prompt-chips" aria-label="Suggested prompts">
            {STARTER_PROMPTS.map((sample) => (
              <button
                key={sample}
                type="button"
                className="prompt-chip"
                onClick={() => setQuestion(sample)}
              >
                {sample}
              </button>
            ))}
          </div>
        )}

        {error && (
          <div className="alert-error" style={{ marginTop: "1rem" }}>
            {error}
          </div>
        )}

        {(answerText || finalMeta) && (
          <div className="chat-thread" aria-live="polite">
            <div className="chat-turn">
              <div className="chat-question">
                <span>{askedQuestion || "Answer"}</span>
                {!finalMeta?.abstained && (answerText || finalMeta?.answer) && (
                  <button type="button" className="btn btn-secondary btn-sm" onClick={handleCopy}>
                    {copied ? "Copied" : "Copy"}
                  </button>
                )}
              </div>
              <div className="chat-answer-body">
                {finalMeta?.abstained ? (
                  <div className="alert-abstain" role="status" style={{ marginTop: 0 }}>
                    <strong>Abstained ({finalMeta.abstention_reason}):</strong> {finalMeta.answer}
                  </div>
                ) : (
                  <div className="preview-block" style={{ marginBottom: 0 }}>
                    <p style={{ margin: 0, whiteSpace: "pre-wrap" }}>
                      {answerText || finalMeta?.answer}
                    </p>
                  </div>
                )}

                {citations.length > 0 && (
                  <div style={{ marginTop: "0.85rem" }}>
                    <div className="muted">
                      Verified Citations (click any source to inspect the authorized page):
                    </div>
                    <div className="citation-list">
                      {citations.map((cit) => (
                        <button
                          key={cit.chunk_id}
                          type="button"
                          className="citation-chip"
                          onClick={() => setPreviewCit(cit)}
                        >
                          [{cit.citation_id}] {cit.document_title} v{cit.document_version} · p.
                          {cit.page_start ?? 1}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {finalMeta && (
                  <div className="muted" style={{ marginTop: "0.75rem" }}>
                    Mode: <span className="mono">{finalMeta.retrieval.mode}</span> · Candidates:{" "}
                    {finalMeta.retrieval.candidate_count} · Context chunks:{" "}
                    {finalMeta.retrieval.returned_context_count} · Trace:{" "}
                    <code className="mono">{finalMeta.trace_id}</code>
                  </div>
                )}
              </div>
            </div>
          </div>
        )}
      </div>

      {history.length > 0 && (
        <section className="card" aria-label="Session history">
          <div className="section-header">
            <h2>Previous Questions ({history.length})</h2>
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => setHistory([])}
            >
              Clear History
            </button>
          </div>
          <div className="chat-thread" style={{ marginTop: 0 }}>
            {history.map((item) => (
              <div className="chat-turn" key={item.id}>
                <div className="chat-question">
                  <span>{item.question}</span>
                  <span className="badge">{item.mode}</span>
                </div>
                <div className="chat-answer-body">
                  {item.abstained ? (
                    <div className="alert-abstain" style={{ marginTop: 0 }}>
                      <strong>Abstained ({item.abstentionReason}):</strong> {item.answer}
                    </div>
                  ) : (
                    <p style={{ margin: 0, whiteSpace: "pre-wrap" }}>{item.answer}</p>
                  )}
                  {item.citations.length > 0 && (
                    <div className="citation-list">
                      {item.citations.map((cit) => (
                        <button
                          key={`${item.id}-${cit.chunk_id}`}
                          type="button"
                          className="citation-chip"
                          onClick={() => setPreviewCit(cit)}
                        >
                          [{cit.citation_id}] {cit.document_title} v{cit.document_version} · p.
                          {cit.page_start ?? 1}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {previewCit && (
        <PagePreviewModal
          documentId={previewCit.document_id}
          versionId={previewCit.document_version_id}
          pageNumber={previewCit.page_start ?? 1}
          onClose={() => setPreviewCit(null)}
        />
      )}
    </div>
  );
}

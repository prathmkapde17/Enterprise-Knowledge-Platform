export interface ProblemDetail {
  type?: string;
  title?: string;
  status: number;
  detail: string;
  code?: string;
  request_id?: string;
}

export class ApiError extends Error {
  status: number;
  code: string;
  requestId: string;

  constructor(problem: ProblemDetail) {
    super(problem.detail || problem.title || "API request failed");
    this.status = problem.status;
    this.code = problem.code || `HTTP_${problem.status}`;
    this.requestId = problem.request_id || "";
  }
}

export type TenantRole = "tenant_admin" | "editor" | "viewer";
export type RetrievalMode = "hybrid" | "dense" | "lexical";

export interface UserSummary {
  id: string;
  email: string;
  display_name?: string | null;
}

export interface MembershipItem {
  tenant_id: string;
  tenant_slug: string;
  tenant_name: string;
  role: TenantRole;
}

export interface TenantSummary {
  id: string;
  slug: string;
  name: string;
}

export interface DocumentSummary {
  id: string;
  title: string;
  original_filename: string;
  mime_type: string;
  extension: string;
  visibility: "tenant" | "restricted";
  status: string;
  current_version_id?: string | null;
  current_version_number?: number | null;
  page_count?: number | null;
  created_at: string;
  updated_at: string;
}

export interface AccessGrantSummary {
  id: string;
  subject_type: "role" | "user";
  subject_id: string;
  permission: "read";
}

export interface DocumentDetail extends DocumentSummary {
  sha256: string;
  grants: AccessGrantSummary[];
}

export interface IngestionJobStatus {
  job_id: string;
  document_id: string;
  document_version_id: string;
  status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  stage: string;
  progress: number;
  error_code?: string | null;
  error?: string | null;
}

export interface PagePreviewBlock {
  chunk_id: string;
  chunk_type: string;
  content: string;
  page_start?: number | null;
  page_end?: number | null;
  section_path: string[];
}

export interface PagePreviewResponse {
  document_id: string;
  version_id: string;
  document_title: string;
  version_number: number;
  page_number: number;
  blocks: PagePreviewBlock[];
}

export interface QueryCitation {
  citation_id: string;
  document_id: string;
  document_version_id: string;
  document_title: string;
  document_version: number;
  page_start?: number | null;
  page_end?: number | null;
  chunk_id: string;
}

export interface QueryResponse {
  answer: string;
  citations: QueryCitation[];
  abstained: boolean;
  abstention_reason?: string | null;
  retrieval: {
    mode: RetrievalMode;
    candidate_count: number;
    returned_context_count: number;
  };
  trace_id: string;
}

export interface TenantMemberItem {
  user_id: string;
  email: string;
  display_name: string;
  role: TenantRole;
  status: "active" | "disabled";
  is_active: boolean;
  created_at: string;
}

export interface AuditEventItem {
  id: string;
  actor_user_id?: string | null;
  actor_email?: string | null;
  action: string;
  resource_type: string;
  resource_id?: string | null;
  request_id: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface SessionRestoreResponse {
  identity_token: string;
  user: UserSummary;
  memberships: MembershipItem[];
  tenant_token?: string | null;
  tenant?: TenantSummary | null;
  role?: TenantRole | null;
}

export interface EvaluationRunSummary {
  run_id: string;
  dataset_name: string;
  split_name: string;
  git_sha: string;
  status: string;
  passed_gate?: boolean | null;
  aggregate_metrics: Record<string, number>;
  started_at: string;
  completed_at?: string | null;
}

async function parseError(resp: Response): Promise<ApiError> {
  try {
    const body = (await resp.json()) as ProblemDetail;
    return new ApiError({ ...body, status: body.status || resp.status });
  } catch {
    return new ApiError({ status: resp.status, detail: resp.statusText || "Request failed" });
  }
}

async function requestJson<T>(
  path: string,
  options: RequestInit & { token?: string | null; onUnauthorized?: () => void } = {},
): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (options.token) {
    headers.set("Authorization", `Bearer ${options.token}`);
  }
  if (!(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const resp = await fetch(path, { credentials: "same-origin", ...options, headers });
  if (!resp.ok) {
    if (resp.status === 401 && options.onUnauthorized) {
      options.onUnauthorized();
    }
    throw await parseError(resp);
  }
  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}

export const api = {
  loginToken: (email: string, password: string) =>
    requestJson<{ access_token: string; expires_in: number; user: UserSummary }>(
      "/api/v1/auth/token",
      { method: "POST", body: JSON.stringify({ email, password }) },
    ),

  registerWorkspace: (body: {
    email: string;
    display_name: string;
    password: string;
    tenant_name: string;
    tenant_slug?: string;
  }) =>
    requestJson<{ access_token: string; expires_in: number; user: UserSummary }>(
      "/api/v1/auth/register",
      { method: "POST", body: JSON.stringify(body) },
    ),

  changePassword: (
    token: string,
    currentPassword: string,
    newPassword: string,
    onUnauthorized?: () => void,
  ) =>
    requestJson<void>("/api/v1/auth/change-password", {
      method: "POST",
      token,
      body: JSON.stringify({
        current_password: currentPassword,
        new_password: newPassword,
      }),
      onUnauthorized,
    }),

  listTenantMembers: (token: string, onUnauthorized?: () => void) =>
    requestJson<{ items: TenantMemberItem[] }>("/api/v1/auth/users", {
      token,
      onUnauthorized,
    }),

  addTenantMember: (
    token: string,
    body: { email: string; display_name: string; role: TenantRole; password?: string },
    onUnauthorized?: () => void,
  ) =>
    requestJson<TenantMemberItem>("/api/v1/auth/users", {
      method: "POST",
      token,
      body: JSON.stringify(body),
      onUnauthorized,
    }),

  updateTenantMember: (
    token: string,
    userId: string,
    body: { role?: TenantRole; status?: "active" | "disabled" },
    onUnauthorized?: () => void,
  ) =>
    requestJson<TenantMemberItem>(`/api/v1/auth/users/${userId}`, {
      method: "PATCH",
      token,
      body: JSON.stringify(body),
      onUnauthorized,
    }),

  logoutToken: (token: string) =>
    requestJson<void>("/api/v1/auth/logout", {
      method: "POST",
      token,
    }),

  restoreSession: () => requestJson<SessionRestoreResponse>("/api/v1/auth/session"),

  listAuditEvents: (token: string, limit = 30, onUnauthorized?: () => void) =>
    requestJson<{ items: AuditEventItem[] }>(`/api/v1/auth/audit-events?limit=${limit}`, {
      token,
      onUnauthorized,
    }),

  getMemberships: (identityToken: string, onUnauthorized?: () => void) =>
    requestJson<{ items: MembershipItem[] }>("/api/v1/me/memberships", {
      token: identityToken,
      onUnauthorized,
    }),

  selectTenant: (identityToken: string, tenantSlug: string, onUnauthorized?: () => void) =>
    requestJson<{
      access_token: string;
      expires_in: number;
      tenant: TenantSummary;
      role: TenantRole;
    }>("/api/v1/auth/select-tenant", {
      method: "POST",
      token: identityToken,
      body: JSON.stringify({ tenant_slug: tenantSlug }),
      onUnauthorized,
    }),

  listDocuments: (token: string, onUnauthorized?: () => void) =>
    requestJson<{ items: DocumentSummary[] }>("/api/v1/documents?limit=50", {
      token,
      onUnauthorized,
    }),

  getDocument: (token: string, docId: string, onUnauthorized?: () => void) =>
    requestJson<DocumentDetail>(`/api/v1/documents/${docId}`, { token, onUnauthorized }),

  uploadDocument: (
    token: string,
    form: FormData,
    idempotencyKey: string,
    onUnauthorized?: () => void,
  ) =>
    requestJson<{ document_id: string; version_id: string; job_id: string; status: string }>(
      "/api/v1/documents",
      {
        method: "POST",
        token,
        headers: { "Idempotency-Key": idempotencyKey },
        body: form,
        onUnauthorized,
      },
    ),

  getJobStatus: (token: string, jobId: string, onUnauthorized?: () => void) =>
    requestJson<IngestionJobStatus>(`/api/v1/ingestion-jobs/${jobId}`, { token, onUnauthorized }),

  deleteDocument: (token: string, docId: string, onUnauthorized?: () => void) =>
    requestJson<void>(`/api/v1/documents/${docId}`, {
      method: "DELETE",
      token,
      onUnauthorized,
    }),

  updateDocumentAccess: (
    token: string,
    docId: string,
    visibility: "tenant" | "restricted",
    grants: Array<{ subject_type: "role" | "user"; subject_id: string; permission: "read" }>,
    onUnauthorized?: () => void,
  ) =>
    requestJson<DocumentDetail>(`/api/v1/documents/${docId}/access`, {
      method: "PUT",
      token,
      body: JSON.stringify({ visibility, grants }),
      onUnauthorized,
    }),

  getPagePreview: (
    token: string,
    docId: string,
    versionId: string,
    pageNumber: number,
    onUnauthorized?: () => void,
  ) =>
    requestJson<PagePreviewResponse>(
      `/api/v1/documents/${docId}/versions/${versionId}/pages/${pageNumber}`,
      { token, onUnauthorized },
    ),

  listEvaluationRuns: (token: string, onUnauthorized?: () => void) =>
    requestJson<{ items: EvaluationRunSummary[] }>("/api/v1/evaluations/runs", {
      token,
      onUnauthorized,
    }),

  createEvaluationRun: (
    token: string,
    splitName: "dev" | "holdout" | "all",
    mode: RetrievalMode,
    onUnauthorized?: () => void,
  ) =>
    requestJson<EvaluationRunSummary>("/api/v1/evaluations/runs", {
      method: "POST",
      token,
      body: JSON.stringify({
        dataset_name: "data/eval/v1.jsonl",
        split_name: splitName,
        retrieval_mode: mode,
      }),
      onUnauthorized,
    }),

  async streamQuery(
    token: string,
    body: { question: string; retrieval_mode: RetrievalMode; top_k?: number },
    handlers: {
      onToken: (text: string) => void;
      onCitation: (cit: QueryCitation) => void;
      onFinal: (finalResp: QueryResponse) => void;
      onError: (err: ApiError) => void;
    },
    signal?: AbortSignal,
    onUnauthorized?: () => void,
  ): Promise<void> {
    const resp = await fetch("/api/v1/query/stream", {
      method: "POST",
      credentials: "same-origin",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(body),
      signal,
    });
    if (!resp.ok || !resp.body) {
      if (resp.status === 401 && onUnauthorized) {
        onUnauthorized();
      }
      throw await parseError(resp);
    }

    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      const frames = buffer.split("\n\n");
      buffer = frames.pop() || "";
      for (const frame of frames) {
        if (!frame.trim()) continue;
        let eventType = "message";
        let dataLine = "";
        for (const line of frame.split("\n")) {
          if (line.startsWith("event: ")) {
            eventType = line.slice(7).trim();
          } else if (line.startsWith("data: ")) {
            dataLine += line.slice(6);
          }
        }
        if (!dataLine) continue;
        const parsed = JSON.parse(dataLine);
        if (eventType === "token") {
          handlers.onToken(String(parsed.text || ""));
        } else if (eventType === "citation") {
          handlers.onCitation(parsed as QueryCitation);
        } else if (eventType === "final") {
          handlers.onFinal(parsed as QueryResponse);
        } else if (eventType === "error") {
          handlers.onError(new ApiError({ status: 500, detail: parsed.detail, code: parsed.code }));
        }
      }
    }
  },
};

# Threat Model & Security Controls

**System:** Permission-Aware Enterprise Knowledge Platform (EKP)

## 1. Security Boundaries

1. **Authentication & Workspace Selection:**
   - Passwords hashed with Argon2id (`app/security/passwords.py`).
   - Two-stage short-lived JWT (`HS256` fixed allowlist): identity token (`scope="identity"`) cannot access tenant resources; tenant token (`scope="tenant"`, `tid`) requires verified active membership in `tenant_memberships` and re-verifies membership status on every request (`app/security/tenant_context.py`).
   - Client-supplied `tenant_id`, `role`, or `user_id` fields in request bodies or headers never grant authority.
2. **Database Isolation (Defense in Depth):**
   - Runtime DB role (`ekp_app`) is non-superuser, non-table-owner, and lacks `BYPASSRLS`.
   - `ENABLE ROW LEVEL SECURITY` and `FORCE ROW LEVEL SECURITY` are enabled on `tenant_memberships`, `audit_events`, `documents`, `document_versions`, `document_access_grants`, `ingestion_jobs`, `document_chunks`, `evaluation_runs`, and `evaluation_results`.
   - Transaction-local `set_config('app.tenant_id', ..., true)` and `set_config('app.user_id', ..., true)` prevent pooled connection reuse from leaking tenant context.
3. **Retrieval & Document ACLs:**
   - Both pgvector dense search and PostgreSQL FTS lexical search enforce `visibility = 'tenant' OR :role = 'tenant_admin' OR EXISTS (document_access_grants)` inside SQL before any chunk reaches the application or LLM.
   - Soft-deleted (`deleted_at IS NOT NULL`) and superseded versions (`current_version_id != document_version_id`) are excluded at query time.
4. **LLM Prompt-Injection & Citation Validation:**
   - System prompts explicitly delimit retrieved chunks inside `<retrieved_evidence>` as untrusted data.
   - Every cited chunk UUID returned by the LLM is validated server-side against the exact retrieved authorized chunk set; titles, versions, and page numbers are resolved from PostgreSQL, never model text.
5. **Upload & Storage Safety:**
   - Extension allowlist, magic-byte/OOXML inspection (rejecting macro-enabled `.docx` `vbaProject.bin`), filename sanitization, 25 MiB / 300-page bounds, random object keys never returned in API payloads, and automatic object cleanup on DB error.
6. **Observability Privacy:**
   - `TRACE_CONTENT_ENABLED=false` by default; `SafeJsonFormatter` redacts JWTs, Bearer tokens, DSN passwords, and sensitive keys (`raw_prompt`, `raw_answer`, `llm_api_key`, etc.).

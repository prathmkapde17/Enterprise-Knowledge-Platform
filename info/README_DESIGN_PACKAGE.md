# Permission-Aware Enterprise Knowledge Platform — Design Package v1.2

This package contains the product architecture, implementation specification, repository layout, completion checklist and a concrete cloud release runbook for the first portfolio project.

## Files to give the coding agent

1. `HLD_Enterprise_Knowledge_RAG.md` — product scope, goals, architecture, security boundaries, non-functional requirements and milestones.
2. `LLD_Enterprise_Knowledge_RAG.md` — detailed repository structure, database schema/RLS, APIs, ingestion/retrieval/answer flow, UI contract, tests, CI/CD and deployment requirements.
3. `DEPLOYMENT_RUNBOOK_GCP.md` — Google Cloud infrastructure, secrets, network, migration, API/worker deployment, smoke test, monitoring, rollback and teardown.
4. `PROJECT_COMPLETION_CHECKLIST.md` — evidence-based milestone and final release checklist.
5. `deploy/gcp/worker-pool.yaml.example` — non-secret Cloud Run worker-pool manifest starter; validate/adapt it to the current Cloud Run API/CLI.
6. `deploy/gcp/terraform/README.md` — infrastructure-as-code requirements and resource layout.
7. `OPERATIONS_RUNBOOK_TEMPLATE.md` — operational runbook structure the coding agent must complete with implementation-specific values and tested procedures.
8. `CODING_AGENT_START_HERE.md` — mandatory execution order and prompt to start the implementation.

## Human-readable copies

- `HLD_Enterprise_Knowledge_RAG.pdf` / `.docx`
- `LLD_Enterprise_Knowledge_RAG.pdf` / `.docx`

## Recommended coding-agent inputs

Feed the HLD, LLD, deployment runbook, completion checklist, operations-runbook template and `CODING_AGENT_START_HERE.md`. Also provide the `deploy/` directory so the agent can inspect the deployment templates and helper scripts. These Markdown files are canonical because they preserve code fences, folder trees and commands. PDFs/DOCX are for human review.

## Important boundary

These are design and implementation instructions, not the finished application source code. The coding agent still has to inspect the pinned upstream repository, implement the milestones, run the tests, create the cloud resources under your Google Cloud account, configure your secrets/provider key and verify the deployed HTTPS application. Do not claim success for any step that has not actually run.

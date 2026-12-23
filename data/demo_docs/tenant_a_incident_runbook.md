# Acme Synthetic Corp — Incident Response & SRE Runbook (RB-SRE-309)

## 1. Severity Matrix & Escalation SLAs

| Severity | Customer Impact | Initial Response SLA | Escalation Channel |
| --- | --- | --- | --- |
| SEV-1 | Complete service outage or data exposure | 15 minutes | PagerDuty `#inc-sev1-bridge` |
| SEV-2 | Degraded latency > 2000ms or partial errors | 30 minutes | Slack `#sre-triage` |
| SEV-3 | Single-component warning, no user impact | 4 business hours | Jira SRE-Ops queue |

## 2. Database & Queue Recovery

When ingestion worker leases expire (`lease_expires_at < now()`), PostgreSQL `claim_next_ingestion_job` automatically reclaims stalled jobs up to 3 attempts. Operators must never disable Row-Level Security (`FORCE ROW LEVEL SECURITY`) during incident triage.

## 3. Post-Incident Review

Blameless postmortems (`PIR-TEMPLATE-v3`) must be drafted within 48 hours of SEV-1 or SEV-2 resolution and reviewed at the weekly Reliability Sync every Thursday at 10:00 UTC.

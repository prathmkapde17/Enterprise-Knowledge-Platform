"""End-to-end deployment smoke test covering auth, upload, worker ingestion, query, abstention, and isolation."""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import uuid

import httpx


async def run_smoke(
    *,
    base_url: str,
    email_a: str,
    password_a: str,
    tenant_a: str,
    email_b: str,
    password_b: str,
    tenant_b: str,
    poll_timeout_s: float = 60.0,
) -> dict:
    marker = f"SMOKE-CODE-{uuid.uuid4().hex[:8].upper()}"
    async with httpx.AsyncClient(base_url=base_url.rstrip("/"), timeout=30.0) as client:
        # 0. UI root serves HTML
        root = await client.get("/")
        root.raise_for_status()
        assert "text/html" in root.headers.get("content-type", "")

        # 1. Health endpoints
        live = await client.get("/health/live")
        live.raise_for_status()
        assert live.json()["status"] == "ok"

        ready = await client.get("/health/ready")
        ready.raise_for_status()
        ready_body = ready.json()
        assert ready_body["status"] == "ready"
        assert "postgresql://" not in json.dumps(ready_body)

        # 2. Unauthenticated protected route rejected
        unauth = await client.get("/api/v1/documents")
        assert unauth.status_code == 401

        # 3. Login + memberships + tenant selection for Tenant A editor/admin
        login_a = await client.post("/api/v1/auth/token", json={"email": email_a, "password": password_a})
        login_a.raise_for_status()
        id_tok_a = login_a.json()["access_token"]

        memb_a = await client.get("/api/v1/me/memberships", headers={"Authorization": f"Bearer {id_tok_a}"})
        memb_a.raise_for_status()
        assert any(m["tenant_slug"] == tenant_a for m in memb_a.json()["items"])

        sel_a = await client.post(
            "/api/v1/auth/select-tenant",
            headers={"Authorization": f"Bearer {id_tok_a}"},
            json={"tenant_slug": tenant_a},
        )
        sel_a.raise_for_status()
        tok_a = sel_a.json()["access_token"]

        # 4. Upload synthetic document and wait for worker completion
        content = (
            f"# Smoke Verification Policy\n\n"
            f"The mandatory verification token for smoke tests is {marker}.\n"
        ).encode()
        up = await client.post(
            "/api/v1/documents",
            headers={"Authorization": f"Bearer {tok_a}"},
            data={"title": f"Smoke Doc {marker}", "visibility": "tenant"},
            files={"file": ("smoke_policy.md", content, "text/markdown")},
        )
        assert up.status_code == 202, up.text
        job_id = up.json()["job_id"]
        doc_id = up.json()["document_id"]

        deadline = time.monotonic() + poll_timeout_s
        job_status = "queued"
        while time.monotonic() < deadline:
            jr = await client.get(
                f"/api/v1/ingestion-jobs/{job_id}",
                headers={"Authorization": f"Bearer {tok_a}"},
            )
            jr.raise_for_status()
            job_status = jr.json()["status"]
            if job_status == "succeeded":
                break
            if job_status == "failed":
                raise RuntimeError(f"Smoke ingestion job failed: {jr.json()}")
            await asyncio.sleep(1.0)
        if job_status != "succeeded":
            raise TimeoutError(f"Ingestion job {job_id} did not succeed within {poll_timeout_s}s")

        # 5. Query returns cited answer
        q_ok = await client.post(
            "/api/v1/query",
            headers={"Authorization": f"Bearer {tok_a}"},
            json={"question": f"What is the verification token {marker}?", "retrieval_mode": "hybrid"},
        )
        q_ok.raise_for_status()
        q_body = q_ok.json()
        assert q_body["abstained"] is False
        assert len(q_body["citations"]) >= 1
        assert q_body["citations"][0]["document_id"] == doc_id

        # 6. Unanswerable query abstains
        q_abs = await client.post(
            "/api/v1/query",
            headers={"Authorization": f"Bearer {tok_a}"},
            json={"question": "What is the submarine reactor core temperature?", "retrieval_mode": "lexical"},
        )
        q_abs.raise_for_status()
        assert q_abs.json()["abstained"] is True

        # 7. Cross-tenant negative test from Tenant B
        login_b = await client.post("/api/v1/auth/token", json={"email": email_b, "password": password_b})
        login_b.raise_for_status()
        sel_b = await client.post(
            "/api/v1/auth/select-tenant",
            headers={"Authorization": f"Bearer {login_b.json()['access_token']}"},
            json={"tenant_slug": tenant_b},
        )
        sel_b.raise_for_status()
        tok_b = sel_b.json()["access_token"]

        cross_doc = await client.get(
            f"/api/v1/documents/{doc_id}",
            headers={"Authorization": f"Bearer {tok_b}"},
        )
        assert cross_doc.status_code == 404

        cross_q = await client.post(
            "/api/v1/query",
            headers={"Authorization": f"Bearer {tok_b}"},
            json={"question": marker, "retrieval_mode": "hybrid"},
        )
        cross_q.raise_for_status()
        assert cross_q.json()["abstained"] is True
        assert cross_q.json()["citations"] == []

        # Clean up smoke doc
        await client.delete(f"/api/v1/documents/{doc_id}", headers={"Authorization": f"Bearer {tok_a}"})

    return {"status": "passed", "marker": marker, "document_id": doc_id, "job_id": job_id}


def main() -> int:
    parser = argparse.ArgumentParser(description="Run deployed HTTPS smoke tests.")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--email-a", default="editor-a@example.test")
    parser.add_argument("--password-a", default="DemoPass123!")
    parser.add_argument("--tenant-a", default="tenant-a")
    parser.add_argument("--email-b", default="viewer-b@example.test")
    parser.add_argument("--password-b", default="DemoPass123!")
    parser.add_argument("--tenant-b", default="tenant-b")
    parser.add_argument("--timeout", type=float, default=60.0)
    args = parser.parse_args()
    try:
        res = asyncio.run(
            run_smoke(
                base_url=args.base_url,
                email_a=args.email_a,
                password_a=args.password_a,
                tenant_a=args.tenant_a,
                email_b=args.email_b,
                password_b=args.password_b,
                tenant_b=args.tenant_b,
                poll_timeout_s=args.timeout,
            )
        )
        print(json.dumps(res, indent=2))
        return 0
    except Exception as exc:  # noqa: BLE001
        print(json.dumps({"status": "failed", "error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

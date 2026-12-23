"""Unit tests for M1 security primitives: Argon2id, JWT, RBAC, ACL, redaction."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.config import Settings
from app.core.errors import AuthenticationError, PermissionDeniedError
from app.core.logging import redact_mapping, redact_text
from app.security.authorization import (
    can_delete_document,
    can_manage_access,
    can_run_evaluation,
    can_upload,
    is_document_accessible,
    require_role,
)
from app.security.passwords import hash_password, verify_password
from app.security.principal import RequestPrincipal
from app.security.tokens import create_identity_token, create_tenant_token, decode_token


def _settings() -> Settings:
    return Settings(
        app_env="test",
        jwt_secret_key="unit-test-secret-key-with-at-least-32-bytes",
        jwt_issuer="test-issuer",
        jwt_audience="test-audience",
        jwt_access_ttl_minutes=15,
    )


def test_argon2id_password_roundtrip() -> None:
    hashed = hash_password("StrongPass123!")
    assert hashed.startswith("$argon2id$")
    assert verify_password("StrongPass123!", hashed) is True
    assert verify_password("WrongPass123!", hashed) is False
    assert verify_password("", hashed) is False


def test_identity_and_tenant_tokens() -> None:
    cfg = _settings()
    uid = uuid.uuid4()
    tid = uuid.uuid4()

    id_tok, ttl = create_identity_token(user_id=uid, email="a@example.test", settings=cfg)
    assert ttl == 900
    id_claims = decode_token(id_tok, cfg)
    assert id_claims.scope == "identity"
    assert id_claims.tid is None
    assert id_claims.sub == str(uid)

    t_tok, _ = create_tenant_token(user_id=uid, tenant_id=tid, email="a@example.test", settings=cfg)
    t_claims = decode_token(t_tok, cfg)
    assert t_claims.scope == "tenant"
    assert t_claims.tid == str(tid)


def test_token_rejects_none_alg_and_expired() -> None:
    cfg = _settings()
    uid = uuid.uuid4()

    none_tok = jwt.encode(
        {
            "sub": str(uid),
            "email": "a@example.test",
            "scope": "identity",
            "iss": cfg.jwt_issuer,
            "aud": cfg.jwt_audience,
            "jti": "j1",
            "iat": int(datetime.now(UTC).timestamp()),
            "exp": int((datetime.now(UTC) + timedelta(minutes=5)).timestamp()),
        },
        "",
        algorithm="none",
    )
    with pytest.raises(AuthenticationError):
        decode_token(none_tok, cfg)

    expired_tok, _ = create_identity_token(
        user_id=uid, email="a@example.test", settings=cfg, ttl_minutes=-1
    )
    with pytest.raises(AuthenticationError) as exc_info:
        decode_token(expired_tok, cfg)
    assert exc_info.value.code == "TOKEN_EXPIRED"


def test_role_and_document_acl_policy() -> None:
    tid = uuid.uuid4()
    other_tid = uuid.uuid4()
    uid_admin = uuid.uuid4()
    uid_editor = uuid.uuid4()
    uid_viewer = uuid.uuid4()

    admin = RequestPrincipal(user_id=uid_admin, tenant_id=tid, role="tenant_admin", email="ad@x.test")
    editor = RequestPrincipal(user_id=uid_editor, tenant_id=tid, role="editor", email="ed@x.test")
    viewer = RequestPrincipal(user_id=uid_viewer, tenant_id=tid, role="viewer", email="vw@x.test")

    assert can_upload("tenant_admin") is True
    assert can_upload("editor") is True
    assert can_upload("viewer") is False
    assert can_manage_access("tenant_admin") is True
    assert can_manage_access("editor") is False
    assert can_run_evaluation("editor") is True
    assert can_run_evaluation("viewer") is False
    assert can_delete_document(editor, uid_editor) is True
    assert can_delete_document(editor, uid_admin) is False
    assert can_delete_document(viewer, uid_viewer) is False

    with pytest.raises(PermissionDeniedError):
        require_role(viewer, {"tenant_admin"}, "grant access")

    # Tenant-visible document
    assert is_document_accessible(
        principal=viewer, document_tenant_id=tid, visibility="tenant", deleted_at=None, grants=[]
    )
    # Cross-tenant denied even if tenant-visible
    assert not is_document_accessible(
        principal=viewer, document_tenant_id=other_tid, visibility="tenant", deleted_at=None, grants=[]
    )
    # Soft-deleted denied
    assert not is_document_accessible(
        principal=admin,
        document_tenant_id=tid,
        visibility="tenant",
        deleted_at=datetime.now(UTC),
        grants=[],
    )
    # Restricted document: admin sees it, ungranted viewer does not, granted viewer/role does
    assert is_document_accessible(
        principal=admin, document_tenant_id=tid, visibility="restricted", deleted_at=None, grants=[]
    )
    assert not is_document_accessible(
        principal=viewer, document_tenant_id=tid, visibility="restricted", deleted_at=None, grants=[]
    )
    assert is_document_accessible(
        principal=viewer,
        document_tenant_id=tid,
        visibility="restricted",
        deleted_at=None,
        grants=[("user", str(uid_viewer), "read")],
    )
    assert is_document_accessible(
        principal=editor,
        document_tenant_id=tid,
        visibility="restricted",
        deleted_at=None,
        grants=[("role", "editor", "read")],
    )


def test_log_redaction() -> None:
    sample = "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjMifQ.sig postgresql+asyncpg://ekp_app:supersecret@localhost/db"
    redacted = redact_text(sample)
    assert "supersecret" not in redacted
    assert "eyJhbGciOiJIUzI1NiJ9" not in redacted

    mapping = redact_mapping({"jwt_secret_key": "abc", "safe_id": "123"})
    assert mapping["jwt_secret_key"] == "[REDACTED]"
    assert mapping["safe_id"] == "123"


async def test_jti_revocation_fallback() -> None:
    from app.security.revocation import is_token_revoked, revoke_token

    jti = f"test-jti-{uuid.uuid4()}"
    assert await is_token_revoked(None, jti=jti) is False
    await revoke_token(None, jti=jti, exp_timestamp=int(datetime.now(UTC).timestamp()) + 300)
    assert await is_token_revoked(None, jti=jti) is True


async def test_openai_compatible_provider_maps_upstream_errors() -> None:
    import httpx
    from openai import APIStatusError, APITimeoutError

    from app.core.errors import BadGatewayError, ServiceUnavailableError
    from app.llm.provider import OpenAICompatibleLLMProvider
    from app.retrieval.contracts import RetrievedChunk

    cfg = Settings(
        app_env="test",
        llm_api_key="dummy-key",
        llm_base_url="https://example.invalid/v1",
        llm_model="missing-model",
    )
    provider = OpenAICompatibleLLMProvider(cfg)
    chunk = RetrievedChunk(
        chunk_id=uuid.uuid4(),
        parent_chunk_id=None,
        document_id=uuid.uuid4(),
        document_version_id=uuid.uuid4(),
        document_title="Doc",
        document_version=1,
        chunk_type="paragraph",
        content="Sample content",
        page_start=1,
        page_end=1,
        section_path=[],
        table_id=None,
        score=0.9,
        channel_ranks={"dense": 1},
    )

    req = httpx.Request("POST", "https://example.invalid/v1/chat/completions")
    resp_404 = httpx.Response(404, request=req)

    async def _fail_404(**_kwargs: object) -> object:
        raise APIStatusError("not found", response=resp_404, body={"error": "not found"})

    provider._client.chat.completions.create = _fail_404  # type: ignore[method-assign]
    with pytest.raises(BadGatewayError) as bg_exc:
        await provider.generate_answer(question="Q?", chunks=[chunk])
    assert bg_exc.value.status_code == 502
    assert bg_exc.value.code == "UPSTREAM_LLM_ERROR"

    async def _fail_timeout(**_kwargs: object) -> object:
        raise APITimeoutError(request=req)

    provider._client.chat.completions.create = _fail_timeout  # type: ignore[method-assign]
    with pytest.raises(ServiceUnavailableError) as su_exc:
        await provider.generate_answer(question="Q?", chunks=[chunk])
    assert su_exc.value.status_code == 503
    assert su_exc.value.code == "LLM_TIMEOUT"

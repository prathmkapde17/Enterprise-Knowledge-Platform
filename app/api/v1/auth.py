"""Auth, self-registration, and workspace member API routes."""
from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response

from app.core.config import Settings
from app.core.errors import AuthenticationError, PermissionDeniedError
from app.core.rate_limits import enforce_rate_limit
from app.schemas.auth import (
    AuditEventListResponse,
    ChangePasswordRequest,
    CreateTenantMemberRequest,
    IdentityTokenResponse,
    LoginRequest,
    MembershipListResponse,
    MeResponse,
    RegisterRequest,
    SelectTenantRequest,
    SessionRestoreResponse,
    TenantMemberItem,
    TenantMemberListResponse,
    TenantTokenResponse,
    UpdateTenantMemberRequest,
)
from app.security.principal import IdentityPrincipal, RequestPrincipal
from app.security.revocation import is_token_revoked, revoke_token
from app.security.tenant_context import (
    get_identity_principal,
    get_request_principal,
    get_session_factory,
)
from app.security.tokens import decode_token
from app.services.auth_service import AuthService

router = APIRouter(tags=["auth"])

IDENTITY_COOKIE_NAME = "ekp_identity"
TENANT_COOKIE_NAME = "ekp_tenant"


def _is_https(request: Request, settings: Settings) -> bool:
    if request.url.scheme == "https":
        return True
    if settings.trust_proxy_headers:
        return request.headers.get("X-Forwarded-Proto", "").split(",")[0].strip().lower() == "https"
    return False


def _set_auth_cookie(
    response: Response,
    request: Request,
    settings: Settings,
    *,
    name: str,
    value: str,
    max_age: int,
) -> None:
    response.set_cookie(
        key=name,
        value=value,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=_is_https(request, settings),
        path="/",
    )


def _clear_auth_cookies(response: Response, request: Request, settings: Settings) -> None:
    secure = _is_https(request, settings)
    for name in (IDENTITY_COOKIE_NAME, TENANT_COOKIE_NAME):
        response.delete_cookie(key=name, path="/", httponly=True, samesite="lax", secure=secure)


def _client_host(request: Request) -> str:
    settings: Settings = request.app.state.settings
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
        if forwarded:
            return forwarded
    return request.client.host if request.client else "unknown"


def _auth_service(request: Request) -> AuthService:
    settings: Settings = request.app.state.settings
    return AuthService(get_session_factory(request), settings)


@router.post("/auth/token", response_model=IdentityTokenResponse)
async def login_token(
    request: Request,
    response: Response,
    body: LoginRequest,
    service: AuthService = Depends(_auth_service),
) -> IdentityTokenResponse:
    settings: Settings = request.app.state.settings
    await enforce_rate_limit(
        redis_client=getattr(request.app.state, "redis_client", None),
        bucket_key=f"login:{_client_host(request)}:{body.email}",
        limit=settings.rate_limit_login_per_minute,
        window_seconds=60,
    )
    tok = await service.authenticate_user(email=body.email, password=body.password)
    _set_auth_cookie(
        response,
        request,
        settings,
        name=IDENTITY_COOKIE_NAME,
        value=tok.access_token,
        max_age=tok.expires_in,
    )
    response.delete_cookie(
        key=TENANT_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=_is_https(request, settings),
    )
    return tok


@router.post("/auth/register", response_model=IdentityTokenResponse, status_code=201)
async def register_workspace(
    request: Request,
    response: Response,
    body: RegisterRequest,
    service: AuthService = Depends(_auth_service),
) -> IdentityTokenResponse:
    settings: Settings = request.app.state.settings
    if not settings.allow_self_registration:
        raise PermissionDeniedError(
            "Self-service workspace registration is disabled.",
            code="REGISTRATION_DISABLED",
        )
    await enforce_rate_limit(
        redis_client=getattr(request.app.state, "redis_client", None),
        bucket_key=f"register:{_client_host(request)}",
        limit=settings.rate_limit_register_per_hour,
        window_seconds=3600,
    )
    tok = await service.register_workspace(body)
    _set_auth_cookie(
        response,
        request,
        settings,
        name=IDENTITY_COOKIE_NAME,
        value=tok.access_token,
        max_age=tok.expires_in,
    )
    response.delete_cookie(
        key=TENANT_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=_is_https(request, settings),
    )
    return tok


@router.get("/auth/session", response_model=SessionRestoreResponse)
async def restore_session(
    request: Request,
    response: Response,
    service: AuthService = Depends(_auth_service),
) -> SessionRestoreResponse:
    settings: Settings = request.app.state.settings
    redis_client = getattr(request.app.state, "redis_client", None)
    raw_id = request.cookies.get(IDENTITY_COOKIE_NAME)
    if not raw_id:
        raise AuthenticationError("No active session cookie", code="SESSION_NOT_FOUND")

    try:
        id_claims = decode_token(raw_id, settings)
        if id_claims.scope != "identity":
            raise AuthenticationError("Invalid session scope", code="INVALID_TOKEN")
        if await is_token_revoked(redis_client, jti=id_claims.jti):
            raise AuthenticationError("Session token has been revoked", code="TOKEN_REVOKED")
        user_id = UUID(id_claims.sub)
    except (AuthenticationError, ValueError) as exc:
        _clear_auth_cookies(response, request, settings)
        if isinstance(exc, AuthenticationError):
            raise
        raise AuthenticationError("Malformed session token", code="INVALID_TOKEN") from exc

    valid_tenant_token: str | None = None
    valid_tenant_id: UUID | None = None
    raw_tenant = request.cookies.get(TENANT_COOKIE_NAME)
    if raw_tenant:
        try:
            t_claims = decode_token(raw_tenant, settings)
            if (
                t_claims.scope == "tenant"
                and t_claims.sub == str(user_id)
                and t_claims.tid
                and not await is_token_revoked(redis_client, jti=t_claims.jti)
            ):
                valid_tenant_token = raw_tenant
                valid_tenant_id = UUID(t_claims.tid)
        except (AuthenticationError, ValueError):
            valid_tenant_token = None
            valid_tenant_id = None

    if raw_tenant and valid_tenant_token is None:
        response.delete_cookie(
            key=TENANT_COOKIE_NAME,
            path="/",
            httponly=True,
            samesite="lax",
            secure=_is_https(request, settings),
        )

    return await service.restore_session(
        identity_token=raw_id,
        user_id=user_id,
        tenant_token=valid_tenant_token,
        tenant_id=valid_tenant_id,
    )


@router.post("/auth/logout", status_code=204)
async def logout_token(
    request: Request,
    principal: IdentityPrincipal = Depends(get_identity_principal),
) -> Response:
    settings: Settings = request.app.state.settings
    redis_client = getattr(request.app.state, "redis_client", None)
    await revoke_token(
        redis_client,
        jti=principal.token_id,
        exp_timestamp=principal.token_exp,
    )
    for cookie_name in (IDENTITY_COOKIE_NAME, TENANT_COOKIE_NAME):
        raw_cookie = request.cookies.get(cookie_name)
        if not raw_cookie:
            continue
        try:
            claims = decode_token(raw_cookie, settings)
            await revoke_token(redis_client, jti=claims.jti, exp_timestamp=claims.exp)
        except AuthenticationError:
            pass

    resp = Response(status_code=204)
    _clear_auth_cookies(resp, request, settings)
    return resp


@router.post("/auth/change-password", status_code=204)
async def change_password(
    body: ChangePasswordRequest,
    principal: IdentityPrincipal = Depends(get_identity_principal),
    service: AuthService = Depends(_auth_service),
) -> Response:
    await service.change_password(
        principal,
        current_password=body.current_password,
        new_password=body.new_password,
    )
    return Response(status_code=204)


@router.get("/me/memberships", response_model=MembershipListResponse)
async def my_memberships(
    principal: IdentityPrincipal = Depends(get_identity_principal),
    service: AuthService = Depends(_auth_service),
) -> MembershipListResponse:
    return await service.get_memberships(principal)


@router.post("/auth/select-tenant", response_model=TenantTokenResponse)
async def select_tenant(
    request: Request,
    response: Response,
    body: SelectTenantRequest,
    principal: IdentityPrincipal = Depends(get_identity_principal),
    service: AuthService = Depends(_auth_service),
) -> TenantTokenResponse:
    settings: Settings = request.app.state.settings
    tok = await service.select_tenant(principal, tenant_slug=body.tenant_slug)
    _set_auth_cookie(
        response,
        request,
        settings,
        name=TENANT_COOKIE_NAME,
        value=tok.access_token,
        max_age=tok.expires_in,
    )
    return tok


@router.get("/me", response_model=MeResponse)
async def get_me(
    principal: RequestPrincipal = Depends(get_request_principal),
    service: AuthService = Depends(_auth_service),
) -> MeResponse:
    return await service.get_me(principal)


@router.get("/auth/users", response_model=TenantMemberListResponse)
async def list_tenant_members(
    principal: RequestPrincipal = Depends(get_request_principal),
    service: AuthService = Depends(_auth_service),
) -> TenantMemberListResponse:
    return await service.list_tenant_members(principal)


@router.post("/auth/users", response_model=TenantMemberItem, status_code=201)
async def add_tenant_member(
    body: CreateTenantMemberRequest,
    principal: RequestPrincipal = Depends(get_request_principal),
    service: AuthService = Depends(_auth_service),
) -> TenantMemberItem:
    return await service.add_tenant_member(principal, body)


@router.patch("/auth/users/{user_id}", response_model=TenantMemberItem)
async def update_tenant_member(
    user_id: UUID,
    body: UpdateTenantMemberRequest,
    principal: RequestPrincipal = Depends(get_request_principal),
    service: AuthService = Depends(_auth_service),
) -> TenantMemberItem:
    return await service.update_tenant_member(principal, target_user_id=user_id, body=body)


@router.get("/auth/audit-events", response_model=AuditEventListResponse)
async def list_audit_events(
    limit: int = Query(default=50, ge=1, le=200),
    principal: RequestPrincipal = Depends(get_request_principal),
    service: AuthService = Depends(_auth_service),
) -> AuditEventListResponse:
    return await service.list_audit_events(principal, limit=limit)

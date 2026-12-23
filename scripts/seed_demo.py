"""Seed synthetic tenants and demo users for local/test environments only."""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.db.models import Tenant, TenantMembership, User
from app.db.session import set_transaction_tenant_context
from app.security.passwords import hash_password

DEMO_PASSWORD = os.getenv("EKP_DEMO_PASSWORD", "DemoPass123!")

DEMO_TENANTS = [
    ("tenant-a", "Acme Synthetic Corp"),
    ("tenant-b", "Beacon Synthetic Labs"),
]

DEMO_USERS = [
    # email, display_name, memberships: [(tenant_slug, role)]
    ("admin-a@example.test", "Alice Admin (Tenant A)", [("tenant-a", "tenant_admin")]),
    ("editor-a@example.test", "Evan Editor (Tenant A)", [("tenant-a", "editor")]),
    ("viewer-a@example.test", "Vera Viewer (Tenant A)", [("tenant-a", "viewer")]),
    (
        "multi-ab@example.test",
        "Maya Multi-Tenant (Editor A / Viewer B)",
        [("tenant-a", "editor"), ("tenant-b", "viewer")],
    ),
    ("admin-b@example.test", "Bob Admin (Tenant B)", [("tenant-b", "tenant_admin")]),
    ("viewer-b@example.test", "Victor Viewer (Tenant B)", [("tenant-b", "viewer")]),
]


async def seed_demo() -> None:
    settings = get_settings()
    if settings.app_env in {"production", "staging"}:
        raise RuntimeError("Refusing to run seed_demo.py in staging or production mode.")

    engine = create_async_engine(settings.effective_migration_url)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    tenant_map: dict[str, Tenant] = {}
    async with factory() as session, session.begin():
        for slug, name in DEMO_TENANTS:
            tenant = await session.scalar(select(Tenant).where(Tenant.slug == slug))
            if tenant is None:
                tenant = Tenant(slug=slug, name=name, status="active")
                session.add(tenant)
                await session.flush()
            else:
                tenant.name = name
                tenant.status = "active"
            tenant_map[slug] = tenant

        for email, display_name, memberships in DEMO_USERS:
            user = await session.scalar(select(User).where(User.email == email))
            if user is None:
                user = User(
                    email=email,
                    display_name=display_name,
                    password_hash=hash_password(DEMO_PASSWORD),
                    is_active=True,
                )
                session.add(user)
                await session.flush()
            else:
                user.password_hash = hash_password(DEMO_PASSWORD)
                user.is_active = True

            for slug, role in memberships:
                tenant = tenant_map[slug]
                await set_transaction_tenant_context(session, tenant_id=tenant.id, user_id=user.id)
                existing = await session.scalar(
                    select(TenantMembership).where(
                        TenantMembership.tenant_id == tenant.id,
                        TenantMembership.user_id == user.id,
                    )
                )
                if existing is None:
                    session.add(
                        TenantMembership(
                            tenant_id=tenant.id,
                            user_id=user.id,
                            role=role,
                            status="active",
                        )
                    )
                else:
                    existing.role = role
                    existing.status = "active"

    await engine.dispose()
    print(f"Seeded {len(DEMO_TENANTS)} tenants and {len(DEMO_USERS)} users.")


def main() -> None:
    asyncio.run(seed_demo())


if __name__ == "__main__":
    main()

"""Bootstrap an initial tenant and tenant_admin user."""
from __future__ import annotations

import argparse
import asyncio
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


async def _create_admin(
    *,
    tenant_slug: str,
    tenant_name: str,
    email: str,
    display_name: str,
    password: str,
) -> None:
    settings = get_settings()
    engine = create_async_engine(settings.effective_migration_url)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    normalized_slug = tenant_slug.strip().lower()
    normalized_email = email.strip().lower()

    async with factory() as session, session.begin():
        tenant = await session.scalar(select(Tenant).where(Tenant.slug == normalized_slug))
        if tenant is None:
            tenant = Tenant(slug=normalized_slug, name=tenant_name.strip(), status="active")
            session.add(tenant)
            await session.flush()

        user = await session.scalar(select(User).where(User.email == normalized_email))
        if user is None:
            user = User(
                email=normalized_email,
                display_name=display_name.strip(),
                password_hash=hash_password(password),
                is_active=True,
            )
            session.add(user)
            await session.flush()

        await set_transaction_tenant_context(session, tenant_id=tenant.id, user_id=user.id)
        membership = await session.scalar(
            select(TenantMembership).where(
                TenantMembership.tenant_id == tenant.id,
                TenantMembership.user_id == user.id,
            )
        )
        if membership is None:
            membership = TenantMembership(
                tenant_id=tenant.id,
                user_id=user.id,
                role="tenant_admin",
                status="active",
            )
            session.add(membership)
        else:
            membership.role = "tenant_admin"
            membership.status = "active"

    await engine.dispose()
    print(f"Bootstrapped tenant_admin '{normalized_email}' in tenant '{normalized_slug}'.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Bootstrap an initial tenant and tenant_admin user.")
    parser.add_argument("--tenant-slug", required=True)
    parser.add_argument("--tenant-name", required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--display-name", default="Tenant Admin")
    parser.add_argument("--password", required=True)
    args = parser.parse_args()
    asyncio.run(
        _create_admin(
            tenant_slug=args.tenant_slug,
            tenant_name=args.tenant_name,
            email=args.email,
            display_name=args.display_name,
            password=args.password,
        )
    )


if __name__ == "__main__":
    main()

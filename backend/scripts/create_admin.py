"""Bootstrap the first PaperMark administrator (docs/06 §2, docs/07 §6.2).

Run ONCE per environment from a trusted machine. Needs, in backend/.env or the environment:
DATABASE_URL, SUPABASE_URL, SUPABASE_SECRET_KEY (server-only) and AUTH_REDIRECT_URL (the
frontend's /auth/set-password page). Public sign-up stays disabled: the Auth Admin API
invite used here is not affected by that switch.

    uv run python -m scripts.create_admin --email admin@institution.edu --full-name "Name"
    uv run python -m scripts.create_admin ... --dry-run     # checks only, changes nothing

The invited person receives an email, opens the link and sets their own password. No
password is ever chosen, printed or stored by this script.

Safety: refuses when an active admin already exists (use --allow-additional for a second
admin), asks for typed confirmation unless --yes, and audits the bootstrap.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from dataclasses import dataclass

from sqlalchemy import func, insert, select

from app.audit import AuditContext, write_audit
from app.config import Settings
from app.core.errors import AppError
from app.db.models import Profile, UserRole
from app.db.session import Database, build_engine, build_sessionmaker
from app.integrations.supabase_auth import AuthAdmin, SupabaseAuthAdmin
from app.schemas.common import normalize_email


@dataclass(frozen=True)
class BootstrapResult:
    profile_id: str
    email: str


class BootstrapError(Exception):
    pass


async def bootstrap_admin(
    db: Database,
    auth_admin: AuthAdmin,
    *,
    email: str,
    full_name: str,
    redirect_to: str | None,
    allow_additional: bool = False,
    dry_run: bool = False,
) -> BootstrapResult | None:
    try:
        email = normalize_email(email)
    except ValueError as exc:
        raise BootstrapError("Invalid email address") from exc
    full_name = " ".join(full_name.split())
    if not 1 <= len(full_name) <= 200:
        raise BootstrapError("Full name must be 1-200 characters")

    async with db.system_tx() as session:
        if await session.scalar(select(Profile.id).where(func.lower(Profile.email) == email)):
            raise BootstrapError("A PaperMark profile with this email already exists")
        admins = await session.scalar(
            select(func.count())
            .select_from(Profile)
            .where(Profile.role == UserRole.admin, Profile.is_active.is_(True))
        )
    if admins and not allow_additional:
        raise BootstrapError(
            f"{admins} active administrator(s) already exist; use --allow-additional "
            "to add another, or invite through the application."
        )
    if dry_run:
        return None

    auth_user = await auth_admin.invite(email, redirect_to)
    try:
        async with db.system_tx() as session:
            await session.execute(
                insert(Profile).values(
                    id=auth_user.id,
                    email=email,
                    full_name=full_name,
                    role=UserRole.admin,
                    is_active=True,
                )
            )
            await write_audit(
                session,
                AuditContext(user_agent="scripts.create_admin"),
                action="admin.bootstrap",
                entity_type="profile",
                entity_id=auth_user.id,
                after={"email": email, "full_name": full_name, "role": "admin"},
                actor_id=auth_user.id,
            )
    except Exception:
        # Compensation: never leave a login without a PaperMark profile.
        await auth_admin.delete_user(auth_user.id)
        raise
    return BootstrapResult(profile_id=str(auth_user.id), email=email)


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--email", required=True)
    p.add_argument("--full-name", required=True)
    p.add_argument("--allow-additional", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--yes", action="store_true", help="skip the typed confirmation")
    return p


def _check_config(settings: Settings) -> list[str]:
    return [
        name
        for name, value in (
            ("DATABASE_URL", settings.database_url),
            ("SUPABASE_URL", settings.supabase_url),
            ("SUPABASE_SECRET_KEY", settings.supabase_secret_key),
            ("AUTH_REDIRECT_URL", settings.auth_redirect_url),
        )
        if not value
    ]


async def _run(args: argparse.Namespace, settings: Settings) -> int:
    assert settings.supabase_url and settings.supabase_secret_key
    engine = build_engine(settings)
    assert engine is not None
    db = Database(build_sessionmaker(engine))
    auth_admin = SupabaseAuthAdmin(
        settings.supabase_url, settings.supabase_secret_key.get_secret_value()
    )
    try:
        result = await bootstrap_admin(
            db,
            auth_admin,
            email=args.email,
            full_name=args.full_name,
            redirect_to=settings.auth_redirect_url,
            allow_additional=args.allow_additional,
            dry_run=args.dry_run,
        )
    except (BootstrapError, AppError) as exc:
        print(f"Bootstrap refused: {exc}", file=sys.stderr)
        return 1
    finally:
        await engine.dispose()

    if result is None:
        print("Dry run passed: configuration and database checks OK. Nothing was changed.")
    else:
        print(f"Invitation sent to {result.email}. Profile id {result.profile_id} (role admin).")
    return 0


def main() -> int:
    args = _parser().parse_args()
    settings = Settings()
    missing = _check_config(settings)
    if missing:
        print("Missing configuration: " + ", ".join(missing), file=sys.stderr)
        return 2
    if not args.dry_run and not args.yes:
        print(f"Environment: {settings.environment}   Supabase: {settings.supabase_url}")
        typed = input(f"Type the admin email ({args.email}) to confirm the invitation: ")
        if typed.strip().lower() != args.email.strip().lower():
            print("Confirmation did not match; nothing was changed.", file=sys.stderr)
            return 1
    return asyncio.run(_run(args, settings))


if __name__ == "__main__":
    sys.exit(main())

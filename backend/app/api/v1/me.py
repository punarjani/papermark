from __future__ import annotations

from fastapi import APIRouter, Request

from app.audit import AuditContext
from app.core.deps import CurrentUserDep, DatabaseDep
from app.schemas.users import MeOut, MeUpdate, ProfileOut
from app.services import profiles

router = APIRouter(tags=["me"])


def _me(profile: object, role_permissions: list[str]) -> MeOut:
    base = ProfileOut.model_validate(profile)
    return MeOut(**base.model_dump(), permissions=role_permissions)


@router.get("/me", response_model=MeOut)
async def get_me(user: CurrentUserDep, db: DatabaseDep) -> MeOut:
    """Current profile, role and permissions. The role comes from `profiles`, never the token."""
    profile = await profiles.get_me(db, user)
    return _me(profile, profiles.permissions_for(profile.role))


@router.patch("/me", response_model=MeOut)
async def update_me(
    body: MeUpdate, request: Request, user: CurrentUserDep, db: DatabaseDep
) -> MeOut:
    """Users may change only their own `full_name` and `phone`."""
    profile = await profiles.update_me(db, user, body, AuditContext.from_request(request))
    return _me(profile, profiles.permissions_for(profile.role))

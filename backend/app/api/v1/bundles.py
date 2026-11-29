from __future__ import annotations

import uuid

from fastapi import APIRouter, Request, Response, status

from app.audit import AuditContext
from app.core.deps import AdminUser, CurrentUserDep, DatabaseDep, TeacherUser
from app.db.models import AssignmentStatus
from app.schemas.bundles import (
    AddScripts,
    AdminDashboard,
    AssignBody,
    AssignmentOut,
    AutoSplit,
    BundleCreate,
    BundleDetail,
    BundleOut,
    ExamProgress,
    ReassignBody,
    TeacherDashboard,
)
from app.services import bundles as svc

router = APIRouter(tags=["bundles"])


@router.get("/exams/{exam_id}/bundles", response_model=list[BundleOut])
async def list_bundles(exam_id: uuid.UUID, admin: AdminUser, db: DatabaseDep) -> list[BundleOut]:
    return await svc.list_bundles(db, admin, exam_id)


@router.post(
    "/exams/{exam_id}/bundles", response_model=BundleOut, status_code=status.HTTP_201_CREATED
)
async def create_bundle(
    exam_id: uuid.UUID, body: BundleCreate, request: Request, admin: AdminUser, db: DatabaseDep
) -> BundleOut:
    return await svc.create_bundle(db, admin, exam_id, body, AuditContext.from_request(request))


@router.post("/exams/{exam_id}/bundles:auto-split", response_model=list[BundleOut])
async def auto_split(
    exam_id: uuid.UUID, body: AutoSplit, request: Request, admin: AdminUser, db: DatabaseDep
) -> list[BundleOut]:
    """`{size}`: open bundles of N scripts. `{teacher_ids}`: split evenly and assign."""
    return await svc.auto_split(db, admin, exam_id, body, AuditContext.from_request(request))


@router.get("/exams/{exam_id}/progress", response_model=ExamProgress)
async def exam_progress(exam_id: uuid.UUID, admin: AdminUser, db: DatabaseDep) -> ExamProgress:
    return await svc.exam_progress(db, admin, exam_id)


@router.get("/bundles/{bundle_id}", response_model=BundleDetail)
async def get_bundle(bundle_id: uuid.UUID, user: CurrentUserDep, db: DatabaseDep) -> BundleDetail:
    """Admins: any bundle. Teachers: only their own (others are 404)."""
    return await svc.get_bundle(db, user, bundle_id)


@router.post("/bundles/{bundle_id}:assign", response_model=BundleOut)
async def assign_bundle(
    bundle_id: uuid.UUID, body: AssignBody, request: Request, admin: AdminUser, db: DatabaseDep
) -> BundleOut:
    return await svc.assign(
        db, admin, bundle_id, body.teacher_id, body.due_at, AuditContext.from_request(request)
    )


@router.post("/bundles/{bundle_id}:reassign", response_model=BundleOut)
async def reassign_bundle(
    bundle_id: uuid.UUID, body: ReassignBody, request: Request, admin: AdminUser, db: DatabaseDep
) -> BundleOut:
    """Revokes unsubmitted assignments of the current teacher (kept for audit)."""
    return await svc.reassign(
        db, admin, bundle_id, body.teacher_id, body.reason, AuditContext.from_request(request)
    )


@router.post("/bundles/{bundle_id}/submissions", response_model=BundleOut)
async def add_scripts(
    bundle_id: uuid.UUID, body: AddScripts, request: Request, admin: AdminUser, db: DatabaseDep
) -> BundleOut:
    return await svc.add_scripts(
        db, admin, bundle_id, body.submission_ids, AuditContext.from_request(request)
    )


@router.delete(
    "/bundles/{bundle_id}/submissions/{submission_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def remove_script(
    bundle_id: uuid.UUID,
    submission_id: uuid.UUID,
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
) -> Response:
    await svc.remove_script(db, admin, bundle_id, submission_id, AuditContext.from_request(request))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/my/bundles", response_model=list[BundleOut])
async def my_bundles(teacher: TeacherUser, db: DatabaseDep) -> list[BundleOut]:
    return await svc.my_bundles(db, teacher)


@router.get("/my/assignments", response_model=list[AssignmentOut])
async def my_assignments(
    teacher: TeacherUser,
    db: DatabaseDep,
    status: AssignmentStatus | None = None,
    bundle_id: uuid.UUID | None = None,
) -> list[AssignmentOut]:
    return await svc.my_assignments(db, teacher, status, bundle_id)


@router.get("/dashboard/teacher", response_model=TeacherDashboard)
async def teacher_dashboard(teacher: TeacherUser, db: DatabaseDep) -> TeacherDashboard:
    return await svc.teacher_dashboard(db, teacher)


@router.get("/dashboard/admin", response_model=AdminDashboard)
async def admin_dashboard(admin: AdminUser, db: DatabaseDep) -> AdminDashboard:
    return await svc.admin_dashboard(db, admin)

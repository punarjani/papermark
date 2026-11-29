"""Submit/reopen valuations; admin review, correction and approval (docs/03 §7, §7a)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Query, Request, status

from app.api.v1.submissions import SettingsDep, StorageDep
from app.api.v1.workspace import IfMatch, _version
from app.audit import AuditContext
from app.core.deps import AdminUser, DatabaseDep, TeacherUser
from app.db.models import ResultStatus
from app.schemas.results import (
    BulkApproveIn,
    BulkApproveOut,
    CorrectionsIn,
    Reason,
    ResultDetail,
    ResultList,
    SubmitOut,
    ValidateOut,
)
from app.schemas.workspace import SessionOut
from app.services import evaluation as ev
from app.services import results as svc

router = APIRouter(tags=["evaluation"])


@router.post("/sessions/{session_id}:validate", response_model=ValidateOut)
async def validate(session_id: uuid.UUID, teacher: TeacherUser, db: DatabaseDep) -> ValidateOut:
    """Dry run of submit: what still needs marks, and the backend totals."""
    return await ev.validate_session(db, teacher, session_id)


@router.post("/sessions/{session_id}:submit", response_model=SubmitOut)
async def submit(
    session_id: uuid.UUID,
    request: Request,
    teacher: TeacherUser,
    db: DatabaseDep,
    if_match: IfMatch = None,
) -> SubmitOut:
    """Final validation and freeze. Creates the result for admin review."""
    return await ev.submit_session(
        db, teacher, session_id, _version(if_match), AuditContext.from_request(request)
    )


@router.post("/sessions/{session_id}:reopen", response_model=SessionOut)
async def reopen_session(
    session_id: uuid.UUID, body: Reason, request: Request, admin: AdminUser, db: DatabaseDep
) -> SessionOut:
    return await ev.reopen_session(
        db, admin, session_id, body.reason, AuditContext.from_request(request)
    )


@router.get("/exams/{exam_id}/results", response_model=ResultList)
async def list_results(
    exam_id: uuid.UUID,
    admin: AdminUser,
    db: DatabaseDep,
    status_: Annotated[ResultStatus | None, Query(alias="status")] = None,
) -> ResultList:
    return await svc.list_results(db, admin, exam_id, status_)


@router.post("/exams/{exam_id}/results:approve-bulk", response_model=BulkApproveOut)
async def approve_bulk(
    exam_id: uuid.UUID, body: BulkApproveIn, request: Request, admin: AdminUser, db: DatabaseDep
) -> BulkApproveOut:
    """Approves pending results without corrections; `{"confirm": true}` is required."""
    return await svc.approve_bulk(db, admin, exam_id, AuditContext.from_request(request))


@router.get("/results/{result_id}", response_model=ResultDetail)
async def get_result(
    result_id: uuid.UUID,
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
    storage: StorageDep,
    settings: SettingsDep,
) -> ResultDetail:
    return await svc.get_result(
        db, storage, settings, admin, result_id, AuditContext.from_request(request)
    )


@router.put("/results/{result_id}/marks", response_model=ResultDetail)
async def correct(
    result_id: uuid.UUID,
    body: CorrectionsIn,
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
    storage: StorageDep,
    settings: SettingsDep,
    if_match: IfMatch = None,
) -> ResultDetail:
    """`If-Match: <result version>`. Every changed mark needs `correction_reason`."""
    ctx = AuditContext.from_request(request)
    await svc.correct_marks(db, admin, result_id, body, _version(if_match), ctx)
    return await svc.get_result(db, storage, settings, admin, result_id, ctx)


@router.post("/results/{result_id}:approve", status_code=status.HTTP_204_NO_CONTENT)
async def approve(
    result_id: uuid.UUID,
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
    if_match: IfMatch = None,
) -> None:
    await svc.approve(db, admin, result_id, _version(if_match), AuditContext.from_request(request))


@router.post("/results/{result_id}:withhold", status_code=status.HTTP_204_NO_CONTENT)
async def withhold(
    result_id: uuid.UUID, body: Reason, request: Request, admin: AdminUser, db: DatabaseDep
) -> None:
    await svc.withhold(db, admin, result_id, body.reason, AuditContext.from_request(request))


@router.post("/results/{result_id}:reopen", status_code=status.HTTP_204_NO_CONTENT)
async def reopen_result(
    result_id: uuid.UUID, body: Reason, request: Request, admin: AdminUser, db: DatabaseDep
) -> None:
    await svc.reopen(db, admin, result_id, body.reason, AuditContext.from_request(request))

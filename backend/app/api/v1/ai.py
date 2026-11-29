"""AI suggestions (docs/03 §8). No endpoint lets AI output become a mark without a teacher
action, and none submits or approves anything."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request, status

from app.api.v1.submissions import SettingsDep
from app.api.v1.workspace import IfMatch, _version
from app.audit import AuditContext
from app.core.deps import AdminUser, CurrentUserDep, DatabaseDep, TeacherUser
from app.db.models import AIDecision
from app.schemas.ai import (
    AcceptIn,
    AIEvaluationOut,
    AISettings,
    AIStatusOut,
    BulkTriggerOut,
    ModifyIn,
    RejectIn,
    TriggerIn,
    TriggerOut,
)
from app.schemas.workspace import MarksOut
from app.services import ai as svc

router = APIRouter(tags=["ai"])


@router.post(
    "/submissions/{submission_id}/ai-evaluations",
    response_model=TriggerOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def trigger(
    submission_id: uuid.UUID,
    body: TriggerIn,
    request: Request,
    user: CurrentUserDep,
    db: DatabaseDep,
    settings: SettingsDep,
) -> TriggerOut:
    """Admins; teachers only when the exam allows it and they hold the script."""
    return await svc.trigger(
        db, settings, user, submission_id, body.question_ids, AuditContext.from_request(request)
    )


@router.post("/exams/{exam_id}/ai-evaluations:bulk", response_model=BulkTriggerOut)
async def trigger_bulk(
    exam_id: uuid.UUID, request: Request, admin: AdminUser, db: DatabaseDep, settings: SettingsDep
) -> BulkTriggerOut:
    return await svc.trigger_bulk(db, settings, admin, exam_id, AuditContext.from_request(request))


@router.get("/submissions/{submission_id}/ai-evaluations", response_model=list[AIEvaluationOut])
async def latest(
    submission_id: uuid.UUID, user: CurrentUserDep, db: DatabaseDep
) -> list[AIEvaluationOut]:
    """Latest suggestion per question."""
    return await svc.latest(db, user, submission_id)


@router.get("/ai-evaluations/{ai_id}", response_model=AIEvaluationOut)
async def get(ai_id: uuid.UUID, user: CurrentUserDep, db: DatabaseDep) -> AIEvaluationOut:
    return await svc.get(db, user, ai_id)


@router.post("/ai-evaluations/{ai_id}:accept", response_model=MarksOut)
async def accept(
    ai_id: uuid.UUID,
    body: AcceptIn,
    request: Request,
    teacher: TeacherUser,
    db: DatabaseDep,
    if_match: IfMatch = None,
) -> MarksOut:
    """`If-Match: <session version>`. Writes the suggested mark as the teacher."""
    out = await svc.decide(
        db,
        teacher,
        ai_id,
        AIDecision.accepted,
        AuditContext.from_request(request),
        if_match=_version(if_match),
        batch_id=body.batch_id,
        comment=body.comment,
    )
    assert out is not None
    return out


@router.post("/ai-evaluations/{ai_id}:modify", response_model=MarksOut)
async def modify(
    ai_id: uuid.UUID,
    body: ModifyIn,
    request: Request,
    teacher: TeacherUser,
    db: DatabaseDep,
    if_match: IfMatch = None,
) -> MarksOut:
    out = await svc.decide(
        db,
        teacher,
        ai_id,
        AIDecision.modified,
        AuditContext.from_request(request),
        if_match=_version(if_match),
        batch_id=body.batch_id,
        awarded=body.awarded_marks,
        comment=body.comment,
    )
    assert out is not None
    return out


@router.post("/ai-evaluations/{ai_id}:reject", status_code=status.HTTP_204_NO_CONTENT)
async def reject(
    ai_id: uuid.UUID, body: RejectIn, request: Request, teacher: TeacherUser, db: DatabaseDep
) -> None:
    await svc.decide(
        db,
        teacher,
        ai_id,
        AIDecision.rejected,
        AuditContext.from_request(request),
        reason=body.reason,
    )


@router.get("/ai/status", response_model=AIStatusOut)
async def ai_status(admin: AdminUser, db: DatabaseDep, settings: SettingsDep) -> AIStatusOut:
    return await svc.status(db, settings, admin)


@router.put("/settings/ai", response_model=AISettings)
async def put_ai_settings(
    body: AISettings, request: Request, admin: AdminUser, db: DatabaseDep
) -> AISettings:
    """Provider allow-list and the hosted-processing approval record (docs/06 §10)."""
    return await svc.put_settings(db, admin, body, AuditContext.from_request(request))

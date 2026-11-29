"""Reports and analytics (docs/03 §10). Administrators only; exports are audited."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse, Response

from app.audit import AuditContext
from app.core.deps import AdminUser, DatabaseDep
from app.services import reports as svc

router = APIRouter(tags=["reports"])

MEDIA = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
ApprovedOnly = Annotated[bool, Query()]


@router.get("/exams/{exam_id}/reports/marks", response_model=None)
async def marks(
    exam_id: uuid.UUID,
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
    format: Literal["json", "csv", "xlsx"] = "json",
    approved_only: ApprovedOnly = False,
) -> Response:
    content, name = await svc.marks_export(
        db, admin, exam_id, format, approved_only, AuditContext.from_request(request)
    )
    if isinstance(content, dict):
        return JSONResponse(content)
    return Response(
        content,
        media_type=MEDIA[format],
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/exams/{exam_id}/reports/summary", response_model=svc.ExamSummary)
async def summary(
    exam_id: uuid.UUID, admin: AdminUser, db: DatabaseDep, approved_only: ApprovedOnly = False
) -> svc.ExamSummary:
    return await svc.summary(db, admin, exam_id, approved_only)


@router.get("/exams/{exam_id}/reports/question-analysis", response_model=list[svc.QuestionReport])
async def question_analysis(
    exam_id: uuid.UUID, admin: AdminUser, db: DatabaseDep, approved_only: ApprovedOnly = False
) -> list[svc.QuestionReport]:
    return await svc.question_analysis(db, admin, exam_id, approved_only)


@router.get("/exams/{exam_id}/reports/teacher-summary", response_model=list[svc.TeacherReport])
async def teacher_summary(
    exam_id: uuid.UUID, admin: AdminUser, db: DatabaseDep
) -> list[svc.TeacherReport]:
    return await svc.teacher_summary(db, admin, exam_id)


@router.get("/exams/{exam_id}/reports/ai-agreement", response_model=svc.AIAgreement)
async def ai_agreement(exam_id: uuid.UUID, admin: AdminUser, db: DatabaseDep) -> svc.AIAgreement:
    return await svc.ai_agreement(db, admin, exam_id)

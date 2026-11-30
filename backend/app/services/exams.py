"""Exam CRUD and lifecycle (docs/03 §4). Admin only; every change audited.

Lifecycle (V1):
    draft --publish--> published --start-evaluation--> evaluating
    published --unpublish--> draft            (fix mistakes before evaluation starts)
    draft | published | completed --archive--> archived (read-only)
`evaluating -> under_review -> completed` is driven by the review workflow (Phase 6).
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import AuditContext, write_audit
from app.core.deps import CurrentUser
from app.core.errors import AppError
from app.db.models import Exam, ExamStatus
from app.db.session import Database
from app.exams.structure import Problem, readiness_problems, structure_errors
from app.schemas.common import PageParams
from app.schemas.exams import STRUCTURAL_FIELDS, ExamCreate, ExamUpdate
from app.services import exam_structure

SORTS: dict[str, Any] = {
    "created_at": Exam.created_at,
    "exam_date": Exam.exam_date,
    "code": func.lower(Exam.code),
    "title": func.lower(Exam.title),
    "academic_year": Exam.academic_year,
}

TRANSITIONS: dict[str, tuple[set[ExamStatus], ExamStatus]] = {
    "publish": ({ExamStatus.draft}, ExamStatus.published),
    "unpublish": ({ExamStatus.published}, ExamStatus.draft),
    "start_evaluation": ({ExamStatus.published}, ExamStatus.evaluating),
    "archive": (
        {ExamStatus.draft, ExamStatus.published, ExamStatus.completed},
        ExamStatus.archived,
    ),
}


def not_found() -> AppError:
    return AppError(404, "NOT_FOUND", "Exam not found")


def problems_error(message: str, problems: list[Problem], status: int = 422) -> AppError:
    return AppError(
        status,
        "VALIDATION_ERROR" if status == 422 else "INVALID_STATE",
        message,
        [{"field": p.path, "issue": "invalid", "message": p.message} for p in problems],
    )


def _snapshot(exam: Exam) -> dict[str, Any]:
    keep = (
        "code title course_code course_name academic_year semester class_name exam_date "
        "duration_minutes total_max_marks pass_marks marks_step ai_enabled "
        "teacher_can_trigger_ai instructions status"
    ).split()
    return {k: getattr(exam, k) for k in keep}


async def get_exam_row(session: AsyncSession, exam_id: uuid.UUID, *, lock: bool = False) -> Exam:
    stmt = select(Exam).where(Exam.id == exam_id)
    if lock:
        stmt = stmt.with_for_update()
    exam = await session.scalar(stmt)
    if exam is None:
        raise not_found()
    return exam


def _check_marks(total: Decimal, step: Decimal, pass_marks: Decimal | None) -> None:
    details = []
    if (total / step) != (total / step).to_integral_value():
        details.append(
            {
                "field": "total_max_marks",
                "issue": "step",
                "message": f"Total must be a multiple of the marking step {step}",
            }
        )
    if pass_marks is not None and pass_marks > total:
        details.append(
            {
                "field": "pass_marks",
                "issue": "range",
                "message": "Pass marks cannot exceed the total",
            }
        )
    if details:
        raise AppError(422, "VALIDATION_ERROR", str(details[0]["message"]), details)


async def _code_taken(session: AsyncSession, code: str, exclude: uuid.UUID | None = None) -> bool:
    stmt = select(Exam.id).where(func.lower(Exam.code) == code.lower())
    if exclude:
        stmt = stmt.where(Exam.id != exclude)
    return bool(await session.scalar(stmt))


def _duplicate_code() -> AppError:
    return AppError(
        409,
        "CONFLICT",
        "An exam with this code already exists",
        [{"field": "code", "issue": "duplicate"}],
    )


async def list_exams(
    db: Database,
    admin: CurrentUser,
    page: PageParams,
    status: ExamStatus | None,
    academic_year: str | None,
    q: str | None,
    sort: str,
) -> tuple[list[Exam], int]:
    column = SORTS.get(sort.lstrip("-"))
    if column is None:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "Unsupported sort",
            [{"field": "sort", "issue": "allowed: " + ", ".join(sorted(SORTS))}],
        )
    conditions = []
    if status:
        conditions.append(Exam.status == status)
    if academic_year:
        conditions.append(Exam.academic_year == academic_year)
    if q:
        pattern = (
            "%"
            + q.strip().lower().replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
            + "%"
        )
        conditions.append(
            or_(
                *(
                    func.lower(c).like(pattern, escape="\\")
                    for c in (Exam.code, Exam.title, Exam.course_code, Exam.course_name)
                )
            )
        )
    order = column.desc().nulls_last() if sort.startswith("-") else column.asc().nulls_last()
    async with db.user_tx(admin.claims_json) as session:
        total = await session.scalar(select(func.count()).select_from(Exam).where(*conditions))
        rows = await session.scalars(
            select(Exam)
            .where(*conditions)
            .order_by(order, Exam.id)
            .offset(page.offset)
            .limit(page.page_size)
        )
        return list(rows), int(total or 0)


async def create_exam(
    db: Database, admin: CurrentUser, data: ExamCreate, ctx: AuditContext
) -> Exam:
    _check_marks(data.total_max_marks, data.marks_step, data.pass_marks)
    values = data.model_dump()
    values["valuation_mode"] = data.valuation_mode.value
    try:
        async with db.user_tx(admin.claims_json) as session:
            if await _code_taken(session, data.code):
                raise _duplicate_code()
            exam_id = await session.scalar(
                insert(Exam).values(**values, created_by=admin.id).returning(Exam.id)
            )
            assert exam_id is not None
            exam = await get_exam_row(session, exam_id)
            await write_audit(
                session,
                ctx,
                action="exam.create",
                entity_type="exam",
                entity_id=exam.id,
                exam_id=exam.id,
                after=_snapshot(exam),
            )
            return exam
    except IntegrityError as exc:
        raise _duplicate_code() from exc


async def get_exam(db: Database, user: CurrentUser, exam_id: uuid.UUID) -> Exam:
    async with db.user_tx(user.claims_json) as session:
        return await get_exam_row(session, exam_id)


async def update_exam(
    db: Database, admin: CurrentUser, exam_id: uuid.UUID, data: ExamUpdate, ctx: AuditContext
) -> Exam:
    changes = {k: getattr(data, k) for k in data.model_fields_set}
    for required in (
        "title",
        "course_name",
        "code",
        "course_code",
        "academic_year",
        "total_max_marks",
        "marks_step",
    ):
        if required in changes and changes[required] is None:
            raise AppError(
                422,
                "VALIDATION_ERROR",
                f"{required} cannot be empty",
                [{"field": required, "issue": "required"}],
            )
    async with db.user_tx(admin.claims_json) as session:
        exam = await get_exam_row(session, exam_id, lock=True)
        if exam.status in (ExamStatus.archived, ExamStatus.completed):
            raise AppError(409, "INVALID_STATE", f"A {exam.status.value} exam cannot be edited")
        structural = STRUCTURAL_FIELDS & changes.keys()
        if structural and exam.status is not ExamStatus.draft:
            raise AppError(
                409,
                "INVALID_STATE",
                "Code, course code, academic year, total marks and marking step can only be "
                "changed while the exam is a draft",
                [{"field": f, "issue": "locked"} for f in sorted(structural)],
            )
        total = changes.get("total_max_marks", exam.total_max_marks)
        step = changes.get("marks_step", exam.marks_step)
        pass_marks = changes["pass_marks"] if "pass_marks" in changes else exam.pass_marks
        _check_marks(total, step, pass_marks)
        if "code" in changes and await _code_taken(session, changes["code"], exam_id):
            raise _duplicate_code()
        if "marks_step" in changes:
            sections = await exam_structure.load_nodes(session, exam_id)
            errors = structure_errors(sections, step)
            if errors:
                raise problems_error(
                    "The existing questions do not fit the new marking step", errors
                )
        before = {k: getattr(exam, k) for k in changes}
        if changes and before != changes:
            await session.execute(update(Exam).where(Exam.id == exam_id).values(**changes))
            await write_audit(
                session,
                ctx,
                action="exam.update",
                entity_type="exam",
                entity_id=exam_id,
                exam_id=exam_id,
                before=before,
                after=changes,
            )
            await session.refresh(exam)
        return exam


async def transition(
    db: Database, admin: CurrentUser, exam_id: uuid.UUID, action: str, ctx: AuditContext
) -> Exam:
    allowed, target = TRANSITIONS[action]
    async with db.user_tx(admin.claims_json) as session:
        exam = await get_exam_row(session, exam_id, lock=True)
        if exam.status not in allowed:
            raise AppError(
                409,
                "INVALID_STATE",
                f"Cannot {action.replace('_', ' ')} an exam that is {exam.status.value}",
            )
        if action == "publish":
            sections = await exam_structure.load_nodes(session, exam_id)
            problems = structure_errors(sections, exam.marks_step) + readiness_problems(
                sections, exam.total_max_marks
            )
            if problems:
                raise problems_error("The exam is not ready to publish", problems, status=409)
        before = exam.status
        await session.execute(update(Exam).where(Exam.id == exam_id).values(status=target))
        await write_audit(
            session,
            ctx,
            action=f"exam.{action}",
            entity_type="exam",
            entity_id=exam_id,
            exam_id=exam_id,
            before={"status": before.value},
            after={"status": target.value},
        )
        await session.refresh(exam)
        return exam

"""Versioned marking schemes (docs/02 §4.5). A version is immutable once created; a new
version becomes the active one, and evaluations/AI always reference a specific version."""

from __future__ import annotations

import asyncio
import re
import uuid
from decimal import Decimal

from sqlalchemy import func, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import AuditContext, write_audit
from app.config import Settings
from app.core.deps import CurrentUser
from app.core.errors import AppError
from app.db.models import ExamQuestion, ExamStatus, MarkingScheme
from app.db.session import Database
from app.pdf.validate import PdfRejected, inspect_pdf
from app.schemas.exams import (
    ActiveSchemeOut,
    SchemeCreate,
    SchemeDocumentRequest,
    SchemeDocumentSlot,
    SchemeOut,
)
from app.services.exams import get_exam_row
from app.storage.client import SCHEME_DOCUMENTS, ObjectNotFound, ObjectTooLarge, Storage


async def _question(
    session: AsyncSession, exam_id: uuid.UUID, question_id: uuid.UUID
) -> ExamQuestion:
    q = await session.scalar(
        select(ExamQuestion).where(ExamQuestion.id == question_id, ExamQuestion.exam_id == exam_id)
    )
    if q is None:
        raise AppError(404, "NOT_FOUND", "Question not found")
    return q


async def _has_children(session: AsyncSession, question_id: uuid.UUID) -> bool:
    return bool(
        await session.scalar(
            select(ExamQuestion.id).where(ExamQuestion.parent_id == question_id).limit(1)
        )
    )


async def list_versions(
    db: Database, admin: CurrentUser, exam_id: uuid.UUID, question_id: uuid.UUID
) -> list[MarkingScheme]:
    async with db.user_tx(admin.claims_json) as session:
        await get_exam_row(session, exam_id)
        await _question(session, exam_id, question_id)
        rows = await session.scalars(
            select(MarkingScheme)
            .where(MarkingScheme.exam_question_id == question_id)
            .order_by(MarkingScheme.version.desc())
        )
        return list(rows)


async def create_version(
    db: Database,
    admin: CurrentUser,
    exam_id: uuid.UUID,
    question_id: uuid.UUID,
    data: SchemeCreate,
    ctx: AuditContext,
    storage: Storage | None = None,
    settings: Settings | None = None,
) -> MarkingScheme:
    if data.document_path:
        if storage is None or settings is None:
            raise AppError(503, "NOT_CONFIGURED", "File storage is not available")
        await _validate_document(storage, settings, exam_id, data.document_path)
    try:
        async with db.user_tx(admin.claims_json) as session:
            exam = await get_exam_row(session, exam_id)
            if exam.status in (ExamStatus.completed, ExamStatus.archived):
                raise AppError(
                    409,
                    "INVALID_STATE",
                    f"Marking schemes of a {exam.status.value} exam cannot change",
                )
            question = await _question(session, exam_id, question_id)
            if await _has_children(session, question_id):
                raise AppError(
                    422,
                    "VALIDATION_ERROR",
                    f"Question {question.number} has sub-questions; add the scheme to each "
                    "sub-question instead",
                )
            if data.rubric:
                rubric_total = sum((r.marks for r in data.rubric), Decimal(0))
                if rubric_total != question.max_marks:
                    raise AppError(
                        422,
                        "VALIDATION_ERROR",
                        f"Rubric points add up to {rubric_total:.2f}, but question "
                        f"{question.number} is worth {question.max_marks}",
                        [{"field": "rubric", "issue": "total"}],
                    )
            if not (data.model_answer or data.rubric or data.evaluator_notes or data.document_path):
                raise AppError(
                    422,
                    "VALIDATION_ERROR",
                    "Provide a model answer, rubric points, evaluator notes or a scheme document",
                )

            current = await session.scalar(
                select(func.max(MarkingScheme.version)).where(
                    MarkingScheme.exam_question_id == question_id
                )
            )
            version = (current or 0) + 1
            await session.execute(
                update(MarkingScheme)
                .where(
                    MarkingScheme.exam_question_id == question_id, MarkingScheme.is_active.is_(True)
                )
                .values(is_active=False)
            )
            scheme_id = await session.scalar(
                insert(MarkingScheme)
                .values(
                    exam_question_id=question_id,
                    version=version,
                    model_answer=(data.model_answer or "").strip() or None,
                    rubric=[r.model_dump(mode="json") for r in data.rubric],
                    alternative_methods=[
                        a.model_dump(mode="json") for a in data.alternative_methods
                    ],
                    evaluator_notes=(data.evaluator_notes or "").strip() or None,
                    document_path=data.document_path,
                    is_active=True,
                    created_by=admin.id,
                )
                .returning(MarkingScheme.id)
            )
            await write_audit(
                session,
                ctx,
                action="scheme.create",
                entity_type="marking_scheme",
                entity_id=scheme_id,
                exam_id=exam_id,
                after={
                    "question": question.number,
                    "version": version,
                    "rubric_items": len(data.rubric),
                },
            )
            scheme = await session.scalar(
                select(MarkingScheme).where(MarkingScheme.id == scheme_id)
            )
            assert scheme is not None
            return scheme
    except IntegrityError as exc:  # concurrent version creation
        raise AppError(
            409, "CONFLICT", "Another version was saved at the same time; retry"
        ) from exc


async def active_schemes(
    db: Database, user: CurrentUser, exam_id: uuid.UUID
) -> list[ActiveSchemeOut]:
    """Every leaf question (the ones that receive marks) with its active scheme, if any."""
    async with db.user_tx(user.claims_json) as session:
        await get_exam_row(session, exam_id)
        questions = list(
            await session.scalars(
                select(ExamQuestion)
                .where(ExamQuestion.exam_id == exam_id)
                .order_by(ExamQuestion.display_order)
            )
        )
        parents = {q.parent_id for q in questions if q.parent_id}
        schemes = {
            s.exam_question_id: s
            for s in await session.scalars(
                select(MarkingScheme)
                .join(ExamQuestion, ExamQuestion.id == MarkingScheme.exam_question_id)
                .where(ExamQuestion.exam_id == exam_id, MarkingScheme.is_active.is_(True))
            )
        }
        return [
            ActiveSchemeOut(
                exam_question_id=q.id,
                number=q.number,
                max_marks=q.max_marks,
                scheme=SchemeOut.model_validate(schemes[q.id]) if q.id in schemes else None,
            )
            for q in questions
            if q.id not in parents
        ]


SCHEME_DOCUMENT_MAX_PAGES = 500


def _document_path_ok(exam_id: uuid.UUID, path: str) -> bool:
    return re.fullmatch(rf"{exam_id}/[0-9a-f]{{32}}\.pdf", path) is not None


async def request_document_upload(
    db: Database,
    storage: Storage,
    settings: Settings,
    admin: CurrentUser,
    exam_id: uuid.UUID,
    body: SchemeDocumentRequest,
    ctx: AuditContext,
) -> SchemeDocumentSlot:
    if body.size_bytes > settings.upload_max_file_mb * 1024 * 1024:
        raise AppError(
            422, "VALIDATION_ERROR", f"The file is larger than {settings.upload_max_file_mb} MB."
        )
    async with db.user_tx(admin.claims_json) as session:
        exam = await get_exam_row(session, exam_id)
        if exam.status in (ExamStatus.completed, ExamStatus.archived):
            raise AppError(
                409, "INVALID_STATE", f"Marking schemes of a {exam.status.value} exam cannot change"
            )
        path = f"{exam_id}/{uuid.uuid4().hex}.pdf"
        await write_audit(
            session,
            ctx,
            action="scheme_document.upload_url",
            entity_type="exam",
            entity_id=exam_id,
            exam_id=exam_id,
            after={"document_path": path},
        )
    signed = await storage.signed_upload_url(SCHEME_DOCUMENTS, path)
    return SchemeDocumentSlot(
        document_path=path, upload_url=signed.url, expires_at=signed.expires_at
    )


async def _validate_document(
    storage: Storage, settings: Settings, exam_id: uuid.UUID, path: str
) -> None:
    if not _document_path_ok(exam_id, path):
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "Unknown scheme document",
            [{"field": "document_path", "issue": "invalid"}],
        )
    max_bytes = settings.upload_max_file_mb * 1024 * 1024
    try:
        data = await storage.download(SCHEME_DOCUMENTS, path, max_bytes)
        await asyncio.to_thread(
            inspect_pdf, data, max_bytes=max_bytes, max_pages=SCHEME_DOCUMENT_MAX_PAGES
        )
    except ObjectNotFound as exc:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "The scheme document was not uploaded",
            [{"field": "document_path", "issue": "missing"}],
        ) from exc
    except ObjectTooLarge as exc:
        raise AppError(422, "VALIDATION_ERROR", "The scheme document is too large") from exc
    except PdfRejected as exc:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            f"Scheme document: {exc.reason}",
            [{"field": "document_path", "issue": "invalid_pdf"}],
        ) from exc


async def document_url(
    db: Database,
    storage: Storage,
    settings: Settings,
    admin: CurrentUser,
    exam_id: uuid.UUID,
    scheme_id: uuid.UUID,
    ctx: AuditContext,
) -> str:
    async with db.user_tx(admin.claims_json) as session:
        scheme = await session.scalar(
            select(MarkingScheme)
            .join(ExamQuestion, ExamQuestion.id == MarkingScheme.exam_question_id)
            .where(MarkingScheme.id == scheme_id, ExamQuestion.exam_id == exam_id)
        )
        if scheme is None or not scheme.document_path:
            raise AppError(404, "NOT_FOUND", "Scheme document not found")
        url = await storage.signed_download_url(
            SCHEME_DOCUMENTS, scheme.document_path, settings.signed_download_seconds
        )
        await write_audit(
            session,
            ctx,
            action="scheme_document.download_url",
            entity_type="marking_scheme",
            entity_id=scheme_id,
            exam_id=exam_id,
        )
        return url

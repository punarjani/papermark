from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Header, Query, Request
from pydantic import ValidationError

from app.api.v1.submissions import SettingsDep, StorageDep
from app.audit import AuditContext
from app.core.deps import CurrentUserDep, DatabaseDep, TeacherUser
from app.core.errors import AppError
from app.schemas.workspace import (
    AnnotationOut,
    BatchResult,
    HistoryOut,
    MarksBatch,
    MarksOut,
    SessionBundle,
    SessionOut,
    SessionPatch,
)
from app.services import workspace as svc
from app.workspace.annotations import AnnotationBatch

router = APIRouter(tags=["workspace"])

# Annotation batches may carry long strokes; keep a hard cap on the raw body.
MAX_BATCH_BYTES = 2 * 1024 * 1024


def _version(if_match: str | None) -> int | None:
    if if_match is None:
        return None
    value = if_match.strip().strip('"').removeprefix("W/").strip('"')
    if not value.isdigit():
        raise AppError(400, "BAD_REQUEST", "If-Match must be the session version number")
    return int(value)


IfMatch = Annotated[str | None, Header(alias="If-Match")]


@router.post("/assignments/{assignment_id}/session", response_model=SessionBundle)
async def open_session(
    assignment_id: uuid.UUID,
    request: Request,
    teacher: TeacherUser,
    db: DatabaseDep,
    storage: StorageDep,
    settings: SettingsDep,
) -> SessionBundle:
    """Open or resume the caller's evaluation of an assigned script."""
    return await svc.open_session(
        db, storage, settings, teacher, assignment_id, AuditContext.from_request(request)
    )


@router.get("/sessions/{session_id}", response_model=SessionOut)
async def get_session(session_id: uuid.UUID, user: CurrentUserDep, db: DatabaseDep) -> SessionOut:
    return await svc.get_session(db, user, session_id)


@router.patch("/sessions/{session_id}", response_model=SessionOut)
async def patch_session(
    session_id: uuid.UUID, body: SessionPatch, teacher: TeacherUser, db: DatabaseDep
) -> SessionOut:
    """Resume position only; does not change the version."""
    return await svc.set_last_page(db, teacher, session_id, body.last_page)


@router.get("/sessions/{session_id}/annotations", response_model=list[AnnotationOut])
async def list_annotations(
    session_id: uuid.UUID,
    user: CurrentUserDep,
    db: DatabaseDep,
    page: Annotated[int | None, Query(ge=1, le=2000)] = None,
) -> list[AnnotationOut]:
    return await svc.list_annotations(db, user, session_id, page)


@router.put("/sessions/{session_id}/annotations:batch", response_model=BatchResult)
async def annotation_batch(
    session_id: uuid.UUID,
    request: Request,
    teacher: TeacherUser,
    db: DatabaseDep,
    if_match: IfMatch = None,
) -> BatchResult:
    """`If-Match: <version>`. Upserts by client UUID and soft-deletes; at most 500 ops."""
    raw = await request.body()
    if len(raw) > MAX_BATCH_BYTES:
        raise AppError(413, "PAYLOAD_TOO_LARGE", "Annotation batch is larger than 2 MB")
    try:
        batch = AnnotationBatch.model_validate_json(raw)
    except ValidationError as exc:
        details = [
            {"field": ".".join(str(p) for p in e["loc"]), "issue": e["type"], "message": e["msg"]}
            for e in exc.errors()[:20]
        ]
        raise AppError(422, "VALIDATION_ERROR", "Invalid annotation batch", details) from exc
    if batch.total_ops() > 500:
        raise AppError(422, "VALIDATION_ERROR", "At most 500 annotation changes per batch")
    return await svc.apply_annotation_batch(db, teacher, session_id, batch, _version(if_match))


@router.get("/sessions/{session_id}/marks", response_model=MarksOut)
async def get_marks(session_id: uuid.UUID, user: CurrentUserDep, db: DatabaseDep) -> MarksOut:
    return await svc.get_marks(db, user, session_id)


@router.put("/sessions/{session_id}/marks", response_model=MarksOut)
async def save_marks(
    session_id: uuid.UUID,
    body: MarksBatch,
    request: Request,
    teacher: TeacherUser,
    db: DatabaseDep,
    if_match: IfMatch = None,
) -> MarksOut:
    """`If-Match: <version>`. Returns backend-computed totals."""
    return await svc.save_marks(
        db, teacher, session_id, body, _version(if_match), AuditContext.from_request(request)
    )


@router.get("/sessions/{session_id}/history", response_model=list[HistoryOut])
async def mark_history(
    session_id: uuid.UUID, user: CurrentUserDep, db: DatabaseDep
) -> list[HistoryOut]:
    return [HistoryOut.model_validate(h) for h in await svc.history(db, user, session_id)]

"""Answer-script submissions and private storage (docs/01 §5.1, docs/03 §5, docs/06 §5).

Upload flow:
1. `request_uploads` creates `submissions` rows (status `uploading`) and returns one signed
   upload URL per file, for a fresh quarantine path `quarantine/<submission>/<nonce>.pdf`.
2. The browser PUTs the file straight to Storage (large files never pass through the API).
3. `finalize` downloads the quarantine object, validates it (size, magic bytes, PyMuPDF,
   encryption, page count), records page geometry and SHA-256, moves it to
   `originals/<exam>/<submission>.pdf` and marks the submission `ready` — or `rejected` with a
   reason (the quarantine object is deleted). Originals are written once and never changed.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from typing import Any

from sqlalchemy import delete, func, insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import AuditContext, write_audit
from app.config import Settings
from app.core.deps import CurrentUser
from app.core.errors import AppError
from app.db.models import (
    BundleSubmission,
    ExamStatus,
    Submission,
    SubmissionPage,
    SubmissionSource,
    SubmissionStatus,
    ValuationType,
)
from app.db.session import Database
from app.pdf.validate import PdfInfo, PdfRejected, inspect_pdf
from app.schemas.common import PageParams
from app.schemas.submissions import (
    PageOut,
    SubmissionDetail,
    SubmissionOut,
    SubmissionUpdate,
    UploadRequest,
    UploadSlot,
    UploadSlots,
)
from app.services.exams import get_exam_row
from app.storage.client import ANSWER_SCRIPTS, ObjectNotFound, ObjectTooLarge, Storage

logger = logging.getLogger("papermark.submissions")

UPLOAD_EXAM_STATUSES = {ExamStatus.draft, ExamStatus.published, ExamStatus.evaluating}
REPLACEABLE = {SubmissionStatus.uploading, SubmissionStatus.rejected}
DELETABLE = {SubmissionStatus.uploading, SubmissionStatus.rejected, SubmissionStatus.ready}
SORTS: dict[str, Any] = {
    "register_number": func.lower(Submission.register_number),
    "student_name": func.lower(Submission.student_name),
    "created_at": Submission.created_at,
    "status": Submission.status,
}


def not_found() -> AppError:
    return AppError(404, "NOT_FOUND", "Submission not found")


def original_path(exam_id: uuid.UUID, submission_id: uuid.UUID) -> str:
    return f"originals/{exam_id}/{submission_id}.pdf"


def _max_bytes(settings: Settings) -> int:
    return settings.upload_max_file_mb * 1024 * 1024


async def _get(
    session: AsyncSession, submission_id: uuid.UUID, *, lock: bool = False
) -> Submission:
    stmt = select(Submission).where(Submission.id == submission_id)
    if lock:
        stmt = stmt.with_for_update()
    sub = await session.scalar(stmt)
    if sub is None:
        raise not_found()
    return sub


async def _duplicates(
    session: AsyncSession, subs: list[Submission]
) -> dict[uuid.UUID, list[uuid.UUID]]:
    hashes = {s.original_sha256 for s in subs if s.original_sha256}
    if not hashes:
        return {}
    rows = (
        await session.execute(
            select(Submission.id, Submission.original_sha256).where(
                Submission.original_sha256.in_(hashes)
            )
        )
    ).all()
    by_hash: dict[str, list[uuid.UUID]] = {}
    for sid, sha in rows:
        if sha:
            by_hash.setdefault(sha, []).append(sid)
    return {
        s.id: [other for other in by_hash.get(s.original_sha256 or "", []) if other != s.id]
        for s in subs
    }


def _out(sub: Submission, dupes: dict[uuid.UUID, list[uuid.UUID]]) -> SubmissionOut:
    out = SubmissionOut.model_validate(sub)
    out.duplicate_of = dupes.get(sub.id, [])
    return out


# ------------------------------------------------------------------------------- uploading


async def request_uploads(
    db: Database,
    storage: Storage,
    settings: Settings,
    admin: CurrentUser,
    exam_id: uuid.UUID,
    payload: UploadRequest,
    ctx: AuditContext,
) -> UploadSlots:
    max_bytes = _max_bytes(settings)
    source = (
        SubmissionSource.bulk_upload if len(payload.files) > 1 else SubmissionSource.manual_upload
    )
    slots: list[UploadSlot] = []
    seen: set[str] = set()

    async with db.user_tx(admin.claims_json) as session:
        exam = await get_exam_row(session, exam_id)
        if exam.status not in UPLOAD_EXAM_STATUSES:
            raise AppError(
                409, "INVALID_STATE", f"Scripts cannot be uploaded to a {exam.status.value} exam"
            )
        existing = {
            s.register_number.lower(): s
            for s in await session.scalars(
                select(Submission).where(
                    Submission.exam_id == exam_id,
                    func.lower(Submission.register_number).in_(
                        [f.register_number.lower() for f in payload.files]
                    ),
                )
            )
        }

        planned: list[tuple[int, str, uuid.UUID, str]] = []
        for index, item in enumerate(payload.files):
            key = item.register_number.lower()
            slot = UploadSlot(index=index, register_number=item.register_number)
            slots.append(slot)
            if key in seen:
                slot.error = "This register number appears more than once in the upload."
                continue
            seen.add(key)
            if not item.file_name.lower().endswith(".pdf"):
                slot.error = "Only PDF files can be uploaded."
                continue
            if item.size_bytes > max_bytes:
                slot.error = f"The file is larger than {settings.upload_max_file_mb} MB."
                continue
            nonce = uuid.uuid4().hex
            current = existing.get(key)
            if current is not None and current.status not in REPLACEABLE:
                slot.error = "A script for this register number already exists."
                continue
            if current is not None:
                submission_id = current.id
                path = f"quarantine/{submission_id}/{nonce}.pdf"
                await session.execute(
                    update(Submission)
                    .where(Submission.id == submission_id)
                    .values(
                        status=SubmissionStatus.uploading,
                        student_name=item.student_name or current.student_name,
                        upload_path=path,
                        rejection_reason=None,
                        uploaded_by=admin.id,
                    )
                )
                stale = current.upload_path
            else:
                submission_id = uuid.uuid4()
                path = f"quarantine/{submission_id}/{nonce}.pdf"
                await session.execute(
                    insert(Submission).values(
                        id=submission_id,
                        exam_id=exam_id,
                        register_number=item.register_number,
                        student_name=item.student_name,
                        status=SubmissionStatus.uploading,
                        source=source,
                        upload_path=path,
                        uploaded_by=admin.id,
                    )
                )
                stale = None
            planned.append((index, path, submission_id, stale or ""))
            slot.submission_id = submission_id

        if planned:
            await write_audit(
                session,
                ctx,
                action="submission.upload_slots",
                entity_type="exam",
                entity_id=exam_id,
                exam_id=exam_id,
                after={"requested": len(payload.files), "slots": len(planned)},
            )

    # Signed URLs after the rows exist; a failure here leaves `uploading` rows that can be
    # re-requested (they are replaceable).
    for index, path, _sid, stale in planned:
        signed = await storage.signed_upload_url(ANSWER_SCRIPTS, path)
        slots[index].upload_url = signed.url
        slots[index].expires_at = signed.expires_at
        if stale:
            try:
                await storage.remove(ANSWER_SCRIPTS, [stale])
            except AppError:
                logger.warning("Could not remove a stale quarantine object")
    return UploadSlots(max_file_bytes=max_bytes, items=slots)


async def finalize(
    db: Database,
    storage: Storage,
    settings: Settings,
    admin: CurrentUser,
    submission_id: uuid.UUID,
    ctx: AuditContext,
) -> SubmissionDetail:
    async with db.user_tx(admin.claims_json) as session:
        sub = await _get(session, submission_id, lock=True)
        if sub.status not in (SubmissionStatus.uploading, SubmissionStatus.validating):
            raise AppError(409, "INVALID_STATE", f"The submission is already {sub.status.value}")
        if not sub.upload_path:
            raise AppError(409, "INVALID_STATE", "No upload is pending for this submission")
        quarantine = sub.upload_path
        await session.execute(
            update(Submission)
            .where(Submission.id == submission_id)
            .values(status=SubmissionStatus.validating)
        )

    max_bytes = _max_bytes(settings)
    destination = original_path(sub.exam_id, sub.id)
    info: PdfInfo | None = None
    reason: str | None = None
    already_moved = False
    try:
        try:
            data = await storage.download(ANSWER_SCRIPTS, quarantine, max_bytes)
        except ObjectNotFound:
            # Resume an earlier finalize that moved the file but did not finish.
            data = await storage.download(ANSWER_SCRIPTS, destination, max_bytes)
            already_moved = True
        info = await asyncio.to_thread(
            inspect_pdf, data, max_bytes=max_bytes, max_pages=settings.upload_max_pages
        )
    except ObjectNotFound:
        reason = "The file was not uploaded. Upload it again."
    except ObjectTooLarge:
        reason = f"The file is larger than {settings.upload_max_file_mb} MB."
    except PdfRejected as exc:
        reason = exc.reason

    if info is None:
        async with db.user_tx(admin.claims_json) as session:
            await session.execute(
                update(Submission)
                .where(Submission.id == submission_id)
                .values(status=SubmissionStatus.rejected, rejection_reason=reason, upload_path=None)
            )
            await write_audit(
                session,
                ctx,
                action="submission.reject",
                entity_type="submission",
                entity_id=submission_id,
                exam_id=sub.exam_id,
                after={"reason": reason},
            )
        try:
            await storage.remove(ANSWER_SCRIPTS, [quarantine])
        except AppError:
            logger.warning("Could not remove a rejected quarantine object")
        return await get_submission(db, admin, submission_id)

    async with db.user_tx(admin.claims_json) as session:
        sub = await _get(session, submission_id, lock=True)
        # Move first: if it fails, nothing in the database claims the original exists.
        if not already_moved:
            await storage.move(ANSWER_SCRIPTS, quarantine, destination)
        await session.execute(delete(SubmissionPage).where(SubmissionPage.submission_id == sub.id))
        await session.execute(
            insert(SubmissionPage),
            [
                {
                    "submission_id": sub.id,
                    "page_number": p.number,
                    "width_pt": p.width_pt,
                    "height_pt": p.height_pt,
                    "rotation": p.rotation,
                }
                for p in info.pages
            ],
        )
        await session.execute(
            update(Submission)
            .where(Submission.id == sub.id)
            .values(
                status=SubmissionStatus.ready,
                original_path=destination,
                original_sha256=info.sha256,
                file_size_bytes=info.size_bytes,
                page_count=len(info.pages),
                upload_path=None,
                rejection_reason=None,
            )
        )
        await write_audit(
            session,
            ctx,
            action="submission.finalize",
            entity_type="submission",
            entity_id=sub.id,
            exam_id=sub.exam_id,
            after={"pages": len(info.pages), "size_bytes": info.size_bytes, "sha256": info.sha256},
        )
    return await get_submission(db, admin, submission_id)


# --------------------------------------------------------------------------------- reading


async def list_submissions(
    db: Database,
    admin: CurrentUser,
    exam_id: uuid.UUID,
    page: PageParams,
    status: SubmissionStatus | None,
    q: str | None,
    sort: str,
    assigned: bool | None = None,
) -> tuple[list[SubmissionOut], int, dict[str, int]]:
    column = SORTS.get(sort.lstrip("-"))
    if column is None:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "Unsupported sort",
            [{"field": "sort", "issue": "allowed: " + ", ".join(sorted(SORTS))}],
        )
    conditions: list[Any] = [Submission.exam_id == exam_id]
    if status:
        conditions.append(Submission.status == status)
    if assigned is not None:
        # "assigned" = placed in a bundle for first valuation (docs/03 §5 filter).
        in_bundle = select(BundleSubmission.submission_id).where(
            BundleSubmission.valuation_type == ValuationType.first
        )
        conditions.append(
            Submission.id.in_(in_bundle) if assigned else Submission.id.not_in(in_bundle)
        )
    if q:
        pattern = (
            "%"
            + q.strip().lower().replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
            + "%"
        )
        conditions.append(
            or_(
                func.lower(Submission.register_number).like(pattern, escape="\\"),
                func.lower(func.coalesce(Submission.student_name, "")).like(pattern, escape="\\"),
            )
        )
    order = column.desc().nulls_last() if sort.startswith("-") else column.asc().nulls_last()
    async with db.user_tx(admin.claims_json) as session:
        await get_exam_row(session, exam_id)
        total = await session.scalar(
            select(func.count()).select_from(Submission).where(*conditions)
        )
        rows = list(
            await session.scalars(
                select(Submission)
                .where(*conditions)
                .order_by(order, Submission.id)
                .offset(page.offset)
                .limit(page.page_size)
            )
        )
        counts = {
            str(s.value if hasattr(s, "value") else s): int(n)
            for s, n in (
                await session.execute(
                    select(Submission.status, func.count())
                    .where(Submission.exam_id == exam_id)
                    .group_by(Submission.status)
                )
            ).all()
        }
        dupes = await _duplicates(session, rows)
        return [_out(s, dupes) for s in rows], int(total or 0), counts


async def get_submission(
    db: Database, user: CurrentUser, submission_id: uuid.UUID
) -> SubmissionDetail:
    async with db.user_tx(user.claims_json) as session:
        sub = await _get(session, submission_id)
        pages = list(
            await session.scalars(
                select(SubmissionPage)
                .where(SubmissionPage.submission_id == sub.id)
                .order_by(SubmissionPage.page_number)
            )
        )
        base = _out(sub, await _duplicates(session, [sub]) if user.is_admin else {})
        if not user.is_admin:
            # Teachers evaluate by register number; identifying details stay with admins.
            base.student_name = None
            base.uploaded_by = None
        return SubmissionDetail(
            **base.model_dump(), pages=[PageOut.model_validate(p) for p in pages]
        )


async def file_url(
    db: Database,
    storage: Storage,
    settings: Settings,
    user: CurrentUser,
    submission_id: uuid.UUID,
    ctx: AuditContext,
) -> str:
    async with db.user_tx(user.claims_json) as session:
        sub = await _get(session, submission_id)
        if not sub.original_path:
            raise AppError(409, "INVALID_STATE", "This submission has no validated file yet")
        url = await storage.signed_download_url(
            ANSWER_SCRIPTS, sub.original_path, settings.signed_download_seconds
        )
        await write_audit(
            session,
            ctx,
            action="submission.download_url",
            entity_type="submission",
            entity_id=sub.id,
            exam_id=sub.exam_id,
        )
        return url


# --------------------------------------------------------------------------------- editing


async def update_submission(
    db: Database,
    admin: CurrentUser,
    submission_id: uuid.UUID,
    data: SubmissionUpdate,
    ctx: AuditContext,
) -> SubmissionDetail:
    changes = {k: getattr(data, k) for k in data.model_fields_set}
    if "register_number" in changes and not changes["register_number"]:
        raise AppError(422, "VALIDATION_ERROR", "Register number cannot be empty")
    async with db.user_tx(admin.claims_json) as session:
        sub = await _get(session, submission_id, lock=True)
        if sub.status in (SubmissionStatus.approved,):
            raise AppError(409, "INVALID_STATE", "An approved result cannot be relabelled")
        if "register_number" in changes:
            clash = await session.scalar(
                select(Submission.id).where(
                    Submission.exam_id == sub.exam_id,
                    func.lower(Submission.register_number) == changes["register_number"].lower(),
                    Submission.id != sub.id,
                )
            )
            if clash:
                raise AppError(
                    409,
                    "CONFLICT",
                    "Another script already uses this register number",
                    [{"field": "register_number", "issue": "duplicate"}],
                )
        before = {k: getattr(sub, k) for k in changes}
        if changes and before != changes:
            await session.execute(
                update(Submission).where(Submission.id == sub.id).values(**changes)
            )
            await write_audit(
                session,
                ctx,
                action="submission.update",
                entity_type="submission",
                entity_id=sub.id,
                exam_id=sub.exam_id,
                before=before,
                after=changes,
            )
    return await get_submission(db, admin, submission_id)


async def delete_submission(
    db: Database,
    storage: Storage,
    admin: CurrentUser,
    submission_id: uuid.UUID,
    ctx: AuditContext,
) -> None:
    """Only scripts that were never assigned. A validated original stays in storage under the
    retention policy (docs/03 §5); only quarantine uploads are removed."""
    async with db.user_tx(admin.claims_json) as session:
        sub = await _get(session, submission_id, lock=True)
        if sub.status not in DELETABLE:
            raise AppError(
                409, "INVALID_STATE", "Scripts that were assigned for evaluation cannot be deleted"
            )
        quarantine = sub.upload_path
        await session.execute(delete(Submission).where(Submission.id == sub.id))
        await write_audit(
            session,
            ctx,
            action="submission.delete",
            entity_type="submission",
            entity_id=sub.id,
            exam_id=sub.exam_id,
            before={
                "register_number": sub.register_number,
                "status": sub.status.value,
                "original_path": sub.original_path,
            },
        )
    if quarantine:
        try:
            await storage.remove(ANSWER_SCRIPTS, [quarantine])
        except AppError:
            logger.warning("Could not remove a quarantine object after delete")

"""`google_import` job: pull PDF answer scripts from Classroom or Forms into submissions.

Every file goes through the same path as a manual upload: a `submissions` row (source
`google_classroom` / `google_forms`, `external_ref` = the Google submission or response id),
the file into the quarantine area, then `submissions.finalize` (magic bytes, size, encryption,
page count, hash; rejection with a reason). The job acts as the admin who requested it, under
RLS. `(exam, source, external_ref)` is unique, so re-running an import skips what is there.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, insert, select, update

from app.audit import AuditContext
from app.config import Settings
from app.core.deps import CurrentUser
from app.core.errors import AppError
from app.core.security import TokenClaims
from app.db.models import (
    Exam,
    ExamExternalSource,
    GoogleIntegration,
    IntegrationProvider,
    Profile,
    Submission,
    SubmissionSource,
    SubmissionStatus,
    UserRole,
)
from app.db.session import Database
from app.integrations import google as g
from app.jobs.evaluated_pdf import PermanentJobError
from app.services import google as svc
from app.services import submissions as subs_svc
from app.storage.client import ANSWER_SCRIPTS, Storage

JOB_TYPE = svc.JOB_TYPE


@dataclass
class Item:
    external_ref: str
    register_number: str | None
    student_name: str | None
    file_id: str | None
    note: str | None = None


def _register_from(mapping: dict[str, Any], email: str | None) -> str | None:
    if not email:
        return None
    if mapping.get("mode") == "table":
        value = (mapping.get("entries") or {}).get(email.lower())
        return str(value) if value else None
    return email.split("@", 1)[0]


async def _classroom_items(gc: g.GoogleClient, token: str, src: ExamExternalSource) -> list[Item]:
    assert src.course_id and src.coursework_id
    items: list[Item] = []
    profiles: dict[str, dict[str, Any]] = {}
    for s in await gc.student_submissions(token, src.course_id, src.coursework_id):
        user = str(s.get("userId", ""))
        if user not in profiles:
            try:
                profiles[user] = await gc.user_profile(token, user)
            except g.GoogleError as exc:
                if exc.transient:
                    raise
                profiles[user] = {}
        p = profiles[user]
        attachments = ((s.get("assignmentSubmission") or {}).get("attachments")) or []
        files = [a["driveFile"] for a in attachments if isinstance(a, dict) and a.get("driveFile")]
        pdfs = [f for f in files if str(f.get("title", "")).lower().endswith(".pdf")] or files
        items.append(
            Item(
                external_ref=f"classroom:{s.get('id')}",
                register_number=_register_from(src.register_mapping, p.get("emailAddress")),
                student_name=(p.get("name") or {}).get("fullName"),
                file_id=str(pdfs[0]["id"]) if pdfs else None,
                note="several files; the first PDF was imported" if len(pdfs) > 1 else None,
            )
        )
    return items


async def _forms_items(gc: g.GoogleClient, token: str, src: ExamExternalSource) -> list[Item]:
    assert src.form_id and src.register_number_field and src.file_question_id
    items = []
    for r in await gc.responses(token, src.form_id):
        answers = r.get("answers") or {}
        text = ((answers.get(src.register_number_field) or {}).get("textAnswers") or {}).get(
            "answers"
        ) or []
        files = ((answers.get(src.file_question_id) or {}).get("fileUploadAnswers") or {}).get(
            "answers"
        ) or []
        items.append(
            Item(
                external_ref=f"forms:{r.get('responseId')}",
                register_number=str(text[0].get("value", "")).strip() if text else None,
                student_name=None,
                file_id=str(files[0]["fileId"]) if files and files[0].get("fileId") else None,
                note="several files; the first was imported" if len(files) > 1 else None,
            )
        )
    return items


async def _admin(db: Database, profile_id: uuid.UUID | None) -> CurrentUser:
    async with db.system_tx() as session:
        p = (
            await session.scalar(select(Profile).where(Profile.id == profile_id))
            if profile_id
            else None
        )
    if p is None or not p.is_active or p.role is not UserRole.admin:
        raise PermanentJobError("the administrator who requested the import is no longer active")
    return CurrentUser(
        id=p.id,
        email=p.email,
        full_name=p.full_name,
        role=p.role,
        claims=TokenClaims(sub=p.id, email=p.email, session_id=None, aal=None, raw={}),
    )


async def run(
    db: Database, storage: Storage, settings: Settings, payload: dict[str, Any]
) -> dict[str, Any]:
    source_id = uuid.UUID(str(payload["source_id"]))
    async with db.system_tx() as session:
        src = await session.scalar(
            select(ExamExternalSource).where(ExamExternalSource.id == source_id)
        )
        if src is None:
            raise PermanentJobError("import source not found")
        integ_status = await session.scalar(
            select(GoogleIntegration.status).where(GoogleIntegration.id == src.integration_id)
        )
        exam = await session.scalar(select(Exam).where(Exam.id == src.exam_id))
        session.expunge(src)
    if exam is None or exam.status not in subs_svc.UPLOAD_EXAM_STATUSES:
        raise PermanentJobError("the exam no longer accepts answer scripts")
    if integ_status is None or integ_status.value != "active":
        raise PermanentJobError("the Google connection is not active; reconnect it")
    requested_by = payload.get("requested_by")
    admin = await _admin(db, uuid.UUID(str(requested_by)) if requested_by else src.created_by)
    source = (
        SubmissionSource.google_classroom
        if src.provider is IntegrationProvider.google_classroom
        else SubmissionSource.google_forms
    )
    try:
        token = await svc.access_token(db, settings, src.integration_id)
        gc = svc.client(settings)
        items = (
            await _classroom_items(gc, token, src)
            if src.provider is IntegrationProvider.google_classroom
            else await _forms_items(gc, token, src)
        )
    except AppError as exc:
        raise PermanentJobError(exc.message) from exc
    except g.GoogleError as exc:
        if exc.transient:
            raise
        raise PermanentJobError(str(exc)) from exc

    result: dict[str, Any] = {
        "found": len(items),
        "imported": 0,
        "existing": 0,
        "rejected": 0,
        "unmapped": 0,
        "conflicts": 0,
        "no_file": 0,
        "failed": 0,
        "messages": [],
    }

    def note(msg: str) -> None:
        if len(result["messages"]) < 50:
            result["messages"].append(msg)

    max_bytes = settings.upload_max_file_mb * 1024 * 1024
    for it in items[: settings.google_max_import_files]:
        async with db.user_tx(admin.claims_json) as session:
            already = await session.scalar(
                select(Submission.id).where(
                    Submission.exam_id == src.exam_id,
                    Submission.source == source,
                    Submission.external_ref == it.external_ref,
                    Submission.status != SubmissionStatus.uploading,
                )
            )
        if already:
            result["existing"] += 1
            continue
        if not it.register_number or not svc.REGISTER.match(it.register_number):
            result["unmapped"] += 1
            note(f"{it.external_ref}: no valid register number")
            continue
        if not it.file_id:
            result["no_file"] += 1
            note(f"{it.register_number}: no file attached")
            continue
        async with db.user_tx(admin.claims_json) as session:
            other = await session.scalar(
                select(Submission).where(
                    Submission.exam_id == src.exam_id,
                    func.lower(Submission.register_number) == it.register_number.lower(),
                )
            )
            if other is not None and other.external_ref != it.external_ref:
                result["conflicts"] += 1
                note(f"{it.register_number}: a script for this register number already exists")
                continue
            sid = other.id if other is not None else uuid.uuid4()
            path = f"quarantine/{sid}/{uuid.uuid4().hex}.pdf"
            if other is None:
                await session.execute(
                    insert(Submission).values(
                        id=sid,
                        exam_id=src.exam_id,
                        register_number=it.register_number,
                        student_name=it.student_name,
                        status=SubmissionStatus.uploading,
                        source=source,
                        external_ref=it.external_ref,
                        upload_path=path,
                        uploaded_by=admin.id,
                    )
                )
            else:  # an earlier interrupted attempt (still uploading)
                await session.execute(
                    update(Submission).where(Submission.id == sid).values(upload_path=path)
                )
        try:
            _, data = await gc.download_pdf(token, it.file_id, max_bytes)
            await storage.upload(ANSWER_SCRIPTS, path, data, "application/pdf")
        except g.GoogleError as exc:
            if exc.transient:
                raise  # retry the job later; finished items are skipped next time
            result["rejected"] += 1
            note(f"{it.register_number}: {exc}")
            async with db.user_tx(admin.claims_json) as session:
                await session.execute(
                    update(Submission)
                    .where(Submission.id == sid)
                    .values(
                        status=SubmissionStatus.rejected,
                        rejection_reason=str(exc)[:500],
                        upload_path=None,
                    )
                )
            continue
        detail = await subs_svc.finalize(db, storage, settings, admin, sid, AuditContext())
        if detail.status == SubmissionStatus.ready:
            result["imported"] += 1
            if it.note:
                note(f"{it.register_number}: {it.note}")
        else:
            result["rejected"] += 1
            note(f"{it.register_number}: {detail.rejection_reason}")
    if len(items) > settings.google_max_import_files:
        note(f"Only the first {settings.google_max_import_files} files were imported; run again")

    async with db.system_tx() as session:
        now = datetime.now(UTC)
        await session.execute(
            update(ExamExternalSource)
            .where(ExamExternalSource.id == source_id)
            .values(last_imported_at=now, last_result=result)
        )
        await session.execute(
            update(GoogleIntegration)
            .where(GoogleIntegration.id == src.integration_id)
            .values(last_synced_at=now, last_error=None)
        )
    return result

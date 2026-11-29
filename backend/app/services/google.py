"""Google Classroom / Forms integration (docs/03 §11, docs/06 §11; ADR 0009). Admins only.

* Connect: server-side state + PKCE (single use, 10 minutes); the refresh token is encrypted
  before it is stored and never returned. Disconnect revokes the token at Google and discards
  it.
* Import: a background job pulls PDFs and creates submissions through the SAME validation as
  manual uploads (`submissions.finalize`), acting as the admin who requested it. Re-running an
  import never duplicates scripts: `(exam, source, external_ref)` is unique.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import AuditContext, write_audit
from app.config import Settings
from app.core.crypto import CipherError, TokenCipher
from app.core.deps import CurrentUser
from app.core.errors import AppError
from app.db.models import (
    Exam,
    ExamExternalSource,
    GoogleIntegration,
    GoogleOAuthState,
    IntegrationProvider,
    IntegrationStatus,
)
from app.db.session import Database
from app.integrations import google as g
from app.jobs import queue

JOB_TYPE = "google_import"
REGISTER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9/_.-]{0,49}$")

# Test seam: tests install an httpx MockTransport that plays Google.
transport_override: httpx.AsyncBaseTransport | None = None

Product = Literal["google_classroom", "google_forms"]


class IntegrationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    provider: IntegrationProvider
    google_account_email: str
    scopes: list[str]
    status: IntegrationStatus
    connected_at: datetime
    last_synced_at: datetime | None
    last_error: str | None


class StartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Product


class RegisterMapping(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["email_local_part", "table"] = "email_local_part"
    # email (lower case) → register number, for mode "table".
    entries: dict[str, str] = Field(default_factory=dict, max_length=5000)


class SourceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    integration_id: uuid.UUID
    course_id: str | None = Field(default=None, max_length=100)
    coursework_id: str | None = Field(default=None, max_length=100)
    form_id: str | None = Field(default=None, max_length=200, pattern=r"^[A-Za-z0-9_-]+$")
    register_number_field: str | None = Field(default=None, max_length=200)
    file_question_id: str | None = Field(default=None, max_length=200)
    register_mapping: RegisterMapping = Field(default_factory=RegisterMapping)


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    exam_id: uuid.UUID
    integration_id: uuid.UUID
    provider: IntegrationProvider
    course_id: str | None
    coursework_id: str | None
    form_id: str | None
    register_number_field: str | None
    file_question_id: str | None
    register_mapping: dict[str, Any]
    title: str | None
    created_at: datetime
    last_imported_at: datetime | None
    last_result: dict[str, Any] | None


def client(settings: Settings) -> g.GoogleClient:
    cid, secret, redirect = g.require_config(settings)
    return g.GoogleClient(cid, secret, redirect, transport=transport_override)


def cipher(settings: Settings) -> TokenCipher:
    if not settings.token_encryption_key:
        raise AppError(503, "NOT_CONFIGURED", "TOKEN_ENCRYPTION_KEY is not set on this server")
    return TokenCipher(settings.token_encryption_key.get_secret_value())


def _purpose(integration_id: uuid.UUID) -> str:
    return f"google-refresh:{integration_id}"


def _google_error(exc: g.GoogleError) -> AppError:
    return AppError(502 if exc.transient else 409, "GOOGLE_ERROR", str(exc))


# ------------------------------------------------------------------------- connect


async def start(
    db: Database, settings: Settings, admin: CurrentUser, provider: Product, ctx: AuditContext
) -> dict[str, str]:
    cid, _, redirect = g.require_config(settings)
    c = cipher(settings)
    state, verifier = g.new_state(), g.new_verifier()
    async with db.system_tx() as session:
        await session.execute(
            delete(GoogleOAuthState).where(GoogleOAuthState.expires_at < datetime.now(UTC))
        )
        session.add(
            GoogleOAuthState(
                state=state,
                profile_id=admin.id,
                provider=IntegrationProvider(provider),
                code_verifier_encrypted=c.encrypt(verifier, f"pkce:{state}"),
                expires_at=datetime.now(UTC) + timedelta(minutes=10),
            )
        )
        await write_audit(
            session,
            ctx,
            action="integration.connect_start",
            entity_type="google_integration",
            after={"provider": provider},
            actor_id=admin.id,
        )
    return {"url": g.auth_url(cid, redirect, provider, state, verifier)}


def _landing(settings: Settings, outcome: str) -> str:
    base = settings.google_post_connect_url or (
        (settings.cors_origins[0] + "/admin/integrations") if settings.cors_origins else "/"
    )
    sep = "&" if "?" in base else "?"
    return f"{base}{sep}google={outcome}"


async def callback(
    db: Database,
    settings: Settings,
    state: str | None,
    code: str | None,
    error: str | None,
    ctx: AuditContext,
) -> str:
    """Returns the frontend URL to redirect the browser to. Never raises to the browser."""
    if not state:
        return _landing(settings, "error")
    async with db.system_tx() as session:
        row = await session.scalar(
            select(GoogleOAuthState).where(GoogleOAuthState.state == state).with_for_update()
        )
        if row is not None:
            await session.delete(row)  # single use, whatever happens next
    if row is None or row.expires_at < datetime.now(UTC):
        return _landing(settings, "expired")
    if error or not code:
        return _landing(settings, "denied")
    try:
        c = cipher(settings)
        verifier = c.decrypt(row.code_verifier_encrypted, f"pkce:{state}")
        gc = client(settings)
        tokens = await gc.exchange(code, verifier)
        if not tokens.refresh_token:
            return _landing(settings, "no-offline-access")
        email = await gc.email(tokens.access_token)
    except (g.GoogleError, CipherError, AppError):
        return _landing(settings, "error")
    missing = set(g.SCOPES[row.provider.value]) - set(tokens.scopes) - {"openid", "email"}
    if missing:
        return _landing(settings, "scopes")
    async with db.system_tx() as session:
        existing = await session.scalar(
            select(GoogleIntegration).where(
                GoogleIntegration.profile_id == row.profile_id,
                GoogleIntegration.provider == row.provider,
                GoogleIntegration.google_account_email == email,
            )
        )
        integration_id = existing.id if existing else uuid.uuid4()
        blob = c.encrypt(tokens.refresh_token, _purpose(integration_id))
        if existing:
            await session.execute(
                update(GoogleIntegration)
                .where(GoogleIntegration.id == existing.id)
                .values(
                    refresh_token_encrypted=blob,
                    scopes=tokens.scopes,
                    status=IntegrationStatus.active,
                    last_error=None,
                    connected_at=datetime.now(UTC),
                )
            )
        else:
            session.add(
                GoogleIntegration(
                    id=integration_id,
                    profile_id=row.profile_id,
                    provider=row.provider,
                    google_account_email=email,
                    scopes=tokens.scopes,
                    refresh_token_encrypted=blob,
                    status=IntegrationStatus.active,
                )
            )
        await session.flush()
        await write_audit(
            session,
            ctx,
            action="integration.connect",
            entity_type="google_integration",
            entity_id=integration_id,
            after={"provider": row.provider.value, "account": email},
            actor_id=row.profile_id,
        )
    return _landing(settings, "connected")


async def list_integrations(db: Database, admin: CurrentUser) -> list[IntegrationOut]:
    async with db.user_tx(admin.claims_json) as session:
        rows = await session.scalars(
            select(GoogleIntegration).order_by(GoogleIntegration.connected_at.desc())
        )
        return [IntegrationOut.model_validate(r) for r in rows]


async def _integration(session: AsyncSession, integration_id: uuid.UUID) -> GoogleIntegration:
    row = await session.scalar(
        select(GoogleIntegration).where(GoogleIntegration.id == integration_id)
    )
    if row is None:
        raise AppError(404, "NOT_FOUND", "Google connection not found")
    return row


async def access_token(db: Database, settings: Settings, integration_id: uuid.UUID) -> str:
    """Refresh an access token (privileged read of the encrypted refresh token)."""
    async with db.system_tx() as session:
        # Explicit column select: the token column is deferred and never loaded implicitly.
        found = (
            await session.execute(
                select(GoogleIntegration.status, GoogleIntegration.refresh_token_encrypted).where(
                    GoogleIntegration.id == integration_id
                )
            )
        ).first()
        if found is None:
            raise AppError(404, "NOT_FOUND", "Google connection not found")
        if found.status is not IntegrationStatus.active:
            raise AppError(
                409, "INVALID_STATE", "This Google connection is not active; reconnect it"
            )
        blob = found.refresh_token_encrypted
    try:
        refresh = cipher(settings).decrypt(blob, _purpose(integration_id))
        return await client(settings).refresh(refresh)
    except g.GoogleError as exc:
        if not exc.transient:
            async with db.system_tx() as session:
                await session.execute(
                    update(GoogleIntegration)
                    .where(GoogleIntegration.id == integration_id)
                    .values(status=IntegrationStatus.error, last_error=str(exc)[:1000])
                )
        raise
    except CipherError as exc:
        raise AppError(500, "INTERNAL_ERROR", "Stored Google token cannot be decrypted") from exc


async def disconnect(
    db: Database,
    settings: Settings,
    admin: CurrentUser,
    integration_id: uuid.UUID,
    ctx: AuditContext,
) -> None:
    async with db.user_tx(admin.claims_json) as session:
        await _integration(session, integration_id)  # admin can see it (404 otherwise)
    async with db.system_tx() as session:
        blob = await session.scalar(
            select(GoogleIntegration.refresh_token_encrypted).where(
                GoogleIntegration.id == integration_id
            )
        )
    revoked_at_google = False
    try:
        token = cipher(settings).decrypt(blob, _purpose(integration_id)) if blob else None
        if token:
            await client(settings).revoke(token)
            revoked_at_google = True
    except (g.GoogleError, CipherError, AppError):
        revoked_at_google = False
    async with db.system_tx() as session:
        await session.execute(
            update(GoogleIntegration)
            .where(GoogleIntegration.id == integration_id)
            .values(
                status=IntegrationStatus.revoked,
                refresh_token_encrypted=b"",
                last_error=None
                if revoked_at_google
                else "Token discarded; Google did not confirm revocation",
            )
        )
        await write_audit(
            session,
            ctx,
            action="integration.revoke",
            entity_type="google_integration",
            entity_id=integration_id,
            after={"revoked_at_google": revoked_at_google},
            actor_id=admin.id,
        )


# --------------------------------------------------------------------------- browse


async def _token_for(
    db: Database,
    settings: Settings,
    admin: CurrentUser,
    integration_id: uuid.UUID,
    provider: Product,
) -> str:
    async with db.user_tx(admin.claims_json) as session:
        row = await _integration(session, integration_id)
        if row.provider.value != provider:
            raise AppError(409, "INVALID_STATE", "This connection is for another Google product")
    try:
        return await access_token(db, settings, integration_id)
    except g.GoogleError as exc:
        raise _google_error(exc) from exc


async def courses(
    db: Database, settings: Settings, admin: CurrentUser, iid: uuid.UUID
) -> list[dict[str, Any]]:
    token = await _token_for(db, settings, admin, iid, "google_classroom")
    try:
        return [
            {"id": c.get("id"), "name": c.get("name"), "section": c.get("section")}
            for c in await client(settings).courses(token)
        ]
    except g.GoogleError as exc:
        raise _google_error(exc) from exc


async def coursework(
    db: Database, settings: Settings, admin: CurrentUser, iid: uuid.UUID, course_id: str
) -> list[dict[str, Any]]:
    token = await _token_for(db, settings, admin, iid, "google_classroom")
    try:
        return [
            {
                "id": w.get("id"),
                "title": w.get("title"),
                "state": w.get("state"),
                "due_date": w.get("dueDate"),
            }
            for w in await client(settings).coursework(token, course_id)
        ]
    except g.GoogleError as exc:
        raise _google_error(exc) from exc


def form_questions(form: dict[str, Any]) -> list[dict[str, str]]:
    out = []
    for item in form.get("items", []):
        q = (item.get("questionItem") or {}).get("question") or {}
        if not q.get("questionId"):
            continue
        kind = "file" if "fileUploadQuestion" in q else "text" if "textQuestion" in q else "other"
        out.append(
            {"question_id": str(q["questionId"]), "title": str(item.get("title", "")), "kind": kind}
        )
    return out


async def form(
    db: Database, settings: Settings, admin: CurrentUser, iid: uuid.UUID, form_id: str
) -> dict[str, Any]:
    token = await _token_for(db, settings, admin, iid, "google_forms")
    try:
        f = await client(settings).form(token, form_id)
    except g.GoogleError as exc:
        raise _google_error(exc) from exc
    return {
        "form_id": form_id,
        "title": (f.get("info") or {}).get("title"),
        "questions": form_questions(f),
    }


# -------------------------------------------------------------------------- sources


async def create_source(
    db: Database,
    settings: Settings,
    admin: CurrentUser,
    exam_id: uuid.UUID,
    body: SourceIn,
    ctx: AuditContext,
) -> SourceOut:
    async with db.user_tx(admin.claims_json) as session:
        exam = await session.scalar(select(Exam).where(Exam.id == exam_id))
        if exam is None:
            raise AppError(404, "NOT_FOUND", "Exam not found")
        integ = await _integration(session, body.integration_id)
        provider = integ.provider
    title: str | None = None
    if provider is IntegrationProvider.google_classroom:
        if not (body.course_id and body.coursework_id) or body.form_id:
            raise AppError(422, "VALIDATION_ERROR", "Choose a course and a coursework")
        works = await coursework(db, settings, admin, integ.id, body.course_id)
        match = next((w for w in works if w["id"] == body.coursework_id), None)
        if match is None:
            raise AppError(422, "VALIDATION_ERROR", "Coursework not found in this course")
        title = str(match.get("title") or "")
        if body.register_mapping.mode == "table" and not body.register_mapping.entries:
            raise AppError(422, "VALIDATION_ERROR", "Add the email to register-number table")
    else:
        if (
            not (body.form_id and body.register_number_field and body.file_question_id)
            or body.course_id
        ):
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "Choose the form, its register-number and file-upload questions",
            )
        f = await form(db, settings, admin, integ.id, body.form_id)
        kinds = {q["question_id"]: q["kind"] for q in f["questions"]}
        if kinds.get(body.register_number_field) != "text":
            raise AppError(
                422, "VALIDATION_ERROR", "The register-number question must be a text question"
            )
        if kinds.get(body.file_question_id) != "file":
            raise AppError(
                422, "VALIDATION_ERROR", "The answer-script question must be a file upload"
            )
        title = f.get("title")
    bad = [r for r in body.register_mapping.entries.values() if not REGISTER.match(r)]
    if bad:
        raise AppError(422, "VALIDATION_ERROR", f"Invalid register number in the table: {bad[0]}")
    async with db.user_tx(admin.claims_json) as session:
        row = ExamExternalSource(
            exam_id=exam_id,
            integration_id=body.integration_id,
            provider=provider,
            course_id=body.course_id,
            coursework_id=body.coursework_id,
            form_id=body.form_id,
            register_number_field=body.register_number_field,
            file_question_id=body.file_question_id,
            register_mapping={
                "mode": body.register_mapping.mode,
                "entries": {k.lower(): v for k, v in body.register_mapping.entries.items()},
            },
            title=title,
            created_by=admin.id,
        )
        session.add(row)
        await session.flush()
        await write_audit(
            session,
            ctx,
            action="integration.source_create",
            entity_type="exam_external_source",
            entity_id=row.id,
            exam_id=exam_id,
            after={"provider": provider.value, "title": title},
        )
        await session.refresh(row)
        return SourceOut.model_validate(row)


async def list_sources(db: Database, admin: CurrentUser, exam_id: uuid.UUID) -> list[SourceOut]:
    async with db.user_tx(admin.claims_json) as session:
        rows = await session.scalars(
            select(ExamExternalSource)
            .where(ExamExternalSource.exam_id == exam_id)
            .order_by(ExamExternalSource.created_at)
        )
        return [SourceOut.model_validate(r) for r in rows]


async def request_import(
    db: Database, admin: CurrentUser, exam_id: uuid.UUID, source_id: uuid.UUID, ctx: AuditContext
) -> dict[str, Any]:
    async with db.user_tx(admin.claims_json) as session:
        src = await session.scalar(
            select(ExamExternalSource).where(
                ExamExternalSource.id == source_id, ExamExternalSource.exam_id == exam_id
            )
        )
        if src is None:
            raise AppError(404, "NOT_FOUND", "Import source not found")
        job_id = await queue.enqueue(
            session,
            JOB_TYPE,
            {"source_id": str(src.id), "requested_by": str(admin.id)},
            dedupe_key=f"import:{src.id}",
            created_by=admin.id,
            max_attempts=3,
        )
        await write_audit(
            session,
            ctx,
            action="integration.import_request",
            entity_type="exam_external_source",
            entity_id=src.id,
            exam_id=exam_id,
            after={"job_id": str(job_id) if job_id else None},
        )
        return {"queued": job_id is not None, "job_id": job_id}

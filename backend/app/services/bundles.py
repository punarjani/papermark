"""Bundles and paper assignments (docs/01 §5.2, docs/03 §6).

* A bundle groups ready scripts of one exam; it is `open` until a teacher is assigned.
* Assigning creates one live `paper_assignment` per script (first valuation, round 1).
* Reassigning revokes the previous teacher's unsubmitted assignments (kept for audit) and
  creates new ones; submitted valuations are never moved.
* Teachers see only their own bundles and assigned scripts (service checks + RLS).
"""

from __future__ import annotations

import uuid
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import AuditContext, write_audit
from app.core.deps import CurrentUser
from app.core.errors import AppError
from app.db.models import (
    AssignmentStatus,
    Bundle,
    BundleStatus,
    BundleSubmission,
    Exam,
    ExamStatus,
    PaperAssignment,
    Profile,
    Submission,
    SubmissionStatus,
    UserRole,
    ValuationType,
)
from app.db.session import Database
from app.schemas.bundles import (
    AdminDashboard,
    AssignmentOut,
    AutoSplit,
    BundleCreate,
    BundleDetail,
    BundleOut,
    BundleScript,
    ExamProgress,
    Progress,
    TeacherDashboard,
    TeacherWorkload,
)
from app.services.exams import get_exam_row

ASSIGNABLE_EXAM = {ExamStatus.published, ExamStatus.evaluating}
LIVE = (AssignmentStatus.assigned, AssignmentStatus.in_progress, AssignmentStatus.submitted)
FIRST = ValuationType.first


def not_found() -> AppError:
    return AppError(404, "NOT_FOUND", "Bundle not found")


# ---------------------------------------------------------------------------- helpers


async def _bundle(session: AsyncSession, bundle_id: uuid.UUID, *, lock: bool = False) -> Bundle:
    stmt = select(Bundle).where(Bundle.id == bundle_id)
    if lock:
        stmt = stmt.with_for_update()
    bundle = await session.scalar(stmt)
    if bundle is None:
        raise not_found()
    return bundle


async def _active_teacher(session: AsyncSession, teacher_id: uuid.UUID) -> Profile:
    teacher = await session.scalar(
        select(Profile).where(
            Profile.id == teacher_id, Profile.role == UserRole.teacher, Profile.is_active.is_(True)
        )
    )
    if teacher is None:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "Choose an active teacher",
            [{"field": "teacher_id", "issue": "not_an_active_teacher"}],
        )
    return teacher


def _require_assignable(exam: Exam) -> None:
    if exam.status not in ASSIGNABLE_EXAM:
        raise AppError(
            409,
            "INVALID_STATE",
            "Scripts can be allocated only after the exam is published "
            f"(this exam is {exam.status.value})",
        )


async def _progress_by_bundle(
    session: AsyncSession, bundle_ids: list[uuid.UUID]
) -> dict[uuid.UUID, Progress]:
    out = {bid: Progress() for bid in bundle_ids}
    if not bundle_ids:
        return out
    rows = (
        await session.execute(
            select(PaperAssignment.bundle_id, PaperAssignment.status, func.count())
            .where(
                PaperAssignment.bundle_id.in_(bundle_ids),
                PaperAssignment.status != AssignmentStatus.revoked,
            )
            .group_by(PaperAssignment.bundle_id, PaperAssignment.status)
        )
    ).all()
    for bid, status, n in rows:
        p = out[bid]
        setattr(p, status.value, int(n))
        p.total += int(n)
    return out


async def _bundle_outs(session: AsyncSession, bundles: list[Bundle]) -> list[BundleOut]:
    ids = [b.id for b in bundles]
    progress = await _progress_by_bundle(session, ids)
    counts = (
        dict(
            (
                await session.execute(
                    select(BundleSubmission.bundle_id, func.count())
                    .where(BundleSubmission.bundle_id.in_(ids))
                    .group_by(BundleSubmission.bundle_id)
                )
            ).all()
        )
        if ids
        else {}
    )
    teacher_ids = {b.teacher_id for b in bundles if b.teacher_id}
    names = (
        dict(
            (
                await session.execute(
                    select(Profile.id, Profile.full_name).where(Profile.id.in_(teacher_ids))
                )
            ).all()
        )
        if teacher_ids
        else {}
    )
    return [
        BundleOut(
            id=b.id,
            exam_id=b.exam_id,
            name=b.name,
            status=b.status,
            teacher_id=b.teacher_id,
            teacher_name=names.get(b.teacher_id) if b.teacher_id else None,
            due_at=b.due_at,
            created_at=b.created_at,
            script_count=int(counts.get(b.id, 0)),
            progress=progress[b.id],
        )
        for b in bundles
    ]


async def _check_scripts(
    session: AsyncSession, exam_id: uuid.UUID, submission_ids: list[uuid.UUID]
) -> list[Submission]:
    """Scripts must belong to the exam, be validated (`ready`) and not be in a bundle."""
    unique = list(dict.fromkeys(submission_ids))
    subs = list(
        await session.scalars(select(Submission).where(Submission.id.in_(unique)).with_for_update())
    )
    found = {s.id: s for s in subs}
    bundled = set(
        await session.scalars(
            select(BundleSubmission.submission_id).where(
                BundleSubmission.submission_id.in_(unique), BundleSubmission.valuation_type == FIRST
            )
        )
    )
    problems = []
    for sid in unique:
        s = found.get(sid)
        if s is None or s.exam_id != exam_id:
            problems.append(
                {
                    "field": str(sid),
                    "issue": "not_found",
                    "message": "Script not found in this exam",
                }
            )
        elif s.status is not SubmissionStatus.ready:
            problems.append(
                {
                    "field": str(sid),
                    "issue": "not_ready",
                    "message": f"Script {s.register_number} is {s.status.value}",
                }
            )
        elif sid in bundled:
            problems.append(
                {
                    "field": str(sid),
                    "issue": "bundled",
                    "message": f"Script {s.register_number} is already in a bundle",
                }
            )
    if problems:
        raise AppError(409, "CONFLICT", "Some scripts cannot be added", problems)
    return [found[sid] for sid in unique]


async def _create_assignments(
    session: AsyncSession,
    bundle: Bundle,
    teacher_id: uuid.UUID,
    submission_ids: list[uuid.UUID],
    actor: uuid.UUID,
) -> int:
    if not submission_ids:
        return 0
    await session.execute(
        insert(PaperAssignment),
        [
            {
                "submission_id": sid,
                "bundle_id": bundle.id,
                "teacher_id": teacher_id,
                "valuation_type": FIRST,
                "valuation_round": 1,
                "status": AssignmentStatus.assigned,
                "assigned_by": actor,
            }
            for sid in submission_ids
        ],
    )
    await session.execute(
        update(Submission)
        .where(Submission.id.in_(submission_ids), Submission.status == SubmissionStatus.ready)
        .values(status=SubmissionStatus.assigned)
    )
    return len(submission_ids)


# ---------------------------------------------------------------------------- admin


async def list_bundles(db: Database, admin: CurrentUser, exam_id: uuid.UUID) -> list[BundleOut]:
    async with db.user_tx(admin.claims_json) as session:
        await get_exam_row(session, exam_id)
        bundles = list(
            await session.scalars(
                select(Bundle)
                .where(Bundle.exam_id == exam_id)
                .order_by(Bundle.created_at, Bundle.name)
            )
        )
        return await _bundle_outs(session, bundles)


async def create_bundle(
    db: Database, admin: CurrentUser, exam_id: uuid.UUID, data: BundleCreate, ctx: AuditContext
) -> BundleOut:
    async with db.user_tx(admin.claims_json) as session:
        exam = await get_exam_row(session, exam_id, lock=True)
        _require_assignable(exam)
        name = " ".join(data.name.split())
        if await session.scalar(
            select(Bundle.id).where(
                Bundle.exam_id == exam_id, func.lower(Bundle.name) == name.lower()
            )
        ):
            raise AppError(
                409,
                "CONFLICT",
                "A bundle with this name already exists",
                [{"field": "name", "issue": "duplicate"}],
            )
        scripts = await _check_scripts(session, exam_id, data.submission_ids)
        bundle_id = await session.scalar(
            insert(Bundle)
            .values(
                exam_id=exam_id,
                name=name,
                due_at=data.due_at,
                status=BundleStatus.open,
                created_by=admin.id,
            )
            .returning(Bundle.id)
        )
        await session.execute(
            insert(BundleSubmission),
            [
                {"bundle_id": bundle_id, "submission_id": s.id, "valuation_type": FIRST}
                for s in scripts
            ],
        )
        await write_audit(
            session,
            ctx,
            action="bundle.create",
            entity_type="bundle",
            entity_id=bundle_id,
            exam_id=exam_id,
            after={"name": name, "scripts": len(scripts)},
        )
        bundle = await _bundle(session, bundle_id)  # type: ignore[arg-type]
        return (await _bundle_outs(session, [bundle]))[0]


async def _next_bundle_number(session: AsyncSession, exam_id: uuid.UUID) -> int:
    names = await session.scalars(select(Bundle.name).where(Bundle.exam_id == exam_id))
    numbers = [
        int(n.split()[-1]) for n in names if n.startswith("Bundle ") and n.split()[-1].isdigit()
    ]
    return max(numbers, default=0) + 1


async def auto_split(
    db: Database, admin: CurrentUser, exam_id: uuid.UUID, data: AutoSplit, ctx: AuditContext
) -> list[BundleOut]:
    async with db.user_tx(admin.claims_json) as session:
        exam = await get_exam_row(session, exam_id, lock=True)
        _require_assignable(exam)
        bundled = select(BundleSubmission.submission_id).where(
            BundleSubmission.valuation_type == FIRST
        )
        free = list(
            await session.scalars(
                select(Submission)
                .where(
                    Submission.exam_id == exam_id,
                    Submission.status == SubmissionStatus.ready,
                    Submission.id.not_in(bundled),
                )
                .order_by(func.lower(Submission.register_number))
            )
        )
        if not free:
            raise AppError(409, "INVALID_STATE", "There are no validated scripts left to allocate")

        teachers: list[Profile] = []
        if data.teacher_ids:
            teachers = [await _active_teacher(session, t) for t in dict.fromkeys(data.teacher_ids)]
            parts = len(teachers)
            base, extra = divmod(len(free), parts)
            chunks, start = [], 0
            for i in range(parts):
                size = base + (1 if i < extra else 0)
                chunks.append(free[start : start + size])
                start += size
        else:
            assert data.size is not None
            chunks = [free[i : i + data.size] for i in range(0, len(free), data.size)]

        number = await _next_bundle_number(session, exam_id)
        created: list[Bundle] = []
        for i, chunk in enumerate(chunks):
            if not chunk:
                continue
            teacher = teachers[i] if teachers else None
            bundle_id = await session.scalar(
                insert(Bundle)
                .values(
                    exam_id=exam_id,
                    name=f"Bundle {number}",
                    due_at=data.due_at,
                    teacher_id=teacher.id if teacher else None,
                    status=BundleStatus.assigned if teacher else BundleStatus.open,
                    created_by=admin.id,
                )
                .returning(Bundle.id)
            )
            number += 1
            await session.execute(
                insert(BundleSubmission),
                [
                    {"bundle_id": bundle_id, "submission_id": s.id, "valuation_type": FIRST}
                    for s in chunk
                ],
            )
            bundle = await _bundle(session, bundle_id)  # type: ignore[arg-type]
            if teacher:
                await _create_assignments(
                    session, bundle, teacher.id, [s.id for s in chunk], admin.id
                )
            created.append(bundle)
        await write_audit(
            session,
            ctx,
            action="bundle.auto_split",
            entity_type="exam",
            entity_id=exam_id,
            exam_id=exam_id,
            after={
                "bundles": len(created),
                "scripts": len(free),
                "assigned_to": [str(t.id) for t in teachers],
            },
        )
        return await _bundle_outs(session, created)


async def assign(
    db: Database,
    admin: CurrentUser,
    bundle_id: uuid.UUID,
    teacher_id: uuid.UUID,
    due_at: datetime | None,
    ctx: AuditContext,
) -> BundleOut:
    async with db.user_tx(admin.claims_json) as session:
        bundle = await _bundle(session, bundle_id, lock=True)
        exam = await get_exam_row(session, bundle.exam_id)
        _require_assignable(exam)
        if bundle.status is not BundleStatus.open:
            raise AppError(
                409,
                "INVALID_STATE",
                "This bundle is already assigned; use reassign to change the teacher",
            )
        teacher = await _active_teacher(session, teacher_id)
        scripts = list(
            await session.scalars(
                select(BundleSubmission.submission_id).where(
                    BundleSubmission.bundle_id == bundle.id
                )
            )
        )
        if not scripts:
            raise AppError(409, "INVALID_STATE", "The bundle has no scripts")
        n = await _create_assignments(session, bundle, teacher.id, scripts, admin.id)
        values: dict[str, Any] = {"teacher_id": teacher.id, "status": BundleStatus.assigned}
        if due_at is not None:
            values["due_at"] = due_at
        await session.execute(update(Bundle).where(Bundle.id == bundle.id).values(**values))
        await write_audit(
            session,
            ctx,
            action="bundle.assign",
            entity_type="bundle",
            entity_id=bundle.id,
            exam_id=bundle.exam_id,
            after={"teacher_id": str(teacher.id), "scripts": n},
        )
        await session.refresh(bundle)
        return (await _bundle_outs(session, [bundle]))[0]


async def reassign(
    db: Database,
    admin: CurrentUser,
    bundle_id: uuid.UUID,
    teacher_id: uuid.UUID,
    reason: str,
    ctx: AuditContext,
) -> BundleOut:
    async with db.user_tx(admin.claims_json) as session:
        bundle = await _bundle(session, bundle_id, lock=True)
        if bundle.status in (BundleStatus.open, BundleStatus.completed):
            raise AppError(
                409, "INVALID_STATE", f"A bundle that is {bundle.status.value} cannot be reassigned"
            )
        if bundle.teacher_id == teacher_id:
            raise AppError(422, "VALIDATION_ERROR", "Choose a different teacher")
        teacher = await _active_teacher(session, teacher_id)
        moving = list(
            await session.scalars(
                select(PaperAssignment)
                .where(
                    PaperAssignment.bundle_id == bundle.id,
                    PaperAssignment.status.in_(
                        (AssignmentStatus.assigned, AssignmentStatus.in_progress)
                    ),
                )
                .with_for_update()
            )
        )
        if not moving:
            raise AppError(409, "INVALID_STATE", "All scripts in this bundle are already submitted")
        now = datetime.now(UTC)
        await session.execute(
            update(PaperAssignment)
            .where(PaperAssignment.id.in_([a.id for a in moving]))
            .values(status=AssignmentStatus.revoked, revoked_at=now, revoke_reason=reason.strip())
        )
        await session.flush()
        await _create_assignments(
            session, bundle, teacher.id, [a.submission_id for a in moving], admin.id
        )
        await session.execute(
            update(Bundle)
            .where(Bundle.id == bundle.id)
            .values(teacher_id=teacher.id, status=BundleStatus.assigned)
        )
        await write_audit(
            session,
            ctx,
            action="bundle.reassign",
            entity_type="bundle",
            entity_id=bundle.id,
            exam_id=bundle.exam_id,
            before={"teacher_id": str(bundle.teacher_id)},
            after={
                "teacher_id": str(teacher.id),
                "scripts_moved": len(moving),
                "reason": reason.strip(),
            },
        )
        await session.refresh(bundle)
        return (await _bundle_outs(session, [bundle]))[0]


async def add_scripts(
    db: Database,
    admin: CurrentUser,
    bundle_id: uuid.UUID,
    submission_ids: list[uuid.UUID],
    ctx: AuditContext,
) -> BundleOut:
    async with db.user_tx(admin.claims_json) as session:
        bundle = await _bundle(session, bundle_id, lock=True)
        if bundle.status is BundleStatus.completed:
            raise AppError(409, "INVALID_STATE", "The bundle is completed")
        _require_assignable(await get_exam_row(session, bundle.exam_id))
        scripts = await _check_scripts(session, bundle.exam_id, submission_ids)
        await session.execute(
            insert(BundleSubmission),
            [
                {"bundle_id": bundle.id, "submission_id": s.id, "valuation_type": FIRST}
                for s in scripts
            ],
        )
        if bundle.teacher_id is not None:
            await _create_assignments(
                session, bundle, bundle.teacher_id, [s.id for s in scripts], admin.id
            )
        await write_audit(
            session,
            ctx,
            action="bundle.add_scripts",
            entity_type="bundle",
            entity_id=bundle.id,
            exam_id=bundle.exam_id,
            after={"scripts": [str(s.id) for s in scripts]},
        )
        return (await _bundle_outs(session, [bundle]))[0]


async def remove_script(
    db: Database,
    admin: CurrentUser,
    bundle_id: uuid.UUID,
    submission_id: uuid.UUID,
    ctx: AuditContext,
) -> None:
    async with db.user_tx(admin.claims_json) as session:
        bundle = await _bundle(session, bundle_id, lock=True)
        item = await session.scalar(
            select(BundleSubmission).where(
                BundleSubmission.bundle_id == bundle.id,
                BundleSubmission.submission_id == submission_id,
            )
        )
        if item is None:
            raise AppError(404, "NOT_FOUND", "Script not in this bundle")
        live = await session.scalar(
            select(PaperAssignment)
            .where(
                PaperAssignment.bundle_id == bundle.id,
                PaperAssignment.submission_id == submission_id,
                PaperAssignment.status != AssignmentStatus.revoked,
            )
            .with_for_update()
        )
        if live is not None and live.status is not AssignmentStatus.assigned:
            raise AppError(
                409,
                "INVALID_STATE",
                "Evaluation of this script has started; reassign the bundle instead",
            )
        if live is not None:
            await session.execute(
                update(PaperAssignment)
                .where(PaperAssignment.id == live.id)
                .values(
                    status=AssignmentStatus.revoked,
                    revoked_at=datetime.now(UTC),
                    revoke_reason="Removed from bundle",
                )
            )
        await session.delete(item)
        await session.execute(
            update(Submission)
            .where(Submission.id == submission_id, Submission.status == SubmissionStatus.assigned)
            .values(status=SubmissionStatus.ready)
        )
        await write_audit(
            session,
            ctx,
            action="bundle.remove_script",
            entity_type="bundle",
            entity_id=bundle.id,
            exam_id=bundle.exam_id,
            after={"submission_id": str(submission_id)},
        )


# ------------------------------------------------------------------- admin or teacher


async def get_bundle(db: Database, user: CurrentUser, bundle_id: uuid.UUID) -> BundleDetail:
    async with db.user_tx(user.claims_json) as session:
        bundle = await _bundle(session, bundle_id)  # RLS: teachers see only their own
        if not user.is_admin and bundle.teacher_id != user.id:
            raise not_found()
        exam = await session.scalar(select(Exam).where(Exam.id == bundle.exam_id))
        out = (await _bundle_outs(session, [bundle]))[0]
        live = and_(
            PaperAssignment.submission_id == Submission.id,
            PaperAssignment.bundle_id == bundle.id,
            PaperAssignment.status != AssignmentStatus.revoked,
        )
        if not user.is_admin:
            live = and_(live, PaperAssignment.teacher_id == user.id)
        rows = (
            await session.execute(
                select(Submission, PaperAssignment)
                .join(BundleSubmission, BundleSubmission.submission_id == Submission.id)
                .outerjoin(PaperAssignment, live)
                .where(BundleSubmission.bundle_id == bundle.id)
                .order_by(func.lower(Submission.register_number))
            )
        ).all()
        scripts = [
            BundleScript(
                submission_id=s.id,
                register_number=s.register_number,
                student_name=s.student_name if user.is_admin else None,
                page_count=s.page_count,
                submission_status=s.status,
                assignment_id=a.id if a else None,
                assignment_status=a.status if a else None,
            )
            for s, a in rows
        ]
        return BundleDetail(
            **out.model_dump(),
            exam_title=exam.title if exam else "",
            exam_code=exam.code if exam else "",
            scripts=scripts,
        )


# ---------------------------------------------------------------------------- teacher


async def my_bundles(db: Database, teacher: CurrentUser) -> list[BundleOut]:
    async with db.user_tx(teacher.claims_json) as session:
        bundles = list(
            await session.scalars(
                select(Bundle)
                .where(Bundle.teacher_id == teacher.id)
                .order_by(Bundle.due_at.asc().nulls_last(), Bundle.created_at)
            )
        )
        return await _bundle_outs(session, bundles)


async def my_assignments(
    db: Database,
    teacher: CurrentUser,
    status: AssignmentStatus | None,
    bundle_id: uuid.UUID | None,
) -> list[AssignmentOut]:
    conditions = [
        PaperAssignment.teacher_id == teacher.id,
        PaperAssignment.status != AssignmentStatus.revoked,
    ]
    if status:
        conditions.append(PaperAssignment.status == status)
    if bundle_id:
        conditions.append(PaperAssignment.bundle_id == bundle_id)
    async with db.user_tx(teacher.claims_json) as session:
        rows = (
            await session.execute(
                select(PaperAssignment, Submission, Bundle, Exam)
                .join(Submission, Submission.id == PaperAssignment.submission_id)
                .join(Bundle, Bundle.id == PaperAssignment.bundle_id)
                .join(Exam, Exam.id == Submission.exam_id)
                .where(*conditions)
                .order_by(Bundle.due_at.asc().nulls_last(), func.lower(Submission.register_number))
            )
        ).all()
        return [
            AssignmentOut(
                id=a.id,
                submission_id=s.id,
                register_number=s.register_number,
                page_count=s.page_count,
                bundle_id=b.id,
                bundle_name=b.name,
                exam_id=e.id,
                exam_title=e.title,
                exam_code=e.code,
                status=a.status,
                assigned_at=a.assigned_at,
                due_at=b.due_at,
            )
            for a, s, b, e in rows
        ]


async def teacher_dashboard(db: Database, teacher: CurrentUser) -> TeacherDashboard:
    assignments = await my_assignments(db, teacher, None, None)
    counts = Counter(a.status for a in assignments)
    pending_due = [
        a.due_at for a in assignments if a.due_at and a.status is not AssignmentStatus.submitted
    ]
    exams: dict[uuid.UUID, dict[str, str | int]] = {}
    for a in assignments:
        e = exams.setdefault(
            a.exam_id,
            {
                "exam_id": str(a.exam_id),
                "title": a.exam_title,
                "code": a.exam_code,
                "total": 0,
                "submitted": 0,
            },
        )
        e["total"] = int(e["total"]) + 1
        if a.status is AssignmentStatus.submitted:
            e["submitted"] = int(e["submitted"]) + 1
    return TeacherDashboard(
        assigned=counts[AssignmentStatus.assigned],
        in_progress=counts[AssignmentStatus.in_progress],
        submitted=counts[AssignmentStatus.submitted],
        bundles=len({a.bundle_id for a in assignments}),
        next_due_at=min(pending_due) if pending_due else None,
        exams=list(exams.values()),
    )


# ----------------------------------------------------------------- progress dashboards


async def _workload(session: AsyncSession, exam_id: uuid.UUID | None) -> list[TeacherWorkload]:
    stmt = (
        select(PaperAssignment.teacher_id, PaperAssignment.status, func.count())
        .where(PaperAssignment.status != AssignmentStatus.revoked)
        .group_by(PaperAssignment.teacher_id, PaperAssignment.status)
    )
    if exam_id:
        stmt = stmt.join(Submission, Submission.id == PaperAssignment.submission_id).where(
            Submission.exam_id == exam_id
        )
    rows = (await session.execute(stmt)).all()
    data: dict[uuid.UUID, TeacherWorkload] = {}
    for tid, status, n in rows:
        w = data.setdefault(
            tid, TeacherWorkload(teacher_id=tid, full_name="", bundles=0, progress=Progress())
        )
        setattr(w.progress, status.value, int(n))
        w.progress.total += int(n)
    bundle_counts = (
        dict(
            (
                await session.execute(
                    select(Bundle.teacher_id, func.count())
                    .where(
                        Bundle.teacher_id.in_(list(data)),
                        *([Bundle.exam_id == exam_id] if exam_id else []),
                    )
                    .group_by(Bundle.teacher_id)
                )
            ).all()
        )
        if data
        else {}
    )
    names = (
        dict(
            (
                await session.execute(
                    select(Profile.id, Profile.full_name).where(Profile.id.in_(list(data)))
                )
            ).all()
        )
        if data
        else {}
    )
    for tid, w in data.items():
        w.full_name = names.get(tid, "")
        w.bundles = int(bundle_counts.get(tid, 0))
    return sorted(data.values(), key=lambda w: w.full_name.lower())


async def exam_progress(db: Database, admin: CurrentUser, exam_id: uuid.UUID) -> ExamProgress:
    async with db.user_tx(admin.claims_json) as session:
        await get_exam_row(session, exam_id)
        by_status = {
            s.value: int(n)
            for s, n in (
                await session.execute(
                    select(Submission.status, func.count())
                    .where(Submission.exam_id == exam_id)
                    .group_by(Submission.status)
                )
            ).all()
        }
        bundled = select(BundleSubmission.submission_id).where(
            BundleSubmission.valuation_type == FIRST
        )
        unbundled = await session.scalar(
            select(func.count())
            .select_from(Submission)
            .where(
                Submission.exam_id == exam_id,
                Submission.status == SubmissionStatus.ready,
                Submission.id.not_in(bundled),
            )
        )
        bundles = list(
            await session.scalars(
                select(Bundle)
                .where(Bundle.exam_id == exam_id)
                .order_by(Bundle.created_at, Bundle.name)
            )
        )
        return ExamProgress(
            exam_id=exam_id,
            scripts_total=sum(by_status.values()),
            scripts_ready_unbundled=int(unbundled or 0),
            scripts_by_status=by_status,
            bundles=await _bundle_outs(session, bundles),
            teachers=await _workload(session, exam_id),
        )


async def admin_dashboard(db: Database, admin: CurrentUser) -> AdminDashboard:
    async with db.user_tx(admin.claims_json) as session:
        exams = {
            s.value: int(n)
            for s, n in (
                await session.execute(select(Exam.status, func.count()).group_by(Exam.status))
            ).all()
        }
        scripts = {
            s.value: int(n)
            for s, n in (
                await session.execute(
                    select(Submission.status, func.count()).group_by(Submission.status)
                )
            ).all()
        }
        teachers_active = await session.scalar(
            select(func.count())
            .select_from(Profile)
            .where(Profile.role == UserRole.teacher, Profile.is_active.is_(True))
        )
        workload = await _workload(session, None)
        total = Progress()
        for w in workload:
            for field in ("assigned", "in_progress", "submitted", "total"):
                setattr(total, field, getattr(total, field) + getattr(w.progress, field))
        return AdminDashboard(
            exams_by_status=exams,
            scripts_by_status=scripts,
            teachers_active=int(teachers_active or 0),
            teachers=workload,
            assignments=total,
        )


async def teacher_workload(
    db: Database, admin: CurrentUser, teacher_id: uuid.UUID
) -> TeacherWorkload:
    async with db.user_tx(admin.claims_json) as session:
        for w in await _workload(session, None):
            if w.teacher_id == teacher_id:
                return w
        return TeacherWorkload(teacher_id=teacher_id, full_name="", bundles=0, progress=Progress())

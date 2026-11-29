"""Reading and atomically replacing an exam's section/question tree (docs/03 §4)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import AuditContext, write_audit
from app.core.deps import CurrentUser
from app.core.errors import AppError
from app.db.models import ChoiceRule, Exam, ExamQuestion, ExamSection, ExamStatus, MarkingScheme
from app.db.session import Database
from app.exams.structure import (
    QuestionNode,
    SectionNode,
    iter_questions,
    readiness_problems,
    structure_errors,
)
from app.schemas.exams import (
    ProblemOut,
    QuestionIn,
    QuestionOut,
    SectionOut,
    StructureIn,
    StructureOut,
)


@dataclass
class _Rows:
    sections: list[ExamSection]
    questions: list[ExamQuestion]
    with_scheme: set[uuid.UUID]


async def _load_rows(session: AsyncSession, exam_id: uuid.UUID) -> _Rows:
    sections = list(
        await session.scalars(
            select(ExamSection)
            .where(ExamSection.exam_id == exam_id)
            .order_by(ExamSection.display_order)
        )
    )
    questions = list(
        await session.scalars(
            select(ExamQuestion)
            .where(ExamQuestion.exam_id == exam_id)
            .order_by(ExamQuestion.display_order)
        )
    )
    with_scheme = set(
        await session.scalars(
            select(MarkingScheme.exam_question_id)
            .join(ExamQuestion, ExamQuestion.id == MarkingScheme.exam_question_id)
            .where(ExamQuestion.exam_id == exam_id, MarkingScheme.is_active.is_(True))
        )
    )
    return _Rows(sections, questions, with_scheme)


def _children_map(questions: list[ExamQuestion]) -> dict[uuid.UUID | None, list[ExamQuestion]]:
    children: dict[uuid.UUID | None, list[ExamQuestion]] = {}
    for q in questions:
        children.setdefault(q.parent_id, []).append(q)
    return children


def _nodes(rows: _Rows) -> list[SectionNode]:
    children = _children_map(rows.questions)

    def build(q: ExamQuestion) -> QuestionNode:
        return QuestionNode(
            id=q.id,
            number=q.number,
            max_marks=q.max_marks,
            is_optional=q.is_optional,
            question_text=q.question_text,
            children=[build(c) for c in children.get(q.id, [])],
        )

    return [
        SectionNode(
            id=s.id,
            label=s.label,
            title=s.title,
            max_marks=s.max_marks,
            required_answers=s.required_answers,
            choice_rule=s.choice_rule.value,
            questions=[build(q) for q in children.get(None, []) if q.section_id == s.id],
        )
        for s in rows.sections
    ]


async def load_nodes(session: AsyncSession, exam_id: uuid.UUID) -> list[SectionNode]:
    return _nodes(await _load_rows(session, exam_id))


def _out(exam: Exam, rows: _Rows) -> StructureOut:
    children = _children_map(rows.questions)

    def q_out(q: ExamQuestion) -> QuestionOut:
        return QuestionOut(
            id=q.id,
            number=q.number,
            question_text=q.question_text,
            max_marks=q.max_marks,
            is_optional=q.is_optional,
            display_order=q.display_order,
            has_active_scheme=q.id in rows.with_scheme,
            children=[q_out(c) for c in children.get(q.id, [])],
        )

    sections = [
        SectionOut(
            id=s.id,
            label=s.label,
            title=s.title,
            required_answers=s.required_answers,
            choice_rule=s.choice_rule,
            max_marks=s.max_marks,
            display_order=s.display_order,
            questions=[q_out(q) for q in children.get(None, []) if q.section_id == s.id],
        )
        for s in rows.sections
    ]
    nodes = _nodes(rows)
    problems = structure_errors(nodes, exam.marks_step) + readiness_problems(
        nodes, exam.total_max_marks
    )
    return StructureOut(
        exam_id=exam.id,
        status=exam.status,
        editable=exam.status is ExamStatus.draft,
        total_max_marks=exam.total_max_marks,
        sections_total=sum((s.max_marks for s in rows.sections), Decimal(0)),
        sections=sections,
        problems=[ProblemOut(path=p.path, message=p.message) for p in problems],
        ready_to_publish=not problems,
    )


async def get_structure(db: Database, user: CurrentUser, exam_id: uuid.UUID) -> StructureOut:
    from app.services.exams import get_exam_row

    async with db.user_tx(user.claims_json) as session:
        exam = await get_exam_row(session, exam_id)
        return _out(exam, await _load_rows(session, exam_id))


def _to_nodes(payload: StructureIn) -> list[SectionNode]:
    def q(node: QuestionIn) -> QuestionNode:
        return QuestionNode(
            id=node.id,
            number=node.number.strip(),
            max_marks=node.max_marks,
            is_optional=node.is_optional,
            question_text=(node.question_text or "").strip() or None,
            children=[q(c) for c in node.children],
        )

    return [
        SectionNode(
            id=s.id,
            label=s.label.strip(),
            title=(s.title or "").strip() or None,
            max_marks=s.max_marks,
            required_answers=s.required_answers,
            choice_rule=s.choice_rule.value,
            questions=[q(x) for x in s.questions],
        )
        for s in payload.sections
    ]


def _summary(nodes: list[SectionNode]) -> dict[str, Any]:
    return {
        "sections": len(nodes),
        "questions": len(iter_questions(nodes)),
        "sections_total": str(sum((s.max_marks for s in nodes), Decimal(0))),
    }


async def replace_structure(
    db: Database, admin: CurrentUser, exam_id: uuid.UUID, payload: StructureIn, ctx: AuditContext
) -> StructureOut:
    from app.services.exams import get_exam_row, problems_error

    nodes = _to_nodes(payload)
    async with db.user_tx(admin.claims_json) as session:
        exam = await get_exam_row(session, exam_id, lock=True)
        if exam.status is not ExamStatus.draft:
            raise AppError(
                409, "INVALID_STATE", "The structure can only be changed while the exam is a draft"
            )
        errors = structure_errors(nodes, exam.marks_step)
        if errors:
            raise problems_error("The exam structure is invalid", errors)

        existing = await _load_rows(session, exam_id)
        before = _summary(_nodes(existing))
        known_sections = {s.id for s in existing.sections}
        known_questions = {q.id for q in existing.questions}
        unknown = [
            {"field": "id", "issue": "unknown", "message": f"Unknown section id {s.id}"}
            for s in nodes
            if s.id is not None and s.id not in known_sections
        ] + [
            {"field": "id", "issue": "unknown", "message": f"Unknown question id {q.id}"}
            for _, q, _ in iter_questions(nodes)
            if q.id is not None and q.id not in known_questions
        ]
        if unknown:
            raise AppError(422, "VALIDATION_ERROR", "The structure refers to unknown ids", unknown)

        # Assign ids to new nodes so parents can be referenced before insertion.
        for s in nodes:
            s.id = s.id or uuid.uuid4()
        for _, q, _ in iter_questions(nodes):
            q.id = q.id or uuid.uuid4()
        keep_sections = {s.id for s in nodes}
        keep_questions = {q.id for _, q, _ in iter_questions(nodes)}
        removed_questions = known_questions - keep_questions
        removed_sections = known_sections - keep_sections

        # 1. Detach the whole tree so rows can be moved and removed in any order. The deferred
        #    tree trigger re-checks the final state at commit.
        await session.execute(
            update(ExamQuestion).where(ExamQuestion.exam_id == exam_id).values(parent_id=None)
        )
        # 2. Remove deleted questions (and their scheme versions; allowed only in draft).
        if removed_questions:
            await session.execute(
                delete(MarkingScheme).where(MarkingScheme.exam_question_id.in_(removed_questions))
            )
            await session.execute(
                delete(ExamQuestion).where(ExamQuestion.id.in_(removed_questions))
            )
        # 3. Upsert sections.
        for order, s in enumerate(nodes):
            values: dict[str, Any] = {
                "label": s.label,
                "title": s.title,
                "display_order": order,
                "required_answers": s.required_answers,
                "choice_rule": ChoiceRule(s.choice_rule),
                "max_marks": s.max_marks,
            }
            if s.id in known_sections:
                await session.execute(
                    update(ExamSection).where(ExamSection.id == s.id).values(**values)
                )
            else:
                await session.execute(
                    insert(ExamSection).values(id=s.id, exam_id=exam_id, **values)
                )
        # 4. Upsert questions parents-first (pre-order walk).
        order = 0
        for s in nodes:
            stack: list[tuple[QuestionNode, uuid.UUID | None]] = [
                (q, None) for q in reversed(s.questions)
            ]
            while stack:
                q, parent = stack.pop()
                qvalues: dict[str, Any] = {
                    "section_id": s.id,
                    "parent_id": parent,
                    "number": q.number,
                    "display_order": order,
                    "question_text": q.question_text,
                    "max_marks": q.max_marks,
                    "is_optional": q.is_optional,
                }
                order += 1
                if q.id in known_questions:
                    await session.execute(
                        update(ExamQuestion).where(ExamQuestion.id == q.id).values(**qvalues)
                    )
                else:
                    await session.execute(
                        insert(ExamQuestion).values(id=q.id, exam_id=exam_id, **qvalues)
                    )
                stack.extend((c, q.id) for c in reversed(q.children))
        # 5. Remove deleted sections (no question refers to them any more).
        if removed_sections:
            await session.execute(delete(ExamSection).where(ExamSection.id.in_(removed_sections)))

        await write_audit(
            session,
            ctx,
            action="exam.structure_replace",
            entity_type="exam",
            entity_id=exam_id,
            exam_id=exam_id,
            before=before,
            after={**_summary(nodes), "removed_questions": len(removed_questions)},
        )
        await session.flush()
        return _out(exam, await _load_rows(session, exam_id))

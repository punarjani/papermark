"""Authoritative marks arithmetic (pure; no I/O). docs/01 §4.3.

* Marks are entered on leaf questions. A parent question's score is the sum of its
  sub-questions.
* A section counts all its top-level questions, or — with "answer any N" — the N best
  (`best_n`) or the first N attempted in paper order (`first_n`); the section total is capped
  at the section maximum.
* The overall total is the sum of section totals, capped at the exam total.
* A top-level question is "attempted" if any of its leaves has awarded marks.

The client shows its own preview; these numbers are the ones that are stored.

Submission completeness (docs/01 §4.3, ADR 0006):
* Outside "answer any N" sections every non-optional leaf needs marks or "not attempted".
* In "answer any N" sections a question is optional as a whole, but a question that was
  started (any leaf marked) must be finished: all its leaves marked or "not attempted".
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from decimal import Decimal


@dataclass(frozen=True)
class QuestionDef:
    id: uuid.UUID
    max_marks: Decimal
    is_optional: bool = False
    children: tuple[QuestionDef, ...] = ()


@dataclass(frozen=True)
class SectionDef:
    id: uuid.UUID
    label: str
    max_marks: Decimal
    questions: tuple[QuestionDef, ...]
    required_answers: int | None = None
    choice_rule: str = "best_n"


@dataclass(frozen=True)
class MarkValue:
    awarded: Decimal | None
    not_attempted: bool = False


@dataclass
class SectionTotal:
    section_id: uuid.UUID
    label: str
    total: Decimal
    max: Decimal
    counted_question_ids: list[uuid.UUID] = field(default_factory=list)


@dataclass
class Totals:
    sections: list[SectionTotal]
    overall: Decimal
    max: Decimal
    # Leaves with neither marks nor "not attempted" (questions outside choice sections,
    # not optional). Informational until submit rules arrive in Phase 6.
    unmarked_question_ids: list[uuid.UUID]


ZERO = Decimal("0.00")


def leaves(question: QuestionDef) -> list[QuestionDef]:
    if not question.children:
        return [question]
    out: list[QuestionDef] = []
    for child in question.children:
        out.extend(leaves(child))
    return out


def _score(question: QuestionDef, marks: dict[uuid.UUID, MarkValue]) -> tuple[Decimal, bool]:
    total = ZERO
    attempted = False
    for leaf in leaves(question):
        mark = marks.get(leaf.id)
        if mark is not None and mark.awarded is not None:
            total += mark.awarded
            attempted = True
    return total, attempted


def compute_totals(
    sections: list[SectionDef], marks: dict[uuid.UUID, MarkValue], exam_max: Decimal
) -> Totals:
    out: list[SectionTotal] = []
    unmarked: list[uuid.UUID] = []
    for section in sections:
        scored = [(q, *_score(q, marks)) for q in section.questions]
        if section.required_answers is None:
            counted = [q for q, _, _ in scored]
            raw = sum((s for _, s, _ in scored), ZERO)
            for q in section.questions:
                if q.is_optional:
                    continue
                for leaf in leaves(q):
                    mark = marks.get(leaf.id)
                    if mark is None or (mark.awarded is None and not mark.not_attempted):
                        unmarked.append(leaf.id)
        else:
            attempted = [(q, s) for q, s, a in scored if a]
            if section.choice_rule == "first_n":
                chosen = attempted[: section.required_answers]
            else:  # best_n: highest scores; ties keep paper order
                chosen = sorted(attempted, key=lambda qs: qs[1], reverse=True)[
                    : section.required_answers
                ]
            counted = [q for q, _ in chosen]
            raw = sum((s for _, s in chosen), ZERO)
        out.append(
            SectionTotal(
                section_id=section.id,
                label=section.label,
                total=min(raw, section.max_marks).quantize(ZERO),
                max=section.max_marks,
                counted_question_ids=[q.id for q in counted],
            )
        )
    overall = min(sum((s.total for s in out), ZERO), exam_max).quantize(ZERO)
    return Totals(sections=out, overall=overall, max=exam_max, unmarked_question_ids=unmarked)


@dataclass(frozen=True)
class SubmitProblem:
    question_id: uuid.UUID
    issue: str  # "unmarked" | "incomplete_choice_question"
    message: str


def submission_problems(
    sections: list[SectionDef], marks: dict[uuid.UUID, MarkValue], numbers: dict[uuid.UUID, str]
) -> list[SubmitProblem]:
    """Everything that blocks submitting; empty means the valuation can be submitted."""

    def decided(leaf: QuestionDef) -> bool:
        m = marks.get(leaf.id)
        return m is not None and (m.awarded is not None or m.not_attempted)

    out: list[SubmitProblem] = []
    for section in sections:
        for q in section.questions:
            qleaves = leaves(q)
            if section.required_answers is None:
                if q.is_optional:
                    continue
                for leaf in qleaves:
                    if not decided(leaf):
                        out.append(
                            SubmitProblem(
                                leaf.id,
                                "unmarked",
                                f"Question {numbers.get(leaf.id, '?')} has no marks and is not "
                                "marked as not attempted",
                            )
                        )
            else:
                started = any(
                    (m := marks.get(leaf.id)) is not None and m.awarded is not None
                    for leaf in qleaves
                )
                if started:
                    for leaf in qleaves:
                        if not decided(leaf):
                            out.append(
                                SubmitProblem(
                                    leaf.id,
                                    "incomplete_choice_question",
                                    f"Question {numbers.get(leaf.id, '?')} is part of an "
                                    "answered question; enter marks or mark it not attempted",
                                )
                            )
    return out

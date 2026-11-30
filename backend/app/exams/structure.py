"""Exam structure rules (pure; no I/O). docs/02 §4.3-4.4, docs/01 §4.3.

Two levels of checks:

* `structure_errors` — invariants that must ALWAYS hold. A structure that breaks one cannot be
  saved (HTTP 422): positive marks within `numeric(6,2)`, marks that are multiples of the
  exam's marking step, unique section labels and question numbers, nesting depth <= 3,
  sub-question marks summing exactly to their parent, valid choice rules.
* `readiness_problems` — completeness checks that block PUBLISHING but not saving, so an
  administrator can build a paper step by step: every section has questions, each section's
  maximum matches its questions (all of them, or the N largest when "answer any N"), and the
  section maxima add up to the exam total.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from decimal import Decimal

MAX_DEPTH = 3  # question -> sub-question -> sub-sub-question
MAX_MARKS = Decimal("9999.99")
MAX_SECTIONS = 50
MAX_QUESTIONS = 500


@dataclass
class QuestionNode:
    number: str
    max_marks: Decimal
    is_optional: bool = False
    question_text: str | None = None
    id: uuid.UUID | None = None
    children: list[QuestionNode] = field(default_factory=list)


@dataclass
class SectionNode:
    label: str
    max_marks: Decimal
    title: str | None = None
    required_answers: int | None = None
    choice_rule: str = "best_n"
    id: uuid.UUID | None = None
    questions: list[QuestionNode] = field(default_factory=list)


@dataclass(frozen=True)
class Problem:
    path: str
    message: str


def _walk(questions: list[QuestionNode], depth: int = 1) -> Iterator[tuple[QuestionNode, int]]:
    for q in questions:
        yield q, depth
        yield from _walk(q.children, depth + 1)


def iter_questions(sections: list[SectionNode]) -> list[tuple[SectionNode, QuestionNode, int]]:
    out: list[tuple[SectionNode, QuestionNode, int]] = []
    for s in sections:
        for q, depth in _walk(s.questions):
            out.append((s, q, depth))
    return out


def _is_step_multiple(value: Decimal, step: Decimal) -> bool:
    return step > 0 and (value / step) == (value / step).to_integral_value()


def expected_section_max(section: SectionNode) -> Decimal:
    """Highest score a section can contribute, given its choice rule."""
    maxima = sorted((q.max_marks for q in section.questions), reverse=True)
    if section.required_answers is None:
        return sum(maxima, Decimal(0))
    return sum(maxima[: section.required_answers], Decimal(0))


def structure_errors(sections: list[SectionNode], marks_step: Decimal) -> list[Problem]:
    problems: list[Problem] = []

    def add(path: str, message: str) -> None:
        problems.append(Problem(path, message))

    if len(sections) > MAX_SECTIONS:
        add("sections", f"At most {MAX_SECTIONS} sections")

    labels: set[str] = set()
    numbers: set[str] = set()
    ids: set[uuid.UUID] = set()
    count = 0

    def check_marks(path: str, value: Decimal) -> None:
        if value <= 0 or value > MAX_MARKS:
            problems.append(Problem(path, f"Maximum marks must be between 0.01 and {MAX_MARKS}"))
        elif value != value.quantize(Decimal("0.01")):
            problems.append(Problem(path, "Marks can have at most two decimal places"))
        elif not _is_step_multiple(value, marks_step):
            problems.append(Problem(path, f"Maximum marks must be a multiple of {marks_step}"))

    for si, s in enumerate(sections):
        spath = f"sections[{si}]"
        label = s.label.strip()
        if not label or len(label) > 20:
            problems.append(Problem(f"{spath}.label", "Section label must be 1-20 characters"))
        elif label.lower() in labels:
            problems.append(Problem(f"{spath}.label", f"Duplicate section label '{label}'"))
        labels.add(label.lower())
        check_marks(f"{spath}.max_marks", s.max_marks)
        if s.choice_rule not in ("best_n", "first_n"):
            add(f"{spath}.choice_rule", "Choice rule must be best_n or first_n")
        if s.required_answers is not None and not (
            1 <= s.required_answers <= max(1, len(s.questions))
        ):
            problems.append(
                Problem(
                    f"{spath}.required_answers",
                    "'Answer any N' must be between 1 and the number of questions in the section",
                )
            )
        if s.id is not None:
            if s.id in ids:
                problems.append(Problem(f"{spath}.id", "Duplicate id"))
            ids.add(s.id)

        def visit(qs: list[QuestionNode], qpath: str, depth: int) -> None:
            nonlocal count
            for qi, q in enumerate(qs):
                path = f"{qpath}[{qi}]"
                count += 1
                number = q.number.strip()
                if not number or len(number) > 20:
                    add(f"{path}.number", "Question number must be 1-20 characters")
                elif number.lower() in numbers:
                    add(f"{path}.number", f"Duplicate question number '{number}'")
                numbers.add(number.lower())
                if q.question_text is not None and len(q.question_text) > 5000:
                    problems.append(Problem(f"{path}.question_text", "At most 5000 characters"))
                check_marks(f"{path}.max_marks", q.max_marks)
                if q.id is not None:
                    if q.id in ids:
                        problems.append(Problem(f"{path}.id", "Duplicate id"))
                    ids.add(q.id)
                if depth > MAX_DEPTH:
                    add(path, f"Questions can be nested at most {MAX_DEPTH} levels")
                if q.children:
                    child_sum = sum((c.max_marks for c in q.children), Decimal(0))
                    if child_sum != q.max_marks:
                        problems.append(
                            Problem(
                                f"{path}.max_marks",
                                f"Question {number}: sub-questions add up to {child_sum}, "
                                f"but the question is worth {q.max_marks}",
                            )
                        )
                    visit(q.children, f"{path}.children", depth + 1)

        visit(s.questions, f"{spath}.questions", 1)

    if count > MAX_QUESTIONS:
        problems.append(Problem("sections", f"At most {MAX_QUESTIONS} questions and sub-questions"))
    return problems


def readiness_problems(sections: list[SectionNode], total_max_marks: Decimal) -> list[Problem]:
    problems: list[Problem] = []
    if not sections:
        problems.append(Problem("sections", "Add at least one section"))
    for si, s in enumerate(sections):
        spath = f"sections[{si}]"
        if not s.questions:
            problems.append(Problem(f"{spath}.questions", f"Section {s.label} has no questions"))
            continue
        expected = expected_section_max(s)
        if expected != s.max_marks:
            how = (
                "all its questions"
                if s.required_answers is None
                else f"the {s.required_answers} highest-valued questions"
            )
            problems.append(
                Problem(
                    f"{spath}.max_marks",
                    f"Section {s.label} is worth {s.max_marks}, but {how} add up to {expected}",
                )
            )
    section_total = sum((s.max_marks for s in sections), Decimal(0))
    if sections and section_total != total_max_marks:
        problems.append(
            Problem(
                "total_max_marks",
                f"Sections add up to {section_total}, but the exam total is {total_max_marks}",
            )
        )
    return problems

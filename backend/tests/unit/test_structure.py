"""Exam structure invariants and publish readiness (pure functions)."""

from __future__ import annotations

from decimal import Decimal as D

import pytest

from app.exams.structure import (
    QuestionNode as Q,
)
from app.exams.structure import (
    SectionNode as S,
)
from app.exams.structure import (
    expected_section_max,
    readiness_problems,
    structure_errors,
)

STEP = D("0.5")


def paper() -> list[S]:
    """Section A: Q1 (2) + Q2 (3a 3 + 2b 5 = 8) = 10.  Section B: answer any 2 of 3 x 10 = 20."""
    return [
        S(
            label="A",
            max_marks=D(10),
            questions=[
                Q("1", D(2)),
                Q("2", D(8), children=[Q("2a", D(3)), Q("2b", D(5))]),
            ],
        ),
        S(
            label="B",
            max_marks=D(20),
            required_answers=2,
            questions=[Q("3", D(10)), Q("4", D(10)), Q("5", D(10))],
        ),
    ]


def messages(problems: list) -> str:  # type: ignore[type-arg]
    return " | ".join(f"{p.path}: {p.message}" for p in problems)


def test_valid_paper() -> None:
    assert structure_errors(paper(), STEP) == []
    assert readiness_problems(paper(), D(30)) == []


def test_expected_section_max_uses_largest_n() -> None:
    s = S("C", D(15), required_answers=2, questions=[Q("6", D(5)), Q("7", D(10)), Q("8", D(4))])
    assert expected_section_max(s) == D(15)


def test_sub_questions_must_add_up() -> None:
    p = paper()
    p[0].questions[1].children[1].max_marks = D(4)  # 3 + 4 != 8
    assert "sub-questions add up to 7, but the question is worth 8" in messages(
        structure_errors(p, STEP)
    )


@pytest.mark.parametrize(
    ("value", "fragment"),
    [
        (D(0), "between 0.01"),
        (D(-1), "between 0.01"),
        (D("10000"), "between 0.01"),
        (D("1.234"), "two decimal places"),
        (D("1.25"), "multiple of 0.5"),
    ],
)
def test_mark_values(value: D, fragment: str) -> None:
    p = paper()
    p[0].questions[0].max_marks = value
    assert fragment in messages(structure_errors(p, STEP))


def test_quarter_marks_allowed_with_quarter_step() -> None:
    p = [S("A", D("1.25"), questions=[Q("1", D("1.25"))])]
    assert structure_errors(p, D("0.25")) == []


def test_duplicates_are_case_insensitive() -> None:
    p = paper()
    p[1].label = "a"
    p[1].questions[0].number = "2A"
    text = messages(structure_errors(p, STEP))
    assert "Duplicate section label 'a'" in text
    assert "Duplicate question number '2A'" in text


def test_depth_limit() -> None:
    deep = Q(
        "9", D(1), children=[Q("9a", D(1), children=[Q("9ai", D(1), children=[Q("9aiX", D(1))])])]
    )
    p = [S("A", D(1), questions=[deep])]
    assert "nested at most 3 levels" in messages(structure_errors(p, STEP))


@pytest.mark.parametrize("n", [0, 4])
def test_required_answers_range(n: int) -> None:
    p = paper()
    p[1].required_answers = n
    assert "Answer any N" in messages(structure_errors(p, STEP))


def test_bad_labels_numbers_and_choice_rule() -> None:
    p = paper()
    p[0].label = " "
    p[0].questions[0].number = "x" * 21
    p[1].choice_rule = "random"
    text = messages(structure_errors(p, STEP))
    assert "Section label must be 1-20" in text
    assert "Question number must be 1-20" in text
    assert "best_n or first_n" in text


def test_readiness_section_and_total_mismatch() -> None:
    p = paper()
    p[0].max_marks = D(12)
    text = messages(readiness_problems(p, D(30)))
    assert "Section A is worth 12, but all its questions add up to 10" in text
    assert "Sections add up to 32, but the exam total is 30" in text


def test_readiness_choice_section_message() -> None:
    p = paper()
    p[1].max_marks = D(30)
    text = messages(readiness_problems(p, D(40)))
    assert "the 2 highest-valued questions add up to 20" in text


def test_readiness_empty() -> None:
    assert "Add at least one section" in messages(readiness_problems([], D(10)))
    text = messages(readiness_problems([S("A", D(10))], D(10)))
    assert "Section A has no questions" in text


def test_saving_incomplete_paper_is_allowed() -> None:
    """Invariants hold, so the draft can be saved; it just is not ready to publish."""
    p = [S("A", D(50), questions=[Q("1", D(10))])]
    assert structure_errors(p, STEP) == []
    assert readiness_problems(p, D(100)) != []

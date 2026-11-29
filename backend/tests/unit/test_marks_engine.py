"""Authoritative totals: sub-question roll-up, choice rules, caps."""

from __future__ import annotations

import uuid
from decimal import Decimal as D

import pytest

from app.marks.engine import MarkValue, QuestionDef, SectionDef, compute_totals


def q(max_marks: str, *children: QuestionDef, optional: bool = False) -> QuestionDef:
    return QuestionDef(uuid.uuid4(), D(max_marks), optional, tuple(children))


def paper() -> tuple[list[SectionDef], dict[str, QuestionDef]]:
    q1 = q("2")
    q2a, q2b = q("3"), q("5")
    q2 = q("8", q2a, q2b)
    q3, q4, q5 = q("10"), q("10"), q("10")
    sections = [
        SectionDef(uuid.uuid4(), "A", D(10), (q1, q2)),
        SectionDef(uuid.uuid4(), "B", D(20), (q3, q4, q5), required_answers=2),
    ]
    return sections, {"1": q1, "2": q2, "2a": q2a, "2b": q2b, "3": q3, "4": q4, "5": q5}


def mv(value: str | None, not_attempted: bool = False) -> MarkValue:
    return MarkValue(D(value) if value is not None else None, not_attempted)


def test_roll_up_and_best_n() -> None:
    sections, qs = paper()
    marks = {
        qs["1"].id: mv("1.5"),
        qs["2a"].id: mv("3"),
        qs["2b"].id: mv("4"),
        qs["3"].id: mv("6"),
        qs["4"].id: mv("9"),
        qs["5"].id: mv("7.5"),
    }
    t = compute_totals(sections, marks, D(30))
    assert [s.total for s in t.sections] == [D("8.50"), D("16.50")]
    assert t.sections[1].counted_question_ids == [qs["4"].id, qs["5"].id]
    assert t.overall == D("25.00")
    assert t.unmarked_question_ids == []


def test_first_n_uses_paper_order_of_attempted() -> None:
    sections, qs = paper()
    b = sections[1]
    sections[1] = SectionDef(b.id, b.label, b.max_marks, b.questions, 2, "first_n")
    marks = {qs["3"].id: mv("2"), qs["4"].id: mv(None, True), qs["5"].id: mv("10")}
    t = compute_totals(sections, marks, D(30))
    assert t.sections[1].counted_question_ids == [qs["3"].id, qs["5"].id]
    assert t.sections[1].total == D("12.00")


def test_unmarked_leaves_reported_outside_choice_sections() -> None:
    sections, qs = paper()
    t = compute_totals(sections, {qs["2a"].id: mv(None, True)}, D(30))
    assert set(t.unmarked_question_ids) == {qs["1"].id, qs["2b"].id}
    assert t.overall == D("0.00")


def test_optional_questions_not_reported() -> None:
    opt = q("5", optional=True)
    section = SectionDef(uuid.uuid4(), "A", D(5), (opt,))
    assert compute_totals([section], {}, D(5)).unmarked_question_ids == []


@pytest.mark.parametrize(("awarded", "expected"), [("12", "10.00"), ("9.5", "9.50")])
def test_caps(awarded: str, expected: str) -> None:
    # A misconfigured paper can never produce more than the section or exam maximum.
    leaf = q("12")
    section = SectionDef(uuid.uuid4(), "A", D(10), (leaf,))
    t = compute_totals([section], {leaf.id: mv(awarded)}, D(10))
    assert t.sections[0].total == D(expected)
    assert t.overall <= D(10)


def test_decimal_exactness() -> None:
    leaves = [q("0.5") for _ in range(3)]
    section = SectionDef(uuid.uuid4(), "A", D("1.5"), tuple(leaves))
    t = compute_totals([section], {x.id: mv("0.5") for x in leaves}, D("1.5"))
    assert t.overall == D("1.50")

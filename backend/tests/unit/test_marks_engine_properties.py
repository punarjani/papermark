"""Property-based tests of the authoritative marks engine (docs/05 Phase 6, Hypothesis)."""

from __future__ import annotations

import uuid
from decimal import Decimal

from hypothesis import given, settings
from hypothesis import strategies as st

from app.marks.engine import (
    MarkValue,
    QuestionDef,
    SectionDef,
    compute_totals,
    leaves,
    submission_problems,
)

STEP = Decimal("0.5")


def halves(max_marks: Decimal) -> st.SearchStrategy[Decimal]:
    return st.integers(0, int(max_marks / STEP)).map(lambda n: Decimal(n) * STEP)


@st.composite
def questions(draw: st.DrawFn, depth: int = 0) -> QuestionDef:
    if depth < 1 and draw(st.booleans()):
        children = tuple(draw(st.lists(questions(depth + 1), min_size=1, max_size=3)))
        total = sum((c.max_marks for c in children), Decimal(0))
        return QuestionDef(uuid.uuid4(), total, draw(st.booleans()), children)
    return QuestionDef(uuid.uuid4(), Decimal(draw(st.integers(1, 20))), draw(st.booleans()), ())


@st.composite
def papers(draw: st.DrawFn) -> tuple[list[SectionDef], Decimal]:
    sections = []
    for i in range(draw(st.integers(1, 3))):
        qs = tuple(draw(st.lists(questions(), min_size=1, max_size=5)))
        required = draw(st.one_of(st.none(), st.integers(1, len(qs))))
        raw = sum((q.max_marks for q in qs), Decimal(0))
        cap = Decimal(draw(st.integers(1, int(raw) + 5)))
        sections.append(
            SectionDef(
                uuid.uuid4(),
                chr(65 + i),
                cap,
                qs,
                required_answers=required,
                choice_rule=draw(st.sampled_from(["best_n", "first_n"])),
            )
        )
    exam_max = Decimal(draw(st.integers(1, int(sum(s.max_marks for s in sections)) + 5)))
    return sections, exam_max


@st.composite
def marked(draw: st.DrawFn) -> tuple[list[SectionDef], Decimal, dict[uuid.UUID, MarkValue]]:
    sections, exam_max = draw(papers())
    marks: dict[uuid.UUID, MarkValue] = {}
    for s in sections:
        for q in s.questions:
            for leaf in leaves(q):
                kind = draw(st.sampled_from(["mark", "na", "none"]))
                if kind == "mark":
                    marks[leaf.id] = MarkValue(draw(halves(leaf.max_marks)))
                elif kind == "na":
                    marks[leaf.id] = MarkValue(None, True)
    return sections, exam_max, marks


def q_score(q: QuestionDef, marks: dict[uuid.UUID, MarkValue]) -> Decimal:
    return sum(
        ((m.awarded or Decimal(0)) for leaf in leaves(q) if (m := marks.get(leaf.id))),
        Decimal(0),
    )


@settings(max_examples=300, deadline=None)
@given(marked())
def test_totals_respect_caps_and_sum(
    data: tuple[list[SectionDef], Decimal, dict[uuid.UUID, MarkValue]],
) -> None:
    sections, exam_max, marks = data
    t = compute_totals(sections, marks, exam_max)
    assert len(t.sections) == len(sections)
    for s, st_ in zip(sections, t.sections, strict=True):
        assert Decimal(0) <= st_.total <= s.max_marks
        counted = [q for q in s.questions if q.id in st_.counted_question_ids]
        raw = sum((q_score(q, marks) for q in counted), Decimal(0))
        assert st_.total == min(raw, s.max_marks)
        if s.required_answers is not None:
            assert len(counted) <= s.required_answers
            # best_n: no uncounted attempted question scores more than a counted one
            if s.choice_rule == "best_n" and counted:
                worst = min(q_score(q, marks) for q in counted)
                for q in s.questions:
                    if q not in counted and any(
                        (m := marks.get(leaf.id)) and m.awarded is not None for leaf in leaves(q)
                    ):
                        assert q_score(q, marks) <= worst
    assert t.overall == min(sum((s.total for s in t.sections), Decimal(0)), exam_max)
    assert t.overall <= exam_max


@settings(max_examples=200, deadline=None)
@given(marked(), st.data())
def test_raising_a_mark_never_lowers_the_total(
    data: tuple[list[SectionDef], Decimal, dict[uuid.UUID, MarkValue]], extra: st.DataObject
) -> None:
    sections, exam_max, marks = data
    # Under "first N", newly attempting an earlier question can legitimately displace a later,
    # higher-scoring one (paper order decides); that case is covered separately below.
    all_leaves = [
        leaf
        for s in sections
        for q in s.questions
        for leaf in leaves(q)
        if s.choice_rule == "best_n"
        or s.required_answers is None
        or any((m := marks.get(x.id)) and m.awarded is not None for x in leaves(q))
    ]
    if not all_leaves:
        return
    leaf = extra.draw(st.sampled_from(all_leaves))
    current = marks.get(leaf.id)
    base = current.awarded if current and current.awarded is not None else Decimal(0)
    higher = extra.draw(halves(leaf.max_marks).filter(lambda v: v >= base))
    before = compute_totals(sections, marks, exam_max).overall
    after = compute_totals(sections, {**marks, leaf.id: MarkValue(higher)}, exam_max).overall
    assert after >= before


@settings(max_examples=300, deadline=None)
@given(marked())
def test_submission_problems_match_the_rules(
    data: tuple[list[SectionDef], Decimal, dict[uuid.UUID, MarkValue]],
) -> None:
    sections, _, marks = data
    problems = {p.question_id for p in submission_problems(sections, marks, {})}

    def decided(leaf: QuestionDef) -> bool:
        m = marks.get(leaf.id)
        return m is not None and (m.awarded is not None or m.not_attempted)

    expected: set[uuid.UUID] = set()
    for s in sections:
        for q in s.questions:
            ls = leaves(q)
            if s.required_answers is None:
                if not q.is_optional:
                    expected |= {leaf.id for leaf in ls if not decided(leaf)}
            elif any((m := marks.get(leaf.id)) and m.awarded is not None for leaf in ls):
                expected |= {leaf.id for leaf in ls if not decided(leaf)}
    assert problems == expected


@settings(max_examples=100, deadline=None)
@given(papers())
def test_fully_decided_valuation_has_no_problems(data: tuple[list[SectionDef], Decimal]) -> None:
    sections, _ = data
    marks = {
        leaf.id: MarkValue(None, True) for s in sections for q in s.questions for leaf in leaves(q)
    }
    assert submission_problems(sections, marks, {}) == []


def test_first_n_counts_paper_order_even_if_lower() -> None:
    q1, q2 = QuestionDef(uuid.uuid4(), Decimal(5)), QuestionDef(uuid.uuid4(), Decimal(5))
    sec = SectionDef(
        uuid.uuid4(), "A", Decimal(5), (q1, q2), required_answers=1, choice_rule="first_n"
    )
    only_second = {q2.id: MarkValue(Decimal(4))}
    both = {**only_second, q1.id: MarkValue(Decimal(0))}
    assert compute_totals([sec], only_second, Decimal(5)).overall == Decimal("4.00")
    assert compute_totals([sec], both, Decimal(5)).overall == Decimal("0.00")

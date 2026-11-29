"""Report arithmetic and export formats."""

from __future__ import annotations

import io
from decimal import Decimal as D

from openpyxl import load_workbook

from app.reports import analytics as an

Q = [an.QuestionCol("q1", "1", D(4)), an.QuestionCol("q2", "2a", D("3"))]
S = [an.SectionCol("s1", "A", D(10))]


def rows() -> list[an.StudentRow]:
    return [
        an.StudentRow(
            "SYN-002",
            '=HYPERLINK("x")',
            "approved",
            D("6.5"),
            {"s1": D("6.5")},
            {"q1": D(4), "q2": D("2.5")},
            set(),
            "Synthetic Teacher",
        ),
        an.StudentRow(
            "SYN-001",
            "Student One",
            "pending_review",
            D(1),
            {"s1": D(1)},
            {"q1": D(1), "q2": None},
            {"q2"},
        ),
    ]


def test_marks_table_order_na_and_formula_safety() -> None:
    header, body = an.marks_table(Q, S, rows())
    assert header == [
        "Register number",
        "Student name",
        "Status",
        "Evaluator",
        "Q1 (/4)",
        "Q2a (/3)",
        "Section A (/10)",
        "Total",
    ]
    assert body[0][:3] == ["SYN-001", "Student One", "pending_review"]
    assert body[0][4:] == [1.0, "NA", 1.0, 1.0]
    csv = an.to_csv(header, body).decode("utf-8-sig")
    assert "'=HYPERLINK" in csv  # spreadsheet formula injection neutralized
    wb = load_workbook(io.BytesIO(an.to_xlsx("Synthetic exam", header, body)))
    ws = wb["Marks"]
    assert ws["A1"].value == "Synthetic exam" and ws["A2"].value == "Register number"
    assert ws["B4"].value == '\'=HYPERLINK("x")' and ws["H4"].value == 6.5


def test_question_stats_and_distribution() -> None:
    s = an.question_stats(Q[0], [D(4), D(0), D(2), None], na=1)
    assert (s.answered, s.unmarked, s.not_attempted) == (3, 1, 1)
    assert s.mean == D("2.00") and s.median == D(2) and s.mean_percent == D("50.00")
    assert s.full_marks == 1 and s.zero_marks == 1
    assert s.distribution == [1, 0, 1, 0, 1]
    empty = an.question_stats(Q[0], [], na=0)
    assert empty.mean is None and empty.distribution == [0] * 5


def test_summary_and_total_distribution() -> None:
    totals = [D(10), D(5), D("9.5"), D(0)]
    s = an.summarize(totals, D(5))
    assert s.count == 4 and s.mean == D("6.13") and s.median == D("7.25")
    assert (s.highest, s.lowest, s.pass_count, s.pass_rate) == (D(10), D(0), 3, D("75.00"))
    assert an.summarize(totals, None).pass_rate is None
    assert an.summarize([], D(5)).count == 0
    assert an.total_distribution(totals, D(10)) == [1, 0, 0, 0, 0, 1, 0, 0, 0, 2]

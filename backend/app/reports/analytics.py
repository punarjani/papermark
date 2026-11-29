"""Pure report arithmetic (docs/05 Phase 9). Inputs are plain rows; outputs are plain data.
Decimals throughout, so reports match the stored totals exactly."""

from __future__ import annotations

import csv
import io
import statistics
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

TWO = Decimal("0.01")


def q2(value: Decimal) -> Decimal:
    return value.quantize(TWO, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class QuestionCol:
    id: str
    number: str
    max_marks: Decimal


@dataclass(frozen=True)
class SectionCol:
    id: str
    label: str
    max_marks: Decimal


@dataclass
class StudentRow:
    register_number: str
    student_name: str | None
    status: str
    total: Decimal
    sections: dict[str, Decimal] = field(default_factory=dict)  # section id → total
    marks: dict[str, Decimal | None] = field(default_factory=dict)  # leaf id → awarded
    not_attempted: set[str] = field(default_factory=set)
    teacher: str | None = None


def marks_table(
    questions: list[QuestionCol], sections: list[SectionCol], rows: list[StudentRow]
) -> tuple[list[str], list[list[Any]]]:
    header = ["Register number", "Student name", "Status", "Evaluator"]
    header += [f"Q{q.number} (/{_fmt(q.max_marks)})" for q in questions]
    header += [f"Section {s.label} (/{_fmt(s.max_marks)})" for s in sections]
    header += ["Total"]
    body: list[list[Any]] = []
    for r in sorted(rows, key=lambda r: r.register_number):
        line: list[Any] = [r.register_number, r.student_name or "", r.status, r.teacher or ""]
        for q in questions:
            if q.id in r.not_attempted:
                line.append("NA")
            else:
                v = r.marks.get(q.id)
                line.append("" if v is None else float(v))
        line += [float(r.sections.get(s.id, Decimal(0))) for s in sections]
        line.append(float(r.total))
        body.append(line)
    return header, body


def _fmt(d: Decimal) -> str:
    return f"{d:.2f}".rstrip("0").rstrip(".")


def _safe_cell(value: Any) -> Any:
    """Neutralize spreadsheet formula injection in text cells (OWASP CSV injection)."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def to_csv(header: list[str], body: list[list[Any]]) -> bytes:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(header)
    for line in body:
        w.writerow([_safe_cell(v) for v in line])
    return ("﻿" + out.getvalue()).encode("utf-8")  # BOM: Excel opens UTF-8 correctly


def to_xlsx(title: str, header: list[str], body: list[list[Any]]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Marks"
    ws.append([title])
    ws["A1"].font = Font(bold=True, size=12)
    ws.append(header)
    for cell in ws[2]:
        cell.font = Font(bold=True)
    for line in body:
        ws.append([_safe_cell(v) for v in line])
    ws.freeze_panes = "B3"
    from openpyxl.utils import get_column_letter

    for i, col in enumerate(ws.columns, start=1):
        letter = get_column_letter(i)
        ws.column_dimensions[letter].width = max(
            10, min(40, max(len(str(c.value or "")) for c in col) + 2)
        )
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@dataclass(frozen=True)
class QuestionStats:
    question_id: str
    number: str
    max_marks: Decimal
    answered: int
    not_attempted: int
    unmarked: int
    mean: Decimal | None
    median: Decimal | None
    stdev: Decimal | None
    mean_percent: Decimal | None
    full_marks: int
    zero_marks: int
    distribution: list[int]  # counts per bucket of max/5 (0-20 %, …, 80-100 %)


def question_stats(q: QuestionCol, values: list[Decimal | None], na: int) -> QuestionStats:
    given = [v for v in values if v is not None]
    buckets = [0, 0, 0, 0, 0]
    for v in given:
        frac = v / q.max_marks if q.max_marks else Decimal(0)
        buckets[min(4, int(frac * 5))] += 1
    mean = q2(Decimal(statistics.fmean(given))) if given else None
    return QuestionStats(
        question_id=q.id,
        number=q.number,
        max_marks=q.max_marks,
        answered=len(given),
        not_attempted=na,
        unmarked=len(values) - len(given),
        mean=mean,
        median=q2(Decimal(statistics.median(given))) if given else None,
        stdev=q2(Decimal(statistics.pstdev(given))) if len(given) > 1 else None,
        mean_percent=q2(mean / q.max_marks * 100) if mean is not None and q.max_marks else None,
        full_marks=sum(1 for v in given if v == q.max_marks),
        zero_marks=sum(1 for v in given if v == 0),
        distribution=buckets,
    )


def total_distribution(totals: list[Decimal], max_marks: Decimal, bins: int = 10) -> list[int]:
    counts = [0] * bins
    for t in totals:
        frac = t / max_marks if max_marks else Decimal(0)
        counts[min(bins - 1, int(frac * bins))] += 1
    return counts


@dataclass(frozen=True)
class Summary:
    count: int
    mean: Decimal | None
    median: Decimal | None
    highest: Decimal | None
    lowest: Decimal | None
    pass_count: int | None
    pass_rate: Decimal | None


def summarize(totals: list[Decimal], pass_marks: Decimal | None) -> Summary:
    if not totals:
        return Summary(0, None, None, None, None, None, None)
    passed = sum(1 for t in totals if pass_marks is not None and t >= pass_marks)
    return Summary(
        count=len(totals),
        mean=q2(Decimal(statistics.fmean(totals))),
        median=q2(Decimal(statistics.median(totals))),
        highest=max(totals),
        lowest=min(totals),
        pass_count=passed if pass_marks is not None else None,
        pass_rate=q2(Decimal(passed) / len(totals) * 100) if pass_marks is not None else None,
    )

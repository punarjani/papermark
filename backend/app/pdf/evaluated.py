"""Evaluated-PDF renderer (docs/01 §5.5; ADR 0007). Pure: bytes in, bytes out.

The original is opened from memory and never written back; the output is a new document:
annotations drawn as vector graphics at their normalized positions, plus a marks summary.

Coordinates: annotations are normalized to the UNROTATED page (x, y in [0, 1] from the
top-left; sizes as fractions of the unrotated width). PyMuPDF drawing methods also use the
unrotated page space, so a point is `(x * W, y * H)` with W, H the unrotated crop box size.
Stamps and text are built in display space (as the viewer shows them, upright) and mapped back
with the page's derotation matrix, so they look the same as in the browser on rotated pages.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import pymupdf

SUMMARY_PAGE = (595.0, 842.0)  # A4 portrait, points
MARGIN = 48.0


@dataclass(frozen=True)
class AnnotationIn:
    page_number: int
    type: str
    data: dict[str, Any]
    z_index: int = 0


@dataclass(frozen=True)
class QuestionLine:
    number: str
    awarded: str  # "4", "NA" or "—"
    max_marks: str
    note: str = ""  # e.g. "corrected", "not counted"


@dataclass(frozen=True)
class SectionLine:
    label: str
    total: str
    max_marks: str


@dataclass(frozen=True)
class Summary:
    register_number: str
    exam_title: str
    exam_code: str
    evaluator: str
    status: str  # e.g. "Final (approved)" / "Provisional (under review)"
    overall: str
    max_marks: str
    generated_at: datetime
    version: int
    sections: list[SectionLine] = field(default_factory=list)
    questions: list[QuestionLine] = field(default_factory=list)


def _rgb(hex_color: str) -> tuple[float, float, float]:
    n = int(hex_color.lstrip("#"), 16)
    return ((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255


def _unrotated_size(page: pymupdf.Page) -> tuple[float, float]:
    box = page.cropbox
    return float(box.width), float(box.height)


def _pt(page: pymupdf.Page, x: float, y: float) -> pymupdf.Point:
    w, h = _unrotated_size(page)
    return pymupdf.Point(x * w, y * h)


def _draw_stroke(page: pymupdf.Page, data: dict[str, Any]) -> None:
    w, _ = _unrotated_size(page)
    points = [_pt(page, float(px), float(py)) for px, py in data["points"]]
    if len(points) == 1:
        points.append(points[0] + (0.01, 0))
    shape = page.new_shape()
    shape.draw_polyline(points)
    shape.finish(
        color=_rgb(data["color"]),
        width=max(0.3, float(data["width"]) * w),
        stroke_opacity=float(data.get("opacity", 1.0)),
        closePath=False,
        lineCap=1,
        lineJoin=1,
    )
    shape.commit()


def _draw_stamp(page: pymupdf.Page, kind: str, data: dict[str, Any]) -> None:
    w, _ = _unrotated_size(page)
    c = _pt(page, float(data["x"]), float(data["y"])) * page.rotation_matrix  # display space
    s = float(data["size"]) * w / 2
    if kind == "tick":
        paths = [[(c.x - s, c.y), (c.x - s / 3, c.y + s * 0.7), (c.x + s, c.y - s * 0.8)]]
    else:
        paths = [
            [(c.x - s, c.y - s), (c.x + s, c.y + s)],
            [(c.x + s, c.y - s), (c.x - s, c.y + s)],
        ]
    shape = page.new_shape()
    for path in paths:
        shape.draw_polyline([pymupdf.Point(px, py) * page.derotation_matrix for px, py in path])
    shape.finish(
        color=_rgb(data["color"]), width=max(1.5, s / 4), closePath=False, lineCap=1, lineJoin=1
    )
    shape.commit()


def _draw_text(page: pymupdf.Page, data: dict[str, Any]) -> None:
    w, _ = _unrotated_size(page)
    origin = _pt(page, float(data["x"]), float(data["y"])) * page.rotation_matrix
    font = max(5.0, float(data["font_size"]) * w)
    width = max(20.0, float(data["w"]) * w)
    display = page.rect
    box = pymupdf.Rect(origin.x, origin.y, min(display.x1, origin.x + width), display.y1)
    if box.is_empty:
        return
    page.insert_textbox(
        box * page.derotation_matrix,
        str(data["text"]),
        fontsize=font,
        fontname="helv",
        color=_rgb(data["color"]),
        rotate=page.rotation,
    )


def _draw_mark_label(page: pymupdf.Page, data: dict[str, Any]) -> None:
    w, _ = _unrotated_size(page)
    origin = _pt(page, float(data["x"]), float(data["y"])) * page.rotation_matrix
    box = pymupdf.Rect(origin.x, origin.y, origin.x + 0.2 * w, origin.y + 0.05 * w)
    page.insert_textbox(
        box * page.derotation_matrix,
        str(data["value"]),
        fontsize=max(8.0, 0.025 * w),
        fontname="hebo",
        color=(0.83, 0.18, 0.18),
        rotate=page.rotation,
    )


def _summary_pages(doc: pymupdf.Document, s: Summary) -> None:
    width, height = SUMMARY_PAGE
    lines: list[tuple[str, float, bool]] = [  # text, font size, bold
        ("Evaluation summary", 18, True),
        (f"{s.exam_title} ({s.exam_code})", 11, False),
        (f"Register number: {s.register_number}", 11, False),
        (f"Evaluated by: {s.evaluator}", 11, False),
        (f"Status: {s.status}", 11, False),
        (
            f"Generated: {s.generated_at.strftime('%Y-%m-%d %H:%M UTC')} · version {s.version}",
            9,
            False,
        ),
        ("", 8, False),
        (f"Total: {s.overall} / {s.max_marks}", 16, True),
        ("", 8, False),
    ]
    if s.sections:
        lines.append(("Sections", 12, True))
        lines += [(f"Section {x.label}: {x.total} / {x.max_marks}", 11, False) for x in s.sections]
        lines.append(("", 8, False))
    lines.append(("Questions", 12, True))
    for q in s.questions:
        note = f"   ({q.note})" if q.note else ""
        lines.append((f"Q{q.number}: {q.awarded} / {q.max_marks}{note}", 10, False))

    page = doc.new_page(width=width, height=height)
    y = MARGIN
    for text, size, bold in lines:
        if y + size * 1.5 > height - MARGIN:
            page = doc.new_page(width=width, height=height)
            y = MARGIN
        if text:
            page.insert_text(
                (MARGIN, y + size), text, fontsize=size, fontname="hebo" if bold else "helv"
            )
        y += size * 1.6


def render_evaluated_pdf(
    original: bytes, annotations: list[AnnotationIn], summary: Summary
) -> bytes:
    """Return a NEW PDF: the original pages with annotations, then the marks summary."""
    with pymupdf.open(stream=original, filetype="pdf") as doc:
        if doc.needs_pass:
            raise ValueError("encrypted PDF")
        for a in sorted(annotations, key=lambda a: (a.page_number, a.z_index)):
            if not 1 <= a.page_number <= doc.page_count:
                continue
            page = doc[a.page_number - 1]
            if a.type in ("pen", "pencil", "highlighter"):
                _draw_stroke(page, a.data)
            elif a.type in ("tick", "cross"):
                _draw_stamp(page, a.type, a.data)
            elif a.type == "text":
                _draw_text(page, a.data)
            elif a.type == "mark_label":
                _draw_mark_label(page, a.data)
        _summary_pages(doc, summary)
        meta = dict(doc.metadata or {})
        meta.update(
            {
                "title": f"Evaluated script {summary.register_number}",
                "producer": "PaperMark",
                "subject": summary.exam_title,
            }
        )
        doc.set_metadata(meta)
        out: bytes = doc.tobytes(garbage=3, deflate=True)
        return out

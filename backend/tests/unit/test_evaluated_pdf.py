"""Evaluated-PDF renderer: new document, original unchanged, annotations where the viewer shows
them (pixel sampling at every rotation), summary page. docs/05 Phase 7."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

import pymupdf
import pytest

from app.pdf.evaluated import AnnotationIn, QuestionLine, SectionLine, Summary, render_evaluated_pdf
from tests.support.pdfs import make_pdf

RED = "#ff0000"
BLUE = "#0000ff"


def summary(**kw: object) -> Summary:
    base: dict[str, object] = {
        "register_number": "SYN-2026-007",
        "exam_title": "Synthetic Physics",
        "exam_code": "PHY-SYN",
        "evaluator": "Synthetic Teacher",
        "status": "Provisional (under review)",
        "overall": "7.5",
        "max_marks": "10",
        "generated_at": datetime(2026, 11, 29, tzinfo=UTC),
        "version": 1,
        "sections": [SectionLine("A", "7.5", "10")],
        "questions": [QuestionLine("1", "4", "4"), QuestionLine("2a", "NA", "3", "corrected")],
    }
    base.update(kw)
    return Summary(**base)  # type: ignore[arg-type]


def display_point(x: float, y: float, rotation: int, w: float, h: float) -> tuple[float, float]:
    """Same mapping as the browser (frontend geometry.ts toDisplay); w, h = displayed size."""
    if rotation == 90:
        return (1 - y) * w, x * h
    if rotation == 180:
        return (1 - x) * w, (1 - y) * h
    if rotation == 270:
        return y * w, (1 - x) * h
    return x * w, y * h


def colour_near(
    page: pymupdf.Page, px: float, py: float, rgb: tuple[int, int, int], r: int = 4
) -> bool:
    pix = page.get_pixmap()
    for dx in range(-r, r + 1):
        for dy in range(-r, r + 1):
            x, y = int(px) + dx, int(py) + dy
            if 0 <= x < pix.width and 0 <= y < pix.height:
                c = pix.pixel(x, y)[:3]
                if all(abs(c[i] - rgb[i]) < 60 for i in range(3)):
                    return True
    return False


def test_output_is_new_and_original_untouched() -> None:
    original = make_pdf(2)
    before = hashlib.sha256(original).hexdigest()
    out = render_evaluated_pdf(
        original,
        [AnnotationIn(1, "tick", {"x": 0.5, "y": 0.5, "size": 0.05, "color": RED})],
        summary(),
    )
    assert hashlib.sha256(original).hexdigest() == before
    assert hashlib.sha256(out).hexdigest() != before
    with pymupdf.open(stream=out, filetype="pdf") as doc:
        assert doc.page_count == 3  # two pages + summary
        assert doc.metadata["producer"] == "PaperMark"
        text = doc[2].get_text()
    assert "SYN-2026-007" in text and "Total: 7.5 / 10" in text and "Q2a: NA / 3" in text
    assert "corrected" in text


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_annotations_land_where_the_viewer_draws_them(rotation: int) -> None:
    original = make_pdf(1, size=(600, 800), rotate=rotation)
    stroke = {
        "points": [[0.2, 0.3], [0.22, 0.3], [0.24, 0.3]],
        "width": 0.01,
        "color": RED,
        "opacity": 1.0,
    }
    stamp = {"x": 0.7, "y": 0.6, "size": 0.06, "color": BLUE}
    out = render_evaluated_pdf(
        original,
        [AnnotationIn(1, "pen", stroke), AnnotationIn(1, "cross", stamp)],
        summary(),
    )
    with pymupdf.open(stream=out, filetype="pdf") as doc:
        page = doc[0]
        w, h = page.rect.width, page.rect.height  # displayed (rotated) size
        sx, sy = display_point(0.22, 0.3, rotation, w, h)
        assert colour_near(page, sx, sy, (255, 0, 0)), f"stroke missing at {sx},{sy}"
        cx, cy = display_point(0.7, 0.6, rotation, w, h)
        assert colour_near(page, cx, cy, (0, 0, 255)), f"cross missing at {cx},{cy}"
        # Nothing drawn at the mirrored position (catches a wrong rotation mapping).
        mx, my = display_point(0.78, 0.7, rotation, w, h)
        assert not colour_near(page, mx, my, (255, 0, 0), r=2)


def test_highlighter_is_translucent_and_text_is_searchable() -> None:
    original = make_pdf(1)
    out = render_evaluated_pdf(
        original,
        [
            AnnotationIn(
                1,
                "highlighter",
                {
                    "points": [[0.1, 0.5], [0.4, 0.5]],
                    "width": 0.02,
                    "color": "#facc15",
                    "opacity": 0.35,
                },
            ),
            AnnotationIn(
                1,
                "text",
                {
                    "x": 0.1,
                    "y": 0.6,
                    "w": 0.4,
                    "text": "Show units",
                    "font_size": 0.02,
                    "color": RED,
                },
            ),
            AnnotationIn(
                1,
                "mark_label",
                {
                    "x": 0.8,
                    "y": 0.1,
                    "question_id": "00000000-0000-4000-8000-000000000001",
                    "value": "3/4",
                },
            ),
            AnnotationIn(
                9, "tick", {"x": 0.5, "y": 0.5, "size": 0.05, "color": RED}
            ),  # no page 9: ignored
        ],
        summary(),
    )
    with pymupdf.open(stream=out, filetype="pdf") as doc:
        page = doc[0]
        text = page.get_text()
        assert "Show units" in text and "3/4" in text
        x, y = display_point(0.25, 0.5, 0, page.rect.width, page.rect.height)
        c = page.get_pixmap().pixel(int(x), int(y))[:3]
        assert (
            c != (250, 204, 21) and c[0] > 240 and c[2] < 230
        )  # yellow tint over white, not opaque

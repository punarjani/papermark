"""Map OCR text to question regions (docs/01 §6 step 3).

Question markers ("Q3", "3.", "3)", "3(a)", "3 b)", "Question 3") found at the start of OCR
lines split the script into regions: a question's region runs from its marker to the next
marker, across pages. A leaf without its own marker uses its parent's region. Questions that
cannot be located are reported as unmapped, and the caller falls back to whole pages and flags
`uncertain_mapping`. Pure function; no I/O.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.ai.pipeline.extract import Region, display_bbox_to_unrotated
from app.ai.providers.base import OcrLine

MARKER = re.compile(
    r"^\s*(?:q(?:uestion)?\.?\s*)?(\d{1,3})\s*(?:[.):\-]\s*)?(?:\(?\s*([a-h]|i{1,3}|iv|v|vi{0,3})\s*\))?"
    r"(?=[\s.:)\-]|$)",
    re.IGNORECASE,
)


def normalize_label(label: str) -> str:
    return re.sub(r"[^0-9a-z]", "", label.lower())


@dataclass(frozen=True)
class Marker:
    label: str  # normalized, e.g. "3" or "3a"
    page: int
    y: float  # top, normalized display space
    confidence: float


@dataclass(frozen=True)
class PageLines:
    page: int
    rotation: int
    lines: list[OcrLine]


def find_markers(pages: list[PageLines], known: set[str]) -> list[Marker]:
    """Markers in reading order. Only labels of this exam's questions are accepted."""
    out: list[Marker] = []
    for p in pages:
        for line in sorted(p.lines, key=lambda ln: (ln.bbox[1], ln.bbox[0])):
            if line.bbox[0] > 0.35:  # question numbers sit at the left margin
                continue
            m = MARKER.match(line.text)
            if not m:
                continue
            number, sub = m.group(1), (m.group(2) or "").lower()
            for label in [number + sub, number] if sub else [number]:
                if label in known:
                    out.append(Marker(label, p.page, line.bbox[1], line.confidence))
                    break
    return out


def regions_for(
    pages: list[PageLines], leaves: dict[str, str | None]
) -> tuple[dict[str, list[Region]], dict[str, float]]:
    """`leaves` maps a leaf label to its parent label (None for top-level questions).

    Returns (regions per leaf label, mean OCR confidence of the region's lines). Leaves that
    could not be located are absent from the result.
    """
    known = set(leaves) | {p for p in leaves.values() if p}
    markers = find_markers(pages, known)
    rotation = {p.page: p.rotation for p in pages}
    all_pages = [p.page for p in pages]

    def span(i: int) -> list[Region]:
        start = markers[i]
        end = markers[i + 1] if i + 1 < len(markers) else None
        regions: list[Region] = []
        for page in all_pages:
            if page < start.page or (end and page > end.page):
                continue
            top = start.y if page == start.page else 0.0
            bottom = end.y if end and page == end.page else 1.0
            if bottom - top < 0.01:
                continue
            bbox = display_bbox_to_unrotated(
                (0.0, max(0.0, top - 0.01), 1.0, bottom), rotation[page]
            )
            regions.append(Region(page, bbox))
        return regions

    by_label: dict[str, list[Region]] = {}
    for i, m in enumerate(markers):
        by_label.setdefault(m.label, span(i))
    conf: dict[str, float] = {}
    out: dict[str, list[Region]] = {}
    for leaf, parent in leaves.items():
        regs = by_label.get(leaf) or (by_label.get(parent) if parent else None)
        if regs:
            out[leaf] = regs
            lines = [
                ln.confidence
                for p in pages
                for ln in p.lines
                if any(r.page == p.page for r in regs)
            ]
            conf[leaf] = sum(lines) / len(lines) if lines else 0.0
    return out, conf

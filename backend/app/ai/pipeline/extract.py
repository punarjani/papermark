"""Page rendering and region crops (docs/01 §6 step 1). Images are rendered as displayed
(rotation applied). Regions are stored normalized to the UNROTATED page, like annotations."""

from __future__ import annotations

from dataclasses import dataclass

import pymupdf


@dataclass(frozen=True)
class PageImage:
    page_number: int
    png: bytes
    rotation: int


@dataclass(frozen=True)
class Region:
    page: int
    # Normalized to the unrotated page: x0, y0, x1, y1 in [0, 1].
    bbox: tuple[float, float, float, float]


def display_to_unrotated(x: float, y: float, rotation: int) -> tuple[float, float]:
    """Inverse of the viewer's toDisplay (frontend geometry.ts toNormalized)."""
    if rotation == 90:
        return y, 1 - x
    if rotation == 180:
        return 1 - x, 1 - y
    if rotation == 270:
        return 1 - y, x
    return x, y


def display_bbox_to_unrotated(
    bbox: tuple[float, float, float, float], rotation: int
) -> tuple[float, float, float, float]:
    ax, ay = display_to_unrotated(bbox[0], bbox[1], rotation)
    bx, by = display_to_unrotated(bbox[2], bbox[3], rotation)
    clamp = lambda v: min(1.0, max(0.0, round(v, 5)))  # noqa: E731
    return clamp(min(ax, bx)), clamp(min(ay, by)), clamp(max(ax, bx)), clamp(max(ay, by))


def render_pages(pdf: bytes, dpi: int) -> list[PageImage]:
    out = []
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        for page in doc:
            pix = page.get_pixmap(dpi=dpi)
            out.append(PageImage(page.number + 1, pix.tobytes("png"), page.rotation))
    return out


def crop_regions(pdf: bytes, regions: list[Region], dpi: int) -> list[bytes]:
    """PNG crops of the regions, rendered upright as the teacher sees them."""
    out = []
    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        for r in regions:
            if not 1 <= r.page <= doc.page_count:
                continue
            page = doc[r.page - 1]
            w, h = page.cropbox.width, page.cropbox.height
            unrot = pymupdf.Rect(r.bbox[0] * w, r.bbox[1] * h, r.bbox[2] * w, r.bbox[3] * h)
            clip = (unrot * page.rotation_matrix).normalize()  # clip is in display space
            if clip.is_empty:
                continue
            out.append(page.get_pixmap(dpi=dpi, clip=clip).tobytes("png"))
    return out

"""Server-side PDF validation (docs/06 §5). Runs on the bytes downloaded from quarantine.

Checks, in order: size, magic bytes `%PDF-`, PyMuPDF can parse it, not encrypted, page count
within limits, page geometry readable. Nothing in the file is executed. Rejection reasons are
short, user-facing and never contain file content.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from decimal import Decimal

import pymupdf


class PdfRejected(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class PageInfo:
    number: int
    width_pt: Decimal
    height_pt: Decimal
    rotation: int


@dataclass(frozen=True)
class PdfInfo:
    sha256: str
    size_bytes: int
    pages: list[PageInfo]


def _pt(value: float) -> Decimal:
    return Decimal(str(round(value, 2)))


def inspect_pdf(data: bytes, *, max_bytes: int, max_pages: int) -> PdfInfo:
    if not data:
        raise PdfRejected("The file is empty.")
    if len(data) > max_bytes:
        raise PdfRejected(f"The file is larger than {max_bytes // (1024 * 1024)} MB.")
    if not data.startswith(b"%PDF-"):
        raise PdfRejected("The file is not a PDF.")
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:  # PyMuPDF raises several types for damaged input
        raise PdfRejected("The PDF is damaged and cannot be opened.") from exc
    try:
        if doc.needs_pass or doc.is_encrypted:
            raise PdfRejected("The PDF is password-protected or encrypted.")
        if doc.page_count < 1:
            raise PdfRejected("The PDF has no pages.")
        if doc.page_count > max_pages:
            raise PdfRejected(f"The PDF has {doc.page_count} pages; the limit is {max_pages}.")
        pages: list[PageInfo] = []
        for index in range(doc.page_count):
            try:
                page = doc.load_page(index)
                box = page.cropbox  # unrotated page space, as used for normalized coordinates
                rotation = int(page.rotation) % 360
            except Exception as exc:
                raise PdfRejected(f"Page {index + 1} of the PDF cannot be read.") from exc
            if box.width <= 0 or box.height <= 0:
                raise PdfRejected(f"Page {index + 1} has no size.")
            pages.append(PageInfo(index + 1, _pt(box.width), _pt(box.height), rotation))
    finally:
        doc.close()
    return PdfInfo(sha256=hashlib.sha256(data).hexdigest(), size_bytes=len(data), pages=pages)

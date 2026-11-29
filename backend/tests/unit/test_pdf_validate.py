"""PDF validation (docs/05 Phase 3 tests: disguised non-PDF, oversize, encrypted, corrupt,
zero pages)."""

from __future__ import annotations

import hashlib
from decimal import Decimal

import pytest

from app.pdf.validate import PdfRejected, inspect_pdf
from tests.support.pdfs import (
    CORRUPT_PDF,
    DISGUISED_PNG,
    make_encrypted_pdf,
    make_pdf,
    make_zero_page_pdf,
)

MB = 1024 * 1024


def inspect(data: bytes, max_bytes: int = 40 * MB, max_pages: int = 200):  # type: ignore[no-untyped-def]
    return inspect_pdf(data, max_bytes=max_bytes, max_pages=max_pages)


def test_valid_pdf_geometry_and_hash() -> None:
    data = make_pdf(3, size=(595.28, 841.89))
    info = inspect(data)
    assert info.sha256 == hashlib.sha256(data).hexdigest()
    assert info.size_bytes == len(data)
    assert [p.number for p in info.pages] == [1, 2, 3]
    assert info.pages[0].width_pt == Decimal("595.28")
    assert info.pages[0].height_pt == Decimal("841.89")
    assert info.pages[0].rotation == 0


def test_rotation_recorded_against_unrotated_size() -> None:
    info = inspect(make_pdf(1, size=(595, 842), rotate=90))
    assert info.pages[0].rotation == 90
    assert (info.pages[0].width_pt, info.pages[0].height_pt) == (Decimal(595), Decimal(842))


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (b"", "empty"),
        (DISGUISED_PNG, "not a PDF"),
        (b"Hello, I am a text file renamed to .pdf", "not a PDF"),
        (CORRUPT_PDF, "damaged"),
    ],
)
def test_rejections(data: bytes, reason: str) -> None:
    with pytest.raises(PdfRejected, match=reason):
        inspect(data)


def test_encrypted_rejected() -> None:
    with pytest.raises(PdfRejected, match="password-protected"):
        inspect(make_encrypted_pdf())


def test_zero_pages_rejected() -> None:
    with pytest.raises(PdfRejected, match=r"(no pages|damaged)"):
        inspect(make_zero_page_pdf())


def test_oversize_rejected() -> None:
    data = make_pdf(1)
    with pytest.raises(PdfRejected, match="larger than"):
        inspect(data, max_bytes=len(data) - 1)


def test_page_limit() -> None:
    with pytest.raises(PdfRejected, match="has 5 pages; the limit is 4"):
        inspect(make_pdf(5), max_pages=4)

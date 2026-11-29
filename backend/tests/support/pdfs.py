"""Synthetic PDFs generated at test time (no real answer scripts, nothing committed)."""

from __future__ import annotations

import pymupdf


def make_pdf(
    pages: int = 2,
    *,
    size: tuple[float, float] = (595, 842),
    rotate: int = 0,
    text: str = "Synthetic answer script",
) -> bytes:
    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page(width=size[0], height=size[1])
        page.insert_text((72, 72), f"{text} - page {i + 1}")
        if rotate:
            page.set_rotation(rotate)
    data = doc.tobytes()
    doc.close()
    return bytes(data)


def make_encrypted_pdf() -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Locked synthetic script")
    data = doc.tobytes(
        encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="owner-test", user_pw="user-test"
    )
    doc.close()
    return bytes(data)


def make_zero_page_pdf() -> bytes:
    """Hand-written minimal PDF whose page tree is empty."""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [] /Count 0 >>",
    ]
    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)


CORRUPT_PDF = b"%PDF-1.7\n" + b"\x00\x13garbage-not-a-pdf-body" * 20
DISGUISED_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100

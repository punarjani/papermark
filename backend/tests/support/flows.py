"""Reusable API flows for integration tests (synthetic data only)."""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

from tests.support.pdfs import make_pdf

if TYPE_CHECKING:
    from tests.conftest import ApiEnv

SIMPLE_STRUCTURE: dict[str, Any] = {
    "sections": [
        {
            "label": "A",
            "max_marks": "10",
            "questions": [
                {"number": "1", "max_marks": "4"},
                {
                    "number": "2",
                    "max_marks": "6",
                    "children": [
                        {"number": "2a", "max_marks": "3"},
                        {"number": "2b", "max_marks": "3"},
                    ],
                },
            ],
        }
    ]
}


async def create_exam(api: ApiEnv, h: dict[str, str], *, publish: bool = True) -> str:
    r = await api.client.post(
        "/api/v1/exams",
        headers=h,
        json={
            "code": f"FLOW-{uuid.uuid4().hex[:8]}",
            "title": "Synthetic flow exam",
            "course_code": "CS101",
            "course_name": "Programming",
            "academic_year": "2026-27",
            "total_max_marks": "10",
        },
    )
    assert r.status_code == 201, r.text
    exam_id = str(r.json()["id"])
    r = await api.client.put(f"/api/v1/exams/{exam_id}/structure", headers=h, json=SIMPLE_STRUCTURE)
    assert r.status_code == 200, r.text
    if publish:
        r = await api.client.post(f"/api/v1/exams/{exam_id}:publish", headers=h)
        assert r.status_code == 200, r.text
    return exam_id


async def upload_scripts(
    api: ApiEnv, h: dict[str, str], exam_id: str, registers: list[str]
) -> list[str]:
    """Uploads one synthetic PDF per register number; returns submission ids (all ready)."""
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/submissions/upload-urls",
        headers=h,
        json={
            "files": [
                {
                    "register_number": reg,
                    "file_name": f"{reg}.pdf",
                    "size_bytes": 1000,
                    "student_name": f"Student {reg}",
                }
                for reg in registers
            ]
        },
    )
    assert r.status_code == 200, r.text
    ids = []
    for slot, reg in zip(r.json()["items"], registers, strict=True):
        assert slot["error"] is None, slot
        bucket, path = api.storage.path_from_upload_url(slot["upload_url"])
        api.storage.put(bucket, path, make_pdf(2, text=f"Synthetic script {reg}"))
        f = await api.client.post(
            f"/api/v1/submissions/{slot['submission_id']}:finalize", headers=h
        )
        assert f.json()["status"] == "ready", f.text
        ids.append(str(slot["submission_id"]))
    return ids

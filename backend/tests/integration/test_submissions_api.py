"""Phase 3: submissions, upload/finalize validation and private storage."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.storage.client import ANSWER_SCRIPTS, UnconfiguredStorage
from tests.conftest import ApiEnv, requires_db
from tests.support.pdfs import (
    CORRUPT_PDF,
    DISGUISED_PNG,
    make_encrypted_pdf,
    make_pdf,
    make_zero_page_pdf,
)

pytestmark = [pytest.mark.db, requires_db]


@pytest.fixture
async def admin_h(api: ApiEnv) -> dict[str, str]:
    return api.headers(await api.user("admin"))


async def new_exam(api: ApiEnv, h: dict[str, str]) -> str:
    r = await api.client.post(
        "/api/v1/exams",
        headers=h,
        json={
            "code": f"SUB-{uuid.uuid4().hex[:8]}",
            "title": "Synthetic exam",
            "course_code": "CS101",
            "course_name": "Programming",
            "academic_year": "2026-27",
            "total_max_marks": "10",
        },
    )
    assert r.status_code == 201, r.text
    return str(r.json()["id"])


def item(reg: str, data: bytes | None = None, **overrides: Any) -> dict[str, Any]:
    body = {
        "register_number": reg,
        "student_name": f"Student {reg}",
        "file_name": f"{reg}.pdf",
        "size_bytes": len(data) if data is not None else 1000,
    }
    body.update(overrides)
    return body


async def upload(
    api: ApiEnv, h: dict[str, str], exam_id: str, files: list[tuple[str, bytes]]
) -> list[dict[str, Any]]:
    """Request slots, 'PUT' each file into fake storage, finalize. Returns final details."""
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/submissions/upload-urls",
        headers=h,
        json={"files": [item(reg, data) for reg, data in files]},
    )
    assert r.status_code == 200, r.text
    results = []
    for slot, (_, data) in zip(r.json()["items"], files, strict=True):
        assert slot["error"] is None, slot
        bucket, path = api.storage.path_from_upload_url(slot["upload_url"])
        api.storage.put(bucket, path, data)
        f = await api.client.post(
            f"/api/v1/submissions/{slot['submission_id']}:finalize", headers=h
        )
        assert f.status_code == 200, f.text
        results.append(f.json())
    return results


async def test_upload_finalize_ready(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id = await new_exam(api, admin_h)
    pdf = make_pdf(3)
    [sub] = await upload(api, admin_h, exam_id, [("REG001", pdf)])
    assert sub["status"] == "ready"
    assert sub["page_count"] == 3 and sub["file_size_bytes"] == len(pdf)
    assert [p["page_number"] for p in sub["pages"]] == [1, 2, 3]
    assert sub["pages"][0]["width_pt"] == "595.00"
    original = f"originals/{exam_id}/{sub['id']}.pdf"
    assert api.storage.objects[(ANSWER_SCRIPTS, original)] == pdf
    assert not [k for k in api.storage.objects if k[1].startswith(f"quarantine/{sub['id']}")]
    async with api.engine.connect() as conn:
        actions = (
            (
                await conn.execute(
                    text(
                        "select action from public.audit_logs where entity_id = :s "
                        "order by occurred_at"
                    ),
                    {"s": sub["id"]},
                )
            )
            .scalars()
            .all()
        )
    assert actions == ["submission.finalize"]


@pytest.mark.parametrize(
    ("data", "reason"),
    [
        (DISGUISED_PNG, "not a PDF"),
        (CORRUPT_PDF, "damaged"),
        (make_encrypted_pdf(), "password-protected"),
        (make_zero_page_pdf(), "(no pages|damaged)"),
    ],
)
async def test_invalid_files_rejected(
    api: ApiEnv, admin_h: dict[str, str], data: bytes, reason: str
) -> None:
    import re

    exam_id = await new_exam(api, admin_h)
    [sub] = await upload(api, admin_h, exam_id, [("BAD1", data)])
    assert sub["status"] == "rejected"
    assert re.search(reason, sub["rejection_reason"])
    assert not [k for k in api.storage.objects if sub["id"] in k[1]]  # quarantine removed


async def test_actual_size_checked_not_declared(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id = await new_exam(api, admin_h)
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/submissions/upload-urls",
        headers=admin_h,
        json={"files": [item("BIG1", size_bytes=1000)]},
    )
    slot = r.json()["items"][0]
    bucket, path = api.storage.path_from_upload_url(slot["upload_url"])
    api.storage.put(bucket, path, b"%PDF-" + b"0" * (41 * 1024 * 1024))
    f = await api.client.post(
        f"/api/v1/submissions/{slot['submission_id']}:finalize", headers=admin_h
    )
    assert f.json()["status"] == "rejected"
    assert "larger than 40 MB" in f.json()["rejection_reason"]


async def test_finalize_without_upload(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id = await new_exam(api, admin_h)
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/submissions/upload-urls",
        headers=admin_h,
        json={"files": [item("NOFILE")]},
    )
    sid = r.json()["items"][0]["submission_id"]
    f = await api.client.post(f"/api/v1/submissions/{sid}:finalize", headers=admin_h)
    assert f.json()["status"] == "rejected"
    assert "not uploaded" in f.json()["rejection_reason"]
    again = await api.client.post(f"/api/v1/submissions/{sid}:finalize", headers=admin_h)
    assert again.status_code == 409


async def test_slot_errors_are_per_item(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id = await new_exam(api, admin_h)
    await upload(api, admin_h, exam_id, [("DONE1", make_pdf(1))])
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/submissions/upload-urls",
        headers=admin_h,
        json={
            "files": [
                item("OK1"),
                item("ok1"),
                item("DONE1"),
                item("BIGFILE", size_bytes=41 * 1024 * 1024),
                item("DOCX1", file_name="answers.docx"),
            ]
        },
    )
    assert r.status_code == 200
    errors = [s["error"] for s in r.json()["items"]]
    assert errors[0] is None
    assert "more than once" in errors[1]
    assert "already exists" in errors[2]
    assert "larger than 40 MB" in errors[3]
    assert "Only PDF" in errors[4]
    assert r.json()["max_file_bytes"] == 40 * 1024 * 1024


@pytest.mark.parametrize(
    "bad",
    [
        {"files": []},
        {"files": [item("has space")]},
        {"files": [item("../etc")]},
        {"files": [item("R1", size_bytes=0)]},
        {"files": [item(f"R{i}") for i in range(101)]},
    ],
)
async def test_upload_request_validation(
    api: ApiEnv, admin_h: dict[str, str], bad: dict[str, Any]
) -> None:
    exam_id = await new_exam(api, admin_h)
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/submissions/upload-urls", headers=admin_h, json=bad
    )
    assert r.status_code == 422


async def test_rejected_script_can_be_uploaded_again(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id = await new_exam(api, admin_h)
    [bad] = await upload(api, admin_h, exam_id, [("RETRY1", CORRUPT_PDF)])
    assert bad["status"] == "rejected"
    [good] = await upload(api, admin_h, exam_id, [("RETRY1", make_pdf(2))])
    assert good["id"] == bad["id"] and good["status"] == "ready"
    assert good["rejection_reason"] is None


async def test_no_uploads_to_archived_exam(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id = await new_exam(api, admin_h)
    await api.client.post(f"/api/v1/exams/{exam_id}:archive", headers=admin_h)
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/submissions/upload-urls",
        headers=admin_h,
        json={"files": [item("A1")]},
    )
    assert r.status_code == 409


async def test_list_counts_search_and_duplicates(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id = await new_exam(api, admin_h)
    same = make_pdf(1, text="identical")
    subs = await upload(
        api,
        admin_h,
        exam_id,
        [
            ("A100", same),
            ("A101", same),
            ("B200", make_pdf(1)),
            ("C300", CORRUPT_PDF),
        ],
    )
    r = await api.client.get(
        f"/api/v1/exams/{exam_id}/submissions?sort=register_number", headers=admin_h
    )
    body = r.json()
    assert body["total"] == 4
    assert body["counts"] == {"ready": 3, "rejected": 1}
    by_reg = {s["register_number"]: s for s in body["items"]}
    assert by_reg["A100"]["duplicate_of"] == [subs[1]["id"]]
    assert by_reg["B200"]["duplicate_of"] == []
    r = await api.client.get(
        f"/api/v1/exams/{exam_id}/submissions?q=a10&status=ready", headers=admin_h
    )
    assert [s["register_number"] for s in r.json()["items"]] == ["A100", "A101"]


async def test_file_url_is_short_lived_and_audited(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id = await new_exam(api, admin_h)
    [sub] = await upload(api, admin_h, exam_id, [("URL1", make_pdf(1))])
    r = await api.client.get(f"/api/v1/submissions/{sub['id']}/file-url", headers=admin_h)
    assert r.status_code == 200
    assert r.json()["expires_in"] == 300
    assert r.json()["url"].endswith(f"originals/{exam_id}/{sub['id']}.pdf?expires=300")
    async with api.engine.connect() as conn:
        n = (
            await conn.execute(
                text(
                    "select count(*) from public.audit_logs where entity_id = :s "
                    "and action = 'submission.download_url'"
                ),
                {"s": sub["id"]},
            )
        ).scalar()
    assert n == 1


async def test_edit_and_delete(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id = await new_exam(api, admin_h)
    a, b = await upload(api, admin_h, exam_id, [("E1", make_pdf(1)), ("E2", make_pdf(1))])
    r = await api.client.patch(
        f"/api/v1/submissions/{a['id']}", headers=admin_h, json={"register_number": "e2"}
    )
    assert r.status_code == 409
    r = await api.client.patch(
        f"/api/v1/submissions/{a['id']}",
        headers=admin_h,
        json={"register_number": "E1X", "student_name": "Renamed"},
    )
    assert r.status_code == 200 and r.json()["register_number"] == "E1X"
    r = await api.client.delete(f"/api/v1/submissions/{b['id']}", headers=admin_h)
    assert r.status_code == 204
    assert (
        await api.client.get(f"/api/v1/submissions/{b['id']}", headers=admin_h)
    ).status_code == 404
    # The validated original is retained in storage (retention policy).
    assert (ANSWER_SCRIPTS, f"originals/{exam_id}/{b['id']}.pdf") in api.storage.objects


async def test_original_reference_is_immutable_in_db(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id = await new_exam(api, admin_h)
    [sub] = await upload(api, admin_h, exam_id, [("IMM1", make_pdf(1))])
    async with api.engine.connect() as conn:
        for assignment in (
            "original_path = 'originals/x.pdf'",
            "original_sha256 = repeat('0', 64)",
            "page_count = 99",
            f"exam_id = '{await new_exam(api, admin_h)}'",
        ):
            with pytest.raises(DBAPIError, match="cannot"):
                await conn.execute(
                    text(f"update public.submissions set {assignment} where id = :s"),  # noqa: S608
                    {"s": sub["id"]},
                )
            await conn.rollback()


async def test_ready_requires_file_reference_in_db(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id = await new_exam(api, admin_h)
    async with api.engine.connect() as conn:
        with pytest.raises(DBAPIError, match="submissions_ready_has_file"):
            await conn.execute(
                text(
                    "insert into public.submissions (exam_id, register_number, status, source) "
                    "values (:e, 'X1', 'ready', 'manual_upload')"
                ),
                {"e": exam_id},
            )


async def test_finalize_resumes_after_partial_failure(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id = await new_exam(api, admin_h)
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/submissions/upload-urls",
        headers=admin_h,
        json={"files": [item("RES1")]},
    )
    slot = r.json()["items"][0]
    bucket, path = api.storage.path_from_upload_url(slot["upload_url"])
    pdf = make_pdf(2)
    api.storage.put(bucket, path, pdf)
    api.storage.fail_move = True
    f = await api.client.post(
        f"/api/v1/submissions/{slot['submission_id']}:finalize", headers=admin_h
    )
    assert f.status_code == 502
    api.storage.fail_move = False
    # Simulate: the move happened, but the database update was lost.
    api.storage.objects[(bucket, f"originals/{exam_id}/{slot['submission_id']}.pdf")] = (
        api.storage.objects.pop((bucket, path))
    )
    f = await api.client.post(
        f"/api/v1/submissions/{slot['submission_id']}:finalize", headers=admin_h
    )
    assert f.status_code == 200 and f.json()["status"] == "ready"


async def test_storage_not_configured(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id = await new_exam(api, admin_h)
    api.app.state.storage = UnconfiguredStorage()
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/submissions/upload-urls",
        headers=admin_h,
        json={"files": [item("NC1")]},
    )
    assert r.status_code == 503 and r.json()["error"]["code"] == "NOT_CONFIGURED"


async def test_teacher_has_no_submission_access(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id = await new_exam(api, admin_h)
    [sub] = await upload(api, admin_h, exam_id, [("T1", make_pdf(1))])
    th = api.headers(await api.user("teacher"))
    for path in (f"/api/v1/submissions/{sub['id']}", f"/api/v1/submissions/{sub['id']}/file-url"):
        assert (await api.client.get(path, headers=th)).status_code == 404  # not assigned
    for method, path in [
        ("POST", f"/api/v1/exams/{exam_id}/submissions/upload-urls"),
        ("GET", f"/api/v1/exams/{exam_id}/submissions"),
        ("POST", f"/api/v1/submissions/{sub['id']}:finalize"),
        ("PATCH", f"/api/v1/submissions/{sub['id']}"),
        ("DELETE", f"/api/v1/submissions/{sub['id']}"),
    ]:
        r = await api.client.request(method, path, headers=th, json={"files": [item("X")]})
        assert r.status_code == 403, (method, path)
    assert not [c for c in api.storage.calls if c[0] == "sign_download"]


async def test_buckets_are_private(api: ApiEnv) -> None:
    async with api.engine.connect() as conn:
        rows = (
            await conn.execute(
                text("select id, public, allowed_mime_types from storage.buckets order by id")
            )
        ).all()
    assert [(r[0], r[1]) for r in rows] == [
        ("answer-scripts", False),
        ("evaluated-scripts", False),
        ("scheme-documents", False),
    ]
    assert all(r[2] == ["application/pdf"] for r in rows)


# ------------------------------------------------------------------------ scheme documents


async def _leaf_question(api: ApiEnv, h: dict[str, str], exam_id: str) -> str:
    body = {
        "sections": [
            {"label": "A", "max_marks": "10", "questions": [{"number": "1", "max_marks": "10"}]}
        ]
    }
    r = await api.client.put(f"/api/v1/exams/{exam_id}/structure", headers=h, json=body)
    return str(r.json()["sections"][0]["questions"][0]["id"])


async def test_scheme_document_flow(api: ApiEnv, admin_h: dict[str, str]) -> None:
    from app.storage.client import SCHEME_DOCUMENTS

    exam_id = await new_exam(api, admin_h)
    qid = await _leaf_question(api, admin_h, exam_id)
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/scheme-documents/upload-url",
        headers=admin_h,
        json={"file_name": "key.pdf", "size_bytes": 1000},
    )
    assert r.status_code == 200, r.text
    slot = r.json()
    assert slot["document_path"].startswith(f"{exam_id}/")
    url = f"/api/v1/exams/{exam_id}/questions/{qid}/marking-schemes"

    # Not uploaded yet -> rejected
    r = await api.client.post(url, headers=admin_h, json={"document_path": slot["document_path"]})
    assert r.status_code == 422 and "not uploaded" in r.text

    api.storage.put(SCHEME_DOCUMENTS, slot["document_path"], make_pdf(2))
    r = await api.client.post(url, headers=admin_h, json={"document_path": slot["document_path"]})
    assert r.status_code == 201, r.text
    scheme = r.json()
    assert scheme["document_path"] == slot["document_path"]

    r = await api.client.get(
        f"/api/v1/exams/{exam_id}/marking-schemes/{scheme['id']}/document-url", headers=admin_h
    )
    assert r.status_code == 200 and r.json()["expires_in"] == 300


async def test_scheme_document_must_be_valid_and_own_exam(
    api: ApiEnv, admin_h: dict[str, str]
) -> None:
    from app.storage.client import SCHEME_DOCUMENTS

    exam_id = await new_exam(api, admin_h)
    other_exam = await new_exam(api, admin_h)
    qid = await _leaf_question(api, admin_h, exam_id)
    url = f"/api/v1/exams/{exam_id}/questions/{qid}/marking-schemes"
    foreign = f"{other_exam}/{uuid.uuid4().hex}.pdf"
    api.storage.put(SCHEME_DOCUMENTS, foreign, make_pdf(1))
    r = await api.client.post(url, headers=admin_h, json={"document_path": foreign})
    assert r.status_code == 422 and "Unknown scheme document" in r.text
    r = await api.client.post(url, headers=admin_h, json={"document_path": "../../etc/passwd"})
    assert r.status_code == 422

    bad = f"{exam_id}/{uuid.uuid4().hex}.pdf"
    api.storage.put(SCHEME_DOCUMENTS, bad, DISGUISED_PNG)
    r = await api.client.post(url, headers=admin_h, json={"document_path": bad})
    assert r.status_code == 422 and "not a PDF" in r.text
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/scheme-documents/upload-url",
        headers=admin_h,
        json={"file_name": "key.docx", "size_bytes": 10},
    )
    assert r.status_code == 422

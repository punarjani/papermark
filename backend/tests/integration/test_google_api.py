"""Phase 10: Google Classroom / Forms with a mocked Google (synthetic data only).

Covers OAuth state + PKCE, encrypted refresh tokens, revoke, browsing, linking, and imports
that go through the normal upload validation and are idempotent."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import text

from app.core.crypto import generate_key
from app.db.session import Database, build_sessionmaker
from app.integrations import google as g
from app.jobs.runner import JobRunner
from app.services import google as svc
from tests.conftest import ApiEnv, requires_db
from tests.support.fake_google import FakeGoogle, consent_params
from tests.support.flows import create_exam
from tests.support.pdfs import make_pdf

pytestmark = [pytest.mark.db, requires_db]


@pytest.fixture
async def admin(api: ApiEnv) -> Any:
    return await api.user("admin")


@pytest.fixture
def google(api: ApiEnv) -> Iterator[FakeGoogle]:
    fake = FakeGoogle()
    svc.transport_override = fake.transport()
    original = api.app.state.settings
    api.app.state.settings = original.model_copy(
        update={
            "google_client_id": "synthetic-client.apps.googleusercontent.com",
            "google_client_secret": SecretStr("synthetic-secret"),
            "google_redirect_uri": "https://api.example.test/api/v1/integrations/google/oauth/callback",
            "google_post_connect_url": "https://app.example.test/admin/integrations",
            "token_encryption_key": SecretStr(generate_key()),
        }
    )
    yield fake
    svc.transport_override = None
    api.app.state.settings = original


@pytest.fixture(autouse=True)
async def empty_queue(api: ApiEnv) -> None:
    async with api.engine.begin() as conn:
        await conn.execute(
            text(
                "update public.jobs set status = 'cancelled' where status in ('queued', 'running')"
            )
        )


def runner(api: ApiEnv) -> JobRunner:
    return JobRunner(Database(build_sessionmaker(api.engine)), api.storage, api.app.state.settings)


async def connect(api: ApiEnv, h: dict[str, str], fake: FakeGoogle, provider: str) -> str:
    r = await api.client.post(
        "/api/v1/integrations/google/oauth/start", headers=h, json={"provider": provider}
    )
    assert r.status_code == 200, r.text
    params = consent_params(r.json()["url"])
    fake.last_scope = params["scope"]
    r = await api.client.get(
        "/api/v1/integrations/google/oauth/callback",
        params={"state": params["state"], "code": "good-code"},
    )
    assert r.status_code == 303
    assert r.headers["location"] == "https://app.example.test/admin/integrations?google=connected"
    assert fake.seen_verifier and g.challenge(fake.seen_verifier) == params["code_challenge"]
    items = (await api.client.get("/api/v1/integrations/google", headers=h)).json()
    return str(next(i["id"] for i in items if i["provider"] == provider))


async def test_oauth_state_pkce_and_encrypted_token(
    api: ApiEnv, admin: Any, google: FakeGoogle
) -> None:
    h = api.headers(admin)
    iid = await connect(api, h, google, "google_classroom")
    listing = (await api.client.get("/api/v1/integrations/google", headers=h)).json()
    assert listing[0]["google_account_email"] == google.email and listing[0]["status"] == "active"
    assert "refresh_token" not in str(listing) and google.refresh_token not in str(listing)

    async with api.engine.connect() as conn:
        blob = (
            await conn.execute(
                text(
                    "select refresh_token_encrypted from public.google_integrations where id = :i"
                ),
                {"i": iid},
            )
        ).scalar()
        assert blob is not None
        assert google.refresh_token.encode() not in bytes(blob)
        n_states = (
            await conn.execute(text("select count(*) from public.google_oauth_states"))
        ).scalar()
    assert n_states == 0  # consumed

    # Replaying the same state, an unknown state, or a denied consent never connects.
    r = await api.client.post(
        "/api/v1/integrations/google/oauth/start", headers=h, json={"provider": "google_forms"}
    )
    state = consent_params(r.json()["url"])["state"]
    r = await api.client.get(
        "/api/v1/integrations/google/oauth/callback",
        params={"state": state, "error": "access_denied"},
    )
    assert r.headers["location"].endswith("google=denied")
    r = await api.client.get(
        "/api/v1/integrations/google/oauth/callback", params={"state": state, "code": "good-code"}
    )
    assert r.headers["location"].endswith("google=expired")
    r = await api.client.get(
        "/api/v1/integrations/google/oauth/callback",
        params={"state": "x" * 43, "code": "good-code"},
    )
    assert r.headers["location"].endswith("google=expired")

    # Missing scopes are refused.
    r = await api.client.post(
        "/api/v1/integrations/google/oauth/start", headers=h, json={"provider": "google_forms"}
    )
    params = consent_params(r.json()["url"])
    google.last_scope = "openid email"
    r = await api.client.get(
        "/api/v1/integrations/google/oauth/callback",
        params={"state": params["state"], "code": "good-code"},
    )
    assert r.headers["location"].endswith("google=scopes")

    # The user role cannot read the encrypted column at all.
    async with api.engine.connect() as conn:
        await conn.begin()
        await conn.execute(
            text("select set_config('request.jwt.claims', :c, true)"),
            {"c": f'{{"sub": "{admin.id}"}}'},
        )
        await conn.execute(text("set local role authenticated"))
        with pytest.raises(Exception, match="permission denied"):
            await conn.execute(
                text("select refresh_token_encrypted from public.google_integrations")
            )

    # Teachers have no access.
    th = api.headers(await api.user("teacher"))
    assert (await api.client.get("/api/v1/integrations/google", headers=th)).status_code == 403
    assert (
        await api.client.post(
            "/api/v1/integrations/google/oauth/start", headers=th, json={"provider": "google_forms"}
        )
    ).status_code == 403

    # Disconnect revokes at Google and discards the token.
    r = await api.client.delete(f"/api/v1/integrations/google/{iid}", headers=h)
    assert r.status_code == 204 and google.revoked == [google.refresh_token]
    listing = (await api.client.get("/api/v1/integrations/google", headers=h)).json()
    assert next(i for i in listing if i["id"] == iid)["status"] == "revoked"
    assert (
        await api.client.get(f"/api/v1/integrations/google/{iid}/classroom/courses", headers=h)
    ).status_code == 409


async def test_classroom_import_is_validated_and_idempotent(
    api: ApiEnv, admin: Any, google: FakeGoogle
) -> None:
    h = api.headers(admin)
    exam_id = await create_exam(api, h)
    iid = await connect(api, h, google, "google_classroom")
    courses = (
        await api.client.get(f"/api/v1/integrations/google/{iid}/classroom/courses", headers=h)
    ).json()
    assert courses == [{"id": "c1", "name": "Synthetic Physics", "section": "A"}]
    work = (
        await api.client.get(
            f"/api/v1/integrations/google/{iid}/classroom/courses/c1/coursework", headers=h
        )
    ).json()
    assert work[0]["id"] == "w1"

    tag = uuid.uuid4().hex[:4].upper()
    google.files = {
        "f1": ("script1.pdf", "application/pdf", make_pdf(2)),
        "f2": ("script2.pdf", "application/pdf", b"%PDF-1.4 not really a pdf"),
        "f3": ("photo.jpg", "image/jpeg", b"\xff\xd8"),
        "f4": ("script4.pdf", "application/pdf", make_pdf(1)),
    }
    google.profiles = {
        f"u{i}": {
            "emailAddress": f"G{tag}{i}@school.example",
            "name": {"fullName": f"Synthetic Student {i}"},
        }
        for i in (1, 2, 3, 4)
    }
    google.submissions = [
        {
            "id": f"s{i}",
            "userId": f"u{i}",
            "state": "TURNED_IN",
            "assignmentSubmission": {
                "attachments": [{"driveFile": {"id": f"f{i}", "title": google.files[f"f{i}"][0]}}]
            },
        }
        for i in (1, 2, 3, 4)
    ] + [
        {
            "id": "s5",
            "userId": "u9",
            "state": "TURNED_IN",
            "assignmentSubmission": {"attachments": []},
        }
    ]

    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/external-sources",
        headers=h,
        json={"integration_id": iid, "course_id": "c1", "coursework_id": "missing"},
    )
    assert r.status_code == 422
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/external-sources",
        headers=h,
        json={"integration_id": iid, "course_id": "c1", "coursework_id": "w1"},
    )
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    assert r.json()["title"] == "Midterm answer scripts"

    r = await api.client.post(f"/api/v1/exams/{exam_id}/external-sources/{sid}:import", headers=h)
    assert r.status_code == 202 and r.json()["queued"] is True
    assert await runner(api).run_until_idle() == 1
    src = (await api.client.get(f"/api/v1/exams/{exam_id}/external-sources", headers=h)).json()[0]
    res = src["last_result"]
    assert (res["found"], res["imported"], res["rejected"], res["unmapped"]) == (5, 2, 2, 1)

    listing = (await api.client.get(f"/api/v1/exams/{exam_id}/submissions", headers=h)).json()
    by_reg = {s["register_number"]: s for s in listing["items"]}
    assert by_reg[f"G{tag}1"]["status"] == "ready" and by_reg[f"G{tag}1"]["page_count"] == 2
    assert by_reg[f"G{tag}1"]["source"] == "google_classroom"
    assert (
        by_reg[f"G{tag}2"]["status"] == "rejected"
    )  # disguised non-PDF rejected by the normal validation
    assert by_reg[f"G{tag}3"]["status"] == "rejected"  # not a PDF in Drive

    # Re-running imports nothing new.
    await api.client.post(f"/api/v1/exams/{exam_id}/external-sources/{sid}:import", headers=h)
    await runner(api).run_until_idle()
    res = (await api.client.get(f"/api/v1/exams/{exam_id}/external-sources", headers=h)).json()[0][
        "last_result"
    ]
    assert res["imported"] == 0 and res["existing"] == 4
    async with api.engine.connect() as conn:
        n = (
            await conn.execute(
                text("select count(*) from public.submissions where exam_id = :e"), {"e": exam_id}
            )
        ).scalar()
    assert n == 4


async def test_forms_import_with_register_question(
    api: ApiEnv, admin: Any, google: FakeGoogle
) -> None:
    h = api.headers(admin)
    exam_id = await create_exam(api, h)
    iid = await connect(api, h, google, "google_forms")
    google.form = {
        "formId": "form1",
        "info": {"title": "Synthetic midterm upload"},
        "items": [
            {
                "title": "Register number",
                "questionItem": {"question": {"questionId": "q-reg", "textQuestion": {}}},
            },
            {
                "title": "Answer script",
                "questionItem": {"question": {"questionId": "q-file", "fileUploadQuestion": {}}},
            },
        ],
    }
    tag = uuid.uuid4().hex[:4].upper()
    google.files = {"d1": ("a.pdf", "application/pdf", make_pdf(1))}
    google.responses = [
        {
            "responseId": "r1",
            "answers": {
                "q-reg": {"textAnswers": {"answers": [{"value": f" F{tag}1 "}]}},
                "q-file": {"fileUploadAnswers": {"answers": [{"fileId": "d1"}]}},
            },
        },
        {
            "responseId": "r2",
            "answers": {
                "q-reg": {"textAnswers": {"answers": [{"value": "bad register!"}]}},
                "q-file": {"fileUploadAnswers": {"answers": [{"fileId": "d1"}]}},
            },
        },
    ]
    f = (await api.client.get(f"/api/v1/integrations/google/{iid}/forms/form1", headers=h)).json()
    assert [q["kind"] for q in f["questions"]] == ["text", "file"]
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/external-sources",
        headers=h,
        json={
            "integration_id": iid,
            "form_id": "form1",
            "register_number_field": "q-file",
            "file_question_id": "q-file",
        },
    )
    assert r.status_code == 422
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/external-sources",
        headers=h,
        json={
            "integration_id": iid,
            "form_id": "form1",
            "register_number_field": "q-reg",
            "file_question_id": "q-file",
        },
    )
    assert r.status_code == 201, r.text
    await api.client.post(
        f"/api/v1/exams/{exam_id}/external-sources/{r.json()['id']}:import", headers=h
    )
    await runner(api).run_until_idle()
    res = (await api.client.get(f"/api/v1/exams/{exam_id}/external-sources", headers=h)).json()[0][
        "last_result"
    ]
    assert res["imported"] == 1 and res["unmapped"] == 1
    listing = (await api.client.get(f"/api/v1/exams/{exam_id}/submissions", headers=h)).json()
    assert [s["register_number"] for s in listing["items"]] == [f"F{tag}1"]


async def test_revoked_google_access_stops_imports(
    api: ApiEnv, admin: Any, google: FakeGoogle
) -> None:
    h = api.headers(admin)
    exam_id = await create_exam(api, h)
    iid = await connect(api, h, google, "google_classroom")
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/external-sources",
        headers=h,
        json={"integration_id": iid, "course_id": "c1", "coursework_id": "w1"},
    )
    sid = r.json()["id"]
    google.fail_refresh = "invalid_grant"
    await api.client.post(f"/api/v1/exams/{exam_id}/external-sources/{sid}:import", headers=h)
    await runner(api).run_until_idle()
    async with api.engine.connect() as conn:
        job = (
            await conn.execute(
                text(
                    "select status, last_error from public.jobs where type = 'google_import' "
                    "and payload ->> 'source_id' = :s"
                ),
                {"s": sid},
            )
        ).one()
        integ = (
            await conn.execute(
                text("select status from public.google_integrations where id = :i"), {"i": iid}
            )
        ).scalar()
    assert job.status == "failed" and "reconnect" in job.last_error.lower()
    assert integ == "error"

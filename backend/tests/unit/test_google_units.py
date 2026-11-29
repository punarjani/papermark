"""Token encryption, PKCE and Google helpers."""

from __future__ import annotations

import pytest

from app.core.crypto import CipherError, TokenCipher, generate_key
from app.integrations import google as g
from app.jobs.google_import import _register_from
from app.services.google import form_questions
from tests.support.fake_google import consent_params


def test_token_encryption_round_trip_and_binding() -> None:
    c = TokenCipher(generate_key())
    blob = c.encrypt("1//refresh", "google-refresh:a")
    assert b"1//refresh" not in blob and blob.startswith(b"v1")
    assert c.decrypt(blob, "google-refresh:a") == "1//refresh"
    assert c.encrypt("x", "p") != c.encrypt("x", "p")  # fresh nonce every time
    with pytest.raises(CipherError):
        c.decrypt(blob, "google-refresh:b")  # bound to its purpose
    tampered = blob[:-1] + bytes([blob[-1] ^ 1])
    with pytest.raises(CipherError):
        c.decrypt(tampered, "google-refresh:a")
    with pytest.raises(CipherError):
        TokenCipher(generate_key()).decrypt(blob, "google-refresh:a")  # other key
    with pytest.raises(CipherError):
        TokenCipher("c2hvcnQ")  # 5 bytes


def test_pkce_challenge_rfc7636_vector() -> None:
    assert (
        g.challenge("dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk")
        == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    )
    v = g.new_verifier()
    assert 43 <= len(v) <= 128 and g.new_state() != g.new_state()


def test_consent_url_is_least_privilege() -> None:
    p = consent_params(g.auth_url("cid", "https://api.test/cb", "google_forms", "s" * 43, "v" * 60))
    assert p["code_challenge_method"] == "S256" and p["access_type"] == "offline"
    assert p["state"] == "s" * 43 and p["redirect_uri"] == "https://api.test/cb"
    scopes = p["scope"].split()
    assert "https://www.googleapis.com/auth/forms.responses.readonly" in scopes
    assert not any("classroom" in s for s in scopes)
    assert all(s.endswith(".readonly") or s in ("openid", "email") for s in scopes)


def test_form_questions_and_register_mapping() -> None:
    form = {
        "items": [
            {
                "title": "Register number",
                "questionItem": {"question": {"questionId": "r1", "textQuestion": {}}},
            },
            {
                "title": "Answer script",
                "questionItem": {"question": {"questionId": "f1", "fileUploadQuestion": {}}},
            },
            {"title": "Section header"},
        ]
    }
    assert form_questions(form) == [
        {"question_id": "r1", "title": "Register number", "kind": "text"},
        {"question_id": "f1", "title": "Answer script", "kind": "file"},
    ]
    assert _register_from({"mode": "email_local_part"}, "SYN001@school.example") == "SYN001"
    table = {"mode": "table", "entries": {"a@school.example": "REG-7"}}
    assert _register_from(table, "A@School.example") == "REG-7"
    assert _register_from(table, "b@school.example") is None
    assert _register_from({"mode": "email_local_part"}, None) is None

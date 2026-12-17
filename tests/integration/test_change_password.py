import threading
from concurrent.futures import ThreadPoolExecutor

from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pydantic import SecretStr

from backend.app.features.identity import mfa, service
from backend.app.infrastructure.database import utcnow
from tests.support.administration import (
    ADMIN,
    LOGIN_HEADERS,
    PASSWORD,
    application,
    sign_in,
)

CHANGE = "/api/v1/auth/change-password"
NEW = "Synthetic replacement password"
BODY = {"current_password": PASSWORD, "new_password": NEW}


def login(client, password):
    return client.post(
        "/api/v1/auth/login",
        headers=LOGIN_HEADERS,
        json={"email": ADMIN, "password": password},
    )


def test_change_rotates_current_session_and_invalidates_others(store):
    with (
        TestClient(application(store)) as client,
        TestClient(application(store)) as other,
    ):
        before = sign_in(client).json()
        sign_in(other)
        assert (
            client.post(
                CHANGE, headers={"X-CSRF-Token": "wrong"}, json=BODY
            ).status_code
            == 403
        )
        for invalid in (
            {"new_password": PASSWORD},
            {"new_password": "short"},
            {"new_password": "x" * 257},
            {"account_id": before["account"]["id"]},
        ):
            assert client.post(CHANGE, json=BODY | invalid).status_code == 422
        assert (
            client.post(CHANGE, json=BODY | {"current_password": "wrong"}).status_code
            == 403
        )
        assert other.get("/api/v1/auth/session").json()["account"] == before["account"]
        changed = client.post(CHANGE, json=BODY)
        assert changed.status_code == 200
        assert changed.json()["csrf_token"] != before["csrf_token"]
        assert client.get("/api/v1/auth/session").json() == changed.json()
        assert other.get("/api/v1/auth/session").status_code == 401
        assert login(other, PASSWORD).status_code == 401
        sign_in(other, password=NEW)
        assert client.post("/api/v1/auth/logout").status_code == 403
        client.headers["X-CSRF-Token"] = changed.json()["csrf_token"]
        assert client.post("/api/v1/auth/logout").status_code == 204


def test_change_requires_factor_and_invalidates_challenge(store):
    with (
        TestClient(application(store)) as client,
        TestClient(application(store)) as other,
    ):
        key = SecretStr(Fernet.generate_key().decode())
        for browser in (client, other):
            browser.app.state.settings.provider_encryption_keys = key
        sign_in(client)
        seed = client.post(
            "/api/v1/auth/mfa/setup", json={"password": PASSWORD}
        ).json()["secret"]
        code = mfa.totp(seed).generate(int(utcnow().timestamp())).decode()
        recovery = client.post("/api/v1/auth/mfa/confirm", json={"code": code}).json()[
            "recovery_codes"
        ]
        challenge = login(other, PASSWORD).json()["challenge"]
        assert client.post(CHANGE, json=BODY).status_code == 403
        assert client.post(CHANGE, json=BODY | {"code": recovery[0]}).status_code == 200
        verify = "/api/v1/auth/mfa/verify"
        assert (
            other.post(
                verify,
                headers=LOGIN_HEADERS,
                json={"challenge": challenge, "code": recovery[1]},
            ).status_code
            == 401
        )
        assert login(other, PASSWORD).status_code == 401
        challenge = login(other, NEW).json()["challenge"]
        assert (
            other.post(
                verify,
                headers=LOGIN_HEADERS,
                json={"challenge": challenge, "code": recovery[0]},
            ).status_code
            == 401
        )
        assert (
            other.post(
                verify,
                headers=LOGIN_HEADERS,
                json={"challenge": challenge, "code": recovery[1]},
            ).status_code
            == 200
        )


def test_login_that_verified_old_password_before_change_cannot_issue_session(
    store, monkeypatch
):
    verified = threading.Event()
    resume = threading.Event()
    original = service.password_matches

    async def pause(password, encoded):
        valid = await original(password, encoded)
        verified.set()
        assert resume.wait(10)
        return valid

    with (
        TestClient(application(store)) as client,
        TestClient(application(store)) as other,
        ThreadPoolExecutor() as pool,
    ):
        sign_in(client)
        monkeypatch.setattr(service, "password_matches", pause)
        attempt = pool.submit(login, other, PASSWORD)
        try:
            assert verified.wait(10)
            assert client.post(CHANGE, json=BODY).status_code == 200
        finally:
            resume.set()
        assert attempt.result().status_code == 401
        assert other.get("/api/v1/auth/session").status_code == 401

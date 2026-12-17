"""Synthetic SMTP configuration. Observe issuance without bypassing the real queue."""

from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.app.features.identity.models import Account
from backend.app.features.identity.service import digest
from backend.app.features.notifications import dashboard_mail
from backend.app.features.projects.invitations_models import Invitation
from backend.app.features.projects.models import Membership
from backend.app.infrastructure.database import utcnow
from tests.support.administration import (
    LOGIN_HEADERS,
    PASSWORD,
    ROOT,
    application,
    create,
    sign_in,
)
from tests.support.providers import enable_crypto, provider

API = f"{ROOT}/invitations"
EMAIL = "invited@example.test"
REGISTER = {"display_name": "Example recipient", "password": PASSWORD}


@pytest.fixture
def issued(monkeypatch):
    tokens = []
    queue = dashboard_mail.queue_invitation

    async def observe(db, principal, runtime, invitation, token):
        await queue(db, principal, runtime, invitation, token)
        tokens.append(token)

    monkeypatch.setattr(dashboard_mail, "queue_invitation", observe)
    return tokens


def grant(project, role="viewer"):
    return {"project_id": project["id"], "role": role}


def prepare(client):
    enable_crypto(client.app)
    client.app.state.settings.public_url = "http://127.0.0.1:58080"
    sign_in(client)
    project = create(client, "/projects", name="Fictional studio")
    smtp = provider(client, project["id"])
    return {
        "projects": [grant(project, "template_editor")],
        "email": EMAIL,
        "selection": {
            "provider_revision_id": smtp["latest"]["id"],
            "project_id": project["id"],
            "locale": "en",
        },
    }


def accept(client, token, **values):
    return client.post(
        f"{API}/accept", headers=LOGIN_HEADERS, json={"token": token, **values}
    )


def test_invite_resend_registration_and_replay(store, issued):
    with (
        TestClient(application(store)) as admin,
        TestClient(application(store)) as guest,
    ):
        data = prepare(admin)
        denied = admin.post(API, headers={"X-CSRF-Token": "wrong"}, json=data)
        assert denied.status_code == 403
        assert (
            admin.post(API, json=data | {"projects": data["projects"] * 2}).status_code
            == 422
        )
        assert (
            admin.post(
                API,
                json=data
                | {"selection": data["selection"] | {"project_id": str(uuid4())}},
            ).status_code
            == 422
        )
        item = create(admin, "/invitations", **data)
        old = issued[-1]
        assert item["delivery_status"] == "queued" and item["status"] == "pending"
        assert old not in str(item) and digest(old) not in str(item)
        assert admin.post(API, json=data).status_code == 409
        with Session(store[0]) as db:
            assert db.scalar(select(Account).where(Account.email == EMAIL)) is None
            assert db.get(Invitation, UUID(item["id"])).token_hash == digest(old)
        resend = f"{API}/{item['id']}/resend"
        payload = {"generation": 1, "selection": data["selection"]}
        sent = admin.post(resend, json=payload)
        assert sent.status_code == 200 and sent.json()["generation"] == 2
        assert admin.post(resend, json=payload).status_code == 409
        token = issued[-1]
        assert token != old
        assert accept(guest, old, **REGISTER).status_code == 410
        assert guest.post(f"{API}/inspect", json={"token": token}).status_code == 403
        preview = guest.post(
            f"{API}/inspect", headers=LOGIN_HEADERS, json={"token": token}
        ).json()
        assert preview["email"] == EMAIL and not preview["existing_account"]
        assert accept(admin, token, **REGISTER).status_code == 403
        assert accept(guest, token).status_code == 422
        assert accept(guest, token, **REGISTER).status_code == 200
        assert accept(guest, token, **REGISTER).status_code == 410
        assert guest.get(f"{ROOT}/auth/session").status_code == 401
        sign_in(guest, EMAIL)
        assert guest.get(f"{ROOT}/projects").json()[0]["role"] == "template_editor"
        assert guest.get(API).json() == []
        assert admin.get(API).json()[0]["status"] == "accepted"
        assert admin.post(API, json=data).status_code == 409


def test_existing_account_created_after_invitation(store, issued):
    with (
        TestClient(application(store)) as admin,
        TestClient(application(store)) as guest,
    ):
        data = prepare(admin)
        create(admin, "/invitations", **data)
        token = issued[-1]
        other = create(admin, "/projects", name="Existing access")
        create(
            admin, "/members", email=EMAIL, password=PASSWORD, projects=[grant(other)]
        )
        assert accept(guest, token, **REGISTER).status_code == 409
        sign_in(guest, EMAIL)
        assert accept(guest, token, **REGISTER).status_code == 422
        assert (
            guest.post(
                f"{API}/accept",
                headers=LOGIN_HEADERS | {"X-CSRF-Token": "wrong"},
                json={"token": token},
            ).status_code
            == 403
        )
        assert accept(guest, token).status_code == 200
        assert len(guest.get(f"{ROOT}/projects").json()) == 2


def test_revoked_and_expired_links_and_lost_authority(store, issued):
    with (
        TestClient(application(store)) as admin,
        TestClient(application(store)) as guest,
        TestClient(application(store)) as manager,
    ):
        data = prepare(admin)
        item = create(admin, "/invitations", **data)
        assert (
            admin.post(f"{API}/{item['id']}/revoke", json={"generation": 1}).json()[
                "status"
            ]
            == "revoked"
        )
        assert accept(guest, issued[-1], **REGISTER).status_code == 410
        item = create(admin, "/invitations", **data)
        with Session(store[0]) as db:
            db.execute(
                update(Invitation)
                .where(Invitation.id == UUID(item["id"]))
                .values(expires_at=utcnow() - timedelta(seconds=1))
            )
            db.commit()
        assert accept(guest, issued[-1], **REGISTER).status_code == 410
        assert admin.get(API).json()[0]["status"] == "expired"
        member = create(
            admin,
            "/members",
            email="manager@example.test",
            password=PASSWORD,
            projects=[data["projects"][0] | {"role": "project_admin"}],
        )
        manager.app.state.settings = admin.app.state.settings
        sign_in(manager, member["email"])
        create(manager, "/invitations", **data)
        with Session(store[0]) as db:
            db.execute(
                update(Membership)
                .where(Membership.account_id == UUID(member["account_id"]))
                .values(role="viewer")
            )
            db.commit()
        assert manager.get(API).json() == []
        assert manager.post(API, json=data).status_code == 403
        assert accept(guest, issued[-1], **REGISTER).status_code == 403
        with Session(store[0]) as db:
            assert db.scalar(select(Account).where(Account.email == EMAIL)) is None


@pytest.mark.postgres
def test_two_acceptances_grant_access_once(postgres_store, issued):
    with TestClient(application(postgres_store)) as admin:
        create(admin, "/invitations", **prepare(admin))
        barrier = Barrier(2)

        def submit():
            with TestClient(application(postgres_store)) as guest:
                barrier.wait(timeout=10)
                return accept(guest, issued[-1], **REGISTER).status_code

        with ThreadPoolExecutor(max_workers=2) as pool:
            attempts = [pool.submit(submit) for _ in range(2)]
            assert sorted(result.result(timeout=30) for result in attempts) == [
                200,
                410,
            ]
        assert admin.get(API).json()[0]["status"] == "accepted"

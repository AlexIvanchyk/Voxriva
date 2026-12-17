import asyncio
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.features.notifications.dashboard_mail import builtin, compatible
from backend.app.features.notifications.invitation_worker import consume_invitation
from backend.app.features.notifications.mail_models import InvitationDelivery
from backend.app.features.notifications.models import Notification
from backend.app.features.providers.adapters.smtp import SMTPProvider
from backend.app.shared.provider_contract import ProviderError
from tests.support.administration import PASSWORD, ROOT, application, create, sign_in
from tests.support.providers import enable_crypto, provider

SETTINGS = ROOT + "/email-settings"


def test_scoped_pins_editor_permissions_and_unsaved_draft(store, monkeypatch):
    sent = []
    monkeypatch.setattr(SMTPProvider, "send", lambda self, mail: sent.append(mail))
    app = application(store)
    with TestClient(app) as admin, TestClient(app) as editor:
        enable_crypto(app)
        app.state.settings.public_url = "https://studio.example.test"
        sign_in(admin)
        project = create(admin, "/projects", name="Studio")["id"]
        other = create(admin, "/projects", name="Other")["id"]
        shared = provider(admin)["latest"]["id"]
        local = provider(admin, project)["latest"]["id"]
        foreign = provider(admin, other)["latest"]["id"]
        path = SETTINGS + "?project_id=" + project
        assert admin.put(SETTINGS, json={"test_provider_id": shared}).status_code == 200
        assert admin.put(SETTINGS, json={"generation": 0}).status_code == 409
        assert (
            admin.put(path, json={"invitation_provider_id": foreign}).status_code == 422
        )
        saved = admin.put(path, json={"invitation_provider_id": local}).json()
        assert saved["effective"]["test_provider_id"] == shared
        assert saved["defaults"]["test_provider_id"] is None
        email = "editor@example.test"
        create(
            admin,
            "/members",
            email=email,
            password=PASSWORD,
            projects=[{"project_id": project, "role": "template_editor"}],
        )
        sign_in(editor, email)
        assert editor.put(path, json={"generation": 1}).status_code == 403
        assert editor.get(SETTINGS).status_code == 403
        assert [p["id"] for p in editor.get(path).json()["providers"]] == [shared]
        copy = editor.post(
            SETTINGS + "/customize", json={"project_id": project, "name": "Custom"}
        ).json()
        draft = copy["draft"] | {"subject": "Unsaved"}
        url = ROOT + "/templates/" + copy["id"]
        test = url + "/send-test"
        data = dict(
            project_id=project,
            branch_id=copy["branch_id"],
            draft=draft,
            recipient=email,
            provider_revision_id=shared,
        )
        for override in [
            {"recipient": "else@example.test"},
            {"provider_revision_id": local},
        ]:
            assert editor.post(test, json=data | override).status_code == 403
        assert (
            admin.post(test, json=data | {"provider_revision_id": foreign}).status_code
            == 422
        )
        assert admin.post(test, json=data | {"project_id": other}).status_code == 422
        assert not sent
        assert editor.post(test, json=data).status_code == 200
        assert sent[0].subject == "Unsaved" and "example.invalid" in sent[0].html
        assert editor.get(url).json()["draft"] == copy["draft"]
        with Session(store[0]) as db:
            assert db.scalar(select(Notification)) is None
            assert db.scalar(select(InvitationDelivery)) is None


def test_installation_copy_multi_project_delivery_and_unknown_outcome(
    store, monkeypatch
):
    sent = []

    def uncertain(self, mail):
        sent.append(mail)
        raise ProviderError("send_outcome_unknown")

    monkeypatch.setattr(SMTPProvider, "send", uncertain)
    app = application(store)
    with TestClient(app) as admin:
        enable_crypto(app)
        app.state.settings.public_url = "https://studio.example.test"
        sign_in(admin)
        projects = [
            create(admin, "/projects", name=name)["id"] for name in ("Studio", "Other")
        ]
        local = provider(admin, projects[0])["latest"]["id"]
        shared = provider(admin)["latest"]["id"]
        copy = admin.post(
            SETTINGS + "/customize", json={"name": "Shared", "locale": "en"}
        ).json()
        version = create(
            admin,
            "/templates/" + copy["id"] + "/publish",
            branch_id=copy["branch_id"],
            expected_revision=1,
        )
        pin = dict(locale="en", template_version_id=version["id"])
        assert admin.put(SETTINGS, json=pin).status_code == 200
        options = admin.get(SETTINGS + "?project_id=" + projects[0]).json()
        assert options["templates"][0]["id"] == version["id"]
        selection = dict(project_id=projects[0], provider_revision_id=local, **pin)
        data = dict(
            email="guest@example.test",
            projects=[dict(project_id=p, role="viewer") for p in projects],
            selection=selection,
        )
        assert admin.post(ROOT + "/invitations", json=data).status_code == 422
        selection["provider_revision_id"] = shared
        item = create(admin, "/invitations", **data)
        with Session(store[0]) as db:
            job = db.scalar(
                select(InvitationDelivery).where(
                    InvitationDelivery.invitation_id == UUID(item["id"])
                )
            )
            assert "token=" not in job.encrypted_payload
            identifier = job.id
        for _ in range(2):
            asyncio.run(consume_invitation(store[1], app.state.settings, identifier))
        assert len(sent) == 1
        assert "https://studio.example.test/accept-invitation#token=" in sent[0].html
        assert "Studio" in sent[0].text and "Other" in sent[0].text
        with Session(store[0]) as db:
            job = db.get(InvitationDelivery, identifier)
            assert job.status == "unknown" and job.encrypted_payload is None


def test_only_english_invitation_is_bundled(store):
    with TestClient(application(store)) as admin:
        sign_in(admin)
        original = admin.get(SETTINGS + "/builtin").json()
        assert original["subject"] == "Join Voxriva"
        assert "Accept invitation" in original["html"]
        assert admin.get(SETTINGS + "/builtin?locale=uk").status_code == 422
        assert admin.put(SETTINGS, json={"locale": "uk"}).status_code == 422
        assert (
            admin.post(
                SETTINGS + "/customize", json={"name": "Example", "locale": "uk"}
            ).status_code
            == 422
        )


def test_invitation_button_supports_existing_copies_and_rejects_unsafe_links():
    draft = builtin("en")
    assert compatible(draft)
    link = "https://example.invalid/accept-invitation"
    assert draft.html.count(link) == draft.text.count(link) == 1
    assert 'href="' + link + '" style="' in draft.html
    plain = f'<a href="{link}">Join our team</a>'
    assert compatible(draft.model_copy(update={"html": plain}))
    for invalid in [
        plain + plain,
        plain.replace("href=", "data-href="),
        plain.replace(link, "https://example.org/?next=" + link),
        plain.replace("<a ", '<a onclick="bad()" '),
    ]:
        assert not compatible(draft.model_copy(update={"html": invalid}))

"""Real domain/DB tests plus official SDK client over authenticated HTTP."""

import asyncio
import json
from dataclasses import replace
from datetime import timedelta
from uuid import UUID

import httpx
import httpx2
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import func, select

from backend.app.features.identity.models import Account, AuditEvent
from backend.app.features.identity.schemas import Principal
from backend.app.features.management.authoring_service import Authoring
from backend.app.features.management.models import ManagementCredential
from backend.app.features.management.schemas import AUTHORING_PATH, ChangeSet
from backend.app.features.management.service import issue
from backend.app.features.notifications.models import Notification, NotificationOutbox
from backend.app.features.projects.models import Membership
from backend.app.features.templates.images import synthetic_image
from backend.app.features.templates.rendering import DraftContent
from backend.app.features.templates.schemas import PreviewInput, TemplateInput
from backend.app.features.templates.versions_schemas import LanguageInput
from backend.app.infrastructure.context import ApplicationContext
from backend.app.infrastructure.database import utcnow
from backend.app.infrastructure.errors import ApplicationError
from backend.app.infrastructure.settings import Settings
from backend.mcp_server import AuthoringAPI, create_server, http_app
from tests.support.administration import PASSWORD, ROOT, application, create, sign_in
from tests.support.lifecycle import draft, publish

pytestmark = pytest.mark.integration


def runtime():
    return ApplicationContext(
        asyncio.Semaphore(2),
        Settings(),
        {},
        asyncio.Semaphore(2),
        {},
        asyncio.Semaphore(2),
        {},
    )


@pytest.fixture
def authoring_setup(store):
    with TestClient(application(store)) as client:
        sign_in(client)
        project = create(client, "/projects", name="Fictional Observatory")
        other = create(client, "/projects", name="Fictional Garden")
        template = create(
            client,
            "/templates",
            name="Welcome",
            key="mcp-welcome",
            channel="email",
            project_ids=[project["id"]],
            draft=draft().model_dump(),
        )
        outside = create(
            client,
            "/templates",
            name="Outside",
            key="outside",
            channel="email",
            project_ids=[other["id"]],
        )

        def credential(write=True, projects=None, scopes=None):
            return create(
                client,
                "/management-credentials",
                name="Synthetic MCP",
                project_ids=projects if projects is not None else [project["id"]],
                scopes=scopes
                if scopes is not None
                else (
                    ["templates:read", "templates:write"]
                    if write
                    else ["templates:read"]
                ),
            )

        issued, readonly = credential(), credential(False)
        yield {
            "client": client,
            "project": project,
            "other": other,
            "template": template,
            "outside": outside,
            "issued": issued,
            "readonly": readonly,
            "credential": credential,
            "factory": store[1],
        }


def changes_for(template, revision=1, subject="Updated {{ name }}"):
    return ChangeSet.model_validate(
        {
            "items": [
                {
                    "template_id": template["id"],
                    "branch_id": template["branch_id"],
                    "expected_revision": revision,
                    "draft": draft(subject).model_dump(),
                }
            ]
        }
    )


def test_authoring_management_roles_and_both_promotion_endpoints(authoring_setup):
    s = authoring_setup
    client = s["client"]
    a, b = [s[key]["id"] for key in ("project", "other")]
    stage, outside = [
        create(client, f"/projects/{project}/environments", name=name)["id"]
        for project, name in ((a, "staging"), (b, "production"))
    ]
    shared = create(
        client,
        "/templates",
        name="Shared campaign",
        key="shared-campaign",
        channel="email",
        project_ids=[a, b],
        draft=draft().model_dump(),
    )
    deployment_admin = "mcp-rollout@example.test"
    editor = "mcp-publisher@example.test"
    for email, grants in (
        (deployment_admin, [(a, "project_admin"), (b, "viewer")]),
        (editor, [(a, "template_editor"), (b, "template_editor")]),
    ):
        create(
            client,
            "/members",
            email=email,
            display_name=email,
            password=PASSWORD,
            projects=[
                {"project_id": project, "role": role} for project, role in grants
            ],
        )

    def operation(token, name, **args):
        response = client.post(
            f"{AUTHORING_PATH}/{name}",
            json=args,
            headers={"Authorization": f"Bearer {token}"},
        )
        return response.status_code, response.json().get("result")

    def issue_with(session, projects, *scopes):
        return create(
            session,
            "/management-credentials",
            name="Limited key",
            project_ids=projects,
            scopes=["templates:read", *scopes],
        )["token"]

    with TestClient(client.app) as session:
        sign_in(session, editor)
        for scope in ("templates:deploy", "templates:manage", "templates:global"):
            assert (
                session.post(
                    f"{ROOT}/management-credentials",
                    json={
                        "name": "Denied",
                        "project_ids": [a],
                        "scopes": ["templates:read", scope],
                    },
                ).status_code
                == 403
            )
        publisher = issue_with(session, [a, b], "templates:publish")
        incomplete = issue_with(session, [a], "templates:publish")
        sign_in(session, deployment_admin)
        deployer = issue_with(session, [a], "templates:deploy")

    identity = {"template_id": shared["id"], "confirm": True}
    publish_payload = {"branch_id": shared["branch_id"], "expected_revision": 1}
    assert (
        operation(s["issued"]["token"], "publish", **identity, payload=publish_payload)[
            0
        ]
        == 403
    )
    assert operation(deployer, "publish", **identity, payload=publish_payload)[0] == 403
    assert (
        operation(incomplete, "publish", **identity, payload=publish_payload)[0] == 404
    )
    status, published = operation(
        publisher, "publish", **identity, payload=publish_payload
    )
    assert status == 200 and published["draft_revision"] == 1
    scope_a = {"scope": "environment", "project_id": a, "environment_id": stage}
    scope_b = {"scope": "environment", "project_id": b, "environment_id": outside}
    untouched = {"expected_generation": 0, "expected_effective_version_id": None}
    payload = {**scope_a, **untouched, "version_id": published["id"]}
    assert (
        operation(s["issued"]["token"], "deploy", **identity, payload=payload)[0] == 403
    )
    assert operation(publisher, "deploy", **identity, payload=payload)[0] == 403
    assert (
        operation(
            deployer,
            "deploy",
            **identity,
            payload={**payload, "environment_id": outside},
        )[0]
        == 404
    )
    assert operation(deployer, "deploy", **identity, payload=payload)[0] == 200
    assert (
        operation(
            deployer,
            "set_fallback",
            **identity,
            payload={"locale": "en", "expected_locale": "en"},
        )[0]
        == 403
    )
    for source, target in ((scope_a, scope_b), (scope_b, scope_a)):
        assert (
            operation(
                deployer,
                "promote",
                **identity,
                payload={
                    "source": source,
                    "target": {**target, **untouched},
                    "expected_source_generation": 1,
                },
            )[0]
            == 404
        )
    _, matrix = operation(deployer, "list_deployments", template_id=shared["id"])
    assert {row["project_id"] for row in matrix["rows"]} == {a}
    assert all(row["editable"] for row in matrix["rows"])
    assert operation(deployer, "list_environments", project_id=b)[0] == 404
    _, projects = operation(deployer, "list_projects")
    assert [project["id"] for project in projects] == [a]
    assert (
        operation(
            s["issued"]["token"],
            "bind_projects",
            **identity,
            payload={"project_ids": [a]},
        )[0]
        == 403
    )
    with TestClient(client.app) as session:
        account = sign_in(session, deployment_admin)["account"]
    assert (
        client.patch(
            f"{ROOT}/projects/{a}/members/{account['id']}",
            json={"role": "viewer"},
        ).status_code
        == 200
    )
    assert (
        operation(
            deployer,
            "clear_deployment",
            **identity,
            payload={
                **scope_a,
                "expected_generation": 1,
                "expected_effective_version_id": published["id"],
            },
        )[0]
        == 403
    )


def test_opt_in_global_library_and_reviewed_incomplete_drafts(authoring_setup):
    s = authoring_setup
    client = s["client"]
    global_key = s["credential"](
        projects=[],
        scopes=[
            "templates:read",
            "templates:write",
            "templates:publish",
            "templates:deploy",
            "templates:manage",
            "templates:global",
        ],
    )["token"]
    legacy = s["issued"]["token"]

    def call(token, action, status=200, **args):
        response = client.post(
            f"{AUTHORING_PATH}/{action}",
            json=args,
            headers={"Authorization": f"Bearer {token}"},
        )
        assert response.status_code == status, response.text
        return response.json()

    layout_payload = {
        "name": "Global layout",
        "key": "mcp-global",
        "channel": "email",
        "is_layout": True,
        "draft": {"html": "<header>Header</header><!-- voxriva:body -->"},
    }
    call(legacy, "create_template", 403, payload=layout_payload)
    layout = call(global_key, "create_template", payload=layout_payload)["result"]
    call(legacy, "get_template", 404, template_id=layout["id"])
    assert call(global_key, "list_templates", is_layout=True)["result"]["total"] == 1
    call(
        global_key,
        "bind_projects",
        403,
        template_id=layout["id"],
        confirm=True,
        payload={
            "project_ids": [s["project"]["id"]],
        },
    )
    version = call(
        global_key,
        "publish",
        template_id=layout["id"],
        confirm=True,
        payload={
            "branch_id": layout["branch_id"],
            "expected_revision": 1,
        },
    )["result"]
    call(
        global_key,
        "deploy",
        template_id=layout["id"],
        confirm=True,
        payload={
            "scope": "global",
            "expected_generation": 0,
            "expected_effective_version_id": None,
            "version_id": version["id"],
        },
    )
    assert (
        call(global_key, "list_deployments", template_id=layout["id"])["result"][
            "rows"
        ][0]["scope"]
        == "global"
    )

    scoped = s["credential"](
        scopes=["templates:read", "templates:write", "templates:manage"]
    )["token"]
    a = s["project"]["id"]
    new_layout = call(
        scoped,
        "create_template",
        payload={
            **layout_payload,
            "key": "scoped-layout",
            "project_ids": [a],
        },
    )["result"]
    template = s["template"]
    letter = {"template_id": template["id"]}
    options = call(scoped, "layout_options", **letter)["result"]
    assert [choice["id"] for choice in options["layouts"]] == [new_layout["id"]]
    assert {row["project_id"] for row in options["targets"]} == {a}
    renamed = call(
        scoped,
        "rename_variable",
        **letter,
        payload={
            "draft": template["draft"],
            "old_name": "name",
            "new_name": "visitor",
        },
    )["result"]
    assert "visitor" in renamed["draft"]["subject"]
    raster = synthetic_image().model_dump()
    assert call(scoped, "validate_image", **letter, payload=raster)["result"]["valid"]
    call(
        scoped,
        "validate_image",
        422,
        **letter,
        payload={**raster, "media_type": "image/jpeg"},
    )
    unfinished = changes_for(template, subject="{{ missing }}").model_dump(mode="json")
    plan = call(scoped, "plan_changes", changes=unfinished)
    assert not plan["ok"] and plan["items"][0]["preview"]["errors"]
    unfinished["items"][0]["allow_invalid_preview"] = True
    reviewed = call(scoped, "plan_changes", changes=unfinished)
    assert reviewed["ok"] and reviewed["plan_hash"] != plan["plan_hash"]
    call(
        scoped,
        "apply_changes",
        422,
        changes=unfinished,
        confirmed_plan_hash=plan["plan_hash"],
        confirm=True,
    )
    applied = call(
        scoped,
        "apply_changes",
        changes=unfinished,
        confirmed_plan_hash=reviewed["plan_hash"],
        confirm=True,
    )
    assert (
        applied["items"][0]["draft_revision"] == 2
        and applied["items"][0]["preview"]["errors"]
    )
    call(scoped, "add_language", **letter, payload={"locale": "uk"})
    call(
        scoped,
        "set_primary_language",
        **letter,
        confirm=True,
        payload={"locale": "uk", "expected_locale": "en"},
    )
    call(
        scoped,
        "set_primary_language",
        409,
        **letter,
        confirm=True,
        payload={"locale": "uk", "expected_locale": "en"},
    )
    call(scoped, "delete_template", template_id=new_layout["id"], confirm=True)
    call(scoped, "get_template", 404, template_id=new_layout["id"])


def test_credentials_require_dashboard_csrf_and_never_list_hash_or_token(
    authoring_setup,
):
    s = authoring_setup
    client = s["client"]
    listing = client.get(f"{ROOT}/management-credentials")
    assert listing.status_code == 200
    assert s["issued"]["token"] not in listing.text
    assert "token_hash" not in listing.text
    csrf = client.headers.pop("X-CSRF-Token")
    assert (
        client.delete(
            f"{ROOT}/management-credentials/{s['issued']['credential']['id']}"
        ).status_code
        == 403
    )
    client.headers["X-CSRF-Token"] = csrf
    client.cookies.clear()
    assert (
        client.get(
            f"{ROOT}/management-credentials",
            headers={"Authorization": "Bearer " + s["issued"]["token"]},
        ).status_code
        == 401
    )


def test_scopes_readonly_revocation_expiry_and_no_delivery_key_auth(authoring_setup):
    s = authoring_setup

    async def scenario():
        service = Authoring(s["factory"], runtime())
        token = s["issued"]["token"]
        readonly = s["readonly"]["token"]
        required = Authoring(
            s["factory"], replace(runtime(), settings=Settings(mfa_policy="required"))
        )
        assert (await required.call(token, "list_templates"))["status"] == 401
        inventory = await service.call(token, "list_templates")
        assert [item["id"] for item in inventory["result"]["items"]] == [
            s["template"]["id"]
        ]
        assert (
            await service.call(
                token,
                "get_template",
                template_id=UUID(s["outside"]["id"]),
                branch_id=None,
            )
        )["status"] == 404
        assert (
            await service.call(
                readonly, "plan_changes", changes=changes_for(s["template"])
            )
        )["items"][0]["status"] == 403
        assert (await service.call("vxk_" + "a" * 43, "list_templates"))[
            "status"
        ] == 401
        assert (
            await service.call(
                token,
                "get_template",
                template_id=UUID(s["template"]["id"]),
                branch_id=UUID(s["outside"]["branch_id"]),
            )
        )["status"] == 404
        assert (
            await service.call(
                token,
                "add_language",
                template_id=UUID(s["template"]["id"]),
                payload=LanguageInput(
                    locale="uk",
                    source_branch_id=s["template"]["branch_id"],
                    expected_revision=99,
                ),
            )
        )["status"] == 409
        assert (
            await service.call(
                readonly,
                "preview",
                template_id=UUID(s["template"]["id"]),
                payload=PreviewInput(),
                version_id=None,
            )
        )["ok"]
        async with s["factory"]() as db:
            item = await db.get(
                ManagementCredential, UUID(s["issued"]["credential"]["id"])
            )
            item.expires_at = utcnow() - timedelta(seconds=1)
            await db.commit()
        assert (await service.call(token, "list_templates"))["status"] == 401

    asyncio.run(scenario())
    identifier = s["readonly"]["credential"]["id"]
    assert (
        s["client"].delete(f"{ROOT}/management-credentials/{identifier}").status_code
        == 204
    )
    assert (
        asyncio.run(
            Authoring(s["factory"], runtime()).call(
                s["readonly"]["token"], "list_templates"
            )
        )["status"]
        == 401
    )


def test_batch_planning_is_readonly_explicit_apply_reports_conflicts_and_invalid(
    authoring_setup,
):
    s = authoring_setup

    async def scenario():
        service = Authoring(s["factory"], runtime())
        token = s["issued"]["token"]
        language = await service.call(
            token,
            "add_language",
            template_id=UUID(s["template"]["id"]),
            payload=LanguageInput(
                locale="uk",
                source_branch_id=s["template"]["branch_id"],
                expected_revision=1,
            ),
        )
        assert language["ok"]
        changes = changes_for(s["template"])
        second = changes.items[0].model_copy(
            update={"branch_id": UUID(language["result"]["id"])}
        )
        changes = ChangeSet(items=[changes.items[0], second])
        async with s["factory"]() as db:
            before = await db.scalar(select(func.count()).select_from(AuditEvent))
        planned = await service.call(token, "plan_changes", changes=changes)
        assert planned["ok"] and planned["atomic"] is False
        assert "Updated" in planned["items"][0]["diff"]
        async with s["factory"]() as db:
            assert (
                await db.scalar(select(func.count()).select_from(AuditEvent)) == before
            )
            assert await db.scalar(select(func.count()).select_from(Notification)) == 0
            assert (
                await db.scalar(select(func.count()).select_from(NotificationOutbox))
                == 0
            )
        denied = await service.call(
            token,
            "apply_changes",
            changes=changes,
            confirmed_plan_hash=planned["plan_hash"],
        )
        assert denied["status"] == 422
        assert (
            await service.call(
                token,
                "apply_changes",
                changes=changes,
                confirmed_plan_hash="wrong",
                confirm=True,
            )
        )["status"] == 422
        # An independent editor saves one branch after review, making only that item stale.
        one = ChangeSet(items=[changes.items[0]])
        one_plan = await service.call(token, "plan_changes", changes=one)
        assert (
            await service.call(
                token,
                "apply_changes",
                changes=one,
                confirmed_plan_hash=one_plan["plan_hash"],
                confirm=True,
            )
        )["ok"]
        result = await service.call(
            token,
            "apply_changes",
            changes=changes,
            confirmed_plan_hash=planned["plan_hash"],
            confirm=True,
        )
        assert [item["state"] for item in result["items"]] == ["conflict", "saved"]
        assert result["ok"] is False
        invalid = ChangeSet(
            items=[
                second.model_copy(
                    update={
                        "expected_revision": 2,
                        "draft": DraftContent(subject="{{ missing }}", text="Hi"),
                    }
                )
            ]
        )
        invalid_plan = await service.call(token, "plan_changes", changes=invalid)
        assert not invalid_plan["ok"]
        result = await service.call(
            token,
            "apply_changes",
            changes=invalid,
            confirmed_plan_hash=invalid_plan["plan_hash"],
            confirm=True,
        )
        assert result["items"][0]["state"] == "invalid"

    asyncio.run(scenario())


def test_shared_template_scopes_and_live_role_removal(authoring_setup):
    s = authoring_setup
    client = s["client"]
    shared = create(
        client,
        "/templates",
        name="Shared",
        key="mcp-shared",
        channel="email",
        project_ids=[s["project"]["id"], s["other"]["id"]],
        draft=draft().model_dump(),
    )
    create(
        client,
        "/members",
        email="mcp-editor@example.test",
        display_name="Synthetic Editor",
        password=PASSWORD,
        projects=[
            {"project_id": project["id"], "role": "template_editor"}
            for project in [s["project"], s["other"]]
        ],
    )

    async def scenario():
        service = Authoring(s["factory"], runtime())
        # Even a platform admin's credential cannot edit beyond its project scope.
        result = await service.call(
            s["issued"]["token"], "plan_changes", changes=changes_for(shared)
        )
        assert result["items"][0]["status"] == 404
        visible = await service.call(
            s["issued"]["token"],
            "get_template",
            template_id=UUID(shared["id"]),
            branch_id=None,
        )
        assert (
            len(visible["result"]["projects"]) == 1
            and not visible["result"]["editable"]
        )
        async with s["factory"]() as db:
            account = await db.scalar(
                select(Account).where(Account.email == "mcp-editor@example.test")
            )
            from backend.app.features.management.schemas import CredentialInput

            issued = await issue(
                CredentialInput(
                    name="Live roles",
                    project_ids=[s["project"]["id"], s["other"]["id"]],
                    scopes=["templates:read", "templates:write"],
                ),
                db,
                Principal(account, ""),
            )
            account_id = account.id
        assert (
            await service.call(
                issued.token, "plan_changes", changes=changes_for(shared)
            )
        )["ok"]
        async with s["factory"]() as db:
            membership = await db.get(Membership, (UUID(s["other"]["id"]), account_id))
            membership.role = "viewer"
            await db.commit()
        assert (
            await service.call(
                issued.token, "plan_changes", changes=changes_for(shared)
            )
        )["items"][0]["status"] == 403
        # Keep an out-of-scope membership while removing the only in-scope one.
        async with s["factory"]() as db:
            account = await db.get(Account, account_id)
            from backend.app.features.management.schemas import CredentialInput

            narrow = await issue(
                CredentialInput(name="Narrow", project_ids=[s["project"]["id"]]),
                db,
                Principal(account, ""),
            )
            membership = await db.get(
                Membership, (UUID(s["project"]["id"]), account_id)
            )
            await db.delete(membership)
            await db.commit()
        assert (
            await service.call(
                narrow.token,
                "get_template",
                template_id=UUID(shared["id"]),
                branch_id=None,
            )
        )["status"] == 404
        assert (await service.call(narrow.token, "list_templates"))["result"][
            "total"
        ] == 0

    asyncio.run(scenario())


@pytest.mark.parametrize("fault_kind", ["unexpected", "domain_after_commit"])
def test_batch_retains_results_after_lost_save_acknowledgement(
    authoring_setup, monkeypatch, fault_kind
):
    from backend.app.features.templates import service as templates

    s = authoring_setup

    async def scenario():
        service = Authoring(s["factory"], runtime())
        token = s["issued"]["token"]
        language = await service.call(
            token,
            "add_language",
            template_id=UUID(s["template"]["id"]),
            payload=LanguageInput(
                locale="uk",
                source_branch_id=s["template"]["branch_id"],
                expected_revision=1,
            ),
        )
        first = changes_for(s["template"]).items[0]
        second = first.model_copy(update={"branch_id": UUID(language["result"]["id"])})
        changes = ChangeSet(items=[first, second])
        plan = await service.call(token, "plan_changes", changes=changes)
        original = templates.save_draft

        async def lost_ack(*args, **kwargs):
            result = await original(*args, **kwargs)
            if result.branch_id == first.branch_id:
                if fault_kind == "domain_after_commit":
                    raise ApplicationError(
                        403, "synthetic secret must not be reflected"
                    )
                raise RuntimeError("synthetic secret must not be reflected")
            return result

        monkeypatch.setattr(templates, "save_draft", lost_ack)
        applied = await service.call(
            token,
            "apply_changes",
            changes=changes,
            confirmed_plan_hash=plan["plan_hash"],
            confirm=True,
        )
        assert [item["state"] for item in applied["items"]] == ["unknown", "saved"]
        assert "synthetic secret" not in str(applied)
        read = await service.call(
            token,
            "get_template",
            template_id=first.template_id,
            branch_id=first.branch_id,
        )
        assert read["result"]["draft_revision"] == 2

    asyncio.run(scenario())


def test_real_sdk_streamable_http_discovery_authoring_preview_and_batch(
    authoring_setup,
):
    s = authoring_setup
    s["version"] = publish(s["client"], s["template"])
    managed = s["credential"](
        scopes=[
            "templates:read",
            "templates:write",
            "templates:publish",
            "templates:deploy",
            "templates:manage",
        ]
    )
    project_id = s["project"]["id"]
    stage, production = [
        create(s["client"], f"/projects/{project_id}/environments", name=name)["id"]
        for name in ("staging", "production")
    ]
    api = s["client"].app
    api.state.session_factory = s["factory"]

    async def scenario(upstream: httpx.AsyncClient):
        url = "http://mcp.test/mcp"
        authoring = AuthoringAPI(upstream)
        mcp_app = http_app(create_server(authoring.call), authoring, url)
        transport = httpx2.ASGITransport(app=mcp_app)
        async with mcp_app.router.lifespan_context(mcp_app):
            async with httpx2.AsyncClient(
                headers={"Authorization": "Bearer " + managed["token"]},
                transport=transport,
            ) as http:
                async with Client(
                    streamable_http_client(url, http_client=http)
                ) as client:
                    tools = await client.list_tools()
                    names = {tool.name for tool in tools.tools}
                    assert {
                        "get_template",
                        "create_template",
                        "preview",
                        "plan_changes",
                        "apply_changes",
                    } <= names
                    assert {
                        "publish",
                        "deploy",
                        "promote",
                        "rollback",
                        "clear_deployment",
                    } <= names
                    assert not names & {"send", "replay"}
                    annotations = {tool.name: tool.annotations for tool in tools.tools}
                    assert annotations["rename_variable"].read_only_hint
                    assert annotations["clear_deployment"].destructive_hint

                    async def call(name, **args):
                        response = await client.call_tool(name, args)
                        assert not response.is_error, response
                        return response.structured_content

                    found = await call("list_templates", query="welcome")
                    assert found["result"]["total"] == 1
                    created = await call(
                        "create_template",
                        payload=TemplateInput(
                            name="Synthetic MCP Demo",
                            key="mcp-demo",
                            channel="email",
                            project_ids=[UUID(s["project"]["id"])],
                            draft=draft(),
                        ).model_dump(mode="json"),
                    )
                    assert created["ok"]
                    template = created["result"]
                    current = await call(
                        "get_template",
                        template_id=template["id"],
                        branch_id=template["branch_id"],
                    )
                    assert current["result"]["draft_revision"] == 1
                    preview = await call(
                        "preview",
                        template_id=template["id"],
                        payload={"branch_id": template["branch_id"]},
                    )
                    assert preview["result"]["errors"] == []
                    assert (
                        preview["result"]["rendered"]["subject"]
                        == "Hello Synthetic Example"
                    )
                    language = await call(
                        "add_language",
                        template_id=template["id"],
                        payload={
                            "locale": "uk",
                            "source_branch_id": template["branch_id"],
                            "expected_revision": 1,
                        },
                    )
                    assert language["ok"]
                    forked = await call(
                        "create_branch",
                        template_id=s["template"]["id"],
                        payload={
                            "name": "logo-refresh",
                            "source_version_id": s["version"]["id"],
                        },
                    )
                    assert forked["result"]["source_version_id"] == s["version"]["id"]
                    changes = changes_for(template).model_dump(mode="json")
                    plan = await call("plan_changes", changes=changes)
                    assert plan["ok"] and plan["items"][0]["diff"]
                    applied = await call(
                        "apply_changes",
                        changes=changes,
                        confirmed_plan_hash=plan["plan_hash"],
                        confirm=True,
                    )
                    assert applied["items"][0]["state"] == "saved"
                    repeated = await call(
                        "apply_changes",
                        changes=changes,
                        confirmed_plan_hash=plan["plan_hash"],
                        confirm=True,
                    )
                    assert repeated["items"][0]["state"] == "conflict"
                    identifier = template["id"]
                    publish_payload = {
                        "branch_id": template["branch_id"],
                        "expected_revision": 2,
                    }
                    assert (
                        await call(
                            "publish", template_id=identifier, payload=publish_payload
                        )
                    )["status"] == 422
                    assert (
                        await call(
                            "publish",
                            template_id=identifier,
                            payload={**publish_payload, "expected_revision": 1},
                            confirm=True,
                        )
                    )["status"] == 409
                    first = (
                        await call(
                            "publish",
                            template_id=identifier,
                            payload=publish_payload,
                            confirm=True,
                        )
                    )["result"]
                    assert (
                        await call(
                            "publish",
                            template_id=identifier,
                            payload=publish_payload,
                            confirm=True,
                        )
                    )["status"] == 409
                    translation = (
                        await call(
                            "publish",
                            template_id=identifier,
                            confirm=True,
                            payload={
                                "branch_id": language["result"]["id"],
                                "expected_revision": 1,
                            },
                        )
                    )["result"]
                    assert translation["locale"] == "uk"
                    further = changes_for(
                        template, revision=2, subject="Second {{ name }}"
                    ).model_dump(mode="json")
                    next_plan = await call("plan_changes", changes=further)
                    assert (
                        await call(
                            "apply_changes",
                            changes=further,
                            confirmed_plan_hash=next_plan["plan_hash"],
                            confirm=True,
                        )
                    )["ok"]
                    second = (
                        await call(
                            "publish",
                            template_id=identifier,
                            confirm=True,
                            payload={
                                **publish_payload,
                                "expected_revision": 3,
                            },
                        )
                    )["result"]
                    immutable = (
                        await call(
                            "get_version",
                            template_id=identifier,
                            version_id=first["id"],
                        )
                    )["result"]
                    assert immutable["content"]["subject"] == "Updated {{ name }}"

                    async def rollout(name, payload):
                        return await call(
                            name, template_id=identifier, payload=payload, confirm=True
                        )

                    source = {
                        "scope": "environment",
                        "project_id": project_id,
                        "environment_id": stage,
                    }
                    target = {
                        **source,
                        "environment_id": production,
                        "expected_generation": 0,
                        "expected_effective_version_id": None,
                    }
                    staged = {
                        **target,
                        "environment_id": stage,
                        "version_id": first["id"],
                    }
                    assert (await rollout("deploy", staged))["result"][
                        "generation"
                    ] == 1
                    assert (
                        await rollout("deploy", {**staged, "version_id": second["id"]})
                    )["status"] == 409
                    promotion = {
                        "source": source,
                        "target": target,
                        "expected_source_generation": 1,
                    }
                    assert (
                        await call("promote", template_id=identifier, payload=promotion)
                    )["status"] == 422
                    assert (
                        await rollout(
                            "promote", {**promotion, "expected_source_generation": 2}
                        )
                    )["status"] == 409
                    assert (await rollout("promote", promotion))["result"][
                        "version_id"
                    ] == first["id"]
                    deployed = {
                        **target,
                        "expected_generation": 1,
                        "expected_effective_version_id": first["id"],
                    }
                    assert (
                        await rollout(
                            "rollback", {**deployed, "version_id": second["id"]}
                        )
                    )["status"] == 422
                    assert (
                        await rollout(
                            "deploy",
                            {
                                **deployed,
                                "expected_effective_version_id": None,
                                "version_id": second["id"],
                            },
                        )
                    )["status"] == 409
                    assert (
                        await rollout(
                            "deploy", {**deployed, "version_id": second["id"]}
                        )
                    )["ok"]
                    assert (
                        await rollout(
                            "rollback",
                            {
                                **deployed,
                                "expected_generation": 2,
                                "expected_effective_version_id": second["id"],
                                "version_id": first["id"],
                            },
                        )
                    )["ok"]
                    resolved = await call(
                        "resolve_deployment",
                        template_id=identifier,
                        project_id=project_id,
                        environment_id=production,
                        locale="uk",
                    )
                    assert (
                        resolved["result"]["fallback_used"]
                        and resolved["result"]["version"]["id"] == first["id"]
                    )
                    fallback = {"locale": "uk", "expected_locale": "en"}
                    assert (await rollout("set_fallback", fallback))["status"] == 409
                    assert (
                        await rollout(
                            "set_fallback",
                            {**fallback, "acknowledge_active_change": True},
                        )
                    )["ok"]
                    assert (
                        await rollout(
                            "clear_deployment", {**deployed, "expected_generation": 3}
                        )
                    )["ok"]
                    matrix = (await call("list_deployments", template_id=identifier))[
                        "result"
                    ]
                    row = next(
                        row
                        for row in matrix["rows"]
                        if row["environment_id"] == production
                    )
                    assert row["generation"] == 4 and row["version"] is None
                    assert [event["action"] for event in row["history"]] == [
                        "clear",
                        "rollback",
                        "deploy",
                        "promote",
                    ]
                    assert (
                        await call(
                            "delete_template", template_id=identifier, confirm=True
                        )
                    )["status"] == 409
                    invalid = await client.call_tool(
                        "create_template",
                        {
                            "payload": {
                                "key": "BAD",
                                "password": "never-echo-this-synthetic-secret",
                            }
                        },
                    )
                    assert invalid.is_error
                    assert "never-echo-this-synthetic-secret" not in str(invalid)
                    print(
                        json.dumps(
                            {
                                "transport": "streamable-http",
                                "tools": sorted(names),
                                "read_create_language_branch_preview": "passed",
                                "save": "saved",
                                "repeat": "conflict",
                            }
                        )
                    )
            async with httpx2.AsyncClient(transport=transport) as raw:
                assert (await raw.post(url, json={})).status_code == 401
                headers = {
                    "Authorization": "Bearer " + s["issued"]["token"],
                    "Origin": "https://evil.invalid",
                }
                assert (
                    await raw.post(url, headers=headers, json={})
                ).status_code == 403
                headers = {
                    "Authorization": "Bearer " + s["issued"]["token"],
                    "Host": "evil.invalid",
                }
                assert (
                    await raw.post(url, headers=headers, json={})
                ).status_code == 421

    async def run():
        async with httpx.AsyncClient(
            base_url="http://api", transport=httpx.ASGITransport(app=api)
        ) as upstream:
            reads = f"{AUTHORING_PATH}/list_templates"
            assert (await upstream.post(reads, json={})).status_code == 401
            readonly = {"Authorization": f"Bearer {s['readonly']['token']}"}
            response = await upstream.post(
                reads, headers=readonly, json={"project_id": s["other"]["id"]}
            )
            assert response.status_code == 403
            response = await upstream.post(
                f"{AUTHORING_PATH}/create_template",
                headers=readonly,
                json={
                    "payload": {
                        "name": "Denied",
                        "key": "denied",
                        "channel": "email",
                        "project_ids": [s["project"]["id"]],
                    },
                },
            )
            assert response.status_code == 403
            assert (
                await upstream.post(
                    f"{AUTHORING_PATH}/publish",
                    headers=readonly,
                    json={
                        "template_id": s["template"]["id"],
                        "payload": {
                            "branch_id": s["template"]["branch_id"],
                            "expected_revision": 1,
                        },
                        "confirm": True,
                    },
                )
            ).status_code == 403
            await scenario(upstream)
            assert (
                s["client"]
                .delete(
                    f"{ROOT}/management-credentials/{s['readonly']['credential']['id']}"
                )
                .status_code
                == 204
            )
            assert (
                await upstream.get(f"{AUTHORING_PATH}/credential", headers=readonly)
            ).status_code == 401
            assert (
                await upstream.post(reads, headers=readonly, json={})
            ).status_code == 401

    asyncio.run(run())


def test_authoring_authenticates_before_reading_and_bounds_streaming_body(
    authoring_setup, monkeypatch
):
    s = authoring_setup
    dashboard = s["client"]
    api = dashboard.app
    api.state.session_factory = s["factory"]
    path = f"{AUTHORING_PATH}/list_templates"
    monkeypatch.setattr(
        "backend.app.features.management.authoring_router.MAX_AUTHORING_BODY_BYTES", 16
    )
    consumed = []

    async def stream(*chunks):
        for chunk in chunks:
            consumed.append(chunk)
            yield chunk

    async def run():
        async with httpx.AsyncClient(
            base_url="http://api", transport=httpx.ASGITransport(app=api)
        ) as client:
            for token in (None, "vxm_" + "A" * 43):
                headers = {"Authorization": f"Bearer {token}"} if token else {}
                response = await client.post(
                    path, headers=headers, content=stream(b"{")
                )
                assert response.status_code == 401
                assert response.headers["WWW-Authenticate"] == "Bearer"
                assert consumed == []

            headers = {"Authorization": f"Bearer {s['issued']['token']}"}
            response = await client.post(
                path, headers=headers, content=stream(b"{", b"}" + b" " * 14)
            )
            assert response.status_code == 200 and response.json()["ok"]

            consumed.clear()
            response = await client.post(
                path,
                headers=headers,
                content=stream(b"{" * 8, b" " * 9, b"unread"),
            )
            assert response.status_code == 413 and response.json()["ok"] is False
            assert consumed == [b"{" * 8, b" " * 9]

            for invalid in (b'{"secret":', b"[]"):
                response = await client.post(path, headers=headers, content=invalid)
                assert response.status_code == 422 and response.json()["ok"] is False
                assert "secret" not in response.text

            async def revoke_during_upload():
                yield b"{"
                revoked = dashboard.delete(
                    f"{ROOT}/management-credentials/{s['issued']['credential']['id']}"
                )
                assert revoked.status_code == 204
                yield b"}"

            response = await client.post(
                path, headers=headers, content=revoke_during_upload()
            )
            assert response.status_code == 401
            assert response.headers["WWW-Authenticate"] == "Bearer"

            consumed.clear()
            response = await client.post(path, headers=headers, content=stream(b"{"))
            assert response.status_code == 401
            assert consumed == []

    asyncio.run(run())


def test_mcp_image_draft_plan_apply_preview_and_schema_are_supported(authoring_setup):
    from backend.app.features.templates.images import image_schema
    from tests.support.images import image_value

    s = authoring_setup

    async def scenario():
        service = Authoring(s["factory"], runtime())
        token = s["issued"]["token"]
        content = draft().model_dump()
        content["images"] = {"logo": image_value()}
        content["html"] = '<img src="voxriva-image:logo"><img src="{{ banner }}">'
        content["variable_schema"]["properties"]["banner"] = image_schema()
        content["preview_context"]["banner"] = image_value("blue")
        changes = ChangeSet.model_validate(
            {
                "items": [
                    {
                        "template_id": s["template"]["id"],
                        "branch_id": s["template"]["branch_id"],
                        "expected_revision": 1,
                        "draft": content,
                    }
                ]
            }
        )
        planned = await service.call(token, "plan_changes", changes=changes)
        assert planned["ok"]
        applied = await service.call(
            token,
            "apply_changes",
            changes=changes,
            confirmed_plan_hash=planned["plan_hash"],
            confirm=True,
        )
        assert applied["items"][0]["state"] == "saved"
        preview = await service.call(
            token,
            "preview",
            template_id=UUID(s["template"]["id"]),
            version_id=None,
            payload=PreviewInput(),
        )
        assert preview["ok"] and not preview["result"]["errors"]
        assert len(preview["result"]["rendered"]["images"]) == 2
        blocked = await service.call(
            s["readonly"]["token"],
            "apply_changes",
            changes=changes,
            confirmed_plan_hash=planned["plan_hash"],
            confirm=True,
        )
        assert not blocked["items"][0]["ok"]
        invalid = content.copy()
        invalid["images"] = {
            "logo": {"media_type": "image/png", "content_base64": "AAAA"}
        }
        with pytest.raises(ValueError):
            DraftContent.model_validate(invalid)

    asyncio.run(scenario())

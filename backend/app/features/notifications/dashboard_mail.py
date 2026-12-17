"""Dashboard mail is independent of environment delivery bindings."""

import asyncio
import re
from typing import Any, Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import ColumnElement, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.features.identity.dependencies import Database, PrincipalDependency
from backend.app.features.identity.schemas import Email, Principal
from backend.app.features.identity.service import audit, commit
from backend.app.features.notifications import invitation_design
from backend.app.features.notifications.mail_models import (
    EmailDefaults,
    InvitationDelivery,
)
from backend.app.features.projects import invitations_service
from backend.app.features.projects.invitations_models import Invitation
from backend.app.features.projects.invitations_schemas import InvitationSelection
from backend.app.features.projects.schemas import NamedInput
from backend.app.features.projects.service import project_access, scoped_environment
from backend.app.features.providers import service as providers
from backend.app.features.providers.adapters.crypto import encrypt
from backend.app.features.providers.models import (
    ProviderConfiguration,
    ProviderRevision,
)
from backend.app.features.templates import service as templates
from backend.app.features.templates.models import (
    Template,
    TemplateProject,
    TemplateVersion,
)
from backend.app.features.templates.rendering import (
    DraftContent,
    RenderResult,
    empty_schema,
)
from backend.app.features.templates.schemas import (
    PreviewInput,
    TemplateInput,
    TemplateView,
)
from backend.app.infrastructure.context import ApplicationContext
from backend.app.infrastructure.errors import ApplicationError
from backend.app.infrastructure.http import application_context
from backend.app.shared.provider_contract import BaseProvider, EmailMessage

router = APIRouter(prefix="/api/v1", tags=["Dashboard email"])
LINK = invitation_design.LINK
FIELDS = ("inviter", "projects", "expires_at")


class Defaults(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)
    test_provider_id: UUID | None = None
    invitation_provider_id: UUID | None = None
    template_version_id: UUID | None = None
    locale: str | None = Field(default=None, min_length=1, max_length=35)
    generation: int = Field(default=0, ge=0)


class Customize(NamedInput):
    project_id: UUID | None = None
    locale: Literal["en"] = "en"


class TestDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft: DraftContent
    branch_id: UUID
    project_id: UUID | None = None
    environment_id: UUID | None = None
    recipient: Email
    provider_revision_id: UUID


def builtin(locale: str) -> DraftContent:
    if locale != "en":
        raise ApplicationError(
            422, "The built-in invitation is available only in English"
        )
    return DraftContent(
        subject="Join Voxriva",
        text=invitation_design.TEXT,
        html=invitation_design.HTML,
        variable_schema={
            **empty_schema(),
            "properties": {k: {"type": "string"} for k in FIELDS},
            "required": list(FIELDS),
        },
        preview_context={
            "inviter": "Alex Morgan",
            "projects": "Studio (Viewer)",
            "expires_at": "Jan 1, 2030 at 12:00 UTC",
        },
    )


@router.get("/email-settings/builtin")
async def original(
    principal: PrincipalDependency, locale: Literal["en"] = "en"
) -> DraftContent:
    return builtin(locale)


def has_block(text: str, html: str) -> bool:
    return (
        text.count(LINK) == html.count(LINK) == 1
        and LINK in text.splitlines()
        and re.search(
            r'<a\s+href="'
            + re.escape(LINK)
            + r'"(?: style="'
            + re.escape(invitation_design.BUTTON_STYLE)
            + r'")?>[^<>]+</a>',
            html,
        )
        is not None
    )


def compatible(draft: DraftContent) -> bool:
    schema = draft.variable_schema
    return (
        draft.layout is None
        and schema.get("properties") == {k: {"type": "string"} for k in FIELDS}
        and schema.get("required") == list(FIELDS)
        and has_block(draft.text, draft.html)
    )


async def bindings(db: AsyncSession, identifier: UUID) -> set[UUID]:
    return set(
        await db.scalars(
            select(TemplateProject.project_id).where(
                TemplateProject.template_id == identifier
            )
        )
    )


async def permissions(
    db: AsyncSession, principal: Principal, project: UUID | None
) -> bool:
    if project is None:
        if not principal.account.platform_admin:
            raise ApplicationError(403, "Installation administrator access required")
        return True
    _, role = await project_access(db, principal, project)
    if role not in {"platform_admin", "project_admin", "template_editor"}:
        raise ApplicationError(403, "Template editor access required")
    return role != "template_editor"


async def defaults(db: AsyncSession, project: UUID | None) -> tuple[Defaults, Defaults]:
    row = await db.get(EmailDefaults, str(project))
    local = Defaults.model_validate(row) if row else Defaults()
    parent = await db.get(EmailDefaults, str(None)) if project else None
    base = Defaults.model_validate(parent) if parent else Defaults()
    return local, Defaults(
        test_provider_id=local.test_provider_id or base.test_provider_id,
        invitation_provider_id=local.invitation_provider_id
        or base.invitation_provider_id,
        template_version_id=local.template_version_id
        if local.locale
        else base.template_version_id,
        locale=local.locale or base.locale or "en",
        generation=local.generation,
    )


@router.get("/email-settings")
async def options(
    request: Request,
    db: Database,
    principal: PrincipalDependency,
    project_id: UUID | None = None,
) -> dict[str, Any]:
    admin = await permissions(db, principal, project_id)
    runtime = application_context(request)
    local, effective = await defaults(db, project_id)
    available = []
    for config, rev in await db.execute(
        select(ProviderConfiguration, ProviderRevision)
        .join(ProviderRevision)
        .where(
            (ProviderConfiguration.project_id == project_id)
            | ProviderConfiguration.project_id.is_(None)
        )
        .order_by(ProviderConfiguration.name, ProviderRevision.number.desc())
    ):
        adapter = runtime.provider_registry.get(config.provider_type)
        if (
            adapter
            and adapter.channel == "email"
            and adapter.capabilities.test_send
            and (admin or rev.id == effective.test_provider_id)
        ):
            available.append(
                dict(
                    id=rev.id,
                    number=rev.number,
                    name=config.name,
                    project_id=config.project_id,
                    sender=rev.public_config.get("sender", ""),
                    inline_images=adapter.key != "brevo",
                )
            )
    versions = []
    if admin:
        allowed = await invitations_service.managed(db, principal.account)
        installation = await db.get(EmailDefaults, str(None))
        shared_id = installation.template_version_id if installation else None
        linked = select(TemplateProject.template_id)
        scope: ColumnElement[bool] = Template.id.not_in(linked)
        if project_id:
            scope = (
                Template.id.in_(linked.where(TemplateProject.project_id == project_id))
            ) | (scope & (TemplateVersion.id == shared_id))
        query = (
            select(Template, TemplateVersion)
            .join(TemplateVersion)
            .where(Template.channel == "email", ~Template.is_layout, scope)
        )
        for template, version in await db.execute(
            query.order_by(Template.name, TemplateVersion.number.desc())
        ):
            if compatible(DraftContent.model_validate(version.content)):
                ids = await bindings(db, template.id)
                versions.append(
                    dict(
                        id=version.id,
                        name=template.name,
                        locale=version.locale,
                        number=version.number,
                        project_ids=list(ids & allowed if ids else allowed),
                    )
                )
    return dict(
        defaults=local,
        effective=effective,
        can_manage=admin,
        providers=available,
        templates=versions,
    )


@router.put("/email-settings")
async def save(
    payload: Defaults,
    request: Request,
    db: Database,
    principal: PrincipalDependency,
    project_id: UUID | None = None,
) -> dict[str, Any]:
    if not await permissions(db, principal, project_id):
        raise ApplicationError(403, "Administrator access required")
    scope = str(project_id)
    row = await db.get(EmailDefaults, scope, with_for_update=True)
    if payload.generation != (row.generation if row else 0):
        raise ApplicationError(409, "Settings changed. Reload before saving.")
    choices = await options(request, db, principal, project_id)
    ids = {p["id"] for p in choices["providers"]}
    if any(
        i and i not in ids
        for i in [payload.test_provider_id, payload.invitation_provider_id]
    ):
        raise ApplicationError(422, "Provider revision unavailable")
    if payload.template_version_id:
        if not any(
            t["id"] == payload.template_version_id and t["locale"] == payload.locale
            for t in choices["templates"]
        ):
            raise ApplicationError(422, "Invitation template unavailable")
    elif payload.locale:
        builtin(payload.locale)
    if not row:
        row = EmailDefaults(scope=scope, project_id=project_id)
        db.add(row)
    for name, value in payload.model_dump().items():
        setattr(row, name, value)
    row.generation += 1
    audit(
        db,
        principal.account.id,
        "email_settings.update",
        project_id or principal.account.id,
        project_id,
    )
    await commit(db)
    return await options(request, db, principal, project_id)


@router.post("/email-settings/customize")
async def customize(
    payload: Customize, db: Database, principal: PrincipalDependency
) -> TemplateView:
    return await templates.create_template(
        TemplateInput(
            name=payload.name,
            key="invitation_" + uuid4().hex,
            channel="email",
            locale=payload.locale,
            project_ids=[payload.project_id] if payload.project_id else [],
            draft=builtin(payload.locale),
        ),
        db,
        principal,
    )


async def prepare(
    db: AsyncSession, runtime: ApplicationContext, identifier: UUID, ids: set[UUID]
) -> BaseProvider:
    rev = await db.get(ProviderRevision, identifier)
    config = await db.get(ProviderConfiguration, rev.configuration_id) if rev else None
    if not config or not rev or (config.project_id and ids != {config.project_id}):
        raise ApplicationError(422, "Choose a provider available to every project")
    adapter = providers.adapter_for(runtime, config.provider_type)
    if adapter.channel != "email" or not adapter.capabilities.test_send:
        raise ApplicationError(422, "Email provider required")
    return providers.configured_adapter(rev, adapter, runtime.settings)


def message(
    result: RenderResult, recipient: str, adapter: BaseProvider
) -> EmailMessage:
    if result.errors or not result.rendered:
        raise ApplicationError(422, "Fix template and test data errors before sending")
    data = result.rendered
    if (
        not data.get("subject")
        or any(c in data["subject"] for c in "\r\n")
        or not (data.get("html") or data.get("text"))
    ):
        raise ApplicationError(
            422, "A valid subject and a non-empty email body are required"
        )
    if data.get("images") and adapter.key == "brevo":
        raise ApplicationError(422, "Brevo does not support inline images")
    return EmailMessage(
        recipient=recipient,
        subject=data["subject"],
        html=data["html"],
        text=data["text"],
        images=data.get("images", []),
    )


@router.post("/templates/{template_id}/send-test")
async def send_test(
    template_id: UUID,
    payload: TestDraft,
    request: Request,
    db: Database,
    principal: PrincipalDependency,
) -> dict[str, str]:
    runtime = application_context(request)
    item = await templates.lookup(db, principal, template_id, write=True)
    ids = await bindings(db, item.id)
    project = payload.project_id
    if (
        item.channel != "email"
        or item.is_layout
        or (project not in ids if ids else project is not None)
    ):
        raise ApplicationError(422, "Choose a connected email template project")
    if payload.environment_id:
        if not project:
            raise ApplicationError(422, "Choose a project")
        await scoped_environment(db, project, payload.environment_id)
    if not await permissions(db, principal, project):
        _, effective = await defaults(db, project)
        if (
            payload.recipient != principal.account.email
            or effective.test_provider_id != payload.provider_revision_id
        ):
            raise ApplicationError(
                403, "Use your own address and the configured test provider"
            )
    providers.test_limit(runtime, principal)
    adapter = await prepare(
        db, runtime, payload.provider_revision_id, {project} if project else set()
    )
    branch = await templates.get_branch(db, item.id, payload.branch_id)
    result = await templates.preview_content(
        item,
        payload.draft,
        branch.locale,
        PreviewInput(project_id=project, environment_id=payload.environment_id),
        runtime,
        db,
        principal,
    )
    mail = message(result, payload.recipient, adapter)
    if runtime.provider_slots.locked():
        raise ApplicationError(429, "Test capacity is busy")
    audit(db, principal.account.id, "template.test", item.id, project)
    await commit(db)
    async with runtime.provider_slots:
        try:
            await asyncio.to_thread(adapter.send, mail)
        except Exception:
            audit(db, principal.account.id, "template.test_failed", item.id, project)
            await commit(db)
            raise ApplicationError(
                502, "Could not confirm provider acceptance"
            ) from None
    audit(db, principal.account.id, "template.test_accepted", item.id, project)
    await commit(db)
    return {"message": "Provider accepted the test email."}


async def delivery_status(db: AsyncSession, invitation: Invitation) -> str:
    return (
        await db.scalar(
            select(InvitationDelivery.status).where(
                InvitationDelivery.invitation_id == invitation.id,
                InvitationDelivery.generation == invitation.generation,
            )
        )
        or "unknown"
    )


async def cancel_invitation(db: AsyncSession, invitation: Invitation) -> None:
    await db.execute(
        update(InvitationDelivery)
        .where(
            InvitationDelivery.invitation_id == invitation.id,
            InvitationDelivery.status == "queued",
        )
        .values(status="failed", encrypted_payload=None)
    )


async def queue_invitation(
    db: AsyncSession,
    principal: Principal,
    runtime: ApplicationContext,
    invitation: Invitation,
    token: str,
) -> None:
    origin = (runtime.settings.public_url or "").rstrip("/")
    try:
        url = urlsplit(origin)
        _ = url.port
    except ValueError:
        raise ApplicationError(422, "Invalid public URL") from None
    if (
        not url.hostname
        or url.username is not None
        or not re.fullmatch(r"[a-zA-Z0-9.\[\]:-]+", url.netloc)
        or url.query
        or url.fragment
        or url.path
        or not (
            url.scheme == "https"
            or (
                url.scheme == "http"
                and url.hostname in {"localhost", "127.0.0.1", "::1"}
            )
        )
    ):
        raise ApplicationError(
            422, "Configure a trusted HTTPS public URL or local development origin"
        )
    grants = await invitations_service.projects(db, invitation)
    ids = {g.project_id for g in grants}
    choice = InvitationSelection.model_validate(invitation.selection)
    adapter = await prepare(db, runtime, choice.provider_revision_id, ids)
    if choice.template_version_id:
        version = await db.get(TemplateVersion, choice.template_version_id)
        if not version or version.locale != choice.locale:
            raise ApplicationError(422, "Invitation version unavailable")
        connected = await bindings(db, version.template_id)
        installation = await db.get(EmailDefaults, str(None))
        shared = (
            not connected
            and installation is not None
            and version.id == installation.template_version_id
        )
        if not shared and not ids <= connected:
            raise ApplicationError(
                422, "Choose a published invitation available to every project"
            )
        item = await db.get(Template, version.template_id)
        draft = DraftContent.model_validate(version.content)
        if (
            not item
            or item.channel != "email"
            or item.is_layout
            or not compatible(draft)
        ):
            raise ApplicationError(422, "Incompatible invitation template")
    else:
        draft = builtin(choice.locale)
    result = await templates.run_preview(
        "email",
        draft,
        {
            "inviter": principal.account.display_name or principal.account.email,
            "projects": ", ".join(
                f"{g.project_name} ({g.role.replace('_', ' ').title()})" for g in grants
            ),
            "expires_at": invitation.expires_at.strftime("%b %d, %Y at %H:%M UTC"),
        },
        runtime,
        principal,
        authoring=False,
    )
    mail = message(result, invitation.email, adapter)
    if not has_block(mail.text, mail.html):
        raise ApplicationError(422, "Keep the invitation link in both text and HTML")
    link = f"{origin}/accept-invitation#token={token}"
    mail.text = mail.text.replace(LINK, link)
    mail.html = mail.html.replace(LINK, link)
    await cancel_invitation(db, invitation)
    db.add(
        InvitationDelivery(
            invitation_id=invitation.id,
            generation=invitation.generation,
            provider_revision_id=choice.provider_revision_id,
            template_version_id=choice.template_version_id,
            status="queued",
            encrypted_payload=encrypt(runtime.settings, mail.model_dump()),
        )
    )

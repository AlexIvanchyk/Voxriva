"""Publish IDs repeatedly until claimed. A committed claim is never sent twice."""

import asyncio
from collections.abc import Awaitable, Callable
from datetime import timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.features.identity.mfa import aware
from backend.app.features.identity.service import audit
from backend.app.features.notifications.mail_models import InvitationDelivery
from backend.app.features.projects.invitations_models import Invitation
from backend.app.features.projects.invitations_service import authorize, projects
from backend.app.features.providers.adapters.crypto import decrypt
from backend.app.features.providers.adapters.registry import discover
from backend.app.features.providers.models import (
    ProviderConfiguration,
    ProviderRevision,
)
from backend.app.features.providers.service import configured_adapter
from backend.app.infrastructure.database import utcnow
from backend.app.infrastructure.settings import Settings
from backend.app.shared.provider_contract import EmailMessage, ProviderError


async def publish_queued(
    factory: async_sessionmaker[AsyncSession], publish: Callable[[str], Awaitable[None]]
) -> None:
    async with factory.begin() as db:
        rows = await db.scalars(
            select(InvitationDelivery)
            .where(
                InvitationDelivery.status == "queued",
                InvitationDelivery.updated_at <= utcnow(),
            )
            .order_by(InvitationDelivery.updated_at)
            .limit(25)
            .with_for_update(skip_locked=True)
        )
        for row in rows:
            await publish(str(row.id))
            row.updated_at = utcnow() + timedelta(seconds=30)


async def consume_invitation(
    factory: async_sessionmaker[AsyncSession], settings: Settings, identifier: UUID
) -> None:
    async with factory.begin() as db:
        invite_id = await db.scalar(
            select(InvitationDelivery.invitation_id).where(
                InvitationDelivery.id == identifier
            )
        )
        if not invite_id:
            return
        invitation = await db.get(Invitation, invite_id, with_for_update=True)
        row = await db.get(InvitationDelivery, identifier, with_for_update=True)
        if not invitation or not row or row.status != "queued":
            return
        encrypted = row.encrypted_payload
        row.encrypted_payload = None
        row.updated_at = utcnow()
        row.status = "failed"
        actor = invitation.inviter_id
        if (
            not encrypted
            or invitation.generation != row.generation
            or invitation.status != "pending"
            or aware(invitation.expires_at) <= utcnow()
        ):
            return
        ids = {g.project_id for g in await projects(db, invitation)}
        revision = await db.get(ProviderRevision, row.provider_revision_id)
        config = (
            await db.get(ProviderConfiguration, revision.configuration_id)
            if revision
            else None
        )
        if (
            not config
            or not revision
            or len(ids) != invitation.grant_count
            or (config.project_id and ids != {config.project_id})
        ):
            return
        try:
            await authorize(db, actor, ids)
            mail = EmailMessage.model_validate(decrypt(settings, encrypted))
            adapter = configured_adapter(
                revision, discover()[config.provider_type], settings
            )
        except Exception:
            audit(db, actor, "invitation.failed", identifier)
            return
        # A crash from here on must not cause another external request.
        row.status = "unknown"
    status = "unknown"
    try:
        await asyncio.to_thread(adapter.send, mail)
        status = "accepted_by_provider"
    except ProviderError as error:
        if not error.uncertain:
            status = "failed"
    except Exception:
        pass
    async with factory.begin() as db:
        delivery = await db.get(InvitationDelivery, identifier)
        if delivery:
            delivery.status = status
            delivery.updated_at = utcnow()
            audit(db, actor, "invitation." + status, identifier)

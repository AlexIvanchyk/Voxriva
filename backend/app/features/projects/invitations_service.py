"""Atomic grants. Only the email queue sees the plaintext token at issuance."""

import secrets
from collections.abc import Awaitable, Callable
from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.features.identity.mfa import aware
from backend.app.features.identity.models import Account
from backend.app.features.identity.schemas import Principal
from backend.app.features.identity.service import audit, commit, digest, hash_password
from backend.app.features.projects.invitations_models import Invitation, InvitationGrant
from backend.app.features.projects.invitations_schemas import (
    InvitationAccept,
    InvitationCreate,
    InvitationPreview,
    InvitationProject,
    InvitationResend,
    InvitationSelection,
    InvitationView,
)
from backend.app.features.projects.models import Membership, Project
from backend.app.infrastructure.context import ApplicationContext
from backend.app.infrastructure.database import utcnow
from backend.app.infrastructure.errors import ApplicationError

Queue = Callable[
    [AsyncSession, Principal, ApplicationContext, Invitation, str], Awaitable[None]
]
Cancel = Callable[[AsyncSession, Invitation], Awaitable[None]]
DeliveryStatus = Callable[[AsyncSession, Invitation], Awaitable[str]]
INVALID = "This invitation is invalid or no longer available"
CONFLICT = "Project access changed. No partial access was granted."
LIFETIME = timedelta(hours=72)


async def projects(db: AsyncSession, invitation: Invitation) -> list[InvitationProject]:
    rows = await db.execute(
        select(InvitationGrant, Project.name)
        .join(Project, Project.id == InvitationGrant.project_id)
        .where(InvitationGrant.invitation_id == invitation.id)
        .order_by(Project.name)
    )
    return [
        InvitationProject.model_validate(
            dict(project_id=grant.project_id, project_name=name, role=grant.role)
        )
        for grant, name in rows
    ]


async def managed(db: AsyncSession, account: Account) -> set[UUID]:
    if account.platform_admin:
        return set(await db.scalars(select(Project.id)))
    return set(
        await db.scalars(
            select(Membership.project_id).where(
                Membership.account_id == account.id, Membership.role == "project_admin"
            )
        )
    )


async def authorize(db: AsyncSession, actor: UUID, ids: set[UUID]) -> None:
    # Serialize overlapping invites even if the recipient has no account yet.
    selected = set(
        await db.scalars(
            select(Project.id)
            .where(Project.id.in_(ids))
            .order_by(Project.id)
            .with_for_update()
        )
    )
    admin = await db.scalar(
        select(Account.platform_admin).where(Account.id == actor).with_for_update()
    )
    if not admin:
        selected = set(
            await db.scalars(
                select(Membership.project_id)
                .where(
                    Membership.account_id == actor,
                    Membership.role == "project_admin",
                    Membership.project_id.in_(selected),
                )
                .order_by(Membership.project_id)
                .with_for_update()
            )
        )
    if not ids or selected != ids:
        raise ApplicationError(
            403, "Administrator access is required for every selected project"
        )


async def recipient(db: AsyncSession, email: str, ids: set[UUID]) -> Account | None:
    account = await db.scalar(
        select(Account)
        .where(Account.email == email)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if account and (
        account.platform_admin
        or await db.scalar(
            select(Membership.project_id)
            .where(Membership.account_id == account.id, Membership.project_id.in_(ids))
            .limit(1)
        )
    ):
        raise ApplicationError(
            409, "The recipient already has access to a selected project"
        )
    return account


async def view(
    db: AsyncSession,
    invitation: Invitation,
    grants: list[InvitationProject],
    delivery_status: DeliveryStatus,
) -> InvitationView:
    status = invitation.status
    if status == "pending" and aware(invitation.expires_at) <= utcnow():
        status = "expired"
    return InvitationView(
        id=invitation.id,
        email=invitation.email,
        projects=grants,
        created_at=aware(invitation.created_at),
        expires_at=aware(invitation.expires_at),
        generation=invitation.generation,
        status=status,
        delivery_status=await delivery_status(db, invitation),
        selection=InvitationSelection.model_validate(invitation.selection),
    )


async def directory(
    db: AsyncSession, principal: Principal, delivery_status: DeliveryStatus
) -> list[InvitationView]:
    allowed = await managed(db, principal.account)
    if not allowed:
        return []
    query = (
        select(Invitation)
        .where(
            Invitation.id.in_(
                select(InvitationGrant.invitation_id).where(
                    InvitationGrant.project_id.in_(allowed)
                )
            )
        )
        .order_by(Invitation.created_at.desc())
    )
    result = []
    for invitation in await db.scalars(query):
        grants = await projects(db, invitation)
        if len(grants) == invitation.grant_count and all(
            g.project_id in allowed for g in grants
        ):
            result.append(await view(db, invitation, grants, delivery_status))
    return result


async def locked(
    db: AsyncSession, identifier: UUID, generation: int, principal: Principal
) -> tuple[Invitation, list[InvitationProject]]:
    item = await db.get(Invitation, identifier, with_for_update=True)
    if item is None:
        raise ApplicationError(404, "Invitation not found")
    grants = await projects(db, item)
    if len(grants) != item.grant_count:
        raise ApplicationError(404, "Invitation not found")
    await authorize(db, principal.account.id, {g.project_id for g in grants})
    if item.generation != generation or item.status != "pending":
        raise ApplicationError(409, "Invitation changed. Reload before continuing.")
    return item, grants


async def send(
    db: AsyncSession,
    principal: Principal,
    runtime: ApplicationContext,
    payload: InvitationCreate | InvitationResend,
    identifier: UUID | None,
    queue: Queue,
) -> Invitation:
    if isinstance(payload, InvitationCreate):
        ids = {grant.project_id for grant in payload.projects}
        await authorize(db, principal.account.id, ids)
        item = Invitation(
            id=uuid4(),
            email=payload.email,
            grant_count=len(ids),
            generation=0,
            status="pending",
        )
    else:
        assert identifier is not None
        item, grants = await locked(db, identifier, payload.generation, principal)
        ids = {g.project_id for g in grants}
    if payload.selection.project_id not in ids:
        raise ApplicationError(422, "Choose settings from a selected project")
    await recipient(db, item.email, ids)
    if await db.scalar(
        select(Invitation.id)
        .join(InvitationGrant)
        .where(
            Invitation.email == item.email,
            Invitation.status == "pending",
            Invitation.expires_at > utcnow(),
            Invitation.id != item.id,
            InvitationGrant.project_id.in_(ids),
        )
        .limit(1)
    ):
        raise ApplicationError(
            409, "A pending invitation already includes a selected project"
        )
    token = secrets.token_urlsafe(32)
    item.inviter_id = principal.account.id
    item.generation += 1
    item.token_hash = digest(token)
    item.expires_at = utcnow() + LIFETIME
    item.selection = payload.selection.model_dump(mode="json")
    if isinstance(payload, InvitationCreate):
        db.add(item)
        await db.flush()
        db.add_all(
            InvitationGrant(invitation_id=item.id, project_id=g.project_id, role=g.role)
            for g in payload.projects
        )
    await db.flush()
    await queue(db, principal, runtime, item, token)
    audit(
        db,
        principal.account.id,
        "invitation.create" if item.generation == 1 else "invitation.resend",
        item.id,
    )
    await commit(db)
    return item


async def revoke(
    db: AsyncSession,
    principal: Principal,
    identifier: UUID,
    generation: int,
    cancel: Cancel,
) -> Invitation:
    item, _ = await locked(db, identifier, generation, principal)
    item.status = "revoked"
    item.revoked_at = utcnow()
    await cancel(db, item)
    audit(db, principal.account.id, "invitation.revoke", item.id)
    await commit(db)
    return item


async def lookup(
    db: AsyncSession, token: str, lock: bool = False
) -> tuple[Invitation, list[InvitationProject]]:
    query = select(Invitation).where(Invitation.token_hash == digest(token))
    item = await db.scalar(query.with_for_update() if lock else query)
    if item is None or item.status != "pending" or aware(item.expires_at) <= utcnow():
        raise ApplicationError(410, INVALID)
    grants = await projects(db, item)
    if not grants or len(grants) != item.grant_count:
        raise ApplicationError(410, INVALID)
    return item, grants


async def inspect(db: AsyncSession, token: str) -> InvitationPreview:
    item, grants = await lookup(db, token)
    existing = await db.scalar(select(Account.id).where(Account.email == item.email))
    return InvitationPreview(
        email=item.email,
        projects=grants,
        expires_at=aware(item.expires_at),
        existing_account=existing is not None,
    )


async def accept(
    db: AsyncSession,
    principal: Principal | None,
    runtime: ApplicationContext,
    payload: InvitationAccept,
    cancel: Cancel,
) -> None:
    item, grants = await lookup(db, payload.token, lock=True)
    ids = {grant.project_id for grant in grants}
    await authorize(db, item.inviter_id, ids)
    if principal and principal.account.email != item.email:
        raise ApplicationError(403, "Sign in with the invited email address")
    account = await recipient(db, item.email, ids)
    if account:
        if not principal or principal.account.id != account.id:
            raise ApplicationError(
                409,
                "This account already exists. Sign in with the invited email address.",
            )
        if payload.password is not None or payload.display_name is not None:
            raise ApplicationError(
                422, "Confirm existing account access without changing credentials"
            )
    else:
        if not payload.display_name or not payload.password:
            raise ApplicationError(
                422, "Enter a name and password to create your account"
            )
        async with runtime.password_slots:
            encoded = await hash_password(payload.password)
        account = Account(
            id=uuid4(),
            email=item.email,
            display_name=payload.display_name,
            password_hash=encoded,
            platform_admin=False,
        )
        db.add(account)
        try:
            await db.flush()
        except IntegrityError:
            await db.rollback()
            raise ApplicationError(
                409,
                "Account created concurrently. Sign in with the invited email address.",
            ) from None
        audit(db, account.id, "account.create", account.id)
    now = utcnow()
    claimed = await db.scalar(
        update(Invitation)
        .where(
            Invitation.id == item.id,
            Invitation.status == "pending",
            Invitation.expires_at > now,
            Invitation.token_hash == digest(payload.token),
        )
        .values(status="accepted", accepted_at=now)
        .execution_options(synchronize_session="fetch")
        .returning(Invitation.id)
    )
    if claimed is None:
        raise ApplicationError(410, INVALID)
    await cancel(db, item)
    for grant in grants:
        db.add(
            Membership(
                account_id=account.id, project_id=grant.project_id, role=grant.role
            )
        )
        audit(db, account.id, "membership.create", account.id, grant.project_id)
    audit(db, account.id, "invitation.accept", item.id)
    await commit(db, CONFLICT)

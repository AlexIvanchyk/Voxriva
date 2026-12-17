from uuid import UUID

from fastapi import APIRouter, Request

from backend.app.features.identity.dependencies import (
    Database,
    PrincipalDependency,
    session_principal,
)
from backend.app.features.identity.router import throttle
from backend.app.features.identity.service import cookie_name
from backend.app.features.notifications import dashboard_mail
from backend.app.features.projects import invitations_service as service
from backend.app.features.projects.invitations_schemas import (
    InvitationAccept,
    InvitationAction,
    InvitationCreate,
    InvitationPreview,
    InvitationResend,
    InvitationToken,
    InvitationView,
)
from backend.app.infrastructure.errors import ApplicationError
from backend.app.infrastructure.http import application_context

router = APIRouter(prefix="/api/v1/invitations", tags=["Member invitations"])


@router.get("")
async def directory(
    db: Database, principal: PrincipalDependency
) -> list[InvitationView]:
    return await service.directory(db, principal, dashboard_mail.delivery_status)


@router.post("", status_code=201)
async def invite(
    payload: InvitationCreate,
    request: Request,
    db: Database,
    principal: PrincipalDependency,
) -> InvitationView:
    throttle(request, "invitation-send", 20)
    item = await service.send(
        db,
        principal,
        application_context(request),
        payload,
        None,
        dashboard_mail.queue_invitation,
    )
    return await service.view(
        db, item, await service.projects(db, item), dashboard_mail.delivery_status
    )


@router.post("/{invitation_id}/resend")
async def resend(
    invitation_id: UUID,
    payload: InvitationResend,
    request: Request,
    db: Database,
    principal: PrincipalDependency,
) -> InvitationView:
    throttle(request, "invitation-send", 20)
    item = await service.send(
        db,
        principal,
        application_context(request),
        payload,
        invitation_id,
        dashboard_mail.queue_invitation,
    )
    return await service.view(
        db, item, await service.projects(db, item), dashboard_mail.delivery_status
    )


@router.post("/{invitation_id}/revoke")
async def revoke(
    invitation_id: UUID,
    payload: InvitationAction,
    db: Database,
    principal: PrincipalDependency,
) -> InvitationView:
    item = await service.revoke(
        db,
        principal,
        invitation_id,
        payload.generation,
        dashboard_mail.cancel_invitation,
    )
    return await service.view(
        db, item, await service.projects(db, item), dashboard_mail.delivery_status
    )


def dashboard(request: Request) -> None:
    if request.headers.get("X-Voxriva-Client") != "dashboard":
        raise ApplicationError(403, "Dashboard request header required")
    throttle(request, "invitation-link", 60)


@router.post("/inspect")
async def inspect(
    payload: InvitationToken, request: Request, db: Database
) -> InvitationPreview:
    dashboard(request)
    return await service.inspect(db, payload.token)


@router.post("/accept")
async def accept(
    payload: InvitationAccept, request: Request, db: Database
) -> dict[str, str]:
    dashboard(request)
    runtime = application_context(request)
    principal = None
    if request.cookies.get(cookie_name(runtime.settings)):
        principal = await session_principal(request, db)
    await service.accept(
        db, principal, runtime, payload, dashboard_mail.cancel_invitation
    )
    return {"status": "accepted"}

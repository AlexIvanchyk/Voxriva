from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from backend.app.features.identity.schemas import Email, Password
from backend.app.features.projects.members_schemas import ProjectGrant


class InvitationSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider_revision_id: UUID
    template_version_id: UUID | None = None
    locale: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=35)
    ] = "en"
    project_id: UUID


class InvitationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: Email
    projects: list[ProjectGrant] = Field(min_length=1, max_length=100)
    selection: InvitationSelection

    @model_validator(mode="after")
    def unique_projects(self) -> "InvitationCreate":
        if len({grant.project_id for grant in self.projects}) != len(self.projects):
            raise ValueError("Select each project only once")
        return self


class InvitationAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    generation: int = Field(ge=1)


class InvitationResend(InvitationAction):
    selection: InvitationSelection


class InvitationToken(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{43}$")]


class InvitationAccept(InvitationToken):
    display_name: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
        ]
        | None
    ) = None
    password: Password | None = None


class InvitationProject(ProjectGrant):
    project_name: str


class InvitationDetails(BaseModel):
    email: str
    projects: list[InvitationProject]
    expires_at: datetime


class InvitationPreview(InvitationDetails):
    existing_account: bool


class InvitationView(InvitationDetails):
    id: UUID
    generation: int
    status: str
    created_at: datetime
    delivery_status: str
    selection: InvitationSelection

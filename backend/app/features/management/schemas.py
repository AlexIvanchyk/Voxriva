import re
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from backend.app.features.deployments.schemas import (
    ChangeInput,
    DeployInput,
    PromoteInput,
)
from backend.app.features.templates.rendering import DraftContent

AUTHORING_PATH = "/api/v1/template-authoring"
MAX_AUTHORING_BODY_BYTES = 6_000_000
MANAGEMENT_TOKEN_FORMAT = re.compile(r"vxm_[A-Za-z0-9_-]{43}")
CredentialScope = Literal[
    "templates:read",
    "templates:write",
    "templates:publish",
    "templates:deploy",
    "templates:manage",
    "templates:global",
]


class CredentialInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    project_ids: list[UUID] = Field(max_length=100)
    scopes: list[CredentialScope] = Field(default=["templates:read"], max_length=6)
    expires_in_days: int = Field(default=30, ge=1, le=90)

    @model_validator(mode="after")
    def unique_scopes(self) -> "CredentialInput":
        if "templates:read" not in self.scopes:
            raise ValueError("templates:read is required")
        if not self.project_ids and "templates:global" not in self.scopes:
            raise ValueError("Select at least one project")
        if len(set(self.project_ids)) != len(self.project_ids) or len(
            set(self.scopes)
        ) != len(self.scopes):
            raise ValueError("Duplicate project or scope")
        return self


class CredentialView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    project_ids: list[UUID]
    scopes: list[str]
    expires_at: datetime
    revoked_at: datetime | None
    created_at: datetime


class IssuedCredential(BaseModel):
    credential: CredentialView
    token: str


class RolloutTarget(ChangeInput):
    expected_effective_version_id: UUID | None


class VersionRollout(DeployInput):
    expected_effective_version_id: UUID | None


class PromoteRollout(PromoteInput):
    target: RolloutTarget


class DraftChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    template_id: UUID
    branch_id: UUID
    expected_revision: int = Field(ge=1)
    draft: DraftContent
    allow_invalid_preview: bool = Field(
        default=False, exclude_if=lambda value: not value
    )
    project_id: UUID | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    environment_id: UUID | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class ChangeSet(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[DraftChange] = Field(min_length=1, max_length=20)

    @model_validator(mode="after")
    def unique_branches(self) -> "ChangeSet":
        keys = [(item.template_id, item.branch_id) for item in self.items]
        if len(keys) != len(set(keys)):
            raise ValueError("Each branch may occur once")
        if len(self.model_dump_json().encode()) > MAX_AUTHORING_BODY_BYTES:
            raise ValueError("Change set exceeds 6 MB")
        return self

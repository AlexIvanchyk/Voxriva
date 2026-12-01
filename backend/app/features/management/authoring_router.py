"""HTTP boundary for scoped template authoring."""

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy.exc import SQLAlchemyError

from backend.app.features.deployments.schemas import FallbackInput
from backend.app.features.management.authoring_service import Authoring, failure
from backend.app.features.management.schemas import (
    AUTHORING_PATH,
    MAX_AUTHORING_BODY_BYTES,
    ChangeSet,
    PromoteRollout,
    RolloutTarget,
    VersionRollout,
)
from backend.app.features.management.service import authenticate
from backend.app.features.templates.images import ImageContent
from backend.app.features.templates.locales import Locale
from backend.app.features.templates.schemas import (
    PreviewInput,
    ProjectBindings,
    RenameInput,
    TemplateInput,
)
from backend.app.features.templates.versions_schemas import (
    BranchInput,
    LanguageInput,
    PrimaryLanguageInput,
    PublishInput,
)
from backend.app.infrastructure.errors import ApplicationError
from backend.app.infrastructure.http import application_context

router = APIRouter(prefix=AUTHORING_PATH, tags=["Scoped template authoring"])
Bearer = Annotated[
    HTTPAuthorizationCredentials | None, Depends(HTTPBearer(auto_error=False))
]


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ListTemplates(Arguments):
    project_id: UUID | None = None
    query: str = ""
    offset: int = 0
    limit: int = 50
    is_layout: bool | None = None


class TemplateArguments(Arguments):
    template_id: UUID


class GetTemplate(TemplateArguments):
    branch_id: UUID | None = None


class GetVersion(TemplateArguments):
    version_id: UUID


class DiffVersions(TemplateArguments):
    before: UUID
    after: UUID


class CreateTemplate(Arguments):
    payload: TemplateInput


class AddLanguage(TemplateArguments):
    payload: LanguageInput


class CreateBranch(TemplateArguments):
    payload: BranchInput


class Preview(TemplateArguments):
    payload: PreviewInput
    version_id: UUID | None = None


class PlanChanges(Arguments):
    changes: ChangeSet


class ApplyChanges(PlanChanges):
    confirmed_plan_hash: str
    confirm: bool = False


class ProjectArguments(Arguments):
    project_id: UUID


class ConfirmedTemplate(TemplateArguments):
    confirm: bool = False


class BindProjects(ConfirmedTemplate):
    payload: ProjectBindings


class PrimaryLanguage(ConfirmedTemplate):
    payload: PrimaryLanguageInput


class RenameVariable(TemplateArguments):
    payload: RenameInput


class ValidateImage(TemplateArguments):
    payload: ImageContent


class Publish(ConfirmedTemplate):
    payload: PublishInput


class DeploymentMatrix(TemplateArguments):
    locale: Locale = "en"


class ResolveDeployment(DeploymentMatrix):
    project_id: UUID
    environment_id: UUID


class Deploy(ConfirmedTemplate):
    payload: VersionRollout


class Promote(ConfirmedTemplate):
    payload: PromoteRollout


class Clear(ConfirmedTemplate):
    payload: RolloutTarget


class Fallback(ConfirmedTemplate):
    payload: FallbackInput


OPERATIONS: dict[str, type[Arguments]] = {
    "list_projects": Arguments,
    "list_environments": ProjectArguments,
    "list_templates": ListTemplates,
    "get_template": GetTemplate,
    "list_branches": TemplateArguments,
    "list_versions": TemplateArguments,
    "get_version": GetVersion,
    "diff_versions": DiffVersions,
    "create_template": CreateTemplate,
    "add_language": AddLanguage,
    "create_branch": CreateBranch,
    "preview": Preview,
    "plan_changes": PlanChanges,
    "apply_changes": ApplyChanges,
    "layout_options": TemplateArguments,
    "bind_projects": BindProjects,
    "delete_template": ConfirmedTemplate,
    "set_primary_language": PrimaryLanguage,
    "rename_variable": RenameVariable,
    "validate_image": ValidateImage,
    "publish": Publish,
    "list_deployments": DeploymentMatrix,
    "resolve_deployment": ResolveDeployment,
    "deploy": Deploy,
    "promote": Promote,
    "rollback": Deploy,
    "clear_deployment": Clear,
    "set_fallback": Fallback,
}


async def require_credential(request: Request, bearer: Bearer) -> str:
    if bearer is None:
        raise ApplicationError(401, "Invalid management credential")
    factory = request.app.state.session_factory
    if factory is None:
        raise ApplicationError(503, "Authoring database unavailable")
    try:
        async with factory() as db:
            await authenticate(bearer.credentials, db, request.app.state.settings)
    except SQLAlchemyError as error:
        raise ApplicationError(503, "Authoring database unavailable") from error
    return bearer.credentials


@router.get("/credential", status_code=204)
async def check_credential(request: Request, bearer: Bearer) -> Response:
    try:
        await require_credential(request, bearer)
    except ApplicationError as error:
        if error.status_code != 401:
            raise
        raise ApplicationError(
            error.status_code, error.detail, headers={"WWW-Authenticate": "Bearer"}
        ) from error
    return Response(status_code=204)


@router.post("/{operation}")
async def run_operation(
    operation: str,
    request: Request,
    response: Response,
    bearer: Bearer,
) -> dict[str, Any]:
    try:
        token = await require_credential(request, bearer)
        schema = OPERATIONS.get(operation)
        if schema is None:
            raise ApplicationError(404, "Unknown authoring operation")
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_AUTHORING_BODY_BYTES:
                raise ApplicationError(413, "Authoring request exceeds 6 MB")
            body.extend(chunk)
        validated = schema.model_validate_json(body)
    except (ApplicationError, ValidationError) as error:
        result = failure(error)
    else:
        # Recheck credentials in the operation's session after the body upload.
        result = await Authoring(
            request.app.state.session_factory, application_context(request)
        ).call(token, operation, **dict(validated))
    response.status_code = result.get("status", 200)
    if response.status_code == 401:
        response.headers["WWW-Authenticate"] = "Bearer"
    return result

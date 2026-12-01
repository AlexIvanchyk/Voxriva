"""Transport-independent MCP authoring workflows; writes use domain services."""

import difflib
import hashlib
import hmac
import json
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ValidationError
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from backend.app.features.deployments import service as deployments
from backend.app.features.deployments.schemas import ScopeInput
from backend.app.features.identity.schemas import Principal
from backend.app.features.management.schemas import ChangeSet
from backend.app.features.management.service import (
    Author,
    authenticate,
    template_access,
)
from backend.app.features.projects import service as projects
from backend.app.features.projects.schemas import NamedResource
from backend.app.features.templates import service as templates
from backend.app.features.templates import versions_service as versions
from backend.app.features.templates.layouts import preview_scope
from backend.app.features.templates.schemas import (
    DraftUpdate,
    PreviewInput,
    TemplateInput,
    TemplateView,
)
from backend.app.features.templates.versions_schemas import BranchInput, LanguageInput
from backend.app.infrastructure.context import ApplicationContext
from backend.app.infrastructure.errors import ApplicationError


def encoded(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, list):
        return [encoded(item) for item in value]
    return value


def failure(error: ApplicationError | ValidationError) -> dict[str, Any]:
    if isinstance(error, ValidationError):
        # Pydantic's default errors include the supplied input; never reflect it.
        return {
            "ok": False,
            "status": 422,
            "error": "Invalid tool input",
            "issues": [
                {"path": list(issue["loc"]), "type": issue["type"]}
                for issue in error.errors()
            ],
        }
    return {"ok": False, "status": error.status_code, "error": error.detail}


def plan_hash(changes: ChangeSet) -> str:
    canonical = json.dumps(
        changes.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


CONFIRMED_OPERATIONS = {
    "bind_projects",
    "delete_template",
    "set_primary_language",
    "publish",
    "deploy",
    "promote",
    "rollback",
    "clear_deployment",
    "set_fallback",
}
ROLLOUTS: dict[
    str, Callable[[UUID, Any, AsyncSession, Principal], Awaitable[dict[str, object]]]
] = {
    "deploy": deployments.deploy,
    "promote": deployments.promote,
    "rollback": deployments.rollback,
    "clear_deployment": deployments.clear,
}


def scoped_template(result: TemplateView, author: Author) -> TemplateView:
    result.projects = [p for p in result.projects if p.id in author.project_ids]
    covers_bindings = result.project_count == len(result.projects)
    can_write = "templates:write" in author.credential.scopes and covers_bindings
    result.editable = result.editable and can_write
    result.manage_bindings = (
        result.manage_bindings
        and covers_bindings
        and "templates:manage" in author.credential.scopes
    )
    return result


async def check_preview_target(
    db: AsyncSession,
    author: Author,
    template_id: UUID,
    project_id: UUID | None,
    environment_id: UUID | None,
) -> None:
    if project_id is not None or environment_id is not None:
        await preview_scope(
            db, author.principal, template_id, "en", project_id, environment_id
        )


class Authoring:
    def __init__(
        self, factory: async_sessionmaker[AsyncSession], runtime: ApplicationContext
    ):
        self.factory = factory
        self.runtime = runtime

    async def call(
        self, token: str, operation: str, **arguments: Any
    ) -> dict[str, Any]:
        try:
            if operation in {"plan_changes", "apply_changes"}:
                async with self.factory() as db:
                    await authenticate(token, db, self.runtime.settings)
                return await self.batch(
                    token, apply=operation == "apply_changes", **arguments
                )
            async with self.factory() as db:
                author = await authenticate(token, db, self.runtime.settings)
                return {
                    "ok": True,
                    "result": encoded(
                        await self.execute(db, author, operation, arguments)
                    ),
                }
        except (ApplicationError, ValidationError) as error:
            return failure(error)
        except SQLAlchemyError:
            return {
                "ok": False,
                "status": 503,
                "error": "Database unavailable; re-read before retrying a write",
            }

    async def execute(
        self, db: AsyncSession, author: Author, operation: str, args: dict[str, Any]
    ) -> Any:
        principal = author.principal
        if operation in CONFIRMED_OPERATIONS and not args["confirm"]:
            raise ApplicationError(422, "Explicit user confirmation is required")
        if operation == "list_projects":
            return await projects.list_projects(principal, db)
        if operation == "list_environments":
            return [
                NamedResource.model_validate(item)
                for item in await projects.list_envs(args["project_id"], principal, db)
            ]
        if operation == "list_templates":
            requested = args.get("project_id")
            if requested is not None and requested not in author.project_ids:
                raise ApplicationError(403, "Project outside credential scope")
            query = args.get("query", "").casefold()
            is_layout = args.get("is_layout")
            offset, limit = args.get("offset", 0), args.get("limit", 50)
            if not 0 <= offset or not 1 <= limit <= 100 or len(query) > 200:
                raise ApplicationError(
                    422, "Use offset >= 0, limit 1–100, query <= 200 characters"
                )
            results = await templates.list_templates(db, principal, requested)
            visible = []
            for item in results:
                if is_layout is not None and item.is_layout != is_layout:
                    continue
                if query not in f"{item.name} {item.key}".casefold():
                    continue
                try:
                    await template_access(db, author, item.id)
                except ApplicationError as error:
                    if error.status_code == 404:
                        continue
                    raise
                visible.append(
                    scoped_template(item, author).model_dump(
                        mode="json", exclude={"draft"}
                    )
                )
            return {
                "items": visible[offset : offset + limit],
                "total": len(visible),
                "offset": offset,
            }
        if operation == "create_template":
            author.require_write()
            payload = TemplateInput.model_validate(args["payload"])
            if (not payload.project_ids and not author.global_access) or not (
                set(payload.project_ids) <= author.project_ids
            ):
                raise ApplicationError(403, "Connect only projects in credential scope")
            if payload.draft.layout:
                await template_access(db, author, payload.draft.layout.template_id)
            return scoped_template(
                await templates.create_template(payload, db, principal), author
            )
        template_id = args["template_id"]
        write_draft = operation in {
            "add_language",
            "create_branch",
            "set_primary_language",
            "rename_variable",
            "validate_image",
        } or (operation == "preview" and args["payload"].draft is not None)
        if write_draft:
            author.require_write()
        if operation in {"bind_projects", "delete_template"}:
            author.require("templates:manage")
        if operation == "publish":
            author.require("templates:publish")
        if operation in ROLLOUTS or operation == "set_fallback":
            author.require("templates:deploy")
        rollout_targets: list[ScopeInput] = []
        if operation in ROLLOUTS:
            payload = args["payload"]
            rollout_targets = (
                [payload.source, payload.target]
                if operation == "promote"
                else [payload]
            )
        global_rollout = any(target.scope == "global" for target in rollout_targets)
        if global_rollout and not author.global_access:
            raise ApplicationError(
                403,
                "Global rollout requires installation administrator access and templates:global",
            )
        template = await template_access(
            db,
            author,
            template_id,
            write=write_draft or operation == "publish",
            manage=global_rollout
            or operation in {"bind_projects", "delete_template", "set_fallback"},
            lock=operation in ROLLOUTS,
        )
        if operation in ROLLOUTS:
            for target in rollout_targets:
                await deployments.authorize_scope(db, principal, template, target)
            return await ROLLOUTS[operation](
                template_id, args["payload"], db, principal
            )
        if operation == "get_template":
            return scoped_template(
                await templates.get_template(
                    template_id, db, principal, args["branch_id"]
                ),
                author,
            )
        if operation == "bind_projects":
            binding = args["payload"]
            if (not binding.project_ids and not author.global_access) or not (
                set(binding.project_ids) <= author.project_ids
            ):
                raise ApplicationError(403, "Connect only projects in credential scope")
            return scoped_template(
                await templates.bind_projects(template_id, binding, db, principal),
                author,
            )
        if operation == "delete_template":
            await templates.delete_template(template_id, db, principal)
            return {"deleted": True}
        if operation == "layout_options":
            return await templates.layout_options(template_id, db, principal)
        if operation == "set_primary_language":
            return await versions.primary_language(
                template_id, args["payload"], db, principal
            )
        if operation == "rename_variable":
            return await templates.rename_variable(
                template_id, args["payload"], self.runtime, db, principal
            )
        if operation == "validate_image":
            return {
                "valid": True,
                "media_type": args["payload"].media_type,
                "cid": args["payload"].cid,
            }
        if operation == "list_deployments":
            matrix = await deployments.matrix(
                template_id, db, principal, args["locale"]
            )
            if "templates:deploy" not in author.credential.scopes:
                for row in matrix.rows:
                    row.editable = False
            else:
                current = await templates.view(db, principal, template)
                for row in matrix.rows:
                    if row.scope == "global" and not all(
                        project.id in author.project_ids for project in current.projects
                    ):
                        row.editable = False
            return matrix
        if operation == "resolve_deployment":
            return await deployments.resolve(
                args["project_id"],
                args["environment_id"],
                template_id,
                db,
                principal,
                args["locale"],
            )
        if operation == "set_fallback":
            return await deployments.fallback(
                template_id, args["payload"], db, principal
            )
        if operation == "list_branches":
            return await versions.branches(template_id, db, principal)
        if operation == "list_versions":
            return await versions.versions(template_id, db, principal)
        if operation == "get_version":
            return await versions.get_version(
                template_id, args["version_id"], db, principal
            )
        if operation == "diff_versions":
            comparison = await versions.diff(
                template_id, args["before"], args["after"], db, principal
            )
            return {key: encoded(value) for key, value in comparison.items()}
        if operation == "add_language":
            return await versions.add_language(
                template_id,
                LanguageInput.model_validate(args["payload"]),
                db,
                principal,
            )
        if operation == "create_branch":
            return await versions.fork(
                template_id, BranchInput.model_validate(args["payload"]), db, principal
            )
        if operation == "preview":
            payload = args["payload"]
            await check_preview_target(
                db, author, template_id, payload.project_id, payload.environment_id
            )
            if payload.draft and payload.draft.layout:
                await template_access(db, author, payload.draft.layout.template_id)
            if args["version_id"] is not None:
                return await versions.version_preview(
                    template_id,
                    args["version_id"],
                    args["payload"],
                    self.runtime,
                    db,
                    principal,
                )
            return await templates.preview(
                template_id, args["payload"], self.runtime, db, principal
            )
        if operation == "publish":
            payload = args["payload"]
            await check_preview_target(
                db, author, template_id, payload.project_id, payload.environment_id
            )
            return await versions.publish(
                template_id, payload, self.runtime, db, principal
            )
        raise ApplicationError(422, "Unknown authoring operation")

    async def batch(
        self,
        token: str,
        changes: ChangeSet,
        apply: bool,
        confirmed_plan_hash: str = "",
        confirm: bool = False,
    ) -> dict[str, Any]:
        digest = plan_hash(changes)
        if apply and (
            not confirm
            or not confirmed_plan_hash.isascii()
            or not hmac.compare_digest(digest, confirmed_plan_hash)
        ):
            raise ApplicationError(
                422, "Explicit confirmation and the unchanged plan hash are required"
            )
        # No batch-wide transaction: each item uses the same domain save transaction
        # as the dashboard. Results are ordered, explicit and never all-or-nothing.
        results = []
        for change in changes.items:
            writing = False
            identity = {
                "template_id": str(change.template_id),
                "branch_id": str(change.branch_id),
            }
            try:
                async with self.factory() as db:
                    author = await authenticate(token, db, self.runtime.settings)
                    author.require_write()
                    item = await template_access(
                        db, author, change.template_id, write=True
                    )
                    await check_preview_target(
                        db,
                        author,
                        change.template_id,
                        change.project_id,
                        change.environment_id,
                    )
                    if change.draft.layout:
                        await template_access(
                            db, author, change.draft.layout.template_id
                        )
                    current = await templates.get_template(
                        change.template_id, db, author.principal, change.branch_id
                    )
                    if current.draft_revision != change.expected_revision:
                        raise ApplicationError(
                            409,
                            "Draft revision conflict; read the branch and prepare a new plan",
                        )
                    await templates.validate_draft(
                        db, author.principal, item, change.draft, current.locale
                    )
                    preview_error = False
                    try:
                        report = await templates.preview(
                            change.template_id,
                            PreviewInput(
                                draft=change.draft,
                                branch_id=change.branch_id,
                                project_id=change.project_id,
                                environment_id=change.environment_id,
                            ),
                            self.runtime,
                            db,
                            author.principal,
                        )
                        preview_error = bool(report.errors)
                        preview = encoded(report)
                    except ApplicationError as error:
                        if error.status_code != 422 or not change.allow_invalid_preview:
                            raise
                        preview_error = True
                        preview = failure(error)
                    can_save = not preview_error or change.allow_invalid_preview
                    if apply:
                        if not can_save:
                            results.append(
                                {
                                    **identity,
                                    "ok": False,
                                    "status": 422,
                                    "state": "invalid",
                                    "preview": preview,
                                }
                            )
                            continue
                        writing = True
                        saved = await templates.save_draft(
                            change.template_id,
                            DraftUpdate(
                                draft=change.draft,
                                branch_id=change.branch_id,
                                expected_revision=change.expected_revision,
                            ),
                            db,
                            author.principal,
                        )
                        results.append(
                            {
                                **identity,
                                "ok": True,
                                "state": "saved",
                                "draft_revision": saved.draft_revision,
                                **({"preview": preview} if preview_error else {}),
                            }
                        )
                    else:
                        before = json.dumps(
                            current.draft.model_dump(),
                            sort_keys=True,
                            indent=2,
                            ensure_ascii=False,
                        ).splitlines()
                        after = json.dumps(
                            change.draft.model_dump(),
                            sort_keys=True,
                            indent=2,
                            ensure_ascii=False,
                        ).splitlines()
                        results.append(
                            {
                                **identity,
                                "ok": can_save,
                                "state": "planned",
                                "expected_revision": change.expected_revision,
                                "diff": "\n".join(
                                    difflib.unified_diff(
                                        before,
                                        after,
                                        fromfile="saved",
                                        tofile="proposed",
                                    )
                                ),
                                "preview": preview,
                            }
                        )
            except (ApplicationError, ValidationError) as error:
                if writing and not (
                    isinstance(error, ApplicationError) and error.status_code == 409
                ):
                    results.append(
                        {
                            **identity,
                            "ok": False,
                            "status": 500,
                            "state": "unknown",
                            "error": "Save outcome uncertain; re-read this branch before retrying",
                        }
                    )
                    continue
                results.append(
                    {
                        **identity,
                        **failure(error),
                        "state": "conflict"
                        if isinstance(error, ApplicationError)
                        and error.status_code == 409
                        else "error",
                    }
                )
            except SQLAlchemyError:
                # A lost commit acknowledgement cannot safely be reported as an
                # unsaved item. The caller must re-read the exact branch revision.
                results.append(
                    {
                        **identity,
                        "ok": False,
                        "status": 503,
                        "state": "unknown",
                        "error": "Database failure; re-read this branch before retrying",
                    }
                )
            except Exception:
                # Preserve earlier committed item results even if an unexpected
                # renderer/service failure happens here, including after commit.
                # Do not echo exception text or submitted values.
                results.append(
                    {
                        **identity,
                        "ok": False,
                        "status": 500,
                        "state": "unknown",
                        "error": "Authoring failed; re-read this branch before retrying",
                    }
                )
        return {
            "ok": all(item["ok"] for item in results),
            "mode": "apply" if apply else "plan",
            "plan_hash": digest,
            "atomic": False,
            "items": results,
        }

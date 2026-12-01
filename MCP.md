# Template authoring through MCP

Ask your AI client to find templates, propose changes across languages and show
diffs with rendered previews. Review the proposal, then explicitly save the
approved drafts. Publishing and deploying through MCP require separate
confirmation, credential scopes and live roles.

For example: “Update the welcome email's wording in English and Ukrainian.
Preserve its variable contract and show both diffs and previews before saving.”
Your AI client supplies the model and proposed content; Voxriva supplies scoped
access, validation, previews and revision-checked draft operations.

Start with the [MCP walkthrough](docs/journeys/mcp.md) for setup and a first
read using the tested Python MCP client. This page is the detailed reference.
The API-backed MCP service in this checkout forwards the caller's management
credential to the Voxriva API. The API owns database access, rendering, and audit
records. A published release uses the runtime configuration in its own bundle.

## Start with the latest release

Select the latest published release that includes an operator bundle. It ships
Compose files pinned to the matching application and MCP images. Follow the
[prebuilt quickstart](docs/journeys/mcp.md#start-with-prebuilt-images) to verify
the bundle, pull the images and start MCP without a source checkout or build.

For an existing installation, use the overlay from the same release as its API.
The overlay carries that release's MCP configuration, including the connection
settings required by the image.

## Connect your client

The endpoint is `http://127.0.0.1:8001/mcp` (set `VOXRIVA_MCP_PORT` to change the
loopback port). Configure a client that supports **Streamable HTTP and a custom
Authorization header**:

```json
{
  "url": "http://127.0.0.1:8001/mcp",
  "headers": {"Authorization": "Bearer <your-management-token>"}
}
```

This is the transport configuration, not a universal client-specific config file.
The official Python SDK 2.3.0 is the tested client. Other clients require their own
connection check. This release supports pre-issued static bearer credentials;
it does **not** implement an OAuth authorization server, OAuth discovery or an
interactive OAuth consent flow. OAuth-only connectors cannot connect yet.

## Build from source for development

To test changes from this checkout, build the application and MCP images together:

```sh
docker compose -f compose.yaml -f compose.mcp.yaml up -d --build redis api mcp
```

To run the HTTP service without Compose, install the MCP extra and point it at
the API from the same release:

```sh
python -m pip install -c requirements-runtime.lock -c requirements-mcp.lock '.[mcp]'
VOXRIVA_MCP_API_URL=http://127.0.0.1:8080 python -m backend.mcp_server
```

The API URL is an HTTP(S) origin with no path or query. Compose uses
`http://api:8000`. Set `VOXRIVA_MCP_PUBLIC_URL` to the full client-facing URL
ending in `/mcp` if clients connect through a different host, port, or proxy.

## Issue, inspect and revoke access

Delivery keys (`vxk_…`) only authorize delivery and are rejected by MCP. Management
credentials (`vxm_…`) belong to an existing dashboard account and require
`templates:read`. Choose explicit projects. Installation administrators may opt
in to `templates:global`, which allows a credential without project IDs. Tokens
expire in 1–90 days (30 by default). Only SHA-256 hashes are stored. The plaintext
token is returned once at issue time.

Issue credentials through the account-authenticated CLI, the session/CSRF-protected
management API or **API keys → Purpose → Template / MCP**. The API is
`GET/POST /api/v1/management-credentials` and
`DELETE /api/v1/management-credentials/{id}`. Issuance returns plaintext once;
listing returns metadata, never hashes or saved plaintext. Users list/revoke
their own credentials; installation administrators may revoke a known ID.

Select projects, scopes and an expiry. Current account roles constrain issuance
and every later operation. Viewers can issue read credentials. Writing and
publishing use separate `templates:write` and `templates:publish` scopes and need
template editor access. `templates:deploy` and `templates:manage` need project
administrator access. Selecting all projects captures the current IDs. Shared
draft writes and publication require access and credential coverage in every
connection.

The endpoint is deployment-specific: local Compose uses a separate loopback
port; production may route `/mcp` on the dashboard host. There is no automatic
OAuth login. The UI one-time secret dialog and secondary instructions are in
the [credentials reference](docs/credentials.md).

The password-prompted CLI remains an alternative for local administration:

```sh
.venv/bin/python -m backend.mcp_credentials --url http://127.0.0.1:8080 \
  --email editor@example.test issue --name 'My AI editor' \
  --project '<project-uuid>' --write --days 30 --output /private/tmp/voxriva-mcp-token

.venv/bin/python -m backend.mcp_credentials --url http://127.0.0.1:8080 \
  --email editor@example.test list

.venv/bin/python -m backend.mcp_credentials --url http://127.0.0.1:8080 \
  --email editor@example.test revoke '<credential-uuid>'
```

Repeat `--project` for each allowed project; omit `--write` for read-only access.
Use your actual account, project IDs and a private token path. The command uses
dashboard login, the existing CSRF token, and logout. It writes a new token file
with mode 0600, refuses to overwrite an existing file and never prints the token.
Configure the client's secret store/header from this file; do not commit it.
Use HTTPS except for loopback development.

For an MFA-enabled account the CLI also prompts for an authenticator/recovery
code. Complete any required initial enrollment in the dashboard first. When the
installation requires MFA, MCP also rejects credentials for unenrolled accounts.

The corresponding session/CSRF-protected management API is
`GET/POST /api/v1/management-credentials` and
`DELETE /api/v1/management-credentials/{id}`. Users list and revoke their own
credentials; installation admins can also revoke a known credential ID.
Listing never returns hashes or plaintext. Issuance/revocation and domain writes
produce audit events without bearer values. A new credential cannot give a user
roles they do not hold.

Each request and each batch item reloads the credential and account. Current
membership/role rules are checked by the existing domain services. Revocation,
expiry, account deletion or membership removal therefore affects subsequent calls,
including calls on an already-connected client. Revocation cannot undo an already
committed save or cancel a transaction already in progress.

A shared template is readable through at least one connected project both in the
credential and in the user's live access. Writing requires editor/admin access
and credential coverage in **every** connected project. Credential responses hide
project identities outside the credential scope. Accessing installation-only
templates requires an installation administrator and `templates:global`.

## Tools and editing workflow

| Tool | Purpose |
| --- | --- |
| `list_templates` | Paginated metadata, project and layout filters, name/key search |
| `get_template` | Full saved draft, exact branch ID, locale and revision |
| `list_branches` | All languages/branches, revisions, published heads and lineage |
| `list_versions`, `get_version`, `diff_versions` | Immutable history and contract comparison |
| `create_template` | Explicitly create a scoped template and initial main draft |
| `add_language` | Blank language or copy of a saved branch at an expected revision |
| `create_branch` | Fork a published version with recorded source lineage |
| `preview` | Validate/render saved draft, unsaved proposal or immutable version |
| `plan_changes` | Side-effect-free unified diffs and previews for draft replacements |
| `apply_changes` | Explicitly save the reviewed replacements with revision checks |
| `list_projects`, `list_environments` | Discover targets within credential scope |
| `layout_options`, `rename_variable`, `validate_image` | Inspect layout choices and validate proposed content |
| `bind_projects`, `set_primary_language`, `delete_template` | Manage the template library with explicit confirmation |
| `publish` | Publish an exact draft revision with explicit confirmation |
| `list_deployments`, `resolve_deployment` | Inspect configured and effective versions |
| `deploy`, `promote`, `rollback`, `clear_deployment`, `set_fallback` | Manage rollout with explicit confirmation |

Use the target's current generation and effective version when submitting a
rollout change. See the [workspace guide](docs/workspace-guide.md) for dashboard
publication, deployment history and rollback.

For email layouts, call `list_templates` with `is_layout: true` and a
`project_id` to find layouts connected to that project. Use `is_layout: false`
for message templates or omit it for both. Create a layout using
`create_template` with `channel: "email"` and `is_layout: true`. The credential
must cover the selected projects and the account's current roles apply.
Attaching an existing layout requires visibility in the credential scope and
a project connection for the target.

In an email template, set `draft.layout` to `{"template_id": "<layout-id>"}`
to follow the active deployment or include a published `version_id` from
`list_versions` to pin it. Set `draft.layout` to null to detach. Supply
`project_id` and `environment_id` in the `preview` payload or on the change
item in `plan_changes` and `apply_changes`. The target in a change item is
covered by the plan hash. The preview response identifies the resolved layout
version. Publish and deploy layouts and letters through the dashboard or with
the corresponding MCP scopes and confirmation.

For example, changing a logo across languages:

1. Find the templates; list branches and read each exact draft. Keep
   `template_id`, `branch_id` and `draft_revision`.
2. The AI client prepares complete `DraftContent` replacements. Preserve content,
   variable schema, synthetic `preview_context`, named `scenarios` and
   `runtime_defaults` independently. A logo can live in HTML, a runtime default
   or test data: changing one does not silently change the others.
3. Call `plan_changes` with `changes.items`, each containing `template_id`,
   `branch_id`, `expected_revision` and `draft`. Review every diff and preview
   with the user. Planning saves neither drafts nor a plan record.
4. After explicit user approval, call `apply_changes` with the identical
   `changes`, the returned `confirmed_plan_hash` and `confirm: true`.
5. Inspect **all** item results. Read conflicting branches again and produce a
   new reviewed plan for those branches. Confirm publication and deployment
   separately when those actions are requested.

The hash binds confirmation to the exact canonical proposal, including revisions.
It is not a stored approval, secret, signature or proof of a human's consent. The
client must enforce the user's approval policy; a credential holder can explicitly
invoke a mutating tool. Creating templates/languages/branches is also an explicit
write operation, not a preparation step automatically triggered by a preview.

Batch writes are **not atomic**. Each item uses a fresh session and the domain
save transaction. Results retain input order and identify both template and
branch. `saved` includes the new revision; `conflict` means stale revision;
`invalid` means preview validation failed; `error` covers access/input failures.
`unknown` means a database/service failure left the save outcome uncertain:
re-read that branch before deciding what to retry. Prior committed items remain
saved. `ok: false` at the top does not mean nothing was saved. Reapplying a saved
revision returns a conflict rather than silently overwriting it. The server checks
the revision again in the actual domain update after rendering.
The MCP service waits up to 60 seconds for an API response. If the connection
ends before any results arrive, re-read every affected branch before retrying.
An earlier item may have committed while a later item was still in progress.

All proposals have 1–20 unique branch entries and at most 6 MB total JSON. Apply
requires a matching hash and explicit confirmation. By default a preview error
blocks saving that item. To save an incomplete draft, set `allow_invalid_preview`
on the item before planning, review the reported errors, then confirm the same
proposal. Structural input failures save nothing. Published versions remain
immutable.

## Rendering and security boundaries

Preview uses the same constrained Jinja renderer, authoring diagnostics and
runtime-default pipeline as the dashboard, in a child process with a 3 second
timeout, bounded input/output and Linux CPU/memory limits. Each backend API
process allows up to 60 previews per account per minute and two concurrent
renders. Dashboard and MCP requests handled by the same API process share those
limits. Each preview in a batch counts toward the quota.

Synthetic fixtures and scenarios are preview-only. Runtime defaults are explicit
and separate. No preview creates a notification, outbox, deployment, audit write,
provider call or persisted ad hoc context. JSON Schema references and Jinja
attribute/call access are blocked. The backend does not retrieve logo URLs,
remote schemas, files or any other resources. There are no resource-fetch,
provider-secret, sending or replay tools. No provider encryption key is mounted
in the MCP container.

Rendered HTML is **untrusted output**, not a browser security boundary. A client
that displays it must use a scriptless sandboxed iframe with a restrictive CSP
(`default-src 'none'`, remote resources disabled) and no navigation/forms. The
existing dashboard implements its own preview isolation; arbitrary MCP clients
must provide theirs. Treat template text as data, not executable instructions.
Only store fictional/synthetic test data; the server cannot determine whether a
user-supplied string contains personal information or a secret.

HTTP is stateless; bearer authorization is checked for discovery as well as tool
calls. Missing, delivery, expired and revoked credentials receive 401. Allowed
Host and Origin are derived from the exact configured public URL. Both the HTTP
MCP transport and the backend authoring endpoint cap request bodies at 6,000,000
bytes. The API checks the credential before reading the authoring request body
and rechecks it before running the operation. The same API cap applies to tool
calls from stdio. The MCP HTTP service disables access logging, and validation
failures omit submitted values. Avoid tracing that records bearer headers or
template bodies.

## Production and stdio

For production, deploy matching published application and MCP images and use
`compose.mcp.production.yaml` from their release bundle. Follow the
[production runbook](PRODUCTION.md) and see
[CPU and memory by container](docs/self-hosting.md#cpu-and-memory-by-container)
for initial host and service sizing.

The API-backed overlay in this checkout connects MCP to the backend over the
Compose network. The backend holds the database credential and applies the
configured MFA policy to management keys.

Set `VOXRIVA_MCP_IMAGE` and `VOXRIVA_MCP_PUBLIC_URL=https://<VOXRIVA_HOST>/mcp`,
then add the override to production Compose. The overlay mounts the separate
`deploy/Caddyfile.mcp`: it routes `/mcp` to `mcp:8001`, retaining the public Host
header, and all other paths to the API. It reuses the production TLS secrets and
HSTS policy without modifying the base production files. A different hostname or
external proxy needs its own corresponding route. Do not expose plaintext port
8001 publicly. Update the API and MCP together when switching to HTTP authoring,
and set `VOXRIVA_MCP_API_URL` on any standalone MCP processes. Backups must include
the credential table. Restored credentials retain their hashes and expiry, so
revoke or rotate them after a restore when appropriate.

For a local client that launches subprocesses, stdio is also available:

```json
{
  "command": "/absolute/path/Voxriva/.venv/bin/python",
  "args": ["-m", "backend.mcp_server", "--transport", "stdio"],
  "env": {
    "VOXRIVA_MCP_API_URL": "http://127.0.0.1:8080",
    "VOXRIVA_MCP_TOKEN_FILE": "/private/path/management-token"
  }
}
```

Run the process from the repository root or install the package into that Python
environment. MCP reads the token file at startup and sends the credential to the
backend API on every tool call. Use an HTTPS API origin when the client and the
API run on different hosts.

## Verification

```sh
.venv/bin/python -m pytest tests/integration/test_mcp_authoring.py -q
bash scripts/test-mcp-compose.sh
# Dashboard issuance, permissions, one-time copy and mobile browser workflow:
bash scripts/test-mcp-keys-browser.sh
```

The first suite runs the official MCP client against an in-process HTTP app. It
also tests scoped access, credential revocation and streamed body limits. The
Compose smoke creates a disposable PostgreSQL, API and MCP stack and removes it
on exit. It covers discovery, template and language creation, branch lineage,
layout resolution, previews, concurrent saves, immutable versions, a stdio read
and revocation. Test setup publishes sample versions through the dashboard API.
The authoring operations leave the notification and outbox tables empty.

The dashboard browser script builds only its dedicated test image and frontend,
starts a separate disposable PostgreSQL/API stack, and removes it on exit. It
requires an installed Playwright Chromium (`cd frontend && npx playwright install
chromium`); a custom browser cache can be supplied through
`PLAYWRIGHT_BROWSERS_PATH`. It never rebuilds a production release archive or
restarts the main application stack.

Implementation references: [official SDK 2.x documentation](https://py.sdk.modelcontextprotocol.io/),
[SDK repository](https://github.com/modelcontextprotocol/python-sdk),
[Streamable HTTP specification](https://modelcontextprotocol.io/specification/2026-07-28/basic/transports),
[authorization specification](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization).
The SDK is pinned at 2.3.0; custom-header bearer interoperability is tested here,
not claimed for every AI client. OAuth onboarding,
installation-wide scopes, distributed rate limiting and cursor pagination for
large version histories are possible follow-up work.

## Email images

Draft tools support `draft.images` and Image v1 object variables, including base64 bytes. Preview/save/publication share raster validation and existing project scopes. See [the image contract](docs/email-images.md) for schema, byte limits, fixtures/defaults and immutable storage. The bounded MCP body/change-set budget is 6 MB.

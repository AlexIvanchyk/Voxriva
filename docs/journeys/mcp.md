# Edit templates with an AI client

Ask an AI client to find a template, adjust wording or languages, and show diffs
and rendered previews before saving. Voxriva's self-hosted MCP service gives the
client scoped access to drafts, typed variables and version history. Your client
provides the AI model. Publishing and deployment require separate confirmation
and credential scopes when performed through MCP.

For your first Voxriva launch from Docker images, start with the
[Voxriva Quickstart](../quickstart.md#start-locally). This guide sets up a
persistent installation for using MCP with templates.

## 1. Start with prebuilt images { #start-with-prebuilt-images }

Open the [GitHub releases](https://github.com/AlexIvanchyk/Voxriva/releases) and
select the latest published release that includes `Voxriva-<version>-operator.tar.gz`.
Download that archive and `OPERATOR-SHA256SUMS` from the same release. The bundle
pins both Docker images to its version. Docker with Compose v2 can start them
without downloading the repository or building either image.

Set `VERSION` to the version in the downloaded filename and verify the checksum:

```sh
VERSION='replace-with-version'
shasum -a 256 -c OPERATOR-SHA256SUMS &&
  tar -xzf "Voxriva-${VERSION}-operator.tar.gz" &&
  cd "Voxriva-${VERSION}" &&
  docker compose -p voxriva-mcp-local -f compose.yaml -f compose.mcp.yaml \
    up -d --no-build --pull missing --wait --wait-timeout 180 redis api mcp
```

For this new local installation, create an administrator once. The command
prompts for the password:

```sh
docker compose -p voxriva-mcp-local -f compose.yaml -f compose.mcp.yaml \
  exec api python -m backend.app.features.identity.bootstrap --email admin@example.test
```

Open the dashboard at `http://127.0.0.1:8080`. Create a project and connect a
template to it using the [workspace guide](workspace.md). The default MCP
endpoint is `http://127.0.0.1:8001/mcp`. If you set `VOXRIVA_PORT` or
`VOXRIVA_MCP_PORT`, use those ports. This setup uses its own Compose project and
persistent data, separate from the first-email example.

If you already operate Voxriva with Compose, use its existing project and add
the MCP overlay shipped with the running API's release. Issue credentials in
that installation. For source changes, see
[build from source for development](../../MCP.md#build-from-source-for-development).

For deployment, follow the [self-hosting guide](../self-hosting.md). Use the
application and MCP images from the same release with that release's
`compose.mcp.production.yaml`. Set `VOXRIVA_MCP_PUBLIC_URL` to the client-facing
HTTPS URL ending in `/mcp`. When upgrading from a version that gives MCP direct
database access, upgrade the API, MCP image, and Compose overlay together.

## 2. Create an authoring credential

In **API keys**, select **Purpose → Template / MCP**. Name the credential, select
the template's project and an expiry, and start with `templates:read`. Copy the
one-time secret into your client's secret store. Use **Connect** for endpoint
instructions. Add `templates:write` when you are ready to save changes and your
project roles permit them.

A Delivery key is for notification requests; it cannot authorize MCP. MFA-required
installations also require the authoring account to complete enrollment. See
[credential scopes](../credentials.md) for shared-template access and revocation.

## 3. Make a first read with the tested client

The project's protocol tests use the **official Python MCP SDK 2.3.0** over
Streamable HTTP with a custom bearer header. With Python 3.12+, create a separate
client environment:

```sh
python3 -m venv /tmp/voxriva-mcp-client
/tmp/voxriva-mcp-client/bin/python -m pip install 'mcp==2.3.0'
```

Save this as `mcp-read.py` and run it with that environment's Python. It prompts
for your Template / MCP credential without echoing it, lists available tools and
reads template metadata. It makes no changes:

```python
import asyncio
from getpass import getpass

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


async def main(token):
    async with httpx2.AsyncClient(
        headers={"Authorization": "Bearer " + token}
    ) as http:
        async with Client(streamable_http_client(
            "http://127.0.0.1:8001/mcp", http_client=http
        )) as client:
            tools = await client.list_tools()
            print([tool.name for tool in tools.tools])
            result = await client.call_tool("list_templates", {"limit": 5})
            data = result.structured_content or {}
            if result.is_error or not data.get("ok"):
                raise RuntimeError("Template listing failed; check credential scope and roles")
            print(data["result"])


asyncio.run(main(getpass("Template / MCP credential: ")))
```

Expect authoring tools such as `list_templates`, `get_template` and `preview`.
The template listing is scoped to your selected projects and current roles. An
empty list means no visible templates; check the project's template connections.

Other clients must support Streamable HTTP and custom Authorization headers,
or launch the [documented stdio transport](../../MCP.md#production-and-stdio).
OAuth-only connectors cannot connect to this static-bearer service. No broader
AI-client compatibility is claimed by the Python protocol tests.

## 4. Preview a proposed edit, then save deliberately

Once your AI client is connected, try a read-only request:

> Find my welcome template, read its exact saved draft and render a preview with
> fictional test data. Show any validation errors. Do not save changes.

For an editing session with a write credential:

> Propose clearer welcome-email wording in the existing languages. Preserve the
> variables, runtime defaults and image references. Show the diffs and previews,
> and wait for my approval before saving the drafts.

The client should read exact branch revisions, call `plan_changes`, show each
diff/preview, and use `apply_changes` only for the approved identical proposal.
Review every batch result; partial saves and revision conflicts are possible.
Inspect the saved content in the dashboard. Publish and deploy there, or use the
separate MCP tools with the required credential scopes and explicit confirmation.

See the [complete MCP tools and workflow](../../MCP.md#tools-and-editing-workflow)
for layout discovery, scoped previews, payloads, concurrency and limits. An authoring preview
does not send a notification; runtime sending uses the [Delivery API](../api.md).

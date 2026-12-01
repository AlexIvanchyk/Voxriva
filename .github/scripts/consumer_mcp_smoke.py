"""Verify authenticated MCP against the downloaded, disposable operator example."""

import asyncio
import json
import sys

import httpx
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client


async def main():
    state = json.load(sys.stdin)
    async with httpx.AsyncClient(
        base_url="http://api:8000",
        headers={"X-Voxriva-Client": "dashboard"},
        timeout=15,
    ) as dashboard:
        login = await dashboard.post(
            "/api/v1/auth/login",
            json={key: state[key] for key in ("email", "password")},
        )
        login.raise_for_status()
        dashboard.headers["X-CSRF-Token"] = login.json()["csrf_token"]
        response = await dashboard.get("/api/v1/projects")
        response.raise_for_status()
        project_ids = [project["id"] for project in response.json()]
        response = await dashboard.post(
            "/api/v1/management-credentials",
            json={
                "name": "Disposable operator consumer check",
                "project_ids": project_ids,
                "scopes": ["templates:read"],
            },
        )
        response.raise_for_status()
        credential = response.json()
        try:
            async with httpx2.AsyncClient(
                headers={"Authorization": f"Bearer {credential['token']}"}
            ) as http:
                async with Client(
                    streamable_http_client("http://127.0.0.1:8001/mcp", http_client=http)
                ) as client:
                    discovery = await client.list_tools()
                    assert "list_templates" in {tool.name for tool in discovery.tools}
                    result = await client.call_tool("list_templates", {})
                    assert not result.is_error and result.structured_content["ok"]
                    assert result.structured_content["result"]["total"] > 0
        finally:
            identifier = credential["credential"]["id"]
            (await dashboard.delete(f"/api/v1/management-credentials/{identifier}")).raise_for_status()
            (await dashboard.post("/api/v1/auth/logout")).raise_for_status()
    print(json.dumps({"transport": "Streamable HTTP", "authenticated_template_read": "passed"}))


if __name__ == "__main__":
    asyncio.run(main())

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from backend.app.features.templates import service
from backend.app.features.templates.rendering import DraftContent, RenderResult, failure
from backend.app.infrastructure.preview_cache import PreviewCache


@pytest.fixture
def previews(monkeypatch):
    draft = DraftContent(subject="Hello")
    principal = SimpleNamespace(account=SimpleNamespace(id=uuid4()))
    runtime = SimpleNamespace(
        preview_cache=PreviewCache(),
        preview_limits={},
        preview_slots=asyncio.Semaphore(2),
    )
    render = AsyncMock(
        side_effect=lambda *args, **kwargs: RenderResult(rendered={"text": "Hi"})
    )
    monkeypatch.setattr(service, "render_message", render)

    async def preview(**changes):
        request = dict(
            channel="email",
            draft=draft,
            context={},
            runtime=runtime,
            principal=principal,
        )
        return await service.run_preview(**(request | changes))

    return preview, render, runtime


@pytest.mark.parametrize(
    "change",
    [
        {"channel": "push"},
        {"draft": DraftContent(subject="Goodbye")},
        {"context": {"name": "Alex"}},
        {"wrappers": {"html": ["<header>Layout</header>", ""]}},
        {"authoring": False},
        {"generate_example": True},
        {"principal": SimpleNamespace(account=SimpleNamespace(id=uuid4()))},
    ],
)
def test_only_matching_render_inputs_and_account_reuse_preview(previews, change):
    preview, render, _ = previews

    async def scenario():
        first = await preview()
        first.rendered["text"] = "modified by caller"
        first.layout = {"version": 1}
        cached = await preview()
        assert cached.rendered == {"text": "Hi"} and cached.layout is None
        await preview(**change)
        assert render.await_count == 2

    asyncio.run(scenario())


def test_context_object_order_can_change_template_iteration(previews):
    preview, render, _ = previews

    async def scenario():
        await preview(context={"items": {"a": 1, "b": 2}})
        await preview(context={"items": {"b": 2, "a": 1}})
        assert render.await_count == 2

    asyncio.run(scenario())


async def start_overlapping_previews(preview, render):
    started = asyncio.Event()
    finish = asyncio.Event()

    async def blocked_render(*args, **kwargs):
        started.set()
        await finish.wait()
        return RenderResult(rendered={"text": "Hi"})

    render.side_effect = blocked_render
    first = asyncio.create_task(preview())
    await asyncio.wait_for(started.wait(), timeout=2)
    second = asyncio.create_task(preview())
    await asyncio.sleep(0)
    return first, second, finish


def test_concurrent_identical_previews_share_one_render(previews):
    preview, render, _ = previews

    async def scenario():
        first, second, finish = await start_overlapping_previews(preview, render)
        finish.set()
        first_result, second_result = await asyncio.gather(first, second)
        assert first_result == second_result
        first_result.rendered["text"] = "changed"
        assert second_result.rendered["text"] == "Hi"
        render.assert_awaited_once()

    asyncio.run(scenario())


def test_unsuccessful_preview_can_be_retried(previews):
    preview, render, _ = previews
    success = RenderResult(rendered={"text": "OK"})
    render.side_effect = [failure("limit", "Timed out"), success]

    async def scenario():
        assert (await preview()).errors
        assert await preview() == success
        assert await preview() == success
        assert render.await_count == 2

    asyncio.run(scenario())


def test_preview_cache_respects_entry_and_byte_budgets(previews):
    preview, render, runtime = previews

    async def scenario():
        runtime.preview_cache = PreviewCache(max_entries=1, max_bytes=1024)
        await preview()
        await preview(context={"name": "Alex"})
        await preview()
        assert render.await_count == 3

        runtime.preview_cache = PreviewCache(max_entries=10, max_bytes=128)
        render.side_effect = None
        render.return_value = RenderResult(rendered={"text": "x" * 256})
        await preview()
        await preview()
        assert render.await_count == 5

    asyncio.run(scenario())


def test_total_cached_results_stay_within_byte_budget(previews):
    preview, render, runtime = previews
    runtime.preview_cache = PreviewCache(max_entries=20, max_bytes=1024)
    render.side_effect = None
    render.return_value = RenderResult(rendered={"text": "x" * 640})

    async def scenario():
        await preview(context={"id": 1})
        await preview(context={"id": 1})
        await preview(context={"id": 2})
        await preview(context={"id": 1})
        assert render.await_count == 3

    asyncio.run(scenario())


@pytest.mark.parametrize("cancel_owner", [True, False])
def test_one_cancelled_request_does_not_cancel_other_previews(previews, cancel_owner):
    preview, render, _ = previews

    async def scenario():
        owner, follower, finish = await start_overlapping_previews(preview, render)
        cancelled, remaining = (owner, follower) if cancel_owner else (follower, owner)
        cancelled.cancel()
        with pytest.raises(asyncio.CancelledError):
            await cancelled
        finish.set()
        result = await asyncio.wait_for(remaining, timeout=2)
        assert result.rendered == {"text": "Hi"}
        assert await preview() == result
        assert render.await_count == (2 if cancel_owner else 1)

    asyncio.run(scenario())

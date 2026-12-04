"""Bounded preview results shared by requests on one API event loop."""

import asyncio
from collections import OrderedDict
from collections.abc import Awaitable, Callable


class PreviewCache:
    def __init__(
        self, max_entries: int = 128, max_bytes: int = 4 * 1024 * 1024
    ) -> None:
        self.max_entries = max_entries
        self.max_bytes = max_bytes
        self._size = 0
        self._results: OrderedDict[bytes, bytes] = OrderedDict()
        self._pending: dict[bytes, asyncio.Future[bytes | None]] = {}

    async def get_or_render(
        self, key: bytes, render: Callable[[], Awaitable[tuple[bytes, bool]]]
    ) -> bytes:
        while True:
            if key in self._results:
                self._results.move_to_end(key)
                return self._results[key]
            pending = self._pending.get(key)
            if pending is None:
                break
            output = await asyncio.shield(pending)
            if output is not None:
                return output
            # The owner was cancelled. A remaining caller can retry.

        pending = asyncio.get_running_loop().create_future()
        self._pending[key] = pending
        try:
            output, successful = await render()
            if successful and len(output) <= self.max_bytes and self.max_entries > 0:
                while self._results and (
                    len(self._results) >= self.max_entries
                    or self._size + len(output) > self.max_bytes
                ):
                    _, evicted = self._results.popitem(last=False)
                    self._size -= len(evicted)
                self._results[key] = output
                self._size += len(output)
            pending.set_result(output)
            return output
        except Exception as error:
            pending.set_exception(error)
            pending.exception()  # An owner may have no waiters to observe the error.
            raise
        finally:
            if not pending.done():
                pending.set_result(None)
            del self._pending[key]

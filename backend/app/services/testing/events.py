import asyncio
from typing import Any


class EventBus:
    """Per-run fan-out to WebSocket subscribers. `None` is the end-of-stream sentinel."""

    def __init__(self) -> None:
        self._subs: dict[str, set[asyncio.Queue[dict[str, Any] | None]]] = {}

    def subscribe(self, run_id: str) -> "asyncio.Queue[dict[str, Any] | None]":
        q: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        self._subs.setdefault(run_id, set()).add(q)
        return q

    def unsubscribe(self, run_id: str, q: "asyncio.Queue[dict[str, Any] | None]") -> None:
        subs = self._subs.get(run_id)
        if subs is not None:
            subs.discard(q)
            if not subs:
                del self._subs[run_id]

    def publish(self, run_id: str, event: dict[str, Any]) -> None:
        for q in list(self._subs.get(run_id, ())):
            q.put_nowait(event)

    def close(self, run_id: str) -> None:
        for q in list(self._subs.get(run_id, ())):
            q.put_nowait(None)
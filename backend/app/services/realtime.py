import asyncio
import json
from datetime import datetime
from typing import Any
from fastapi import WebSocket


class RealtimeHub:
    """In-memory WebSocket broadcaster for real-time Inbox, Inventory, Analytics & Payroll updates."""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._connections.add(ws)

    async def disconnect(self, ws: WebSocket) -> None:
        async with self._lock:
            self._connections.discard(ws)

    async def broadcast(self, event_type: str, payload: dict[str, Any]) -> None:
        message = json.dumps(
            {
                "type": event_type,
                "timestamp": datetime.utcnow().isoformat() + "Z",
                "data": payload,
            },
            ensure_ascii=False,
            default=str,
        )
        async with self._lock:
            targets = list(self._connections)
        dead: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_text(message)
            except Exception:
                dead.append(ws)
        if dead:
            async with self._lock:
                for ws in dead:
                    self._connections.discard(ws)


realtime_hub = RealtimeHub()

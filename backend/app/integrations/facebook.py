from __future__ import annotations

import asyncio
import hashlib
import hmac
import re
from typing import Awaitable, Callable

import httpx
from app.config import settings

try:
    import redis.asyncio as aioredis
except ImportError:
    aioredis = None  # type: ignore


# Phát hiện SĐT Việt Nam (kể cả viết cách dấu chấm, gạch ngang, khoảng trắng để tránh bị đối thủ cướp khách trên FB comment)
VN_PHONE_REGEX = re.compile(r"(?:\+?84|0)[\s.\-]*(?:3|5|7|8|9)(?:[\s.\-]*\d){8}\b")


def contains_phone_number(text: str) -> bool:
    return bool(VN_PHONE_REGEX.search(text or ""))


def extract_phone_number(text: str) -> str | None:
    match = VN_PHONE_REGEX.search(text or "")
    if not match:
        return None
    digits = re.sub(r"\D", "", match.group(0))
    if digits.startswith("84") and len(digits) == 11:
        digits = "0" + digits[2:]
    return digits


def mask_phone(phone: str) -> str:
    digits = re.sub(r"\D", "", str(phone or ""))
    if len(digits) >= 9:
        return f"{digits[:3]}***{digits[-4:]}"
    return digits


def verify_fb_signature(raw_body: bytes, signature_header: str | None) -> bool:
    if settings.demo_mode or not settings.fb_app_secret:
        return True
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(settings.fb_app_secret.encode(), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(signature_header.split("=", 1)[1], expected)


class MessageDebouncer:
    """
    Pilot v2 Debouncer: dùng Redis list buffer khi chạy Docker Compose (`REDIS_URL`),
    tự động fallback sang in-memory asyncio buffer khi chạy local đơn lẻ.
    Gom các tin nhắn rời rạc 3-5 giây trước khi gọi OpenAI gpt-4o-mini.
    """

    def __init__(self, delay_seconds: float = 3.0) -> None:
        self.delay_seconds = delay_seconds
        self._buffers: dict[int, list[str]] = {}
        self._tasks: dict[int, asyncio.Task] = {}
        self._redis = None
        if settings.redis_url and aioredis is not None:
            try:
                self._redis = aioredis.from_url(settings.redis_url, decode_responses=True)
            except Exception:
                self._redis = None

    async def enqueue(
        self,
        conversation_id: int,
        text: str,
        callback: Callable[[int, str], Awaitable[None]],
        delay_override: float | None = None,
    ) -> None:
        redis_key = f"fashion_ops:debounce:{conversation_id}"
        if self._redis:
            try:
                await self._redis.rpush(redis_key, text)
                await self._redis.expire(redis_key, 60)
            except Exception:
                self._buffers.setdefault(conversation_id, []).append(text)
        else:
            self._buffers.setdefault(conversation_id, []).append(text)

        existing = self._tasks.get(conversation_id)
        if existing and not existing.done():
            existing.cancel()

        delay = self.delay_seconds if delay_override is None else delay_override

        async def _runner() -> None:
            try:
                if delay > 0:
                    await asyncio.sleep(delay)
                chunks: list[str] = []
                if self._redis:
                    try:
                        chunks = await self._redis.lrange(redis_key, 0, -1)
                        await self._redis.delete(redis_key)
                    except Exception:
                        chunks = self._buffers.pop(conversation_id, [])
                else:
                    chunks = self._buffers.pop(conversation_id, [])
                self._tasks.pop(conversation_id, None)
                merged = "\n".join(chunks).strip()
                if merged:
                    await callback(conversation_id, merged)
            except asyncio.CancelledError:
                return

        self._tasks[conversation_id] = asyncio.create_task(_runner())


class FacebookClient:
    """Meta Graph API client (Send API + Hide Comment API) with Demo no-op mode."""

    GRAPH_BASE = "https://graph.facebook.com/v21.0"

    @property
    def is_live(self) -> bool:
        return (not settings.demo_mode) and bool(settings.fb_page_access_token)

    async def send_text_message(self, psid: str, text: str) -> dict:
        if not self.is_live or not psid:
            return {"status": "demo_sent", "recipient_id": psid, "text_preview": text[:80]}
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{self.GRAPH_BASE}/me/messages",
                params={"access_token": settings.fb_page_access_token},
                json={"recipient": {"id": psid}, "message": {"text": text}},
            )
            return resp.json()

    async def hide_comment(self, comment_id: str) -> dict:
        if not self.is_live or not comment_id:
            return {"status": "demo_hidden", "comment_id": comment_id}
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(
                f"{self.GRAPH_BASE}/{comment_id}",
                params={"access_token": settings.fb_page_access_token},
                data={"is_hidden": "true"},
            )
            return resp.json()


fb_client = FacebookClient()
message_debouncer = MessageDebouncer(delay_seconds=0.0)

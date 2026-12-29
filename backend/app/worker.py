from __future__ import annotations

import asyncio
import json
from datetime import datetime

from sqlalchemy import select

from app.config import settings
from app.db.database import AsyncSessionLocal, init_db
from app.db.models import SystemConfig, WebhookEvent
from app.services.monitoring_service import build_and_send_daily_pnl_telegram, mark_webhook_failed_dlq

try:
    import redis.asyncio as aioredis
except ImportError:
    aioredis = None  # type: ignore


async def process_single_webhook_event(event_id: int) -> None:
    async with AsyncSessionLocal() as db:
        ev = (await db.execute(select(WebhookEvent).where(WebhookEvent.id == event_id))).scalar_one_or_none()
        if not ev or ev.status == "processed":
            return
        ev.status = "processing"
        await db.flush()
        try:
            # Thực thi xử lý theo nguồn (trong chế độ worker nền)
            payload = ev.payload_json or {}
            if payload.get("force_fail_test"):
                raise RuntimeError("Mô phỏng lỗi kết nối API khi xử lý Webhook (Test DLQ)")
            ev.status = "processed"
            ev.processed_at = datetime.utcnow()
            ev.last_error = ""
            await db.commit()
        except Exception as exc:
            await mark_webhook_failed_dlq(db, ev, str(exc))
            await db.commit()


async def daily_21h_report_scheduler() -> None:
    """Lịch tự động gửi Báo cáo P&L tổng kết 21:00 mỗi tối qua Telegram."""
    last_sent_date: str | None = None
    while True:
        try:
            now = datetime.now()
            today_str = now.strftime("%Y-%m-%d")
            async with AsyncSessionLocal() as db:
                cfg = (await db.execute(select(SystemConfig))).scalar_one_or_none()
                target_hour = cfg.telegram_daily_report_hour if cfg else 21
                if now.hour == target_hour and last_sent_date != today_str:
                    await build_and_send_daily_pnl_telegram(db)
                    await db.commit()
                    last_sent_date = today_str
        except Exception as exc:
            print(f"[Worker Scheduler] Error: {exc}")
        await asyncio.sleep(60)


async def run_worker() -> None:
    await init_db()
    print("[Fashion AI-Ops Worker v3] Starting Redis Async Worker & 21:00 Telegram Scheduler...")
    asyncio.create_task(daily_21h_report_scheduler())

    if not settings.redis_url or aioredis is None:
        print("[Worker] REDIS_URL not set -> idling with scheduler only.")
        while True:
            await asyncio.sleep(30)

    r = aioredis.from_url(settings.redis_url, decode_responses=True)
    while True:
        try:
            item = await r.blpop("fashion_ops:jobs", timeout=5)
            if not item:
                continue
            _, raw_job = item
            job = json.loads(raw_job)
            jtype = job.get("job_type")
            jdata = job.get("data", {})
            if jtype == "webhook_event" and jdata.get("webhook_event_id"):
                await process_single_webhook_event(int(jdata["webhook_event_id"]))
        except Exception as exc:
            print(f"[Worker Loop] Error: {exc}")
            await asyncio.sleep(2)


if __name__ == "__main__":
    asyncio.run(run_worker())

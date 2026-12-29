from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.models import (
    LLMUsageLog,
    SystemConfig,
    TelegramAlertLog,
    WebhookEvent,
)
from app.services.realtime import realtime_hub

try:
    import redis.asyncio as aioredis
except ImportError:
    aioredis = None  # type: ignore

# Bảng giá tham khảo OpenAI gpt-4o-mini (USD / 1M tokens)
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gemini-2.5-flash": (0.10, 0.40),
}


def estimate_llm_cost_usd(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    in_rate, out_rate = MODEL_PRICING_PER_1M.get(model, (0.15, 0.60))
    return round((prompt_tokens * in_rate + completion_tokens * out_rate) / 1_000_000.0, 6)


async def send_telegram_alert(
    session: AsyncSession,
    alert_type: str,
    title: str,
    message: str,
    severity: str = "info",
) -> dict[str, Any]:
    """Gửi cảnh báo thật tới Telegram Bot API nếu đã cấu hình Token & Chat ID; nếu chưa thì lưu Demo Log & phát WebSocket."""
    cfg = (await session.execute(select(SystemConfig))).scalar_one_or_none()
    bot_token = (cfg.telegram_bot_token if cfg and cfg.telegram_bot_token else settings.telegram_bot_token).strip()
    chat_id = (cfg.telegram_chat_id if cfg and cfg.telegram_chat_id else settings.telegram_chat_id).strip()

    delivered = True
    delivery_mode = "demo_logged"
    icon = "🚨" if severity == "critical" else ("⚠️" if severity == "warning" else "📊")
    formatted = f"{icon} <b>{title}</b>\n{message}"

    if bot_token and chat_id and not settings.demo_mode:
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.post(
                    f"https://api.telegram.org/bot{bot_token}/sendMessage",
                    json={"chat_id": chat_id, "text": formatted, "parse_mode": "HTML"},
                )
                delivered = resp.status_code == 200
                delivery_mode = "telegram_live"
        except Exception:
            delivered = False
            delivery_mode = "telegram_failed"

    log = TelegramAlertLog(
        alert_type=alert_type,
        severity=severity,
        title=title,
        message=message,
        delivered=delivered,
        delivery_mode=delivery_mode,
    )
    session.add(log)
    await session.flush()

    payload = {
        "id": log.id,
        "alert_type": alert_type,
        "severity": severity,
        "title": title,
        "message": message,
        "delivered": delivered,
        "delivery_mode": delivery_mode,
        "created_at": log.created_at.isoformat(),
    }
    await realtime_hub.broadcast("telegram_alert", payload)
    return payload


async def get_today_openai_budget_status(session: AsyncSession) -> dict[str, Any]:
    cfg = (await session.execute(select(SystemConfig))).scalar_one_or_none()
    daily_cap = float(cfg.daily_openai_budget_usd if cfg else settings.daily_openai_budget_usd)

    start_today = datetime.combine(date.today(), datetime.min.time())
    rows = (
        await session.execute(select(LLMUsageLog).where(LLMUsageLog.created_at >= start_today))
    ).scalars().all()
    used_usd = round(sum(r.cost_usd for r in rows), 5)
    total_tokens = sum(r.total_tokens for r in rows)
    calls_count = len(rows)
    pct = round((used_usd / daily_cap) * 100.0, 1) if daily_cap > 0 else 0.0

    return {
        "date": date.today().isoformat(),
        "daily_budget_usd": daily_cap,
        "used_usd": used_usd,
        "remaining_usd": round(max(0.0, daily_cap - used_usd), 5),
        "usage_pct": pct,
        "total_tokens": total_tokens,
        "calls_count": calls_count,
        "warning_80_reached": pct >= 80.0,
        "budget_exceeded": pct >= 100.0,
    }


async def record_llm_usage(
    session: AsyncSession,
    agent_name: str,
    provider: str,
    model: str,
    prompt_tokens: int,
    completion_tokens: int,
    conversation_id: int | None = None,
) -> dict[str, Any]:
    cost = estimate_llm_cost_usd(model, prompt_tokens, completion_tokens)
    log = LLMUsageLog(
        agent_name=agent_name,
        provider=provider,
        model=model,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
        cost_usd=cost,
        conversation_id=conversation_id,
    )
    session.add(log)
    await session.flush()

    status = await get_today_openai_budget_status(session)
    if status["budget_exceeded"]:
        await send_telegram_alert(
            session,
            alert_type="openai_budget",
            title="Chạm trần ngân sách OpenAI trong ngày (100%)",
            message=f"Đã dùng ${status['used_usd']:.4f} / ${status['daily_budget_usd']:.2f} ({status['total_tokens']:,} tokens). Hệ thống tự động chuyển về Co-pilot/Tool Fallback để tránh vượt ngân sách!",
            severity="critical",
        )
    elif status["warning_80_reached"]:
        await send_telegram_alert(
            session,
            alert_type="openai_budget",
            title="Cảnh báo chi phí OpenAI đạt >= 80% hạn mức ngày",
            message=f"Đã dùng ${status['used_usd']:.4f} / ${status['daily_budget_usd']:.2f} ({status['usage_pct']}%).",
            severity="warning",
        )
    return status


async def push_redis_job(job_type: str, data: dict[str, Any]) -> bool:
    if not settings.redis_url or aioredis is None:
        return False
    try:
        r = aioredis.from_url(settings.redis_url, decode_responses=True)
        await r.rpush("fashion_ops:jobs", json.dumps({"job_type": job_type, "data": data}, ensure_ascii=False))
        await r.aclose()
        return True
    except Exception:
        return False


async def enqueue_webhook_event(
    session: AsyncSession,
    event_uid: str,
    source: str,
    payload: dict[str, Any],
    channel_id: int | None = None,
) -> tuple[WebhookEvent, bool]:
    """
    Idempotency check: nếu `event_uid` đã tồn tại -> trả về (existing, is_duplicate=True) để chống xử lý trùng lặp.
    Ngược lại ghi mới ở trạng thái `queued` và đẩy sang Redis queue (nếu có).
    """
    existing = (
        await session.execute(select(WebhookEvent).where(WebhookEvent.event_uid == event_uid))
    ).scalar_one_or_none()
    if existing:
        return existing, True

    ev = WebhookEvent(
        event_uid=event_uid,
        source=source,
        channel_id=channel_id,
        payload_json=payload,
        status="queued",
    )
    session.add(ev)
    await session.flush()
    await push_redis_job("webhook_event", {"webhook_event_id": ev.id})
    return ev, False


async def mark_webhook_failed_dlq(session: AsyncSession, ev: WebhookEvent, error_msg: str) -> None:
    ev.status = "failed_dlq"
    ev.retry_count += 1
    ev.last_error = str(error_msg)[:800]
    await session.flush()
    await send_telegram_alert(
        session,
        alert_type="webhook_dlq",
        title=f"Lỗi Webhook [{ev.source.upper()}] đẩy vào Dead-Letter Queue",
        message=f"Event `{ev.event_uid}` thất bại (lần #{ev.retry_count}): {ev.last_error[:200]}. Vào trang /monitoring để bấm Retry.",
        severity="critical",
    )


async def build_and_send_daily_pnl_telegram(session: AsyncSession, month: str | None = None) -> dict[str, Any]:
    from app.services.analytics_service import get_monthly_pnl_dashboard
    from app.services.inventory_service import get_inventory_matrix

    pnl = await get_monthly_pnl_dashboard(session, month=month or "all")
    inv = await get_inventory_matrix(session)
    budget = await get_today_openai_budget_status(session)
    kpi = pnl["kpi"]

    def _vnd(v: int) -> str:
        return f"{int(round(v)):,}đ".replace(",", ".")

    msg = (
        f"Kỳ báo cáo: {pnl['selected_month']} (Báo cáo tự động 21:00)\n"
        f"• Tổng đơn: {kpi['total_orders']:,} đơn ({kpi['total_units']:,} sp)\n"
        f"• Tổng thu COD: {_vnd(kpi['gross_cod'])}\n"
        f"• Phí sàn (Shopee/TikTok): {_vnd(kpi.get('total_platform_fee', 0))}\n"
        f"• Lãi dự kiến: {_vnd(kpi['estimated_net_profit'])} (Hoàn thực tế: {kpi['actual_return_rate_pct']}%)\n"
        f"• Cảnh báo kho: {inv['summary']['out_of_stock_count']} size hết hàng, {inv['summary']['low_stock_count']} sắp hết\n"
        f"• Chi phí OpenAI hôm nay: ${budget['used_usd']:.4f} / ${budget['daily_budget_usd']:.2f} ({budget['usage_pct']}%)"
    )
    return await send_telegram_alert(
        session,
        alert_type="daily_pnl_21h",
        title="Báo Cáo Tổng Kết Kinh Doanh 21:00 (Đa Kênh)",
        message=msg,
        severity="info",
    )


async def get_monitoring_dashboard(session: AsyncSession) -> dict[str, Any]:
    budget = await get_today_openai_budget_status(session)
    dlq_rows = (
        await session.execute(select(WebhookEvent).order_by(desc(WebhookEvent.id)).limit(40))
    ).scalars().all()
    alerts = (
        await session.execute(select(TelegramAlertLog).order_by(desc(TelegramAlertLog.id)).limit(40))
    ).scalars().all()
    usage_rows = (
        await session.execute(select(LLMUsageLog).order_by(desc(LLMUsageLog.id)).limit(30))
    ).scalars().all()

    dlq_failed_count = sum(1 for r in dlq_rows if r.status == "failed_dlq")
    dlq_processed_count = sum(1 for r in dlq_rows if r.status == "processed")

    return {
        "openai_budget": budget,
        "worker_mode": "redis_async_worker" if settings.redis_url else "in_process_async_fallback",
        "webhook_summary": {
            "total_recent": len(dlq_rows),
            "failed_dlq_count": dlq_failed_count,
            "processed_count": dlq_processed_count,
        },
        "webhook_events": [
            {
                "id": e.id,
                "event_uid": e.event_uid,
                "source": e.source,
                "status": e.status,
                "retry_count": e.retry_count,
                "last_error": e.last_error,
                "created_at": e.created_at.isoformat(),
                "processed_at": e.processed_at.isoformat() if e.processed_at else None,
            }
            for e in dlq_rows
        ],
        "telegram_alerts": [
            {
                "id": a.id,
                "alert_type": a.alert_type,
                "severity": a.severity,
                "title": a.title,
                "message": a.message,
                "delivered": a.delivered,
                "delivery_mode": a.delivery_mode,
                "created_at": a.created_at.isoformat(),
            }
            for a in alerts
        ],
        "recent_llm_usage": [
            {
                "id": u.id,
                "agent_name": u.agent_name,
                "provider": u.provider,
                "model": u.model,
                "total_tokens": u.total_tokens,
                "cost_usd": u.cost_usd,
                "created_at": u.created_at.isoformat(),
            }
            for u in usage_rows
        ],
    }

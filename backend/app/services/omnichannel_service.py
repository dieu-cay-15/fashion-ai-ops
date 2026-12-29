from __future__ import annotations

from datetime import date, datetime
from typing import Any

import httpx
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import settings
from app.db.models import (
    ChannelStaffAssignment,
    Product,
    ProductVariant,
    SalesChannel,
    ShiftLog,
    Staff,
)
from app.services.monitoring_service import push_redis_job, send_telegram_alert
from app.services.realtime import realtime_hub


async def list_sales_channels(session: AsyncSession) -> list[dict[str, Any]]:
    channels = (await session.execute(select(SalesChannel).order_by(SalesChannel.id))).scalars().all()
    assignments = (await session.execute(select(ChannelStaffAssignment).where(ChannelStaffAssignment.is_active.is_(True)))).scalars().all()
    staff_map = {s.id: s for s in (await session.execute(select(Staff))).scalars().all()}

    staff_by_ch: dict[int, list[dict[str, Any]]] = {}
    for a in assignments:
        st = staff_map.get(a.staff_id)
        if st:
            staff_by_ch.setdefault(a.channel_id, []).append(
                {"staff_id": st.id, "staff_code": st.staff_code, "full_name": st.full_name}
            )

    return [
        {
            "id": ch.id,
            "channel_code": ch.channel_code,
            "name": ch.name,
            "platform": ch.platform,
            "external_id": ch.external_id,
            "has_token": bool(ch.access_token),
            "default_platform_fee_rate": ch.default_platform_fee_rate,
            "safety_stock_buffer": ch.safety_stock_buffer,
            "round_robin_index": ch.round_robin_index,
            "is_active": ch.is_active,
            "last_synced_at": ch.last_synced_at.isoformat() if ch.last_synced_at else None,
            "assigned_staff": staff_by_ch.get(ch.id, []),
        }
        for ch in channels
    ]


async def resolve_channel_by_external_id(
    session: AsyncSession,
    platform: str,
    external_id: str = "",
) -> SalesChannel | None:
    if external_id:
        ch = (
            await session.execute(
                select(SalesChannel).where(
                    SalesChannel.platform == platform,
                    SalesChannel.external_id == external_id,
                    SalesChannel.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
        if ch:
            return ch
    return (
        await session.execute(
            select(SalesChannel).where(SalesChannel.platform == platform, SalesChannel.is_active.is_(True)).order_by(SalesChannel.id)
        )
    ).scalars().first()


async def assign_staff_round_robin(session: AsyncSession, sales_channel_id: int | None) -> int | None:
    """
    Chia hội thoại xoay vòng Round-Robin giống Pancake.vn:
    Ưu tiên nhân viên được gắn cho Fanpage/Kênh đó VÀ có ca trực trong ngày hôm nay;
    nếu không có ca hôm nay thì xoay vòng trong danh sách nhân viên phụ trách kênh.
    """
    if not sales_channel_id:
        return None
    ch = (await session.execute(select(SalesChannel).where(SalesChannel.id == sales_channel_id))).scalar_one_or_none()
    if not ch:
        return None

    assigned_ids = list(
        (
            await session.execute(
                select(ChannelStaffAssignment.staff_id).where(
                    ChannelStaffAssignment.channel_id == sales_channel_id,
                    ChannelStaffAssignment.is_active.is_(True),
                ).order_by(ChannelStaffAssignment.staff_id)
            )
        )
        .scalars()
        .all()
    )
    if not assigned_ids:
        return None

    # Check who is actively on shift today
    today_staff_ids = set(
        (
            await session.execute(
                select(ShiftLog.staff_id).where(
                    ShiftLog.work_date == date.today(),
                    ShiftLog.staff_id.in_(assigned_ids),
                )
            )
        )
        .scalars()
        .all()
    )
    pool = sorted(today_staff_ids) if today_staff_ids else assigned_ids
    idx = ch.round_robin_index % len(pool)
    chosen_staff_id = pool[idx]
    ch.round_robin_index = (ch.round_robin_index + 1) % 100000
    await session.flush()
    return chosen_staff_id


async def sync_stock_to_marketplaces(
    session: AsyncSession,
    variant_id: int | None = None,
) -> dict[str, Any]:
    """
    Đồng bộ tồn kho lên sàn Shopee & TikTok Shop áp dụng Tồn đệm an toàn (Safety Stock Buffer):
    marketplace_qty = max(0, (current_stock - reserved_stock) - max(variant.safety_stock_buffer, channel.safety_stock_buffer))
    """
    mp_channels = (
        await session.execute(
            select(SalesChannel).where(
                SalesChannel.platform.in_(["shopee", "tiktok_shop"]),
                SalesChannel.is_active.is_(True),
            )
        )
    ).scalars().all()

    v_stmt = select(ProductVariant).options(selectinload(ProductVariant.product))
    if variant_id:
        v_stmt = v_stmt.where(ProductVariant.id == variant_id)
    variants = (await session.execute(v_stmt)).scalars().all()

    pushed_items = 0
    zeroed_on_marketplace = 0
    sample_payloads: list[dict[str, Any]] = []
    now = datetime.utcnow()

    for ch in mp_channels:
        for v in variants:
            avail = max(0, v.current_stock - v.reserved_stock)
            buffer = max(v.safety_stock_buffer, ch.safety_stock_buffer)
            mp_qty = max(0, avail - buffer)
            pushed_items += 1
            if mp_qty == 0 and avail > 0:
                zeroed_on_marketplace += 1
            if len(sample_payloads) < 10:
                sample_payloads.append(
                    {
                        "channel": ch.channel_code,
                        "platform": ch.platform,
                        "sku_code": v.product.sku_code if v.product else "",
                        "color": v.color,
                        "size": v.size,
                        "warehouse_available": avail,
                        "safety_buffer": buffer,
                        "pushed_marketplace_qty": mp_qty,
                    }
                )
        ch.last_synced_at = now

    await session.flush()
    await push_redis_job("marketplace_stock_sync", {"variant_id": variant_id, "pushed_items": pushed_items})
    await realtime_hub.broadcast(
        "marketplace_stock_synced",
        {"channels": len(mp_channels), "pushed_items": pushed_items, "zeroed_by_safety_buffer": zeroed_on_marketplace},
    )
    return {
        "channels_synced": [c.channel_code for c in mp_channels],
        "pushed_items": pushed_items,
        "zeroed_by_safety_buffer": zeroed_on_marketplace,
        "samples": sample_payloads,
    }


async def send_zalo_oa_message(channel: SalesChannel | None, zalo_user_id: str, text: str) -> dict[str, Any]:
    """Zalo OA Official Send API v3.0 (tự fallback Demo khi chưa điền access_token thật)."""
    if settings.demo_mode or not channel or not channel.access_token or not zalo_user_id:
        return {"status": "demo_zalo_sent", "zalo_user_id": zalo_user_id, "preview": text[:80]}
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            "https://openapi.zalo.me/v3.0/oa/message/cs",
            headers={"access_token": channel.access_token, "Content-Type": "application/json"},
            json={"recipient": {"user_id": zalo_user_id}, "message": {"text": text}},
        )
        return resp.json()


async def check_and_alert_low_stock(session: AsyncSession, variant: ProductVariant) -> None:
    avail = max(0, variant.current_stock - variant.reserved_stock)
    if avail <= variant.low_stock_threshold:
        sku = variant.product.sku_code if variant.product else f"V#{variant.id}"
        pname = variant.product.name if variant.product else sku
        sev = "critical" if avail == 0 else "warning"
        await send_telegram_alert(
            session,
            alert_type="low_stock",
            title=f"{'HẾT SẠCH HÀNG' if avail == 0 else 'SẮP CHÁY HÀNG'}: {pname} ({variant.color} - Size {variant.size})",
            message=f"SKU `{sku}` hiện chỉ còn khả dụng **{avail}** sp (Tồn thực: {variant.current_stock}, Giữ chỗ: {variant.reserved_stock}). Đã tự động đồng bộ trừ đệm an toàn lên Shopee/TikTok!",
            severity=sev,
        )

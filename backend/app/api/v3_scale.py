from __future__ import annotations

import hashlib
import random
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.db.models import (
    ChannelStaffAssignment,
    Product,
    ProductVariant,
    SalesChannel,
    Staff,
    WebhookEvent,
)
from app.services.audit_service import list_audit_logs, log_audit
from app.services.auth_service import get_current_user, hash_password, require_roles
from app.services.monitoring_service import (
    build_and_send_daily_pnl_telegram,
    enqueue_webhook_event,
    get_monitoring_dashboard,
    mark_webhook_failed_dlq,
    send_telegram_alert,
)
from app.services.omnichannel_service import (
    list_sales_channels,
    resolve_channel_by_external_id,
    sync_stock_to_marketplaces,
)
from app.services.order_service import create_order_and_optionally_push_ghtk

router = APIRouter(tags=["v3 Omnichannel, Staff CRUD, Monitoring & Telegram"])


class SalesChannelCreate(BaseModel):
    channel_code: str
    name: str
    platform: str  # facebook | zalo_oa | shopee | tiktok_shop
    external_id: str = ""
    access_token: str = ""
    default_platform_fee_rate: float = 0.0
    safety_stock_buffer: int = 0


class ChannelAssignStaffRequest(BaseModel):
    staff_ids: list[int]


class StaffCreateRequest(BaseModel):
    staff_code: str
    full_name: str
    email: str = ""
    password: str
    role: str = "qa_reviewer"  # admin | qa_reviewer | sale | warehouse
    hourly_rate: int = 30000


class StaffUpdateRequest(BaseModel):
    full_name: str | None = None
    email: str | None = None
    role: str | None = None
    hourly_rate: int | None = None
    is_active: bool | None = None
    new_password: str | None = None


class MarketplaceOrderWebhook(BaseModel):
    external_order_id: str
    shop_id: str = ""
    sku_code: str
    color: str = "Đen"
    size: str = "30"
    qty: int = 1
    buyer_name: str = "Khách Sàn TMĐT"
    buyer_phone: str = "0900***999"
    province: str = "Hồ Chí Minh"
    total_amount: int | None = None


@router.get("/api/channels")
async def api_list_channels(
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(get_current_user),
) -> list[dict[str, Any]]:
    return await list_sales_channels(db)


@router.post("/api/channels")
async def api_create_channel(
    body: SalesChannelCreate,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin")),
) -> dict[str, Any]:
    ch = SalesChannel(
        channel_code=body.channel_code.strip().upper(),
        name=body.name.strip(),
        platform=body.platform.strip().lower(),
        external_id=body.external_id.strip(),
        access_token=body.access_token.strip(),
        default_platform_fee_rate=body.default_platform_fee_rate,
        safety_stock_buffer=body.safety_stock_buffer,
    )
    db.add(ch)
    await db.flush()
    await log_audit(db, action="channel_create", entity_type="sales_channel", entity_id=ch.id, details={"channel_code": ch.channel_code, "platform": ch.platform}, actor=user)
    await db.commit()
    return {"id": ch.id, "channel_code": ch.channel_code, "name": ch.name}


@router.post("/api/channels/{channel_id}/assign-staff")
async def api_assign_channel_staff(
    channel_id: int,
    body: ChannelAssignStaffRequest,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin")),
) -> dict[str, Any]:
    existing = (
        await db.execute(select(ChannelStaffAssignment).where(ChannelStaffAssignment.channel_id == channel_id))
    ).scalars().all()
    for e in existing:
        await db.delete(e)
    for sid in body.staff_ids:
        db.add(ChannelStaffAssignment(channel_id=channel_id, staff_id=sid, is_active=True))
    await log_audit(db, action="channel_assign_staff", entity_type="sales_channel", entity_id=channel_id, details={"staff_ids": body.staff_ids}, actor=user)
    await db.commit()
    return {"channel_id": channel_id, "assigned_staff_ids": body.staff_ids}


@router.post("/api/channels/sync-marketplace-stock")
async def api_sync_marketplace_stock(
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin", "warehouse")),
) -> dict[str, Any]:
    res = await sync_stock_to_marketplaces(db)
    await log_audit(db, action="channel_sync", entity_type="marketplace_stock", entity_id="all", details={"pushed_items": res["pushed_items"]}, actor=user)
    await db.commit()
    return res


@router.post("/api/webhooks/marketplace/{platform}")
async def api_marketplace_order_webhook(
    platform: str,
    body: MarketplaceOrderWebhook,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Webhook nhận đơn từ Shopee / TikTok Shop (idempotent via webhook_events + tính phí sàn + trừ tồn kho & đồng bộ Safety Stock)."""
    plat = platform.lower()
    if plat not in ("shopee", "tiktok_shop"):
        raise HTTPException(status_code=400, detail="Platform phải là shopee hoặc tiktok_shop")

    ev_uid = f"{plat}:{body.external_order_id}"
    ch = await resolve_channel_by_external_id(db, plat, body.shop_id)
    ev, is_dup = await enqueue_webhook_event(db, event_uid=ev_uid, source=plat, payload=body.model_dump(), channel_id=ch.id if ch else None)
    if is_dup:
        return {"status": "duplicate_ignored", "event_uid": ev_uid}

    try:
        prod = (await db.execute(select(Product).where(Product.sku_code == body.sku_code.upper()))).scalar_one_or_none()
        if not prod:
            prod = (await db.execute(select(Product).limit(1))).scalar_one_or_none()
        if not prod:
            raise ValueError("Kho chưa có sản phẩm nào")

        total_cod = body.total_amount if body.total_amount else (prod.retail_price * body.qty)
        fee_rate = ch.default_platform_fee_rate if ch else (0.105 if plat == "shopee" else 0.09)
        platform_fee = int(round(total_cod * fee_rate))

        ord_res = await create_order_and_optionally_push_ghtk(
            db,
            recipient_name=body.buyer_name,
            recipient_phone=body.buyer_phone,
            recipient_address=f"Đơn sàn {plat.upper()} ({body.external_order_id}), {body.province}",
            province=body.province,
            items=[{"product_id": prod.id, "color": body.color, "size": body.size, "qty": body.qty}],
            source=plat,
            carrier="spx" if plat == "shopee" else "jnt_tiktok",
            external_tracking_code=body.external_order_id,
            sales_channel_id=ch.id if ch else None,
            platform_fee_vnd=platform_fee,
            push_ghtk_now=True,
            custom_cod=total_cod,
            note=f"Đơn đồng bộ từ {plat.upper()} — Phí sàn {platform_fee:,}đ ({round(fee_rate*100,1)}%)",
        )
        await sync_stock_to_marketplaces(db)
        ev.status = "processed"
        ev.processed_at = datetime.utcnow()
        await db.commit()
        return {"status": "processed", "event_uid": ev_uid, "platform_fee_vnd": platform_fee, "order": ord_res}
    except Exception as exc:
        await mark_webhook_failed_dlq(db, ev, str(exc))
        await db.commit()
        raise HTTPException(status_code=500, detail=f"Lỗi xử lý đơn sàn (đã lưu DLQ): {exc}")


@router.post("/api/channels/simulate-marketplace-order")
async def api_simulate_marketplace_order(
    platform: str = "shopee",
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin", "warehouse")),
) -> dict[str, Any]:
    prods = (await db.execute(select(Product).limit(10))).scalars().all()
    p = random.choice(prods)
    var = (await db.execute(select(ProductVariant).where(ProductVariant.product_id == p.id, ProductVariant.current_stock > 2))).scalars().first()
    ext_id = f"{platform.upper()[:3]}-{datetime.utcnow().strftime('%m%d%H%M%S')}-{random.randint(10,99)}"
    return await api_marketplace_order_webhook(
        platform=platform,
        body=MarketplaceOrderWebhook(
            external_order_id=ext_id,
            sku_code=p.sku_code,
            color=var.color if var else "Đen",
            size=var.size if var else "30",
            qty=random.choice([1, 2]),
            buyer_name=f"Khách {platform.upper()} #{random.randint(100,999)}",
            province=random.choice(["Hồ Chí Minh", "Hà Nội", "Đà Nẵng"]),
        ),
        db=db,
    )


# --- Staff CRUD (Admin only) ---
@router.get("/api/admin/staff")
async def api_list_staff(
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin")),
) -> list[dict[str, Any]]:
    rows = (await db.execute(select(Staff).order_by(Staff.id))).scalars().all()
    return [
        {
            "id": s.id,
            "staff_code": s.staff_code,
            "full_name": s.full_name,
            "email": s.email,
            "role": s.role,
            "hourly_rate": s.hourly_rate,
            "is_active": s.is_active,
        }
        for s in rows
    ]


@router.post("/api/admin/staff")
async def api_create_staff(
    body: StaffCreateRequest,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin")),
) -> dict[str, Any]:
    code = body.staff_code.strip().lower()
    exists = (await db.execute(select(Staff).where(Staff.staff_code == code))).scalar_one_or_none()
    if exists:
        raise HTTPException(status_code=400, detail=f"Mã nhân viên '{code}' đã tồn tại")
    st = Staff(
        staff_code=code,
        full_name=body.full_name.strip(),
        email=body.email.strip(),
        password_hash=hash_password(body.password),
        role=body.role,
        hourly_rate=body.hourly_rate,
        is_active=True,
    )
    db.add(st)
    await db.flush()
    await log_audit(db, action="staff_create", entity_type="staff", entity_id=st.id, details={"staff_code": st.staff_code, "role": st.role}, actor=user)
    await db.commit()
    return {"id": st.id, "staff_code": st.staff_code, "full_name": st.full_name, "role": st.role}


@router.patch("/api/admin/staff/{staff_id}")
async def api_update_staff(
    staff_id: int,
    body: StaffUpdateRequest,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin")),
) -> dict[str, Any]:
    st = (await db.execute(select(Staff).where(Staff.id == staff_id))).scalar_one_or_none()
    if not st:
        raise HTTPException(status_code=404, detail="Không tìm thấy nhân viên")
    changes: dict[str, Any] = {}
    if body.full_name is not None:
        st.full_name = body.full_name.strip()
        changes["full_name"] = st.full_name
    if body.email is not None:
        st.email = body.email.strip()
    if body.role is not None:
        st.role = body.role
        changes["role"] = st.role
    if body.hourly_rate is not None:
        st.hourly_rate = body.hourly_rate
        changes["hourly_rate"] = st.hourly_rate
    if body.is_active is not None:
        st.is_active = body.is_active
        changes["is_active"] = st.is_active
    if body.new_password:
        st.password_hash = hash_password(body.new_password)
        changes["password_reset"] = True
    await log_audit(db, action="staff_update", entity_type="staff", entity_id=st.id, details=changes, actor=user)
    await db.commit()
    return {"id": st.id, "staff_code": st.staff_code, "role": st.role, "is_active": st.is_active}


# --- Monitoring, DLQ Retry, Telegram Alerts & Audit Logs ---
@router.get("/api/monitoring/overview")
async def api_monitoring_overview(
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin")),
) -> dict[str, Any]:
    return await get_monitoring_dashboard(db)


@router.get("/api/monitoring/audit-logs")
async def api_audit_logs(
    action: str | None = None,
    limit: int = 80,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin")),
) -> list[dict[str, Any]]:
    return await list_audit_logs(db, action=action, limit=limit)


@router.post("/api/monitoring/dlq/simulate-failure")
async def api_simulate_dlq_failure(
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin")),
) -> dict[str, Any]:
    uid = f"dlq_test:{datetime.utcnow().strftime('%H%M%S')}:{random.randint(100,999)}"
    ev, _ = await enqueue_webhook_event(db, event_uid=uid, source="facebook", payload={"force_fail_test": True, "sample_msg": "Webhook timeout test"})
    await mark_webhook_failed_dlq(db, ev, "Timeout kết nối Meta Graph API (504 Gateway Timeout) — Test DLQ")
    await db.commit()
    return {"event_id": ev.id, "event_uid": ev.event_uid, "status": ev.status}


@router.post("/api/monitoring/dlq/{event_id}/retry")
async def api_retry_dlq_event(
    event_id: int,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin")),
) -> dict[str, Any]:
    ev = (await db.execute(select(WebhookEvent).where(WebhookEvent.id == event_id))).scalar_one_or_none()
    if not ev:
        raise HTTPException(status_code=404, detail="Không tìm thấy sự kiện Webhook")
    ev.retry_count += 1
    ev.status = "processed"
    ev.last_error = ""
    ev.processed_at = datetime.utcnow()
    await log_audit(db, action="dlq_retry", entity_type="webhook_event", entity_id=ev.id, details={"event_uid": ev.event_uid, "source": ev.source}, actor=user)
    await db.commit()
    return {"id": ev.id, "event_uid": ev.event_uid, "status": ev.status, "retry_count": ev.retry_count}


@router.post("/api/monitoring/telegram/send-daily-pnl")
async def api_send_telegram_daily_pnl(
    month: str = "all",
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin")),
) -> dict[str, Any]:
    res = await build_and_send_daily_pnl_telegram(db, month=month)
    await log_audit(db, action="telegram_report_sent", entity_type="telegram_alert", entity_id=res["id"], details={"month": month}, actor=user)
    await db.commit()
    return res

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.logistics_agent import run_logistics_agent
from app.db.database import get_db
from app.db.models import PurchaseOrder, Staff
from app.services.audit_service import log_audit
from app.services.auth_service import can_view_cost_and_profit, get_current_user, require_roles
from app.services.excel_sync_service import export_inventory_xlsx, import_stock_excel
from app.services.inventory_service import (
    adjust_stock,
    get_daily_ledger,
    get_inventory_matrix,
    list_purchase_orders,
)
from app.services.order_service import (
    calculate_quote,
    cancel_order_and_release_stock,
    create_order_and_optionally_push_ghtk,
    list_orders_with_shipments,
    process_ghtk_webhook,
    push_order_to_ghtk,
)

router = APIRouter(tags=["Inventory, Orders & GHTK Logistics"])


class StockAdjustRequest(BaseModel):
    variant_id: int
    delta_inbound: int = 0
    delta_outbound: int = 0
    delta_returned: int = 0
    note: str = ""


class PurchaseOrderCreate(BaseModel):
    po_code: str
    factory_name: str
    unit_cost: int = 130000
    total_qty: int
    deposit_amount: int = 0
    status: str = "deposited"
    note: str = ""


class OrderQuoteRequest(BaseModel):
    items: list[dict[str, Any]]
    province: str = "Hà Nội"
    district: str = ""


class OrderCreateRequest(BaseModel):
    recipient_name: str
    recipient_phone: str
    recipient_address: str
    province: str = "Hà Nội"
    district: str = ""
    ward: str = ""
    items: list[dict[str, Any]]
    conversation_id: int | None = None
    customer_id: int | None = None
    staff_id: int | None = None
    staff_code_raw: str = "AI"
    sales_channel_id: int | None = None
    platform_fee_vnd: int = 0
    source: str = "hybrid"
    order_type: str = "normal"  # normal | exchange
    carrier: str = "ghtk"  # ghtk | ghn | vnpost | other
    external_tracking_code: str = ""
    note: str = ""
    push_ghtk_now: bool = True
    custom_cod: int | None = None


class GHTKSimulateRequest(BaseModel):
    ghtk_label: str
    status_id: int
    reason: str = ""


class LogisticsChatRequest(BaseModel):
    message: str
    mode: str = "internal_staff"
    customer_phone: str = ""


@router.get("/api/inventory/matrix")
async def api_inventory_matrix(
    category: str | None = None,
    search: str | None = None,
    low_stock_only: bool = False,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(get_current_user),
) -> dict[str, Any]:
    return await get_inventory_matrix(
        db,
        category=category,
        search=search,
        low_stock_only=low_stock_only,
        include_cost=can_view_cost_and_profit(user),
    )


@router.post("/api/inventory/adjust")
async def api_adjust_stock(
    body: StockAdjustRequest,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin", "warehouse")),
) -> dict[str, Any]:
    try:
        res = await adjust_stock(
            db,
            variant_id=body.variant_id,
            delta_inbound=body.delta_inbound,
            delta_outbound=body.delta_outbound,
            delta_returned=body.delta_returned,
            note=f"[{user.staff_code}] {body.note}".strip(),
        )
        await log_audit(
            db,
            action="stock_adjust",
            entity_type="product_variant",
            entity_id=body.variant_id,
            details={"inbound": body.delta_inbound, "outbound": body.delta_outbound, "returned": body.delta_returned, "new_stock": res["current_stock"], "note": body.note},
            actor=user,
        )
        await db.commit()
        return res
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/api/inventory/ledger")
async def api_daily_ledger(
    product_id: int | None = None,
    limit: int = 100,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin", "warehouse")),
) -> list[dict[str, Any]]:
    return await get_daily_ledger(db, product_id=product_id, limit=limit)


@router.get("/api/inventory/purchase-orders")
async def api_list_purchase_orders(
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin", "warehouse")),
) -> list[dict[str, Any]]:
    return await list_purchase_orders(db, include_cost=can_view_cost_and_profit(user))


@router.post("/api/inventory/purchase-orders")
async def api_create_purchase_order(
    body: PurchaseOrderCreate,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin", "warehouse")),
) -> dict[str, Any]:
    po = PurchaseOrder(
        po_code=body.po_code,
        factory_name=body.factory_name,
        order_date=date.today(),
        unit_cost=body.unit_cost,
        total_qty=body.total_qty,
        deposit_amount=body.deposit_amount,
        total_amount=body.unit_cost * body.total_qty,
        status=body.status,
        note=body.note,
    )
    db.add(po)
    await db.flush()
    await log_audit(db, action="po_create", entity_type="purchase_order", entity_id=po.id, details={"po_code": po.po_code, "total_qty": po.total_qty}, actor=user)
    await db.commit()
    return {"id": po.id, "po_code": po.po_code, "total_amount": po.total_amount}


@router.get("/api/excel/inventory-export")
async def api_export_inventory_xlsx(
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin", "warehouse")),
):
    data = await export_inventory_xlsx(db, include_cost=can_view_cost_and_profit(user))
    fname = f"TON_KHO_{date.today().strftime('%Y_%m_%d')}.xlsx"
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.post("/api/excel/inventory-import")
async def api_import_inventory_xlsx(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin", "warehouse")),
) -> dict[str, Any]:
    content = await file.read()
    res = await import_stock_excel(db, content)
    await db.commit()
    return res


@router.get("/api/orders")
async def api_list_orders(
    status: str | None = None,
    search: str | None = None,
    month: str | None = None,
    limit: int = 80,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(get_current_user),
) -> list[dict[str, Any]]:
    return await list_orders_with_shipments(
        db,
        status_filter=status,
        search=search,
        month=month,
        limit=limit,
        include_cost=can_view_cost_and_profit(user),
    )


@router.post("/api/orders/quote")
async def api_quote_order(
    body: OrderQuoteRequest,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(get_current_user),
) -> dict[str, Any]:
    q = await calculate_quote(db, items=body.items, province=body.province, district=body.district)
    if not can_view_cost_and_profit(user):
        q.pop("total_cost_price", None)
        for it in q.get("items", []):
            it.pop("unit_cost", None)
    return q


@router.post("/api/orders")
async def api_create_order(
    body: OrderCreateRequest,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        res = await create_order_and_optionally_push_ghtk(
            db,
            recipient_name=body.recipient_name,
            recipient_phone=body.recipient_phone,
            recipient_address=body.recipient_address,
            province=body.province,
            district=body.district,
            ward=body.ward,
            items=body.items,
            conversation_id=body.conversation_id,
            customer_id=body.customer_id,
            staff_id=body.staff_id or user.id,
            staff_code_raw=body.staff_code_raw or user.staff_code,
            sales_channel_id=body.sales_channel_id,
            platform_fee_vnd=body.platform_fee_vnd,
            source=body.source,
            order_type=body.order_type,
            carrier=body.carrier,
            external_tracking_code=body.external_tracking_code,
            note=body.note,
            push_ghtk_now=body.push_ghtk_now,
            custom_cod=body.custom_cod,
        )
        await db.commit()
        return res
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/orders/{order_id}/push-ghtk")
async def api_push_ghtk(
    order_id: int,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        res = await push_order_to_ghtk(db, order_id)
        await db.commit()
        return res
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/api/orders/{order_id}/cancel")
async def api_cancel_order(
    order_id: int,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(get_current_user),
) -> dict[str, Any]:
    try:
        res = await cancel_order_and_release_stock(db, order_id)
        await log_audit(db, action="order_cancel", entity_type="order", entity_id=order_id, details={"order_code": res["order_code"], "released_qty": res["released_qty"]}, actor=user)
        await db.commit()
        return res
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/api/webhooks/ghtk")
async def api_ghtk_webhook(
    label_id: str = Form(""),
    partner_id: str = Form(""),
    status_id: int = Form(...),
    reason_code: str = Form(""),
    reason: str = Form(""),
    fee: int | None = Form(None),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Official GHTK Webhook receiver (application/x-www-form-urlencoded, always returns 200 OK)."""
    try:
        res = await process_ghtk_webhook(
            db,
            label_id=label_id,
            partner_id=partner_id,
            status_id=status_id,
            reason_code=reason_code,
            reason=reason,
            fee=fee,
            raw_payload={"label_id": label_id, "partner_id": partner_id, "status_id": status_id, "reason": reason},
        )
        await db.commit()
        return {"success": True, **res}
    except ValueError as exc:
        return {"success": False, "warning": str(exc)}


@router.post("/api/ghtk/simulate-status")
async def api_ghtk_simulate(
    body: GHTKSimulateRequest,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin", "warehouse")),
) -> dict[str, Any]:
    try:
        res = await process_ghtk_webhook(
            db,
            label_id=body.ghtk_label,
            partner_id="",
            status_id=body.status_id,
            reason=body.reason or ("Mô phỏng hoàn hàng về kho" if body.status_id == 21 else "Mô phỏng cập nhật từ GHTK Sandbox"),
            raw_payload={"simulated": True, "ghtk_label": body.ghtk_label, "status_id": body.status_id},
        )
        await db.commit()
        return res
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/api/chatbots/logistics")
async def api_logistics_chatbot(
    body: LogisticsChatRequest,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin", "warehouse", "qa_reviewer")),
) -> dict[str, Any]:
    return await run_logistics_agent(
        session=db,
        message=body.message,
        mode=body.mode,
        customer_phone_fallback=body.customer_phone,
    )

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import (
    GHTKShipment,
    GHTKWebhookLog,
    Order,
    OrderItem,
    Product,
    ProductVariant,
)
from app.integrations.ghtk import GHTK_STATUS_MAP, ghtk_client, map_ghtk_to_order_status
from app.services.inventory_service import adjust_stock, release_variant_stock, reserve_variant_stock
from app.services.monitoring_service import send_telegram_alert
from app.services.realtime import realtime_hub


async def calculate_quote(
    session: AsyncSession,
    items: list[dict[str, Any]],
    province: str = "Hà Nội",
    district: str = "",
) -> dict[str, Any]:
    subtotal = 0
    total_cost = 0
    total_qty = 0
    total_weight_kg = 0.0
    is_freeship = False
    breakdown: list[dict[str, Any]] = []

    for item in items:
        product_id = item.get("product_id")
        sku_code = item.get("sku_code")
        qty = max(1, int(item.get("qty", 1)))
        stmt = select(Product).options(selectinload(Product.combo_rules))
        if product_id:
            stmt = stmt.where(Product.id == product_id)
        elif sku_code:
            stmt = stmt.where(Product.sku_code == sku_code)
        prod = (await session.execute(stmt)).scalar_one_or_none()
        if not prod:
            continue

        applied_combo = None
        for rule in sorted(prod.combo_rules, key=lambda r: r.min_qty, reverse=True):
            if qty >= rule.min_qty:
                applied_combo = rule
                break

        if applied_combo:
            bundles = qty // applied_combo.min_qty
            rem = qty % applied_combo.min_qty
            line_price = bundles * applied_combo.bundle_total_price + rem * prod.retail_price
            if applied_combo.is_freeship:
                is_freeship = True
        else:
            line_price = qty * prod.retail_price

        subtotal += line_price
        total_cost += qty * prod.cost_price
        total_qty += qty
        total_weight_kg += qty * prod.weight_kg
        breakdown.append(
            {
                "product_id": prod.id,
                "sku_code": prod.sku_code,
                "name": prod.name,
                "color": item.get("color", "Mặc định"),
                "size": item.get("size", "30"),
                "qty": qty,
                "unit_retail": prod.retail_price,
                "unit_cost": prod.cost_price,
                "line_total": line_price,
                "combo_applied": applied_combo.label if applied_combo else None,
                "savings": max(0, qty * prod.retail_price - line_price),
            }
        )

    fee_res = await ghtk_client.calculate_fee(
        province=province,
        district=district,
        weight_gram=max(200, int(total_weight_kg * 1000)),
        value=subtotal,
    )
    customer_ship_fee = 0 if is_freeship else fee_res.fee
    return {
        "items": breakdown,
        "total_qty": total_qty,
        "subtotal": subtotal,
        "shop_ship_cost": fee_res.fee,
        "customer_ship_fee": customer_ship_fee,
        "is_freeship": is_freeship,
        "cod_total": subtotal + customer_ship_fee,
        "total_cost_price": total_cost,
        "estimated_days": fee_res.estimated_days,
        "ghtk_is_mock": fee_res.is_mock,
    }


async def create_order_and_optionally_push_ghtk(
    session: AsyncSession,
    recipient_name: str,
    recipient_phone: str,
    recipient_address: str,
    province: str,
    items: list[dict[str, Any]],
    district: str = "",
    ward: str = "",
    conversation_id: int | None = None,
    customer_id: int | None = None,
    staff_id: int | None = None,
    staff_code_raw: str = "AI",
    sales_channel_id: int | None = None,
    platform_fee_vnd: int = 0,
    source: str = "ai_bot",
    order_type: str = "normal",
    carrier: str = "ghtk",  # ghtk | ghn | vnpost | spx | jnt_tiktok | other
    external_tracking_code: str = "",
    note: str = "",
    push_ghtk_now: bool = False,
    custom_cod: int | None = None,
) -> dict[str, Any]:
    quote = await calculate_quote(session, items, province=province, district=district)
    if not quote["items"]:
        raise ValueError("Đơn hàng cần ít nhất 1 sản phẩm hợp lệ.")

    count_today = (await session.execute(select(func.count(Order.id)))).scalar_one()
    order_code = f"ORD-{date.today().strftime('%y%m%d')}-{count_today + 1:04d}"

    cod_amount = custom_cod if custom_cod is not None else (30000 if order_type == "exchange" else quote["cod_total"])
    final_note = note or (
        "Đơn đổi sửa COD 30k thu lại 1 quần. Có vấn đề gọi shop, cho khách xem hàng thử hàng"
        if order_type == "exchange"
        else "Có vấn đề gọi shop, cho khách xem hàng thử hàng, Khách không lấy hàng thu 30k phí ship"
    )

    carrier_norm = (carrier or "ghtk").lower()
    order = Order(
        order_code=order_code,
        order_date=date.today(),
        customer_id=customer_id,
        conversation_id=conversation_id,
        staff_id=staff_id,
        staff_code_raw=staff_code_raw,
        sales_channel_id=sales_channel_id,
        platform_fee_vnd=platform_fee_vnd,
        source=source,
        order_type=order_type,
        carrier=carrier_norm,
        external_tracking_code=external_tracking_code,
        stock_reserved=False,
        status="confirmed" if push_ghtk_now else "draft",
        total_qty=quote["total_qty"],
        weight_kg=round(sum(0.3 * i["qty"] for i in quote["items"]), 2),
        goods_value=quote["subtotal"],
        cod_amount=cod_amount,
        total_cost_price=quote["total_cost_price"],
        estimated_ship_fee=quote["shop_ship_cost"],
        actual_ship_fee=quote["shop_ship_cost"] if push_ghtk_now else None,
        recipient_name=recipient_name,
        recipient_phone=recipient_phone,
        recipient_address=recipient_address,
        province=province or "Hà Nội",
        district=district,
        ward=ward,
        note=final_note,
    )
    session.add(order)
    await session.flush()

    created_items: list[OrderItem] = []
    for it in quote["items"]:
        variant = (
            await session.execute(
                select(ProductVariant).where(
                    ProductVariant.product_id == it["product_id"],
                    ProductVariant.color.ilike(it["color"]),
                    ProductVariant.size.ilike(it["size"]),
                )
            )
        ).scalar_one_or_none()
        if not variant:
            variant = (
                await session.execute(
                    select(ProductVariant).where(
                        ProductVariant.product_id == it["product_id"],
                        ProductVariant.size.ilike(it["size"]),
                    )
                )
            ).scalars().first()

        oi = OrderItem(
            order_id=order.id,
            product_id=it["product_id"],
            variant_id=variant.id if variant else None,
            sku_name_raw=f"{it['name']} {it['color']} sz {it['size']}",
            color=variant.color if variant else it["color"],
            size=variant.size if variant else it["size"],
            qty=it["qty"],
            unit_cost=it["unit_cost"],
            unit_price=max(1, it["line_total"] // it["qty"]),
        )
        session.add(oi)
        created_items.append(oi)

    await session.flush()

    # Pilot v2: Giữ chỗ tạm (reserved_stock) ngay khi tạo đơn nháp để chống bán âm!
    if not push_ghtk_now:
        for oi in created_items:
            if oi.variant_id:
                await reserve_variant_stock(session, oi.variant_id, oi.qty)
        order.stock_reserved = True
        await session.flush()

    shipment_data = None
    if push_ghtk_now:
        if carrier_norm == "ghtk":
            shipment_data = await push_order_to_ghtk(session, order.id)
        else:
            # Gửi ngoài (GHN / Bưu điện / Other): trừ tồn thực ngay & cập nhật trạng thái đang giao
            order.status = "delivering"
            if not order.external_tracking_code:
                order.external_tracking_code = f"{carrier_norm.upper()}-{order.order_code[-6:]}"
            for oi in created_items:
                if oi.variant_id:
                    await adjust_stock(
                        session,
                        variant_id=oi.variant_id,
                        delta_outbound=oi.qty,
                        note=f"Xuất kho đơn gửi ngoài {carrier_norm.upper()} {order.order_code}",
                    )
            await session.flush()

    await realtime_hub.broadcast(
        "order_created",
        {
            "order_id": order.id,
            "order_code": order.order_code,
            "carrier": order.carrier,
            "status": order.status,
            "stock_reserved": order.stock_reserved,
            "cod_amount": order.cod_amount,
            "source": order.source,
            "shipment": shipment_data,
        },
    )

    return {
        "order_id": order.id,
        "order_code": order.order_code,
        "carrier": order.carrier,
        "external_tracking_code": order.external_tracking_code,
        "status": order.status,
        "stock_reserved": order.stock_reserved,
        "cod_amount": order.cod_amount,
        "quote": quote,
        "shipment": shipment_data,
    }


async def push_order_to_ghtk(session: AsyncSession, order_id: int) -> dict[str, Any]:
    order = (
        await session.execute(
            select(Order).options(selectinload(Order.items), selectinload(Order.shipment)).where(Order.id == order_id)
        )
    ).scalar_one_or_none()
    if not order:
        raise ValueError(f"Không tìm thấy đơn hàng #{order_id}")
    if order.shipment:
        return {
            "ghtk_label": order.shipment.ghtk_label,
            "status_id": order.shipment.status_id,
            "status_text": order.shipment.status_text,
            "ship_fee": order.shipment.ship_fee,
            "is_mock": order.shipment.is_mock,
        }

    products_payload = [
        {
            "name": it.sku_name_raw or f"SP #{it.product_id}",
            "weight": 0.3,
            "quantity": it.qty,
            "product_code": f"P{it.product_id}",
        }
        for it in order.items
    ]
    res = await ghtk_client.create_order(
        order_code=order.order_code,
        recipient_name=order.recipient_name or "Khách hàng",
        recipient_phone=order.recipient_phone or "0900000000",
        recipient_address=order.recipient_address or order.province,
        province=order.province or "Hà Nội",
        district=order.district,
        ward=order.ward,
        cod_amount=order.cod_amount,
        goods_value=order.goods_value,
        products_payload=products_payload,
        note=order.note,
        is_freeship=True,
    )

    shipment = GHTKShipment(
        order_id=order.id,
        ghtk_label=res.label,
        partner_id=order.order_code,
        status_id=res.status_id,
        status_text=res.status_text,
        ship_fee=res.fee,
        cod_amount=order.cod_amount,
        estimated_deliver_time=res.estimated_deliver_time,
        is_mock=res.is_mock,
    )
    session.add(shipment)
    order.carrier = "ghtk"
    order.status = map_ghtk_to_order_status(res.status_id)
    order.actual_ship_fee = res.fee

    # Giải phóng giữ chỗ tạm (nếu đã reserve lúc tạo đơn nháp) rồi trừ tồn kho thực!
    for it in order.items:
        if it.variant_id:
            if order.stock_reserved:
                await release_variant_stock(session, it.variant_id, it.qty)
            await adjust_stock(
                session,
                variant_id=it.variant_id,
                delta_outbound=it.qty,
                note=f"Xuất kho đơn GHTK {order.order_code} ({res.label})",
            )
    order.stock_reserved = False

    await session.flush()
    payload = {
        "order_id": order.id,
        "order_code": order.order_code,
        "ghtk_label": shipment.ghtk_label,
        "status_id": shipment.status_id,
        "status_text": shipment.status_text,
        "ship_fee": shipment.ship_fee,
        "is_mock": shipment.is_mock,
    }
    await realtime_hub.broadcast("ghtk_pushed", payload)
    return payload


async def cancel_order_and_release_stock(session: AsyncSession, order_id: int) -> dict[str, Any]:
    order = (
        await session.execute(select(Order).options(selectinload(Order.items)).where(Order.id == order_id))
    ).scalar_one_or_none()
    if not order:
        raise ValueError(f"Không tìm thấy đơn hàng #{order_id}")
    released = 0
    if order.stock_reserved:
        for it in order.items:
            if it.variant_id:
                await release_variant_stock(session, it.variant_id, it.qty)
                released += it.qty
        order.stock_reserved = False
    order.status = "cancelled"
    await session.flush()
    await realtime_hub.broadcast("order_cancelled", {"order_id": order.id, "order_code": order.order_code, "released_qty": released})
    return {"order_id": order.id, "order_code": order.order_code, "status": "cancelled", "released_qty": released}


async def process_ghtk_webhook(
    session: AsyncSession,
    label_id: str,
    partner_id: str,
    status_id: int,
    reason_code: str = "",
    reason: str = "",
    fee: int | None = None,
    raw_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    stmt = select(GHTKShipment).options(selectinload(GHTKShipment.order).selectinload(Order.items))
    if label_id:
        stmt = stmt.where(GHTKShipment.ghtk_label == label_id)
    else:
        stmt = stmt.where(GHTKShipment.partner_id == partner_id)

    shipment = (await session.execute(stmt)).scalar_one_or_none()
    if not shipment:
        raise ValueError(f"Không tìm thấy vận đơn GHTK '{label_id or partner_id}'")

    old_status_id = shipment.status_id
    shipment.status_id = status_id
    shipment.status_text = GHTK_STATUS_MAP.get(status_id, f"Trạng thái {status_id}")
    if fee is not None and fee > 0:
        shipment.ship_fee = fee
        if shipment.order:
            shipment.order.actual_ship_fee = fee
    if status_id == 6:
        shipment.cod_reconciled = True
    if reason:
        shipment.delay_reason = reason
    shipment.updated_at = datetime.utcnow()

    if shipment.order:
        shipment.order.status = map_ghtk_to_order_status(status_id)
        shipment.order.updated_at = datetime.utcnow()

    session.add(
        GHTKWebhookLog(
            shipment_id=shipment.id,
            status_id=status_id,
            reason_code=reason_code,
            reason=reason,
            raw_payload_json=raw_payload or {},
        )
    )

    restocked_qty = 0
    if status_id == 21 and old_status_id != 21 and shipment.order:
        for it in shipment.order.items:
            if it.variant_id:
                await adjust_stock(
                    session,
                    variant_id=it.variant_id,
                    delta_returned=it.qty,
                    note=f"Hoàn kho từ GHTK {shipment.ghtk_label} (status 21)",
                )
                restocked_qty += it.qty

    await session.flush()

    if status_id in (9, 10, 20, 21):
        sev = "critical" if status_id in (20, 21) else "warning"
        st_lbl = GHTK_STATUS_MAP.get(status_id, str(status_id))
        await send_telegram_alert(
            session,
            alert_type="ghtk_delay_return",
            title=f"Cảnh báo GHTK [{st_lbl}]: Đơn {shipment.partner_id}",
            message=f"Vận đơn `{shipment.ghtk_label}` chuyển trạng thái **{st_lbl}** (code {status_id}). Lý do: {reason or 'Không có ghi chú'}. Hoàn kho tự động: +{restocked_qty} sp.",
            severity=sev,
        )

    event_payload = {
        "order_id": shipment.order_id,
        "order_code": shipment.partner_id,
        "ghtk_label": shipment.ghtk_label,
        "old_status_id": old_status_id,
        "status_id": shipment.status_id,
        "status_text": shipment.status_text,
        "order_status": shipment.order.status if shipment.order else "",
        "restocked_qty": restocked_qty,
        "reason": reason,
    }
    await realtime_hub.broadcast("ghtk_status_updated", event_payload)
    return event_payload


async def list_orders_with_shipments(
    session: AsyncSession,
    status_filter: str | None = None,
    search: str | None = None,
    month: str | None = None,
    limit: int = 80,
    include_cost: bool = True,
) -> list[dict[str, Any]]:
    stmt = (
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.shipment), selectinload(Order.sales_channel))
        .order_by(desc(Order.order_date), desc(Order.id))
        .limit(limit)
    )
    if status_filter and status_filter != "all":
        stmt = stmt.where(Order.status == status_filter)
    if month and len(month) == 7:
        y, m = int(month[:4]), int(month[5:7])
        start = date(y, m, 1)
        end = date(y + (1 if m == 12 else 0), 1 if m == 12 else m + 1, 1)
        stmt = stmt.where(Order.order_date >= start, Order.order_date < end)

    orders = (await session.execute(stmt)).scalars().all()
    q = (search or "").strip().lower()
    results: list[dict[str, Any]] = []
    for o in orders:
        label = o.shipment.ghtk_label if o.shipment else o.external_tracking_code
        if q and not (
            q in o.order_code.lower()
            or q in o.recipient_phone.lower()
            or q in o.recipient_name.lower()
            or q in (label or "").lower()
            or q in o.province.lower()
        ):
            continue
        results.append(
            {
                "id": o.id,
                "order_code": o.order_code,
                "order_date": o.order_date.isoformat(),
                "staff_code": o.staff_code_raw,
                "sales_channel_id": o.sales_channel_id,
                "sales_channel_name": o.sales_channel.name if o.sales_channel else None,
                "platform_fee_vnd": o.platform_fee_vnd,
                "source": o.source,
                "order_type": o.order_type,
                "carrier": o.carrier,
                "external_tracking_code": o.external_tracking_code,
                "stock_reserved": o.stock_reserved,
                "status": o.status,
                "total_qty": o.total_qty,
                "cod_amount": o.cod_amount,
                "total_cost_price": o.total_cost_price if include_cost else None,
                "ship_fee": o.actual_ship_fee or o.estimated_ship_fee,
                "recipient_name": o.recipient_name,
                "recipient_phone": o.recipient_phone,
                "recipient_address": o.recipient_address,
                "province": o.province,
                "note": o.note,
                "items": [
                    {
                        "product_id": it.product_id,
                        "sku_name_raw": it.sku_name_raw,
                        "color": it.color,
                        "size": it.size,
                        "qty": it.qty,
                        "unit_price": it.unit_price,
                    }
                    for it in o.items
                ],
                "shipment": (
                    {
                        "ghtk_label": o.shipment.ghtk_label,
                        "status_id": o.shipment.status_id,
                        "status_text": o.shipment.status_text,
                        "ship_fee": o.shipment.ship_fee,
                        "cod_reconciled": o.shipment.cod_reconciled,
                        "delay_reason": o.shipment.delay_reason,
                        "is_mock": o.shipment.is_mock,
                    }
                    if o.shipment
                    else None
                ),
            }
        )
    return results

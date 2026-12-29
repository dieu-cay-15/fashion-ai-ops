from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import InventoryDailyLedger, Product, ProductVariant, PurchaseOrder
from app.services.realtime import realtime_hub


async def get_inventory_matrix(
    session: AsyncSession,
    category: str | None = None,
    search: str | None = None,
    low_stock_only: bool = False,
    include_cost: bool = True,
) -> dict[str, Any]:
    stmt = (
        select(Product)
        .options(selectinload(Product.variants), selectinload(Product.combo_rules))
        .order_by(Product.category, Product.name)
    )
    if category and category != "all":
        stmt = stmt.where(Product.category == category)
    products = (await session.execute(stmt)).scalars().all()

    total_sku = 0
    total_units = 0
    total_reserved = 0
    low_stock_alerts: list[dict[str, Any]] = []
    out_of_stock_count = 0
    rows: list[dict[str, Any]] = []

    q = (search or "").strip().lower()
    for p in products:
        if q and (q not in p.name.lower() and q not in p.sku_code.lower() and q not in p.category.lower()):
            continue

        by_color: dict[str, dict[str, Any]] = {}
        for v in p.variants:
            total_sku += 1
            total_units += v.current_stock
            total_reserved += v.reserved_stock
            avail = max(0, v.current_stock - v.reserved_stock)
            if avail <= 0:
                out_of_stock_count += 1
            if avail <= v.low_stock_threshold:
                low_stock_alerts.append(
                    {
                        "variant_id": v.id,
                        "sku_code": p.sku_code,
                        "product_name": p.name,
                        "color": v.color,
                        "size": v.size,
                        "current_stock": v.current_stock,
                        "reserved_stock": v.reserved_stock,
                        "available_stock": avail,
                        "threshold": v.low_stock_threshold,
                        "severity": "critical" if avail <= 0 else "warning",
                    }
                )
            by_color.setdefault(v.color, {})[v.size] = {
                "variant_id": v.id,
                "stock": v.current_stock,
                "reserved": v.reserved_stock,
                "available": avail,
                "safety_stock_buffer": v.safety_stock_buffer,
                "marketplace_qty": max(0, avail - v.safety_stock_buffer),
                "threshold": v.low_stock_threshold,
            }

        for color, sizes_map in by_color.items():
            if low_stock_only and not any(info["available"] <= info["threshold"] for info in sizes_map.values()):
                continue
            rows.append(
                {
                    "product_id": p.id,
                    "sku_code": p.sku_code,
                    "product_name": p.name,
                    "category": p.category,
                    "size_scale": p.size_scale,
                    "cost_price": p.cost_price if include_cost else None,
                    "retail_price": p.retail_price,
                    "combo_2_price": p.combo_rules[0].bundle_total_price if p.combo_rules else None,
                    "color": color,
                    "sizes": sizes_map,
                    "row_total": sum(info["stock"] for info in sizes_map.values()),
                    "row_reserved": sum(info["reserved"] for info in sizes_map.values()),
                }
            )

    low_stock_alerts.sort(key=lambda x: x["available_stock"])
    return {
        "summary": {
            "total_products": len(products),
            "total_variants": total_sku,
            "total_units": total_units,
            "total_reserved": total_reserved,
            "total_available": max(0, total_units - total_reserved),
            "low_stock_count": len(low_stock_alerts),
            "out_of_stock_count": out_of_stock_count,
        },
        "alerts": low_stock_alerts[:40],
        "matrix": rows,
    }


async def reserve_variant_stock(session: AsyncSession, variant_id: int, qty: int) -> dict[str, Any]:
    """Giữ chỗ tạm (reserved_stock) khi tạo đơn chờ duyệt để tránh bán âm."""
    v = (await session.execute(select(ProductVariant).where(ProductVariant.id == variant_id))).scalar_one_or_none()
    if not v:
        raise ValueError(f"Không tìm thấy biến thể kho #{variant_id}")
    avail = max(0, v.current_stock - v.reserved_stock)
    if avail < qty:
        raise ValueError(f"Không đủ tồn khả dụng cho size {v.size} màu {v.color} (còn khả dụng: {avail}, yêu cầu: {qty})")
    v.reserved_stock += qty
    await session.flush()
    await realtime_hub.broadcast("inventory_reserved", {"variant_id": v.id, "reserved_stock": v.reserved_stock, "available": v.current_stock - v.reserved_stock})
    return {"variant_id": v.id, "reserved_stock": v.reserved_stock, "available_stock": v.current_stock - v.reserved_stock}


async def release_variant_stock(session: AsyncSession, variant_id: int, qty: int) -> dict[str, Any]:
    v = (await session.execute(select(ProductVariant).where(ProductVariant.id == variant_id))).scalar_one_or_none()
    if not v:
        return {"variant_id": variant_id, "reserved_stock": 0}
    v.reserved_stock = max(0, v.reserved_stock - qty)
    await session.flush()
    return {"variant_id": v.id, "reserved_stock": v.reserved_stock, "available_stock": max(0, v.current_stock - v.reserved_stock)}


async def adjust_stock(
    session: AsyncSession,
    variant_id: int,
    delta_inbound: int = 0,
    delta_outbound: int = 0,
    delta_returned: int = 0,
    note: str = "",
    ledger_date: date | None = None,
) -> dict[str, Any]:
    v = (
        await session.execute(
            select(ProductVariant).options(selectinload(ProductVariant.product)).where(ProductVariant.id == variant_id)
        )
    ).scalar_one_or_none()
    if not v:
        raise ValueError(f"Không tìm thấy biến thể kho #{variant_id}")

    today = ledger_date or date.today()
    prev_stock = v.current_stock
    new_stock = max(0, prev_stock + delta_inbound + delta_returned - delta_outbound)
    v.current_stock = new_stock

    ledger = (
        await session.execute(
            select(InventoryDailyLedger).where(
                InventoryDailyLedger.variant_id == v.id,
                InventoryDailyLedger.ledger_date == today,
            )
        )
    ).scalar_one_or_none()

    if not ledger:
        ledger = InventoryDailyLedger(
            ledger_date=today,
            variant_id=v.id,
            opening_qty=prev_stock,
            inbound_qty=delta_inbound,
            outbound_qty=delta_outbound,
            returned_qty=delta_returned,
            closing_qty=new_stock,
            note=note,
        )
        session.add(ledger)
    else:
        ledger.inbound_qty += delta_inbound
        ledger.outbound_qty += delta_outbound
        ledger.returned_qty += delta_returned
        ledger.closing_qty = max(0, ledger.opening_qty + ledger.inbound_qty + ledger.returned_qty - ledger.outbound_qty)
        v.current_stock = ledger.closing_qty
        if note:
            ledger.note = f"{ledger.note}; {note}".strip("; ")[:250]

    await session.flush()

    # v3 Omnichannel: cảnh báo Telegram nếu sắp hết hàng & đồng bộ Safety Stock lên Shopee/TikTok
    if delta_outbound > 0:
        from app.services.omnichannel_service import check_and_alert_low_stock, sync_stock_to_marketplaces
        await check_and_alert_low_stock(session, v)
        await sync_stock_to_marketplaces(session, variant_id=v.id)

    payload = {
        "variant_id": v.id,
        "sku_code": v.product.sku_code if v.product else "",
        "product_name": v.product.name if v.product else "",
        "color": v.color,
        "size": v.size,
        "current_stock": v.current_stock,
        "reserved_stock": v.reserved_stock,
        "available_stock": max(0, v.current_stock - v.reserved_stock),
        "delta_inbound": delta_inbound,
        "delta_outbound": delta_outbound,
        "delta_returned": delta_returned,
        "note": note,
    }
    await realtime_hub.broadcast("inventory_updated", payload)
    return payload


async def get_daily_ledger(
    session: AsyncSession,
    product_id: int | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    stmt = (
        select(InventoryDailyLedger)
        .join(ProductVariant, InventoryDailyLedger.variant_id == ProductVariant.id)
        .join(Product, ProductVariant.product_id == Product.id)
        .options(selectinload(InventoryDailyLedger.variant).selectinload(ProductVariant.product))
        .order_by(desc(InventoryDailyLedger.ledger_date), desc(InventoryDailyLedger.id))
        .limit(limit)
    )
    if product_id:
        stmt = stmt.where(Product.id == product_id)
    rows = (await session.execute(stmt)).scalars().all()
    return [
        {
            "id": l.id,
            "date": l.ledger_date.isoformat(),
            "sku_code": l.variant.product.sku_code,
            "product_name": l.variant.product.name,
            "color": l.variant.color,
            "size": l.variant.size,
            "opening_qty": l.opening_qty,
            "inbound_qty": l.inbound_qty,
            "outbound_qty": l.outbound_qty,
            "returned_qty": l.returned_qty,
            "closing_qty": l.closing_qty,
            "note": l.note,
        }
        for l in rows
    ]


async def list_purchase_orders(session: AsyncSession, include_cost: bool = True) -> list[dict[str, Any]]:
    pos = (await session.execute(select(PurchaseOrder).order_by(desc(PurchaseOrder.order_date)))).scalars().all()
    return [
        {
            "id": po.id,
            "po_code": po.po_code,
            "factory_name": po.factory_name,
            "order_date": po.order_date.isoformat(),
            "expected_date": po.expected_date.isoformat() if po.expected_date else None,
            "unit_cost": po.unit_cost if include_cost else None,
            "total_qty": po.total_qty,
            "deposit_amount": po.deposit_amount if include_cost else None,
            "total_amount": po.total_amount if include_cost else None,
            "remaining_amount": max(0, po.total_amount - po.deposit_amount) if include_cost else None,
            "status": po.status,
            "size_breakdown": po.size_breakdown_json,
            "note": po.note,
        }
        for po in pos
    ]

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import desc, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import (
    GHTKShipment,
    KnowledgeArticle,
    Order,
    Product,
    ProductVariant,
    SizeChart,
)
from app.etl.import_sheets import slugify_sku
from app.services.analytics_service import get_monthly_pnl_dashboard
from app.services.inventory_service import get_inventory_matrix
from app.services.order_service import calculate_quote
from app.services.payroll_service import get_payroll_and_qa_dashboard


async def tool_search_products(
    session: AsyncSession,
    query: str = "",
    category: str | None = None,
    max_price: int | None = None,
    limit: int = 5,
) -> list[dict[str, Any]]:
    stmt = select(Product).options(selectinload(Product.variants), selectinload(Product.combo_rules))
    if category:
        stmt = stmt.where(Product.category == category)
    if max_price:
        stmt = stmt.where(Product.retail_price <= max_price)
    products = (await session.execute(stmt)).scalars().all()

    q_norm = slugify_sku(query).lower()
    q_words = [w for w in re.split(r"[\s_\-]+", q_norm) if len(w) >= 2]

    scored: list[tuple[int, Product]] = []
    for p in products:
        p_slug = p.sku_code.lower()
        p_name_slug = slugify_sku(p.name).lower()
        score = 0
        if q_norm and (q_norm in p_slug or q_norm in p_name_slug):
            score += 10
        for w in q_words:
            if w in p_slug or w in p_name_slug:
                score += 4
            if w in p.category.lower():
                score += 2
            # Common Vietnamese clothing aliases
            if w in ("bo", "jean", "jeans", "quan") and p.category == "jeans":
                score += 1
            if w in ("sip", "boxer", "lot") and p.category == "sip_nam":
                score += 3
            if w in ("short", "soc", "dui") and p.category in ("short", "sip_nam"):
                score += 2
            if w in ("jogger", "jg") and p.category == "jogger":
                score += 3
            if w in ("kaki",) and p.category == "kaki":
                score += 3
            if w in ("ao", "khoac", "jacket", "tau") and p.category == "ao":
                score += 3
        if score > 0 or not q_words:
            scored.append((score, p))

    scored.sort(key=lambda x: (-x[0], -sum(v.current_stock for v in x[1].variants)))
    out = []
    for _, p in scored[:limit]:
        total_stock = sum(max(0, v.current_stock - v.reserved_stock) for v in p.variants)
        avail_colors = sorted({v.color for v in p.variants if (v.current_stock - v.reserved_stock) > 0})
        avail_sizes = sorted({v.size for v in p.variants if (v.current_stock - v.reserved_stock) > 0})
        out.append(
            {
                "product_id": p.id,
                "sku_code": p.sku_code,
                "name": p.name,
                "category": p.category,
                "size_scale": p.size_scale,
                "retail_price": p.retail_price,
                "combo_2_price": p.combo_rules[0].bundle_total_price if p.combo_rules else None,
                "total_stock": total_stock,
                "available_colors": avail_colors,
                "available_sizes": avail_sizes,
            }
        )
    return out


async def tool_check_inventory(
    session: AsyncSession,
    sku_code: str,
    color: str | None = None,
    size: str | None = None,
) -> dict[str, Any]:
    prod = (
        await session.execute(
            select(Product)
            .options(selectinload(Product.variants), selectinload(Product.combo_rules))
            .where(Product.sku_code == sku_code)
        )
    ).scalar_one_or_none()
    if not prod:
        return {"found": False, "sku_code": sku_code, "message": "Không tìm thấy mã sản phẩm trong kho."}

    matches = []
    for v in prod.variants:
        if color and color.lower() not in v.color.lower():
            continue
        if size and v.size.upper() != size.upper():
            continue
        avail = max(0, v.current_stock - v.reserved_stock)
        matches.append(
            {
                "variant_id": v.id,
                "color": v.color,
                "size": v.size,
                "stock": v.current_stock,
                "reserved": v.reserved_stock,
                "available_stock": avail,
                "in_stock": avail > 0,
            }
        )

    return {
        "found": True,
        "product_id": prod.id,
        "sku_code": prod.sku_code,
        "product_name": prod.name,
        "retail_price": prod.retail_price,
        "combo_2_price": prod.combo_rules[0].bundle_total_price if prod.combo_rules else None,
        "matched_variants": matches,
        "any_in_stock": any(m["in_stock"] for m in matches),
        "all_in_stock_sizes": sorted({v.size for v in prod.variants if (v.current_stock - v.reserved_stock) > 0}),
    }


async def tool_recommend_size(
    session: AsyncSession,
    category: str = "jeans",
    height_cm: int | None = None,
    weight_kg: int | None = None,
    fit_pref: str = "vừa",
) -> dict[str, Any]:
    charts = (
        await session.execute(select(SizeChart).where(SizeChart.category == category).order_by(SizeChart.min_weight_kg))
    ).scalars().all()
    if not charts:
        charts = (
            await session.execute(select(SizeChart).where(SizeChart.category == "jeans").order_by(SizeChart.min_weight_kg))
        ).scalars().all()

    if not weight_kg:
        return {
            "recommended": None,
            "need_info": "Chưa có cân nặng của khách hàng",
            "chart_summary": [f"{c.size_label}/{c.waist_size}: {int(c.min_weight_kg)}-{int(c.max_weight_kg)}kg" for c in charts],
        }

    adj_weight = weight_kg + (3 if any(k in fit_pref.lower() for k in ["rộng", "thoải mái", "bụng"]) else 0)
    chosen = charts[-1]
    borderline = False
    for idx, c in enumerate(charts):
        if c.min_weight_kg <= adj_weight <= c.max_weight_kg:
            chosen = c
            if abs(adj_weight - c.max_weight_kg) <= 2 and idx + 1 < len(charts):
                borderline = True
            break
        if adj_weight < c.min_weight_kg:
            chosen = c
            break

    # Height bump for very tall customers
    if height_cm and height_cm >= 178 and chosen.size_label in ("S", "M", "L"):
        idx = charts.index(chosen)
        if idx + 1 < len(charts):
            chosen = charts[idx + 1]

    return {
        "category": category,
        "height_cm": height_cm,
        "weight_kg": weight_kg,
        "recommended_letter": chosen.size_label,
        "recommended_numeric": chosen.waist_size or chosen.size_label,
        "length_cm": chosen.length_cm,
        "borderline": borderline,
        "note": "Ranh giới giữa 2 size, nên hỏi khách thích mặc ôm hay rộng" if borderline else "Chuẩn form bảng size shop",
    }


async def tool_search_knowledge_base(session: AsyncSession, question: str) -> list[dict[str, Any]]:
    articles = (
        await session.execute(select(KnowledgeArticle).where(KnowledgeArticle.is_active.is_(True)))
    ).scalars().all()
    q_slug = slugify_sku(question).lower().replace("_", " ")
    scored = []
    for a in articles:
        kws = [k.strip().lower() for k in a.keywords.split(",") if k.strip()]
        score = sum(3 for kw in kws if kw in q_slug)
        if any(w in slugify_sku(a.title).lower() for w in q_slug.split() if len(w) >= 3):
            score += 2
        if a.category == "qa_learned" and score > 0:
            score += 2  # Ưu tiên câu trả lời mẫu đã được QA nhân viên chuẩn hóa
        if score > 0:
            scored.append((score, a))
    scored.sort(key=lambda x: -x[0])
    return [{"id": a.id, "title": a.title, "category": a.category, "content": a.content} for _, a in scored[:3]]


async def tool_track_ghtk_order(session: AsyncSession, query: str) -> list[dict[str, Any]]:
    q = (query or "").strip()
    if not q:
        return []
    # Normalize digits if phone
    digits = re.sub(r"\D", "", q)
    conditions = [
        Order.order_code.ilike(f"%{q}%"),
        Order.recipient_phone.ilike(f"%{q}%"),
        GHTKShipment.ghtk_label.ilike(f"%{q}%"),
    ]
    if len(digits) >= 4:
        conditions.append(Order.recipient_phone.ilike(f"%{digits[-4:]}%"))

    stmt = (
        select(Order)
        .outerjoin(GHTKShipment, GHTKShipment.order_id == Order.id)
        .options(selectinload(Order.shipment), selectinload(Order.items))
        .where(or_(*conditions))
        .order_by(desc(Order.id))
        .limit(5)
    )
    orders = (await session.execute(stmt)).scalars().all()
    return [
        {
            "order_id": o.id,
            "order_code": o.order_code,
            "order_date": o.order_date.isoformat(),
            "order_type": o.order_type,
            "status": o.status,
            "cod_amount": o.cod_amount,
            "recipient_name": o.recipient_name,
            "recipient_phone": o.recipient_phone,
            "province": o.province,
            "items": [f"{it.sku_name_raw} (SL {it.qty})" for it in o.items],
            "ghtk_label": o.shipment.ghtk_label if o.shipment else "Chưa đẩy GHTK",
            "ghtk_status_id": o.shipment.status_id if o.shipment else None,
            "ghtk_status_text": o.shipment.status_text if o.shipment else "Đơn nháp chưa gửi",
            "delay_reason": o.shipment.delay_reason if o.shipment else "",
            "cod_reconciled": o.shipment.cod_reconciled if o.shipment else False,
        }
        for o in orders
    ]


async def tool_list_problematic_shipments(session: AsyncSession, limit: int = 15) -> dict[str, Any]:
    stmt = (
        select(GHTKShipment)
        .options(selectinload(GHTKShipment.order))
        .where(GHTKShipment.status_id.in_([7, 8, 9, 10, 20]))
        .order_by(desc(GHTKShipment.updated_at))
        .limit(limit)
    )
    shipments = (await session.execute(stmt)).scalars().all()

    unreconciled_stmt = select(GHTKShipment).where(GHTKShipment.status_id == 5, GHTKShipment.cod_reconciled.is_(False))
    unreconciled = (await session.execute(unreconciled_stmt)).scalars().all()

    return {
        "problematic_count": len(shipments),
        "unreconciled_cod_orders": len(unreconciled),
        "unreconciled_cod_total": sum(s.cod_amount for s in unreconciled),
        "shipments": [
            {
                "ghtk_label": s.ghtk_label,
                "order_code": s.partner_id,
                "status_id": s.status_id,
                "status_text": s.status_text,
                "delay_reason": s.delay_reason or "Cần kiểm tra với bưu cục GHTK",
                "cod_amount": s.cod_amount,
                "recipient_phone": s.order.recipient_phone if s.order else "",
                "province": s.order.province if s.order else "",
            }
            for s in shipments
        ],
    }


async def tool_bi_analytics_snapshot(
    session: AsyncSession,
    month: str = "2023-05",
    return_rate_override: float | None = None,
) -> dict[str, Any]:
    pnl = await get_monthly_pnl_dashboard(session, month=month, return_rate_override=return_rate_override)
    inv = await get_inventory_matrix(session)
    pay = await get_payroll_and_qa_dashboard(session)
    return {
        "month": pnl["selected_month"],
        "kpi": pnl["kpi"],
        "by_channel": pnl.get("by_channel", []),
        "top_5_products": pnl["by_product"][:5],
        "bottom_3_products": pnl["by_product"][-3:] if len(pnl["by_product"]) > 3 else [],
        "inventory_summary": inv["summary"],
        "low_stock_alerts": inv["alerts"][:10],
        "payroll_summary": pay["summary"],
        "staff_qa_ranking": sorted(pay["payroll_rows"], key=lambda r: (-r["qa_review_count"], -r["total_hours"]))[:5],
    }

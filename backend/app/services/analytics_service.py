from __future__ import annotations

from collections import defaultdict
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import DailyAdSpend, Order, OrderItem, SalesChannel, SystemConfig


async def get_available_months(session: AsyncSession) -> list[str]:
    dates = (await session.execute(select(Order.order_date).distinct())).scalars().all()
    months = sorted({f"{d.year:04d}-{d.month:02d}" for d in dates}, reverse=True)
    today_m = date.today().strftime("%Y-%m")
    if today_m not in months:
        months.insert(0, today_m)
    return months


async def get_monthly_pnl_dashboard(
    session: AsyncSession,
    month: str | None = None,
    return_rate_override: float | None = None,
    sales_channel_id: int | None = None,
    platform: str | None = None,
) -> dict[str, Any]:
    cfg = (await session.execute(select(SystemConfig))).scalar_one_or_none()
    est_return_rate = return_rate_override if return_rate_override is not None else (cfg.estimated_return_rate if cfg else 0.20)
    avail_months = await get_available_months(session)

    selected_month = month
    if not selected_month:
        selected_month = "2023-05" if "2023-05" in avail_months else (avail_months[0] if avail_months else date.today().strftime("%Y-%m"))

    channels = (await session.execute(select(SalesChannel).order_by(SalesChannel.id))).scalars().all()
    channel_map = {c.id: c for c in channels}

    order_stmt = (
        select(Order)
        .options(selectinload(Order.items).selectinload(OrderItem.product), selectinload(Order.shipment))
        .order_by(Order.order_date, Order.id)
    )
    ad_stmt = select(DailyAdSpend)

    if selected_month != "all" and len(selected_month) == 7:
        y, m = int(selected_month[:4]), int(selected_month[5:7])
        start = date(y, m, 1)
        end = date(y + (1 if m == 12 else 0), 1 if m == 12 else m + 1, 1)
        order_stmt = order_stmt.where(Order.order_date >= start, Order.order_date < end)
        ad_stmt = ad_stmt.where(DailyAdSpend.spend_date >= start, DailyAdSpend.spend_date < end)

    if sales_channel_id:
        order_stmt = order_stmt.where(Order.sales_channel_id == sales_channel_id)
    elif platform and platform != "all":
        matching_ids = [c.id for c in channels if c.platform == platform]
        if matching_ids:
            order_stmt = order_stmt.where(Order.sales_channel_id.in_(matching_ids))

    orders = (await session.execute(order_stmt)).scalars().all()
    ads_rows = (await session.execute(ad_stmt)).scalars().all()

    ads_by_day: dict[str, int] = defaultdict(int)
    ads_by_prod: dict[int, int] = defaultdict(int)
    total_ads = 0
    for ad in ads_rows:
        ads_by_day[ad.spend_date.isoformat()] += ad.ads_cost_vnd
        if ad.product_id:
            ads_by_prod[ad.product_id] += ad.ads_cost_vnd
        total_ads += ad.ads_cost_vnd

    total_orders = 0
    total_units = 0
    gross_cod = 0
    total_cogs = 0
    est_ship_cost = 0
    actual_ship_cost = 0
    total_platform_fee = 0
    returned_orders = 0
    returned_cod = 0
    delivered_orders = 0
    delivered_cod = 0
    delayed_orders = 0

    status_counts: dict[str, int] = defaultdict(int)
    source_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"orders": 0, "cod": 0, "units": 0})
    daily_map: dict[str, dict[str, Any]] = {}
    prod_map: dict[int, dict[str, Any]] = {}
    chan_map: dict[int, dict[str, Any]] = {}

    for o in orders:
        status_counts[o.status] += 1
        if o.status == "cancelled":
            continue

        total_orders += 1
        total_units += o.total_qty
        gross_cod += o.cod_amount
        total_cogs += o.total_cost_price
        est_ship_cost += o.estimated_ship_fee
        ship_actual = o.actual_ship_fee if o.actual_ship_fee is not None else o.estimated_ship_fee
        actual_ship_cost += ship_actual
        pfee = o.platform_fee_vnd or 0
        total_platform_fee += pfee

        is_returned = o.status in ("returned", "returning")
        if is_returned:
            returned_orders += 1
            returned_cod += o.cod_amount
        elif o.status == "delivered":
            delivered_orders += 1
            delivered_cod += o.cod_amount
        elif o.status == "delayed":
            delayed_orders += 1

        src_key = o.source
        source_stats[src_key]["orders"] += 1
        source_stats[src_key]["cod"] += o.cod_amount
        source_stats[src_key]["units"] += o.total_qty

        # Channel P&L aggregation (v3 Omnichannel)
        ch_id = o.sales_channel_id or 0
        ch_obj = channel_map.get(ch_id)
        if ch_id not in chan_map:
            chan_map[ch_id] = {
                "channel_id": ch_id,
                "channel_code": ch_obj.channel_code if ch_obj else "FB_LEGACY",
                "channel_name": ch_obj.name if ch_obj else "Fanpage Chính (Lịch sử)",
                "platform": ch_obj.platform if ch_obj else "facebook",
                "orders": 0,
                "units": 0,
                "gross_cod": 0,
                "cogs": 0,
                "ship_cost": 0,
                "platform_fee": 0,
                "returned_orders": 0,
            }
        cm = chan_map[ch_id]
        cm["orders"] += 1
        cm["units"] += o.total_qty
        cm["gross_cod"] += o.cod_amount
        cm["cogs"] += o.total_cost_price
        cm["ship_cost"] += ship_actual
        cm["platform_fee"] += pfee
        if is_returned:
            cm["returned_orders"] += 1

        d_str = o.order_date.isoformat()
        if d_str not in daily_map:
            daily_map[d_str] = {
                "date": d_str,
                "orders": 0,
                "units": 0,
                "gross_cod": 0,
                "cogs": 0,
                "ship_cost": 0,
                "platform_fee": 0,
                "ads_cost": ads_by_day.get(d_str, 0),
                "returned_orders": 0,
                "returned_cod": 0,
            }
        dm = daily_map[d_str]
        dm["orders"] += 1
        dm["units"] += o.total_qty
        dm["gross_cod"] += o.cod_amount
        dm["cogs"] += o.total_cost_price
        dm["ship_cost"] += ship_actual
        dm["platform_fee"] += pfee
        if is_returned:
            dm["returned_orders"] += 1
            dm["returned_cod"] += o.cod_amount

        if o.items:
            primary = o.items[0]
            pid = primary.product_id
            if pid not in prod_map:
                prod_map[pid] = {
                    "product_id": pid,
                    "sku_code": primary.product.sku_code if primary.product else f"P{pid}",
                    "product_name": primary.product.name if primary.product else primary.sku_name_raw,
                    "category": primary.product.category if primary.product else "jeans",
                    "orders": 0,
                    "units": 0,
                    "gross_cod": 0,
                    "cogs": 0,
                    "ship_cost": 0,
                    "platform_fee": 0,
                    "ads_cost": ads_by_prod.get(pid, 0),
                    "returned_orders": 0,
                    "returned_cod": 0,
                }
            pm = prod_map[pid]
            pm["orders"] += 1
            pm["units"] += o.total_qty
            pm["gross_cod"] += o.cod_amount
            pm["cogs"] += o.total_cost_price
            pm["ship_cost"] += ship_actual
            pm["platform_fee"] += pfee
            if is_returned:
                pm["returned_orders"] += 1
                pm["returned_cod"] += o.cod_amount

    est_return_loss = int(round(gross_cod * est_return_rate))
    est_net_profit = gross_cod - total_cogs - actual_ship_cost - total_platform_fee - total_ads - est_return_loss
    returned_cogs_approx = int(round(total_cogs * (returned_orders / total_orders))) if total_orders > 0 else 0
    actual_net_profit = (gross_cod - returned_cod) - (total_cogs - returned_cogs_approx) - actual_ship_cost - total_platform_fee - total_ads

    daily_series = []
    for d_str in sorted(daily_map.keys()):
        dm = daily_map[d_str]
        ret_prov = int(round(dm["gross_cod"] * est_return_rate))
        est_prof = dm["gross_cod"] - dm["cogs"] - dm["ship_cost"] - dm["platform_fee"] - dm["ads_cost"] - ret_prov
        daily_series.append({**dm, "return_provision": ret_prov, "est_net_profit": est_prof})

    by_product = []
    for pm in prod_map.values():
        ret_prov = int(round(pm["gross_cod"] * est_return_rate))
        est_prof = pm["gross_cod"] - pm["cogs"] - pm["ship_cost"] - pm["platform_fee"] - pm["ads_cost"] - ret_prov
        act_ret_rate = round((pm["returned_orders"] / pm["orders"]) * 100, 1) if pm["orders"] > 0 else 0.0
        margin = round((est_prof / pm["gross_cod"]) * 100, 1) if pm["gross_cod"] > 0 else 0.0
        by_product.append({**pm, "return_provision": ret_prov, "est_net_profit": est_prof, "actual_return_rate_pct": act_ret_rate, "profit_margin_pct": margin})
    by_product.sort(key=lambda x: x["est_net_profit"], reverse=True)

    by_channel = []
    for cm in chan_map.values():
        ret_prov = int(round(cm["gross_cod"] * est_return_rate))
        # Phân bổ ads ước tính theo tỷ trọng doanh thu cho kênh Facebook
        ch_ads = int(round(total_ads * (cm["gross_cod"] / gross_cod))) if (cm["platform"] == "facebook" and gross_cod > 0) else 0
        est_prof = cm["gross_cod"] - cm["cogs"] - cm["ship_cost"] - cm["platform_fee"] - ch_ads - ret_prov
        ret_pct = round((cm["returned_orders"] / cm["orders"]) * 100, 1) if cm["orders"] > 0 else 0.0
        margin = round((est_prof / cm["gross_cod"]) * 100, 1) if cm["gross_cod"] > 0 else 0.0
        by_channel.append({**cm, "ads_cost": ch_ads, "return_provision": ret_prov, "est_net_profit": est_prof, "actual_return_rate_pct": ret_pct, "profit_margin_pct": margin})
    by_channel.sort(key=lambda x: x["gross_cod"], reverse=True)

    actual_return_rate_pct = round((returned_orders / total_orders) * 100, 1) if total_orders > 0 else 0.0

    return {
        "selected_month": selected_month,
        "available_months": avail_months,
        "available_channels": [
            {"id": c.id, "channel_code": c.channel_code, "name": c.name, "platform": c.platform}
            for c in channels
        ],
        "assumptions": {"estimated_return_rate_pct": round(est_return_rate * 100, 1)},
        "kpi": {
            "total_orders": total_orders,
            "total_units": total_units,
            "gross_cod": gross_cod,
            "total_cogs": total_cogs,
            "estimated_ship_cost": est_ship_cost,
            "actual_ship_cost": actual_ship_cost,
            "total_platform_fee": total_platform_fee,
            "total_ads_cost": total_ads,
            "estimated_return_loss": est_return_loss,
            "actual_returned_orders": returned_orders,
            "actual_returned_cod": returned_cod,
            "actual_return_rate_pct": actual_return_rate_pct,
            "delivered_orders": delivered_orders,
            "delivered_cod": delivered_cod,
            "delayed_orders": delayed_orders,
            "estimated_net_profit": est_net_profit,
            "actual_net_profit": actual_net_profit,
            "profit_margin_pct": round((est_net_profit / gross_cod) * 100, 1) if gross_cod > 0 else 0.0,
        },
        "status_breakdown": dict(status_counts),
        "source_breakdown": dict(source_stats),
        "by_channel": by_channel,
        "daily_series": daily_series,
        "by_product": by_product,
    }


async def upsert_daily_ad_spend(
    session: AsyncSession,
    spend_date: date,
    ads_cost_vnd: int,
    product_id: int | None = None,
    note: str = "",
) -> dict[str, Any]:
    stmt = select(DailyAdSpend).where(DailyAdSpend.spend_date == spend_date)
    if product_id is None:
        stmt = stmt.where(DailyAdSpend.product_id.is_(None))
    else:
        stmt = stmt.where(DailyAdSpend.product_id == product_id)
    existing = (await session.execute(stmt)).scalar_one_or_none()
    if existing:
        existing.ads_cost_vnd = ads_cost_vnd
        existing.note = note or existing.note
    else:
        existing = DailyAdSpend(spend_date=spend_date, product_id=product_id, ads_cost_vnd=ads_cost_vnd, note=note)
        session.add(existing)
    await session.flush()
    return {"id": existing.id, "spend_date": existing.spend_date.isoformat(), "product_id": existing.product_id, "ads_cost_vnd": existing.ads_cost_vnd}

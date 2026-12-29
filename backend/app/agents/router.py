from __future__ import annotations

import re
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.logistics_agent import run_logistics_agent
from app.agents.sales_agent import run_sales_agent


LOGISTICS_KEYWORDS = [
    "đơn của", "đơn hàng của", "tới đâu", "đến đâu", "mã vận đơn", "tra đơn",
    "kiểm tra đơn", "shipper", "ghtk", "bao giờ nhận", "chưa nhận được", "delay",
    "hẹn giao", "đổi địa chỉ giao",
]


async def route_customer_message(
    session: AsyncSession,
    customer_message: str,
    history_text: str = "",
    customer_phone: str = "",
    attachments: list[str] | None = None,
    forced_product_id: int | None = None,
) -> dict[str, Any]:
    low = customer_message.lower()
    has_tracking_code = bool(re.search(r"\b(S1\.[A-Z0-9.]+|ORD-[A-Z0-9\-]+)\b", customer_message, re.IGNORECASE))
    is_logistics = has_tracking_code or any(kw in low for kw in LOGISTICS_KEYWORDS)

    if is_logistics:
        res = await run_logistics_agent(
            session=session,
            message=customer_message,
            mode="customer",
            customer_phone_fallback=customer_phone,
        )
        res["intent_category"] = "logistics_tracking"
        return res

    return await run_sales_agent(
        session=session,
        customer_message=customer_message,
        history_text=history_text,
        attachments=attachments,
        forced_product_id=forced_product_id,
    )

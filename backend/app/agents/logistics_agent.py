from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.llm_client import generate_llm_response
from app.agents.tools.shop_tools import tool_list_problematic_shipments, tool_track_ghtk_order
from app.etl.import_sheets import extract_province
from app.integrations.facebook import extract_phone_number
from app.integrations.ghtk import ghtk_client


LOGISTICS_SYSTEM_PROMPT = """Bạn là Trợ lý AI Kho Vận & Vận Đơn GHTK của shop quần áo online.
QUY TẮC:
1. Chỉ báo mã vận đơn, trạng thái GHTK, tiền COD và phí ship dựa đúng trên dữ liệu JSON từ hệ thống GHTK/DB.
2. Nếu là khách hàng hỏi đơn: trả lời lịch sự, rõ mã vận đơn, trạng thái hiện tại, số tiền COD và hướng dẫn tiếp theo.
3. Nếu là nhân viên kho hỏi đơn delay/hoàn/đối soát COD: trình bày súc tích theo gạch đầu dòng kèm hành động cần làm (gọi lại khách, tạo đơn đổi, đối soát)."""


async def run_logistics_agent(
    session: AsyncSession,
    message: str,
    mode: str = "customer",  # customer | internal_staff
    customer_phone_fallback: str = "",
) -> dict[str, Any]:
    low = message.lower()
    tool_calls: list[dict[str, Any]] = []
    tracked_orders: list[dict[str, Any]] = []
    problematic: dict[str, Any] | None = None
    fee_quote: dict[str, Any] | None = None

    # 1. Extract tracking code (S1.xxx or ORD-xxx) or phone
    code_match = re.search(r"\b(S1\.[A-Z0-9.]+|ORD-[A-Z0-9\-]+)\b", message, re.IGNORECASE)
    phone = extract_phone_number(message) or customer_phone_fallback

    if mode == "internal_staff" and any(k in low for k in ["delay", "hoàn", "trễ", "không nghe", "đối soát", "cod", "vấn đề", "cần gọi", "chờ", "tồn đọng"]):
        problematic = await tool_list_problematic_shipments(session, limit=15)
        tool_calls.append(
            {
                "tool": "list_problematic_shipments",
                "args": {"limit": 15},
                "result": {
                    "problematic_count": problematic["problematic_count"],
                    "unreconciled_cod_orders": problematic["unreconciled_cod_orders"],
                    "unreconciled_cod_total": problematic["unreconciled_cod_total"],
                },
            }
        )

    if code_match or phone:
        q = code_match.group(1) if code_match else phone
        tracked_orders = await tool_track_ghtk_order(session, q)
        tool_calls.append(
            {
                "tool": "track_ghtk_order",
                "args": {"query": q},
                "result": [
                    {"order_code": o["order_code"], "ghtk_label": o["ghtk_label"], "status": o["ghtk_status_text"]}
                    for o in tracked_orders
                ],
            }
        )

    if any(k in low for k in ["phí ship", "phi ship", "tính phí", "cước"]):
        prov = extract_province(message)
        fee_res = await ghtk_client.calculate_fee(province=prov, weight_gram=400, value=359000)
        fee_quote = {"province": prov, "fee": fee_res.fee, "estimated_days": fee_res.estimated_days, "is_mock": fee_res.is_mock}
        tool_calls.append({"tool": "estimate_ghtk_fee", "args": {"province": prov}, "result": fee_quote})

    # If internal staff asks generic question with no specific code, show problematic summary by default
    if mode == "internal_staff" and not tool_calls:
        problematic = await tool_list_problematic_shipments(session, limit=10)
        tool_calls.append({"tool": "list_problematic_shipments", "args": {"limit": 10}, "result": {"count": problematic["problematic_count"]}})

    ctx = json.dumps(
        {"mode": mode, "tracked_orders": tracked_orders, "problematic_shipments": problematic, "fee_quote": fee_quote},
        ensure_ascii=False,
    )
    llm_reply, provider = await generate_llm_response(
        LOGISTICS_SYSTEM_PROMPT,
        f"Chế độ: {mode}\nCâu hỏi: {message}\n\nDữ liệu thật từ GHTK & hệ thống:\n{ctx}",
    )

    if llm_reply:
        reply = llm_reply
    else:
        reply = _build_grounded_logistics_reply(mode, tracked_orders, problematic, fee_quote)

    return {
        "agent": "ai_logistics",
        "reply": reply,
        "confidence": 0.93 if (tracked_orders or problematic or fee_quote) else 0.78,
        "needs_qa": not bool(tracked_orders or problematic or fee_quote),
        "tool_calls": tool_calls,
        "orders": tracked_orders,
        "problematic": problematic,
        "provider": provider,
    }


def _build_grounded_logistics_reply(
    mode: str,
    tracked_orders: list[dict[str, Any]],
    problematic: dict[str, Any] | None,
    fee_quote: dict[str, Any] | None,
) -> str:
    lines: list[str] = []

    if tracked_orders:
        lines.append(f"Tìm thấy **{len(tracked_orders)} đơn hàng** trên hệ thống GHTK:")
        for o in tracked_orders[:3]:
            cod_s = f"{o['cod_amount']:,}đ".replace(",", ".")
            extra = f" | Lý do: {o['delay_reason']}" if o["delay_reason"] else ""
            lines.append(
                f"- **{o['order_code']}** (Mã GHTK: `{o['ghtk_label']}`) — **{o['ghtk_status_text']}** | COD: {cod_s} | SP: {', '.join(o['items'])}{extra}"
            )
        if mode == "customer":
            lines.append("Anh/chị giữ máy giúp shop để shipper GHTK liên hệ giao hàng thuận lợi nhé (được kiểm tra & thử hàng trước khi thanh toán ạ)!")

    if problematic:
        cod_unrec = f"{problematic['unreconciled_cod_total']:,}đ".replace(",", ".")
        lines.append(
            f"**Tổng hợp kho vận GHTK cần xử lý ngay:**\n"
            f"- Có **{problematic['problematic_count']} vận đơn** đang bị Delay / Không giao được / Đang hoàn.\n"
            f"- Có **{problematic['unreconciled_cod_orders']} đơn đã giao xong chờ GHTK đối soát COD** (Tổng: **{cod_unrec}**)."
        )
        for s in problematic["shipments"][:6]:
            cod_s = f"{s['cod_amount']:,}đ".replace(",", ".")
            lines.append(
                f"  • `{s['ghtk_label']}` ({s['order_code']}) — **{s['status_text']}** | {s['province']} | SĐT: {s['recipient_phone']} | COD: {cod_s} | Ghi chú: {s['delay_reason']}"
            )

    if fee_quote:
        fee_s = f"{fee_quote['fee']:,}đ".replace(",", ".")
        lines.append(
            f"Cước phí GHTK dự kiến đi **{fee_quote['province']}**: **{fee_s}** (thời gian giao dự kiến: {fee_quote['estimated_days']}; miễn phí ship nếu mua Combo 2 sản phẩm)."
        )

    if not lines:
        return (
            "Dạ để kiểm tra trạng thái đơn hàng GHTK chính xác nhất, anh/chị vui lòng gửi giúp em **Số điện thoại đặt hàng** "
            "hoặc **Mã vận đơn GHTK** (ví dụ `S1.DEMO...` hoặc `ORD-...`) nhé!"
        )
    return "\n".join(lines)

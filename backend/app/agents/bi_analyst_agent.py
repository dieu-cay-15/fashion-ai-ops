from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.llm_client import generate_llm_response
from app.agents.tools.shop_tools import tool_bi_analytics_snapshot


BI_SYSTEM_PROMPT = """Bạn là Trợ lý AI Phân tích Kinh doanh (BI Analyst Copilot) cho chủ shop bán quần áo online đa kênh (Facebook nhiều Fanpage, Zalo OA, Shopee, TikTok Shop).
QUY TẮC NGHIÊM NGẶT:
1. MỌI con số (doanh thu, số đơn, giá vốn, chi phí ship, chi phí quảng cáo, phí sàn Shopee/TikTok, tỷ lệ hoàn, lợi nhuận từng kênh `by_channel`, tồn kho, lương nhân viên) PHẢI lấy chính xác từ dữ liệu JSON `BI_DATA` cung cấp bên dưới.
2. Trả lời trực diện, rõ ràng, định dạng tiền VNĐ dễ đọc (ví dụ 278,1 triệu đ hoặc 159.701.800đ), có nhận xét & khuyến nghị hành động cụ thể cho chủ shop (so sánh biên lãi giữa các kênh, đẩy ads mã lãi cao, nhập thêm size sắp cháy hàng, xử lý mã tỷ lệ hoàn cao)."""


def _vnd(amount: int) -> str:
    return f"{int(round(amount)):,}đ".replace(",", ".")


async def run_bi_analyst_agent(
    session: AsyncSession,
    question: str,
    month: str = "2023-05",
) -> dict[str, Any]:
    low = question.lower()
    tool_calls: list[dict[str, Any]] = []

    # Detect if user asks about a different month or what-if return rate
    selected_month = month
    if "tháng 5" in low or "thang 5" in low:
        selected_month = "2023-05"
    elif "tất cả" in low or "toàn bộ" in low:
        selected_month = "all"

    # What-if return rate simulation detection (e.g. "giảm hoàn xuống 12%")
    sim_rate: float | None = None
    m_rate = re.search(r"(\d{1,2})\s*%", low)
    if m_rate and any(k in low for k in ["nếu", "giả sử", "xuống", "giảm hoàn", "hoàn còn"]):
        sim_rate = int(m_rate.group(1)) / 100.0

    snap = await tool_bi_analytics_snapshot(session, month=selected_month)
    tool_calls.append(
        {
            "tool": "get_monthly_pnl_dashboard",
            "args": {"month": selected_month},
            "result": {
                "total_orders": snap["kpi"]["total_orders"],
                "gross_cod": snap["kpi"]["gross_cod"],
                "estimated_net_profit": snap["kpi"]["estimated_net_profit"],
                "actual_return_rate_pct": snap["kpi"]["actual_return_rate_pct"],
            },
        }
    )

    sim_snap = None
    if sim_rate is not None:
        sim_snap = await tool_bi_analytics_snapshot(session, month=selected_month, return_rate_override=sim_rate)
        delta_profit = sim_snap["kpi"]["estimated_net_profit"] - snap["kpi"]["estimated_net_profit"]
        tool_calls.append(
            {
                "tool": "simulate_return_rate_impact",
                "args": {"new_return_rate_pct": round(sim_rate * 100, 1)},
                "result": {
                    "new_estimated_net_profit": sim_snap["kpi"]["estimated_net_profit"],
                    "profit_gain": delta_profit,
                },
            }
        )

    # Choose relevant table_data to return alongside text reply
    table_data: list[dict[str, Any]] = []
    if any(k in low for k in ["kênh", "fanpage", "shopee", "tiktok", "zalo", "phí sàn", "đa kênh"]):
        by_ch = snap.get("by_channel", [])
        tool_calls.append({"tool": "get_omnichannel_pnl_comparison", "args": {"month": selected_month}, "result": {"channels": len(by_ch)}})
        table_data = [
            {
                "Kênh bán": c["channel_name"],
                "Nền tảng": c["platform"],
                "Số đơn": c["orders"],
                "Tổng thu": _vnd(c["gross_cod"]),
                "Phí sàn": _vnd(c["platform_fee"]),
                "Lãi ròng": _vnd(c["est_net_profit"]),
            }
            for c in by_ch
        ]
    elif any(k in low for k in ["tồn kho", "cháy hàng", "sắp hết", "hết size", "nhập thêm"]):
        tool_calls.append({"tool": "get_low_stock_alerts", "args": {"limit": 10}, "result": {"count": len(snap["low_stock_alerts"])}})
        table_data = [
            {"Mã": a["product_name"], "Màu": a["color"], "Size": a["size"], "Tồn hiện tại": a["current_stock"], "Mức độ": "Hết hàng" if a["current_stock"] == 0 else "Sắp hết"}
            for a in snap["low_stock_alerts"][:8]
        ]
    elif any(k in low for k in ["nhân viên", "lương", "qa", "rà soát", "chính xác"]):
        tool_calls.append({"tool": "get_staff_qa_performance", "args": {}, "result": snap["payroll_summary"]})
        table_data = [
            {
                "Nhân viên": r["full_name"],
                "Giờ trực": r["total_hours"],
                "Lượt QA": r["qa_review_count"],
                "Lỗi AI chặn được": r["critical_bugs_caught"],
                "Tổng lương": _vnd(r["total_salary"]),
            }
            for r in snap["staff_qa_ranking"]
        ]
    else:
        table_data = [
            {
                "Sản phẩm": p["product_name"],
                "Số đơn": p["orders"],
                "Tổng thu": _vnd(p["gross_cod"]),
                "Hoàn thực tế": f"{p['actual_return_rate_pct']}%",
                "Lãi dự kiến": _vnd(p["est_net_profit"]),
            }
            for p in snap["top_5_products"]
        ]

    ctx = json.dumps({"BI_DATA": snap, "SIMULATION": sim_snap["kpi"] if sim_snap else None}, ensure_ascii=False)
    llm_reply, provider = await generate_llm_response(
        BI_SYSTEM_PROMPT,
        f"Câu hỏi chủ shop: {question}\n\n{ctx}",
    )

    if llm_reply:
        reply = llm_reply
    else:
        reply = _build_grounded_bi_reply(low, snap, sim_snap, sim_rate)

    return {
        "agent": "ai_bi_analyst",
        "reply": reply,
        "month": snap["month"],
        "tool_calls": tool_calls,
        "table_data": table_data,
        "provider": provider,
    }


def _build_grounded_bi_reply(
    low: str,
    snap: dict[str, Any],
    sim_snap: dict[str, Any] | None,
    sim_rate: float | None,
) -> str:
    kpi = snap["kpi"]
    m_lbl = snap["month"]

    if sim_snap and sim_rate is not None:
        gain = sim_snap["kpi"]["estimated_net_profit"] - kpi["estimated_net_profit"]
        return (
            f"**Mô phỏng kịch bản tỷ lệ hoàn {int(sim_rate*100)}% (Kỳ {m_lbl}):**\n"
            f"- Lợi nhuận dự kiến hiện tại (hoàn dự phòng 20%): **{_vnd(kpi['estimated_net_profit'])}**\n"
            f"- Lợi nhuận dự kiến nếu tỷ lệ hoàn về **{int(sim_rate*100)}%**: **{_vnd(sim_snap['kpi']['estimated_net_profit'])}**\n"
            f"- Chênh lệch tăng thêm: **+{_vnd(gain)}**!\n"
            f"*(Thực tế tỷ lệ hoàn theo vận đơn GHTK hiện tại đang ở mức **{kpi['actual_return_rate_pct']}%** — lợi nhuận thực tính đạt **{_vnd(kpi['actual_net_profit'])}**).*"
        )

    if any(k in low for k in ["kênh", "fanpage", "shopee", "tiktok", "zalo", "phí sàn", "đa kênh"]):
        by_ch = snap.get("by_channel", [])
        if by_ch:
            ch_lines = "\n".join(
                f"  • **{c['channel_name']}** ({c['platform']}): {c['orders']:,} đơn | Thu **{_vnd(c['gross_cod'])}** | Phí sàn **{_vnd(c['platform_fee'])}** | Lãi dự kiến **{_vnd(c['est_net_profit'])}** (Biên {c['profit_margin_pct']}%)"
                for c in by_ch
            )
            return (
                f"**So sánh Hiệu quả Kinh doanh & Phí sàn Đa kênh (Kỳ {m_lbl}):**\n"
                f"- Tổng phí sàn toàn hệ thống: **{_vnd(kpi.get('total_platform_fee', 0))}**\n"
                f"{ch_lines}\n\n"
                f"*Khuyến nghị:* Các kênh FB Fanpage & Zalo OA không mất phí sàn (~9-11% như Shopee/TikTok), nên ưu tiên giữ chân khách cũ qua Zalo OA / Remarketing để tối đa biên lợi nhuận ròng."
            )

    if any(k in low for k in ["tồn kho", "cháy hàng", "sắp hết", "hết size", "nhập thêm"]):
        inv = snap["inventory_summary"]
        alerts = snap["low_stock_alerts"][:5]
        alert_lines = "\n".join(
            f"  • **{a['product_name']}** ({a['color']} / Size {a['size']}): còn **{a['current_stock']}** sp"
            for a in alerts
        )
        return (
            f"**Báo cáo Tồn kho Real-time:**\n"
            f"- Tổng kho hiện có **{inv['total_units']:,}** sản phẩm trên **{inv['total_products']}** dòng hàng ({inv['total_variants']} biến thể Màu × Size).\n"
            f"- Đang có **{inv['out_of_stock_count']}** biến thể hết sạch hàng (`= 0`) và **{inv['low_stock_count']}** biến thể chạm ngưỡng cảnh báo (`<= 5`).\n"
            f"**Ưu tiên nhập/báo toa xưởng ngay:**\n{alert_lines}"
        )

    if any(k in low for k in ["nhân viên", "lương", "qa", "rà soát", "chính xác"]):
        ps = snap["payroll_summary"]
        top_st = snap["staff_qa_ranking"][:3]
        st_lines = "\n".join(
            f"  • **{r['full_name']}**: {r['total_hours']}h trực | {r['qa_review_count']} lượt rà soát AI | Tổng lương **{_vnd(r['total_salary'])}**"
            for r in top_st
        )
        return (
            f"**Báo cáo Nhân sự Rà soát AI (QA) & Quỹ lương:**\n"
            f"- Độ chính xác AI Chatbot (theo đánh giá QA): **{ps['ai_accuracy_pct']}%** (đã rà soát {ps['total_reviewed_ai_messages']} câu, còn {ps['pending_qa_count']} câu chờ duyệt).\n"
            f"- Tổng quỹ lương tháng ước tính: **{_vnd(ps['total_payroll_vnd'])}**.\n"
            f"**Top nhân sự đóng góp:**\n{st_lines}"
        )

    top_p = snap["top_5_products"]
    top_lines = "\n".join(
        f"  {i+1}. **{p['product_name']}**: {p['orders']:,} đơn ({p['units']:,} sp) | Thu **{_vnd(p['gross_cod'])}** | Lãi dự kiến **{_vnd(p['est_net_profit'])}** (Biên {p['profit_margin_pct']}%)"
        for i, p in enumerate(top_p[:4])
    )
    return (
        f"**Tổng hợp Kinh doanh kỳ {m_lbl} (chuẩn bảng `dtdk` + GHTK Real-time):**\n"
        f"- **Tổng đơn hàng:** {kpi['total_orders']:,} đơn ({kpi['total_units']:,} sản phẩm)\n"
        f"- **Tổng thu (COD):** {_vnd(kpi['gross_cod'])} | **Giá vốn:** {_vnd(kpi['total_cogs'])}\n"
        f"- **Phí vận chuyển GHTK:** {_vnd(kpi['actual_ship_cost'])} | **CP Quảng cáo:** {_vnd(kpi['total_ads_cost'])} | **Phí sàn:** {_vnd(kpi.get('total_platform_fee', 0))}\n"
        f"- **Hoàn dự phòng (20%):** {_vnd(kpi['estimated_return_loss'])} *(Hoàn thực tế GHTK: {kpi['actual_return_rate_pct']}%)*\n"
        f"- **Thu về dự kiến (Lãi ròng):** **{_vnd(kpi['estimated_net_profit'])}** (Thực tính theo GHTK: **{_vnd(kpi['actual_net_profit'])}**)\n\n"
        f"**Top sản phẩm sinh lời cao nhất:**\n{top_lines}"
    )

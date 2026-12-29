from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.agents.llm_client import generate_llm_response, identify_product_from_image
from app.agents.tools.shop_tools import (
    tool_check_inventory,
    tool_recommend_size,
    tool_search_knowledge_base,
    tool_search_products,
)
from app.db.models import Product
from app.etl.import_sheets import extract_province
from app.integrations.facebook import extract_phone_number
from app.services.order_service import calculate_quote


SALES_SYSTEM_PROMPT = """Bạn là AI Sales & CSKH chuyên nghiệp của shop thời trang bán quần áo online trên Facebook Messenger.
QUY TẮC BẮT BUỘC (KHÔNG ĐƯỢC VI PHẠM):
1. CHỈ sử dụng giá, tồn kho khả dụng (đã trừ hàng đang giữ chỗ), màu sắc, size và chính sách từ dữ liệu JSON công cụ (TOOLS_RESULT) cung cấp bên dưới. TUYỆT ĐỐI KHÔNG tự bịa giá, không báo còn hàng nếu available_stock = 0.
2. Trả lời ngắn gọn, thân thiện theo kiểu nhắn tin Facebook (3-6 dòng dễ đọc, xưng shop/em - anh/chị).
3. Nếu khách mua 1 quần và sản phẩm có Combo 2 cái tiết kiệm, hãy khéo léo gợi ý mua Combo 2 màu để được giảm giá + freeship.
4. Luôn nhắc nhẹ quyền lợi của shop: được kiểm tra hàng & thử hàng thoải mái trước khi thanh toán.
5. Nếu có cờ escalation (khiếu nại, hỏi sỉ, ca phức tạp), xin lỗi lịch sự và báo đã chuyển quản lý shop hỗ trợ ngay."""


def _parse_body_measurements(text: str) -> tuple[int | None, int | None]:
    low = text.lower()
    height = None
    weight = None
    m_h1 = re.search(r"1\s*[m.,]\s*(\d{2})", low)
    if m_h1:
        height = 100 + int(m_h1.group(1))
    else:
        m_h2 = re.search(r"(?:cao\s*)?(1[5-9]\d)\s*(?:cm)?", low)
        if m_h2:
            height = int(m_h2.group(1))

    m_w = re.search(r"(\d{2,3})\s*(?:kg|kí|ký|cân)", low)
    if m_w:
        weight = int(m_w.group(1))
    elif height:
        m_pair = re.search(r"1[5-9]\d[\s,/\-]+(\d{2,3})\b", low)
        if m_pair:
            weight = int(m_pair.group(1))
    return height, weight


def _parse_qty(text: str) -> int:
    low = text.lower()
    if any(k in low for k in ["2 màu", "2 mau", "2 cái", "2 cai", "2 quần", "2 quan", "combo 2", "cặp", "đôi"]):
        return 2
    m = re.search(r"\b([2-5])\s*(?:cái|quần|áo|hộp|màu|sp|chiếc)", low)
    if m:
        return int(m.group(1))
    return 1


async def _load_product_summary_by_id(session: AsyncSession, product_id: int) -> dict[str, Any] | None:
    p = (
        await session.execute(
            select(Product).options(selectinload(Product.variants), selectinload(Product.combo_rules)).where(Product.id == product_id)
        )
    ).scalar_one_or_none()
    if not p:
        return None
    avail_colors = sorted({v.color for v in p.variants if (v.current_stock - v.reserved_stock) > 0})
    avail_sizes = sorted({v.size for v in p.variants if (v.current_stock - v.reserved_stock) > 0})
    return {
        "product_id": p.id,
        "sku_code": p.sku_code,
        "name": p.name,
        "category": p.category,
        "size_scale": p.size_scale,
        "retail_price": p.retail_price,
        "combo_2_price": p.combo_rules[0].bundle_total_price if p.combo_rules else None,
        "total_stock": sum(max(0, v.current_stock - v.reserved_stock) for v in p.variants),
        "available_colors": avail_colors,
        "available_sizes": avail_sizes,
    }


async def run_sales_agent(
    session: AsyncSession,
    customer_message: str,
    history_text: str = "",
    attachments: list[str] | None = None,
    forced_product_id: int | None = None,
) -> dict[str, Any]:
    combined = f"{history_text}\n{customer_message}".strip()
    low = customer_message.lower()
    tool_calls: list[dict[str, Any]] = []
    confidence = 0.93
    needs_qa = False
    escalated = False
    intent_category = "inquiry"  # inquiry | order_confirm | exchange | complaint_wholesale
    suggested_tags: list[str] = []
    suggested_order: dict[str, Any] | None = None

    # 1. Check escalation / sensitive intent triggers
    if any(k in low for k in ["khiếu nại", "lừa đảo", "rách", "hàng lỗi", "mua sỉ", "lấy sỉ", "giá sỉ", "xưởng", "50 chiếc", "100 chiếc"]):
        escalated = True
        intent_category = "complaint_wholesale"
        confidence = 0.66
        needs_qa = True
        suggested_tags.append("Cần nhân viên xử lý")
        tool_calls.append({"tool": "escalate_to_human", "args": {"reason": "Khách khiếu nại hoặc hỏi mua sỉ"}, "result": "Đã gắn cờ chuyển quản lý"})
    elif any(k in low for k in ["đổi size", "doi size", "đổi hàng", "đổi mẫu", "bị chật", "bị rộng"]):
        intent_category = "exchange"
        needs_qa = True
        confidence = 0.80
        suggested_tags.append("Yêu cầu đổi hàng")

    # 2. Resolve target product priority: (a) Vision image match -> (b) FB Ad Referral mapping -> (c) Text search
    top_prod: dict[str, Any] | None = None
    vision_info: dict[str, Any] | None = None

    if attachments:
        catalog_all = await tool_search_products(session, query="", limit=30)
        vision_info = await identify_product_from_image(attachments, catalog_all)
        tool_calls.append({"tool": "vision_product_match", "args": {"images_count": len(attachments)}, "result": vision_info})
        suggested_tags.append("Khách gửi ảnh (Vision)")
        if vision_info.get("matched_sku"):
            matched_list = await tool_search_products(session, query=vision_info["matched_sku"], limit=1)
            if matched_list:
                top_prod = matched_list[0]
            if (vision_info.get("confidence") or 0) < 0.85:
                needs_qa = True
                confidence = min(confidence, float(vision_info.get("confidence", 0.79)))

    if not top_prod and forced_product_id:
        top_prod = await _load_product_summary_by_id(session, forced_product_id)
        if top_prod:
            tool_calls.append(
                {
                    "tool": "fb_ad_referral_context",
                    "args": {"product_id": forced_product_id},
                    "result": {"sku": top_prod["sku_code"], "name": top_prod["name"]},
                }
            )
            suggested_tags.append("Từ Quảng cáo FB")

    if not top_prod:
        products = await tool_search_products(session, query=combined, limit=3)
        tool_calls.append(
            {
                "tool": "search_products",
                "args": {"query": customer_message[:80]},
                "result": [{"sku": p["sku_code"], "name": p["name"], "price": p["retail_price"], "avail": p["total_stock"]} for p in products],
            }
        )
        top_prod = products[0] if products else None

    # 3. Size recommendation (prioritize latest customer_message over older history)
    height_cm, weight_kg = _parse_body_measurements(customer_message)
    if height_cm is None or weight_kg is None:
        h_hist, w_hist = _parse_body_measurements(history_text)
        height_cm = height_cm if height_cm is not None else h_hist
        weight_kg = weight_kg if weight_kg is not None else w_hist

    size_rec = None
    if weight_kg or height_cm or "size" in low or "sz" in low:
        cat = top_prod["category"] if top_prod else "jeans"
        fit_pref = "rộng" if any(k in low for k in ["rộng", "thoải mái", "bụng"]) else "vừa"
        size_rec = await tool_recommend_size(session, category=cat, height_cm=height_cm, weight_kg=weight_kg, fit_pref=fit_pref)
        tool_calls.append({"tool": "recommend_size", "args": {"category": cat, "height_cm": height_cm, "weight_kg": weight_kg}, "result": size_rec})
        suggested_tags.append("Tư vấn size")
        if size_rec.get("borderline"):
            needs_qa = True
            confidence = min(confidence, 0.81)

    # 4. Real-time available inventory check (current_stock - reserved_stock)
    req_size = None
    sz_m = re.search(r"\b(?:sz|size)\s*(28|29|30|31|32|34|36|4XL|3XL|2XL|XXL|XL|L|M|S)\b", customer_message, re.IGNORECASE)
    if not sz_m:
        sz_m = re.search(r"\b(?:sz|size)\s*(28|29|30|31|32|34|36|4XL|3XL|2XL|XXL|XL|L|M|S)\b", history_text, re.IGNORECASE)
    if sz_m:
        req_size = sz_m.group(1).upper()
    elif size_rec and size_rec.get("recommended_numeric"):
        req_size = size_rec["recommended_numeric"] if (top_prod and top_prod["size_scale"] == "numeric") else size_rec["recommended_letter"]

    req_color = None
    for col in ["đen", "xanh than", "xanh coban", "xanh đá", "xanh", "xám", "trắng", "nhạt", "đậm", "khói", "vàng", "nâu", "rêu"]:
        if col in low:
            req_color = col
            break
    if not req_color and vision_info and vision_info.get("detected_color"):
        req_color = str(vision_info["detected_color"]).lower()

    inv_res = None
    if top_prod:
        inv_res = await tool_check_inventory(session, sku_code=top_prod["sku_code"], color=req_color, size=req_size)
        tool_calls.append(
            {
                "tool": "check_inventory",
                "args": {"sku_code": top_prod["sku_code"], "color": req_color, "size": req_size},
                "result": {
                    "any_in_stock": inv_res.get("any_in_stock"),
                    "matched": inv_res.get("matched_variants", [])[:5],
                    "all_in_stock_sizes": inv_res.get("all_in_stock_sizes", []),
                },
            }
        )

    # 5. Quote & Combo Upsell
    qty = _parse_qty(customer_message)
    phone = extract_phone_number(combined)
    province = extract_province(combined)
    quote_res = None
    if top_prod:
        quote_res = await calculate_quote(
            session,
            items=[{"product_id": top_prod["product_id"], "color": req_color or "Đen", "size": req_size or "30", "qty": qty}],
            province=province,
        )
        tool_calls.append(
            {
                "tool": "calculate_order_quote",
                "args": {"sku": top_prod["sku_code"], "qty": qty, "province": province},
                "result": {
                    "cod_total": quote_res["cod_total"],
                    "ship_fee": quote_res["customer_ship_fee"],
                    "is_freeship": quote_res["is_freeship"],
                    "combo_applied": quote_res["items"][0]["combo_applied"] if quote_res["items"] else None,
                },
            }
        )
        if qty >= 2:
            suggested_tags.append("Tiềm năng Combo")

    # 6. RAG Policy & QA-learned lookup
    kb_hits = await tool_search_knowledge_base(session, customer_message)
    if kb_hits:
        tool_calls.append({"tool": "search_shop_policy", "args": {"question": customer_message[:60]}, "result": [k["title"] for k in kb_hits]})

    # 7. Order confirm detection -> ALWAYS gated in Hybrid mode for staff QA review!
    if top_prod and (phone or any(k in low for k in ["chốt", "đặt", "lấy cho", "gửi về", "ship về"])):
        if intent_category == "inquiry":
            intent_category = "order_confirm"
        needs_qa = True
        suggested_tags.append("Sẵn sàng lên đơn")
        suggested_order = {
            "product_id": top_prod["product_id"],
            "sku_code": top_prod["sku_code"],
            "product_name": top_prod["name"],
            "color": (req_color or (top_prod["available_colors"][0] if top_prod["available_colors"] else "Đen")).title(),
            "size": req_size or (top_prod["available_sizes"][0] if top_prod["available_sizes"] else "30"),
            "qty": qty,
            "cod_amount": quote_res["cod_total"] if quote_res else top_prod["retail_price"] * qty,
            "phone": phone or "",
            "province": province,
            "address": customer_message if len(customer_message) > 15 else "",
        }

    # 8. OpenAI gpt-4o-mini synthesis (with Vision if images attached) or Tool-grounded demo fallback
    tools_context = json.dumps(
        {
            "escalated": escalated,
            "intent_category": intent_category,
            "vision_match": vision_info,
            "top_product": top_prod,
            "size_recommendation": size_rec,
            "inventory_check": inv_res,
            "quote": quote_res,
            "policy_rag": kb_hits,
            "customer_phone_detected": phone,
        },
        ensure_ascii=False,
    )
    user_prompt = f"Lịch sử gần đây:\n{history_text[-500:]}\n\nTin nhắn mới của khách:\n{customer_message}\n\nTOOLS_RESULT (Dữ liệu thật từ kho & hệ thống):\n{tools_context}"
    llm_reply, provider = await generate_llm_response(
        SALES_SYSTEM_PROMPT,
        user_prompt,
        image_urls=attachments or None,
    )

    if llm_reply:
        reply = llm_reply
    else:
        reply = _build_grounded_sales_reply(
            escalated=escalated,
            vision_info=vision_info,
            top_prod=top_prod,
            size_rec=size_rec,
            inv_res=inv_res,
            quote_res=quote_res,
            kb_hits=kb_hits,
            qty=qty,
            phone=phone,
            province=province,
            req_size=req_size,
        )

    return {
        "agent": "ai_sales",
        "reply": reply,
        "confidence": round(confidence, 2),
        "needs_qa": needs_qa,
        "escalated": escalated,
        "intent_category": intent_category,
        "tool_calls": tool_calls,
        "suggested_tags": list(dict.fromkeys(suggested_tags)),
        "suggested_order": suggested_order,
        "provider": provider,
    }


def _build_grounded_sales_reply(
    *,
    escalated: bool,
    vision_info: dict[str, Any] | None,
    top_prod: dict[str, Any] | None,
    size_rec: dict[str, Any] | None,
    inv_res: dict[str, Any] | None,
    quote_res: dict[str, Any] | None,
    kb_hits: list[dict[str, Any]],
    qty: int,
    phone: str | None,
    province: str,
    req_size: str | None,
) -> str:
    if escalated:
        return (
            "Dạ em đã ghi nhận yêu cầu hỗ trợ đặc biệt (đổi hàng/khiếu nại hoặc đơn sỉ) của anh/chị ạ. "
            "Em xin phép chuyển ngay sang quản lý shop trực tiếp xử lý và báo giá tốt nhất cho mình trong ít phút nhé!"
        )

    parts: list[str] = ["Dạ chào anh/chị ạ!"]

    if vision_info and vision_info.get("matched_sku") and top_prod:
        parts.append(f"Em đã xem ảnh mẫu anh/chị gửi — đây là mẫu **{top_prod['name']}** (`{top_prod['sku_code']}`) bên shop ạ.")

    if size_rec and size_rec.get("recommended_numeric"):
        sz_txt = (
            f"size {size_rec['recommended_numeric']} ({size_rec['recommended_letter']})"
            if size_rec["recommended_numeric"] != size_rec["recommended_letter"]
            else f"size {size_rec['recommended_letter']}"
        )
        parts.append(
            f"Với thông số {size_rec.get('height_cm') or ''}cm / {size_rec['weight_kg']}kg, "
            f"anh/chị mặc **{sz_txt}** là vừa đẹp chuẩn form shop ạ."
        )

    if top_prod and inv_res:
        p_name = top_prod["name"]
        if inv_res.get("any_in_stock"):
            matched = [m for m in inv_res.get("matched_variants", []) if m["in_stock"]]
            colors_str = ", ".join(sorted({m["color"] for m in matched})) or ", ".join(top_prod["available_colors"][:4])
            sz_note = f" size {req_size}" if req_size else ""
            parts.append(f"Mẫu **{p_name}**{sz_note} hiện **còn sẵn hàng khả dụng** (màu: {colors_str}).")
        else:
            avail_sz = ", ".join(inv_res.get("all_in_stock_sizes", [])[:6])
            parts.append(
                f"Rất tiếc mẫu **{p_name}** size {req_size or ''} hiện đang **tạm hết hàng** trong kho. "
                f"Hiện mẫu này shop còn sẵn các size: {avail_sz or 'đang về thêm'}, hoặc em gửi mẫu form tương tự anh/chị xem nhé!"
            )

        retail = f"{top_prod['retail_price']:,}đ".replace(",", ".")
        combo2 = top_prod.get("combo_2_price")
        if quote_res and qty >= 2 and combo2:
            cod_s = f"{quote_res['cod_total']:,}đ".replace(",", ".")
            parts.append(
                f"Lấy **Combo {qty} sản phẩm** tổng chỉ **{cod_s}** + **Freeship GHTK toàn quốc** (rẻ hơn mua lẻ rất nhiều ạ)."
            )
        elif combo2:
            cb_s = f"{combo2:,}đ".replace(",", ".")
            save_s = f"{max(0, top_prod['retail_price'] * 2 - combo2):,}đ".replace(",", ".")
            parts.append(
                f"Giá lẻ **{retail}/sp**, đặc biệt lấy **Combo 2 cái chỉ còn {cb_s} + Freeship** (tiết kiệm {save_s})!"
            )
        else:
            parts.append(f"Giá bán lẻ mẫu này là **{retail}/sp**.")
    elif kb_hits:
        parts.append(kb_hits[0]["content"])

    if phone:
        parts.append(
            f"Em đã nhận được SĐT **{phone}** (khu vực {province}) và tạo sẵn đơn nháp giữ chỗ để chốt gửi GHTK. "
            "Anh/chị xác nhận lại địa chỉ chi tiết + màu/size giúp em nhé (được xem hàng & thử hàng thoải mái trước khi thanh toán ạ)!"
        )
    else:
        parts.append(
            "Shop giao GHTK toàn quốc, cho kiểm tra & thử hàng thoải mái trước khi thanh toán. "
            "Anh/chị cho em xin chiều cao/cân nặng hoặc SĐT + địa chỉ để em lên đơn ngay nhé!"
        )

    return "\n".join(parts)

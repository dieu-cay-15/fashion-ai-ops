from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.agents.router import route_customer_message
from app.config import settings
from app.db.database import get_db
from app.db.models import (
    Conversation,
    Customer,
    FBAdMapping,
    KnowledgeArticle,
    Message,
    Order,
    QuickReplyTemplate,
    SalesChannel,
    Staff,
    SystemConfig,
)
from app.etl.import_sheets import extract_province
from app.integrations.facebook import (
    contains_phone_number,
    extract_phone_number,
    fb_client,
    verify_fb_signature,
)
from app.services.auth_service import get_current_user, require_roles
from app.services.monitoring_service import (
    enqueue_webhook_event,
    get_today_openai_budget_status,
    mark_webhook_failed_dlq,
    record_llm_usage,
)
from app.services.omnichannel_service import (
    assign_staff_round_robin,
    resolve_channel_by_external_id,
    send_zalo_oa_message,
)
from app.services.payroll_service import get_current_ai_accuracy_pct
from app.services.realtime import realtime_hub

router = APIRouter(tags=["Inbox & Facebook Automation"])


class SimulatorSendRequest(BaseModel):
    conversation_id: int | None = None
    customer_name: str = "Khách Test FB"
    customer_phone: str = ""
    channel: str = "web_simulator"  # web_simulator | fb_messenger | fb_comment | zalo_oa
    sales_channel_id: int | None = None
    fb_page_id: str = ""
    zalo_user_id: str = ""
    post_title: str = ""
    fb_ad_id: str = ""
    content: str
    attachments: list[str] = []


class StaffReplyRequest(BaseModel):
    content: str
    staff_id: int | None = None
    pause_ai_minutes: int = 30


class ConversationPatchRequest(BaseModel):
    ai_mode: str | None = None
    tags: list[str] | None = None
    status: str | None = None
    assigned_staff_id: int | None = None
    unread_count: int | None = None


class ApproveDraftRequest(BaseModel):
    edited_content: str | None = None
    staff_id: int | None = None


class QuickReplyCreate(BaseModel):
    shortcut: str
    title: str
    content: str
    category: str = "sales"


class KnowledgeCreate(BaseModel):
    title: str
    category: str = "faq"
    keywords: str = ""
    content: str


class FBAdMappingCreate(BaseModel):
    ad_or_post_id: str
    title: str
    product_id: int
    campaign_name: str = ""
    default_note: str = ""


async def _process_customer_incoming(body: SimulatorSendRequest, db: AsyncSession) -> dict[str, Any]:
    """Core handler shared by Simulator API and real Facebook Graph Webhook."""
    cfg = (await db.execute(select(SystemConfig))).scalar_one_or_none()
    conv: Conversation | None = None
    if body.conversation_id:
        conv = (
            await db.execute(
                select(Conversation)
                .options(selectinload(Conversation.customer), selectinload(Conversation.messages))
                .where(Conversation.id == body.conversation_id)
            )
        ).scalar_one_or_none()

    # Resolve FB Ad Referral / Post ID -> Product ID mapping
    matched_product_id: int | None = None
    ad_title = body.post_title
    if body.fb_ad_id:
        ad_map = (
            await db.execute(
                select(FBAdMapping).where(FBAdMapping.ad_or_post_id == body.fb_ad_id, FBAdMapping.is_active.is_(True))
            )
        ).scalar_one_or_none()
        if ad_map:
            matched_product_id = ad_map.product_id
            ad_title = ad_title or ad_map.title

    # Resolve v3 SalesChannel (multi-Fanpage Facebook / Zalo OA)
    resolved_channel: SalesChannel | None = None
    if body.sales_channel_id:
        resolved_channel = (
            await db.execute(select(SalesChannel).where(SalesChannel.id == body.sales_channel_id))
        ).scalar_one_or_none()
    if not resolved_channel:
        plat_lookup = "zalo_oa" if body.channel == "zalo_oa" else "facebook"
        resolved_channel = await resolve_channel_by_external_id(db, plat_lookup, body.fb_page_id)

    detected_phone = extract_phone_number(body.content) or body.customer_phone
    detected_prov = extract_province(body.content)

    existing_msgs: list[Message] = []
    cust_phone = detected_phone or ""

    if not conv:
        cust = Customer(
            fb_psid=body.zalo_user_id or None,
            full_name=body.customer_name or "Khách FB Demo",
            phone=detected_phone or "",
            province=detected_prov,
            default_address=body.content if len(body.content) > 20 else f"Khu vực {detected_prov}",
        )
        db.add(cust)
        await db.flush()
        rr_staff_id = await assign_staff_round_robin(db, resolved_channel.id if resolved_channel else None)
        conv = Conversation(
            customer_id=cust.id,
            sales_channel_id=resolved_channel.id if resolved_channel else None,
            assigned_staff_id=rr_staff_id,
            channel=body.channel,
            fb_ad_id=body.fb_ad_id,
            matched_product_id=matched_product_id,
            post_title=ad_title,
            ai_mode=cfg.default_ai_mode if cfg else "hybrid",
            tags_json=["Zalo OA"] if body.channel == "zalo_oa" else [],
            status="open",
        )
        db.add(conv)
        await db.flush()
    else:
        existing_msgs = list(conv.messages)
        if resolved_channel and not conv.sales_channel_id:
            conv.sales_channel_id = resolved_channel.id
        if matched_product_id:
            conv.fb_ad_id = body.fb_ad_id
            conv.matched_product_id = matched_product_id
        elif conv.matched_product_id:
            matched_product_id = conv.matched_product_id
        if conv.customer:
            if detected_phone and not conv.customer.phone:
                conv.customer.phone = detected_phone
            if detected_prov and not conv.customer.province:
                conv.customer.province = detected_prov
            cust_phone = conv.customer.phone or cust_phone

    # Pancake Automation: Auto-hide comment chứa SĐT
    is_hidden = False
    tags = list(conv.tags_json or [])
    if body.channel == "fb_comment" and contains_phone_number(body.content) and (not cfg or cfg.auto_hide_phone_comment):
        is_hidden = True
        if "Comment chứa SĐT (Đã ẩn)" not in tags:
            tags.append("Comment chứa SĐT (Đã ẩn)")
        await fb_client.hide_comment(f"demo_cmt_{conv.id}")

    cust_msg = Message(
        conversation_id=conv.id,
        sender_type="customer",
        content=body.content,
        attachments_json=body.attachments,
        is_hidden_comment=is_hidden,
    )
    db.add(cust_msg)
    await db.flush()

    history_lines = [f"{m.sender_type}: {m.content}" for m in sorted(existing_msgs, key=lambda x: x.id)[-6:]]
    history_text = "\n".join(history_lines)

    ai_result = None
    ai_msg_obj = None
    hybrid_gate_reason = ""

    ai_active = conv.ai_mode != "paused_by_human" or (conv.paused_until and conv.paused_until < datetime.utcnow())
    if ai_active:
        ai_result = await route_customer_message(
            session=db,
            customer_message=body.content,
            history_text=history_text,
            customer_phone=cust_phone,
            attachments=body.attachments,
            forced_product_id=matched_product_id,
        )
        for t in ai_result.get("suggested_tags", []):
            if t not in tags:
                tags.append(t)

        # Pilot v2 Hybrid Autonomy Gate + v3 OpenAI Daily Budget Guardrail:
        budget_status = await get_today_openai_budget_status(db)
        intent_cat = ai_result.get("intent_category", "inquiry")
        if budget_status["budget_exceeded"]:
            draft_status = "pending_approval"
            hybrid_gate_reason = f"OpenAI Budget Guardrail: đã vượt trần ${budget_status['daily_budget_usd']}/ngày -> tự động giữ Co-pilot!"
        elif conv.ai_mode == "co_pilot":
            draft_status = "pending_approval"
            hybrid_gate_reason = "Chế độ Co-pilot: chờ nhân viên duyệt 1-click"
        elif conv.ai_mode == "hybrid":
            cur_acc = await get_current_ai_accuracy_pct(db)
            threshold = cfg.hybrid_unlock_accuracy if cfg else 92.0
            sensitive_intent = intent_cat in ("order_confirm", "exchange", "complaint_wholesale") or ai_result.get("escalated")
            if sensitive_intent:
                draft_status = "pending_approval"
                hybrid_gate_reason = f"Hybrid Gate: intent '{intent_cat}' bắt buộc nhân viên duyệt"
            elif cur_acc < threshold:
                draft_status = "pending_approval"
                hybrid_gate_reason = f"Hybrid Gate: AI Accuracy {cur_acc}% < ngưỡng mở khóa {threshold}% (đang giữ Co-pilot)"
            else:
                draft_status = "sent"
                hybrid_gate_reason = f"Hybrid Auto-pilot: AI Accuracy {cur_acc}% >= {threshold}%"
        else:
            draft_status = "pending_approval" if ai_result.get("escalated") else "sent"

        await record_llm_usage(
            db,
            agent_name=ai_result["agent"],
            provider=ai_result.get("provider", "demo"),
            model=cfg.llm_model if cfg else settings.openai_model,
            prompt_tokens=max(180, len(body.content) * 3 + 260),
            completion_tokens=max(80, len(ai_result["reply"]) * 2),
            conversation_id=conv.id,
        )

        ai_msg_obj = Message(
            conversation_id=conv.id,
            sender_type=ai_result["agent"],
            content=ai_result["reply"],
            ai_confidence=ai_result["confidence"],
            tool_calls_json=ai_result["tool_calls"],
            draft_status=draft_status,
            needs_qa=True,
        )
        db.add(ai_msg_obj)
        await db.flush()

        if ai_result.get("escalated"):
            conv.status = "handed_off"
            conv.ai_mode = "paused_by_human"
        elif ai_result.get("needs_qa") or draft_status == "pending_approval":
            conv.status = "pending_qa"

        conv.last_message_preview = ai_result["reply"][:150]
    else:
        conv.last_message_preview = body.content[:150]

    conv.tags_json = tags
    conv.unread_count += 1
    conv.last_message_at = datetime.utcnow()
    await db.commit()

    await realtime_hub.broadcast(
        "inbox_message",
        {
            "conversation_id": conv.id,
            "customer_message_id": cust_msg.id,
            "ai_message_id": ai_msg_obj.id if ai_msg_obj else None,
            "is_hidden_comment": is_hidden,
            "draft_status": ai_msg_obj.draft_status if ai_msg_obj else None,
            "hybrid_gate_reason": hybrid_gate_reason,
            "suggested_order": ai_result.get("suggested_order") if ai_result else None,
        },
    )

    return {
        "conversation_id": conv.id,
        "sales_channel_id": conv.sales_channel_id,
        "assigned_staff_id": conv.assigned_staff_id,
        "customer_message_id": cust_msg.id,
        "is_hidden_comment": is_hidden,
        "matched_product_id": matched_product_id,
        "ai_paused": not ai_active,
        "hybrid_gate_reason": hybrid_gate_reason,
        "ai_message": {
            "id": ai_msg_obj.id,
            "sender_type": ai_msg_obj.sender_type,
            "content": ai_msg_obj.content,
            "ai_confidence": ai_msg_obj.ai_confidence,
            "tool_calls": ai_msg_obj.tool_calls_json,
            "draft_status": ai_msg_obj.draft_status,
            "intent_category": ai_result.get("intent_category") if ai_result else None,
            "provider": ai_result.get("provider") if ai_result else None,
        }
        if ai_msg_obj
        else None,
        "suggested_order": ai_result.get("suggested_order") if ai_result else None,
    }


@router.get("/api/inbox/conversations")
async def list_conversations(
    status: str | None = None,
    ai_mode: str | None = None,
    channel: str | None = None,
    sales_channel_id: int | None = None,
    search: str | None = None,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin", "qa_reviewer", "sale")),
) -> list[dict[str, Any]]:
    stmt = (
        select(Conversation)
        .options(
            selectinload(Conversation.customer),
            selectinload(Conversation.messages),
            selectinload(Conversation.sales_channel),
            selectinload(Conversation.assigned_staff),
        )
        .order_by(desc(Conversation.last_message_at))
        .limit(80)
    )
    if status and status != "all":
        stmt = stmt.where(Conversation.status == status)
    if ai_mode and ai_mode != "all":
        stmt = stmt.where(Conversation.ai_mode == ai_mode)
    if channel and channel != "all":
        stmt = stmt.where(Conversation.channel == channel)
    if sales_channel_id:
        stmt = stmt.where(Conversation.sales_channel_id == sales_channel_id)

    convs = (await db.execute(stmt)).scalars().all()
    q = (search or "").strip().lower()
    out = []
    for c in convs:
        cname = c.customer.full_name if c.customer else "Khách"
        cphone = c.customer.phone if c.customer else ""
        if q and not (q in cname.lower() or q in cphone.lower() or q in (c.last_message_preview or "").lower()):
            continue
        pending_qa = sum(1 for m in c.messages if m.needs_qa)
        pending_draft = sum(1 for m in c.messages if m.draft_status == "pending_approval")
        out.append(
            {
                "id": c.id,
                "channel": c.channel,
                "sales_channel_id": c.sales_channel_id,
                "sales_channel_code": c.sales_channel.channel_code if c.sales_channel else None,
                "sales_channel_name": c.sales_channel.name if c.sales_channel else None,
                "sales_channel_platform": c.sales_channel.platform if c.sales_channel else None,
                "assigned_staff_id": c.assigned_staff_id,
                "assigned_staff_name": c.assigned_staff.full_name if c.assigned_staff else None,
                "fb_ad_id": c.fb_ad_id,
                "post_title": c.post_title,
                "ai_mode": c.ai_mode,
                "status": c.status,
                "tags": c.tags_json or [],
                "unread_count": c.unread_count,
                "pending_qa_count": pending_qa,
                "pending_draft_count": pending_draft,
                "last_message_preview": c.last_message_preview,
                "last_message_at": c.last_message_at.isoformat(),
                "customer": {
                    "id": c.customer.id,
                    "full_name": cname,
                    "phone": cphone,
                    "province": c.customer.province,
                    "total_orders": c.customer.total_orders,
                    "returned_orders": c.customer.returned_orders,
                    "risk_tag": c.customer.risk_tag,
                }
                if c.customer
                else None,
            }
        )
    return out


@router.get("/api/inbox/conversations/{conv_id}")
async def get_conversation_detail(
    conv_id: int,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin", "qa_reviewer", "sale")),
) -> dict[str, Any]:
    conv = (
        await db.execute(
            select(Conversation)
            .options(
                selectinload(Conversation.customer),
                selectinload(Conversation.sales_channel),
                selectinload(Conversation.assigned_staff),
                selectinload(Conversation.messages).selectinload(Message.qa_review),
            )
            .where(Conversation.id == conv_id)
        )
    ).scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="Không tìm thấy hội thoại")

    ord_stmt = select(Order).options(selectinload(Order.shipment), selectinload(Order.items)).order_by(desc(Order.id)).limit(5)
    if conv.customer and conv.customer.phone:
        ord_stmt = ord_stmt.where(
            (Order.conversation_id == conv.id) | (Order.recipient_phone == conv.customer.phone)
        )
    else:
        ord_stmt = ord_stmt.where(Order.conversation_id == conv.id)
    orders = (await db.execute(ord_stmt)).scalars().all()

    msgs_sorted = sorted(conv.messages, key=lambda m: m.id)
    return {
        "id": conv.id,
        "channel": conv.channel,
        "sales_channel_id": conv.sales_channel_id,
        "sales_channel_name": conv.sales_channel.name if conv.sales_channel else None,
        "sales_channel_platform": conv.sales_channel.platform if conv.sales_channel else None,
        "fb_ad_id": conv.fb_ad_id,
        "matched_product_id": conv.matched_product_id,
        "post_title": conv.post_title,
        "ai_mode": conv.ai_mode,
        "paused_until": conv.paused_until.isoformat() if conv.paused_until else None,
        "status": conv.status,
        "tags": conv.tags_json or [],
        "assigned_staff_id": conv.assigned_staff_id,
        "assigned_staff_name": conv.assigned_staff.full_name if conv.assigned_staff else None,
        "customer": {
            "id": conv.customer.id,
            "full_name": conv.customer.full_name,
            "phone": conv.customer.phone,
            "default_address": conv.customer.default_address,
            "province": conv.customer.province,
            "total_orders": conv.customer.total_orders,
            "returned_orders": conv.customer.returned_orders,
            "risk_tag": conv.customer.risk_tag,
        }
        if conv.customer
        else None,
        "messages": [
            {
                "id": m.id,
                "sender_type": m.sender_type,
                "content": m.content,
                "attachments": m.attachments_json or [],
                "ai_confidence": m.ai_confidence,
                "tool_calls": m.tool_calls_json or [],
                "draft_status": m.draft_status,
                "needs_qa": m.needs_qa,
                "is_hidden_comment": m.is_hidden_comment,
                "created_at": m.created_at.isoformat(),
                "qa_review": {
                    "id": m.qa_review.id,
                    "verdict": m.qa_review.verdict,
                    "error_category": m.qa_review.error_category,
                    "corrected_reply": m.qa_review.corrected_reply,
                    "added_to_kb": m.qa_review.added_to_kb,
                    "audit_status": m.qa_review.audit_status,
                }
                if m.qa_review
                else None,
            }
            for m in msgs_sorted
        ],
        "orders": [
            {
                "id": o.id,
                "order_code": o.order_code,
                "carrier": o.carrier,
                "stock_reserved": o.stock_reserved,
                "status": o.status,
                "cod_amount": o.cod_amount,
                "items": [it.sku_name_raw for it in o.items],
                "ghtk_label": o.shipment.ghtk_label if o.shipment else o.external_tracking_code,
                "ghtk_status_text": o.shipment.status_text if o.shipment else None,
            }
            for o in orders
        ],
    }


@router.patch("/api/inbox/conversations/{conv_id}")
async def patch_conversation(
    conv_id: int,
    body: ConversationPatchRequest,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin", "qa_reviewer", "sale")),
) -> dict[str, Any]:
    conv = (await db.execute(select(Conversation).where(Conversation.id == conv_id))).scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="Không tìm thấy hội thoại")
    if body.ai_mode is not None:
        conv.ai_mode = body.ai_mode
        if body.ai_mode != "paused_by_human":
            conv.paused_until = None
    if body.tags is not None:
        conv.tags_json = body.tags
    if body.status is not None:
        conv.status = body.status
    if body.assigned_staff_id is not None:
        conv.assigned_staff_id = body.assigned_staff_id
    if body.unread_count is not None:
        conv.unread_count = body.unread_count
    await db.commit()
    return {"id": conv.id, "ai_mode": conv.ai_mode, "status": conv.status, "tags": conv.tags_json}


@router.post("/api/inbox/conversations/{conv_id}/staff-reply")
async def staff_reply(
    conv_id: int,
    body: StaffReplyRequest,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin", "qa_reviewer", "sale")),
) -> dict[str, Any]:
    conv = (
        await db.execute(
            select(Conversation)
            .options(selectinload(Conversation.customer), selectinload(Conversation.sales_channel))
            .where(Conversation.id == conv_id)
        )
    ).scalar_one_or_none()
    if not conv:
        raise HTTPException(status_code=404, detail="Không tìm thấy hội thoại")

    msg = Message(
        conversation_id=conv.id,
        sender_type="staff",
        staff_id=user.id,
        content=body.content,
        draft_status="sent",
        needs_qa=False,
    )
    db.add(msg)
    conv.ai_mode = "paused_by_human"
    conv.paused_until = datetime.utcnow() + timedelta(minutes=body.pause_ai_minutes)
    conv.last_message_preview = body.content[:150]
    conv.last_message_at = datetime.utcnow()
    conv.unread_count = 0
    await db.commit()

    if conv.customer and conv.customer.fb_psid:
        if conv.channel == "zalo_oa":
            await send_zalo_oa_message(conv.sales_channel, conv.customer.fb_psid, body.content)
        else:
            await fb_client.send_text_message(conv.customer.fb_psid, body.content)

    await realtime_hub.broadcast("inbox_message", {"conversation_id": conv.id, "sender_type": "staff", "content": body.content})
    return {"message_id": msg.id, "ai_mode": conv.ai_mode, "paused_until": conv.paused_until.isoformat()}


@router.post("/api/inbox/messages/{msg_id}/approve")
async def approve_copilot_draft(
    msg_id: int,
    body: ApproveDraftRequest,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin", "qa_reviewer", "sale")),
) -> dict[str, Any]:
    msg = (
        await db.execute(
            select(Message)
            .options(
                selectinload(Message.conversation).selectinload(Conversation.customer),
                selectinload(Message.conversation).selectinload(Conversation.sales_channel),
            )
            .where(Message.id == msg_id)
        )
    ).scalar_one_or_none()
    if not msg:
        raise HTTPException(status_code=404, detail="Không tìm thấy tin nhắn")

    if body.edited_content:
        msg.content = body.edited_content
        msg.draft_status = "edited_and_sent"
    else:
        msg.draft_status = "sent"
    msg.needs_qa = False

    if msg.conversation:
        msg.conversation.last_message_preview = msg.content[:150]
        msg.conversation.last_message_at = datetime.utcnow()
        if msg.conversation.customer and msg.conversation.customer.fb_psid:
            if msg.conversation.channel == "zalo_oa":
                await send_zalo_oa_message(msg.conversation.sales_channel, msg.conversation.customer.fb_psid, msg.content)
            else:
                await fb_client.send_text_message(msg.conversation.customer.fb_psid, msg.content)

    await db.commit()
    await realtime_hub.broadcast("inbox_message", {"conversation_id": msg.conversation_id, "message_id": msg.id, "draft_status": msg.draft_status})
    return {"message_id": msg.id, "draft_status": msg.draft_status, "content": msg.content}


@router.post("/api/inbox/simulator/send")
async def simulator_customer_message(
    body: SimulatorSendRequest,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin", "qa_reviewer", "sale")),
) -> dict[str, Any]:
    return await _process_customer_incoming(body, db)


@router.get("/api/inbox/ad-mappings")
async def list_ad_mappings(
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = (
        await db.execute(select(FBAdMapping).options(selectinload(FBAdMapping.product)).order_by(desc(FBAdMapping.id)))
    ).scalars().all()
    return [
        {
            "id": r.id,
            "ad_or_post_id": r.ad_or_post_id,
            "title": r.title,
            "product_id": r.product_id,
            "product_name": r.product.name if r.product else "",
            "sku_code": r.product.sku_code if r.product else "",
            "campaign_name": r.campaign_name,
            "is_active": r.is_active,
        }
        for r in rows
    ]


@router.post("/api/inbox/ad-mappings")
async def create_ad_mapping(
    body: FBAdMappingCreate,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin")),
) -> dict[str, Any]:
    m = FBAdMapping(
        ad_or_post_id=body.ad_or_post_id.strip(),
        title=body.title.strip(),
        product_id=body.product_id,
        campaign_name=body.campaign_name.strip(),
        default_note=body.default_note.strip(),
    )
    db.add(m)
    await db.commit()
    return {"id": m.id, "ad_or_post_id": m.ad_or_post_id}


@router.get("/api/inbox/quick-replies")
async def get_quick_replies(
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = (await db.execute(select(QuickReplyTemplate).order_by(QuickReplyTemplate.id))).scalars().all()
    return [{"id": r.id, "shortcut": r.shortcut, "title": r.title, "content": r.content, "category": r.category} for r in rows]


@router.post("/api/inbox/quick-replies")
async def create_quick_reply(
    body: QuickReplyCreate,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin", "qa_reviewer")),
) -> dict[str, Any]:
    sc = body.shortcut if body.shortcut.startswith("/") else f"/{body.shortcut}"
    tpl = QuickReplyTemplate(shortcut=sc, title=body.title, content=body.content, category=body.category)
    db.add(tpl)
    await db.commit()
    return {"id": tpl.id, "shortcut": tpl.shortcut, "title": tpl.title, "content": tpl.content}


@router.get("/api/inbox/knowledge")
async def list_knowledge_articles(
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(get_current_user),
) -> list[dict[str, Any]]:
    rows = (await db.execute(select(KnowledgeArticle).order_by(desc(KnowledgeArticle.updated_at)))).scalars().all()
    return [
        {"id": r.id, "title": r.title, "category": r.category, "keywords": r.keywords, "content": r.content, "updated_at": r.updated_at.isoformat()}
        for r in rows
    ]


@router.post("/api/inbox/knowledge")
async def create_knowledge_article(
    body: KnowledgeCreate,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin", "qa_reviewer")),
) -> dict[str, Any]:
    art = KnowledgeArticle(title=body.title, category=body.category, keywords=body.keywords, content=body.content)
    db.add(art)
    await db.commit()
    return {"id": art.id, "title": art.title}


@router.get("/api/webhooks/facebook")
async def verify_facebook_webhook(
    hub_mode: str | None = Query(None, alias="hub.mode"),
    hub_verify_token: str | None = Query(None, alias="hub.verify_token"),
    hub_challenge: str | None = Query(None, alias="hub.challenge"),
):
    if hub_mode == "subscribe" and hub_verify_token == settings.fb_verify_token:
        return int(hub_challenge) if (hub_challenge and hub_challenge.isdigit()) else (hub_challenge or "OK")
    raise HTTPException(status_code=403, detail="Invalid Facebook verify token")


@router.post("/api/webhooks/facebook")
async def receive_facebook_webhook(request: Request, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    raw = await request.body()
    sig = request.headers.get("X-Hub-Signature-256")
    if not verify_fb_signature(raw, sig):
        raise HTTPException(status_code=403, detail="Invalid signature")

    payload = await request.json()
    processed = 0
    for entry in payload.get("entry", []):
        page_id = str(entry.get("id", ""))
        fb_ch = await resolve_channel_by_external_id(db, "facebook", page_id)
        for event in entry.get("messaging", []):
            sender_psid = event.get("sender", {}).get("id")
            msg_data = event.get("message", {})
            mid = str(msg_data.get("mid") or f"{page_id}:{sender_psid}:{event.get('timestamp', '')}")
            ev, is_dup = await enqueue_webhook_event(
                db, event_uid=f"fb:{mid}", source="facebook", payload=event, channel_id=fb_ch.id if fb_ch else None
            )
            if is_dup:
                continue
            text = msg_data.get("text", "")
            is_echo = bool(msg_data.get("is_echo"))

            # Extract FB Ad Referral (`ad_id`) & Image attachments for gpt-4o-mini Vision
            referral = event.get("referral") or event.get("postback", {}).get("referral") or {}
            ad_id = str(referral.get("ad_id") or referral.get("ref") or "")
            img_urls = [
                att.get("payload", {}).get("url", "")
                for att in msg_data.get("attachments", [])
                if att.get("type") == "image" and att.get("payload", {}).get("url")
            ]

            try:
                if is_echo:
                    recipient_psid = event.get("recipient", {}).get("id")
                    cust = (await db.execute(select(Customer).where(Customer.fb_psid == recipient_psid))).scalar_one_or_none()
                    if cust:
                        conv = (await db.execute(select(Conversation).where(Conversation.customer_id == cust.id))).scalars().first()
                        if conv:
                            conv.ai_mode = "paused_by_human"
                            conv.paused_until = datetime.utcnow() + timedelta(minutes=30)
                            processed += 1
                    ev.status = "processed"
                    ev.processed_at = datetime.utcnow()
                    continue

                if sender_psid and (text or img_urls):
                    cust = (await db.execute(select(Customer).where(Customer.fb_psid == sender_psid))).scalar_one_or_none()
                    conv_id = None
                    if cust:
                        conv = (await db.execute(select(Conversation).where(Conversation.customer_id == cust.id))).scalars().first()
                        conv_id = conv.id if conv else None
                    await _process_customer_incoming(
                        SimulatorSendRequest(
                            conversation_id=conv_id,
                            customer_name=f"FB User {sender_psid[-4:]}",
                            channel="fb_messenger",
                            sales_channel_id=fb_ch.id if fb_ch else None,
                            fb_page_id=page_id,
                            fb_ad_id=ad_id,
                            content=text or "Khách gửi ảnh sản phẩm hỏi giá & size",
                            attachments=img_urls,
                        ),
                        db=db,
                    )
                    processed += 1
                ev.status = "processed"
                ev.processed_at = datetime.utcnow()
            except Exception as exc:
                await mark_webhook_failed_dlq(db, ev, str(exc))

        for ch in entry.get("changes", []):
            val = ch.get("value", {})
            if ch.get("field") == "feed" and val.get("item") == "comment" and val.get("message"):
                comment_id = val.get("comment_id", "")
                msg_txt = val.get("message", "")
                post_id = str(val.get("post_id", ""))
                ev, is_dup = await enqueue_webhook_event(
                    db, event_uid=f"fb_cmt:{comment_id or post_id}", source="facebook", payload=val, channel_id=fb_ch.id if fb_ch else None
                )
                if is_dup:
                    continue
                try:
                    if contains_phone_number(msg_txt) and comment_id:
                        await fb_client.hide_comment(comment_id)
                    await _process_customer_incoming(
                        SimulatorSendRequest(
                            customer_name=val.get("from", {}).get("name", "Khách Comment FB"),
                            channel="fb_comment",
                            sales_channel_id=fb_ch.id if fb_ch else None,
                            fb_page_id=page_id,
                            fb_ad_id=post_id,
                            post_title=post_id or "Bài viết Fanpage",
                            content=msg_txt,
                        ),
                        db=db,
                    )
                    ev.status = "processed"
                    ev.processed_at = datetime.utcnow()
                    processed += 1
                except Exception as exc:
                    await mark_webhook_failed_dlq(db, ev, str(exc))

    await db.commit()
    return {"status": "EVENT_RECEIVED", "processed": processed}


@router.post("/api/webhooks/zalo")
async def receive_zalo_oa_webhook(request: Request, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """Zalo OA Official Webhook (idempotent via webhook_events + Round-Robin + AI Sales/Logistics)."""
    payload = await request.json()
    oa_id = str(payload.get("app_id") or payload.get("oa_id") or "")
    sender_id = str(payload.get("sender", {}).get("id") or payload.get("user_id") or "")
    msg = payload.get("message", {})
    msg_id = str(msg.get("msg_id") or payload.get("timestamp") or f"zalo_{sender_id}")
    text = str(msg.get("text") or payload.get("text") or "").strip()

    ch = await resolve_channel_by_external_id(db, "zalo_oa", oa_id)
    ev, is_dup = await enqueue_webhook_event(
        db, event_uid=f"zalo:{msg_id}", source="zalo_oa", payload=payload, channel_id=ch.id if ch else None
    )
    if is_dup:
        return {"status": "duplicate_ignored", "event_uid": ev.event_uid}

    try:
        if not text:
            ev.status = "processed"
            ev.processed_at = datetime.utcnow()
            await db.commit()
            return {"status": "ignored_empty"}

        cust = (await db.execute(select(Customer).where(Customer.fb_psid == sender_id))).scalar_one_or_none() if sender_id else None
        conv_id = None
        if cust:
            conv = (await db.execute(select(Conversation).where(Conversation.customer_id == cust.id, Conversation.channel == "zalo_oa"))).scalars().first()
            conv_id = conv.id if conv else None

        res = await _process_customer_incoming(
            SimulatorSendRequest(
                conversation_id=conv_id,
                customer_name=payload.get("sender", {}).get("name") or f"Zalo User {sender_id[-4:] if sender_id else '001'}",
                channel="zalo_oa",
                sales_channel_id=ch.id if ch else None,
                zalo_user_id=sender_id,
                content=text,
            ),
            db=db,
        )
        if res.get("ai_message") and res["ai_message"].get("draft_status") == "sent" and sender_id:
            await send_zalo_oa_message(ch, sender_id, res["ai_message"]["content"])
        ev.status = "processed"
        ev.processed_at = datetime.utcnow()
        await db.commit()
        return {"status": "EVENT_RECEIVED", "event_uid": ev.event_uid, **res}
    except Exception as exc:
        await mark_webhook_failed_dlq(db, ev, str(exc))
        await db.commit()
        raise HTTPException(status_code=500, detail=f"Lỗi Zalo OA Webhook (đã lưu DLQ): {exc}")

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from typing import Any

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.models import (
    AIQAReview,
    Conversation,
    KnowledgeArticle,
    Message,
    Order,
    ShiftLog,
    Staff,
    SystemConfig,
)
from app.services.realtime import realtime_hub


async def get_current_ai_accuracy_pct(session: AsyncSession) -> float:
    reviews = (await session.execute(select(AIQAReview))).scalars().all()
    if not reviews:
        return 0.0
    # Exclude reviews that failed Admin Audit (QA marked accurate but missed a real error)
    effective_accurate = sum(1 for r in reviews if r.verdict == "accurate" and r.audit_status != "missed_error")
    return round((effective_accurate / len(reviews)) * 100.0, 1)


async def get_payroll_and_qa_dashboard(
    session: AsyncSession,
    month: str | None = None,
    staff_filter_id: int | None = None,
    include_audit_queue: bool = True,
) -> dict[str, Any]:
    cfg = (await session.execute(select(SystemConfig))).scalar_one_or_none()
    if not cfg:
        cfg = SystemConfig()

    shift_dates = (await session.execute(select(ShiftLog.work_date).distinct())).scalars().all()
    avail_months = sorted({f"{d.year:04d}-{d.month:02d}" for d in shift_dates}, reverse=True)
    today_m = date.today().strftime("%Y-%m")
    if today_m not in avail_months:
        avail_months.insert(0, today_m)

    selected_month = month or today_m
    y, m = int(selected_month[:4]), int(selected_month[5:7])
    start_d = date(y, m, 1)
    end_d = date(y + (1 if m == 12 else 0), 1 if m == 12 else m + 1, 1)

    staff_stmt = select(Staff).order_by(Staff.id)
    if staff_filter_id is not None:
        staff_stmt = staff_stmt.where(Staff.id == staff_filter_id)
    staff_list = (await session.execute(staff_stmt)).scalars().all()
    staff_name_map = {s.id: s.full_name for s in (await session.execute(select(Staff))).scalars().all()}

    shift_stmt = (
        select(ShiftLog)
        .where(ShiftLog.work_date >= start_d, ShiftLog.work_date < end_d)
        .order_by(ShiftLog.work_date, ShiftLog.slot_label)
    )
    if staff_filter_id is not None:
        shift_stmt = shift_stmt.where(ShiftLog.staff_id == staff_filter_id)
    shifts = (await session.execute(shift_stmt)).scalars().all()

    reviews = (
        await session.execute(
            select(AIQAReview)
            .options(selectinload(AIQAReview.message).selectinload(Message.conversation).selectinload(Conversation.customer))
            .order_by(desc(AIQAReview.reviewed_at))
        )
    ).scalars().all()

    manual_orders = (
        await session.execute(
            select(Order).where(
                Order.order_date >= start_d,
                Order.order_date < end_d,
                Order.source.in_(["staff_manual", "hybrid"]),
                Order.status != "cancelled",
            )
        )
    ).scalars().all()

    pending_qa_msgs = (
        await session.execute(
            select(Message)
            .options(selectinload(Message.conversation).selectinload(Conversation.customer))
            .where(Message.needs_qa.is_(True))
            .order_by(desc(Message.created_at))
            .limit(40)
        )
    ).scalars().all()

    shifts_by_staff: dict[int, list[ShiftLog]] = defaultdict(list)
    for sh in shifts:
        shifts_by_staff[sh.staff_id].append(sh)

    reviews_by_staff: dict[int, list[AIQAReview]] = defaultdict(list)
    error_cat_counts: dict[str, int] = defaultdict(int)
    verdict_counts: dict[str, int] = defaultdict(int)
    audit_passed_total = 0
    audit_missed_total = 0

    for rev in reviews:
        verdict_counts[rev.verdict] += 1
        if rev.error_category and rev.error_category != "none":
            error_cat_counts[rev.error_category] += 1
        if rev.audit_status == "passed":
            audit_passed_total += 1
        elif rev.audit_status == "missed_error":
            audit_missed_total += 1
        if rev.reviewed_at.year == y and rev.reviewed_at.month == m:
            reviews_by_staff[rev.reviewer_staff_id].append(rev)

    orders_by_staff: dict[int, int] = defaultdict(int)
    for mo in manual_orders:
        if mo.staff_id:
            orders_by_staff[mo.staff_id] += 1

    payroll_rows = []
    total_payroll_vnd = 0
    for st in staff_list:
        st_shifts = shifts_by_staff.get(st.id, [])
        normal_h = sum(s.hours for s in st_shifts if s.day_type == "normal")
        wknd_h = sum(s.hours for s in st_shifts if s.day_type == "weekend")
        tet_h = sum(s.hours for s in st_shifts if s.day_type == "holiday_tet")
        total_h = normal_h + wknd_h + tet_h

        rate = st.hourly_rate or cfg.default_hourly_rate
        base_pay = int(
            round(
                normal_h * rate
                + wknd_h * rate * cfg.weekend_multiplier
                + tet_h * rate * cfg.holiday_tet_multiplier
            )
        )

        st_revs = reviews_by_staff.get(st.id, [])
        rev_count = len(st_revs)
        crit_caught = sum(1 for r in st_revs if r.verdict == "critical_error")
        minor_edits = sum(1 for r in st_revs if r.verdict == "minor_edit")
        qa_bonus = rev_count * cfg.qa_review_bonus + crit_caught * cfg.critical_bug_bonus

        audit_missed = sum(1 for r in st_revs if r.audit_status == "missed_error")
        audit_penalty = sum(r.audit_penalty_vnd for r in st_revs)

        m_ord_cnt = orders_by_staff.get(st.id, 0)
        commission = m_ord_cnt * cfg.manual_order_commission
        total_sal = max(0, base_pay + qa_bonus + commission - audit_penalty)
        total_payroll_vnd += total_sal

        payroll_rows.append(
            {
                "staff_id": st.id,
                "staff_code": st.staff_code,
                "full_name": st.full_name,
                "role": st.role,
                "hourly_rate": rate,
                "normal_hours": round(normal_h, 1),
                "weekend_hours": round(wknd_h, 1),
                "holiday_tet_hours": round(tet_h, 1),
                "total_hours": round(total_h, 1),
                "base_pay": base_pay,
                "qa_review_count": rev_count,
                "minor_edits_count": minor_edits,
                "critical_bugs_caught": crit_caught,
                "qa_bonus": qa_bonus,
                "audit_missed_count": audit_missed,
                "audit_penalty": audit_penalty,
                "manual_orders_count": m_ord_cnt,
                "manual_commission": commission,
                "total_salary": total_sal,
            }
        )

    ai_accuracy_pct = await get_current_ai_accuracy_pct(session)
    hybrid_auto_unlocked = ai_accuracy_pct >= (cfg.hybrid_unlock_accuracy or 92.0)

    shift_grid = [
        {
            "id": sh.id,
            "staff_id": sh.staff_id,
            "work_date": sh.work_date.isoformat(),
            "slot_label": sh.slot_label,
            "hours": sh.hours,
            "day_type": sh.day_type,
            "multiplier": sh.multiplier,
            "note": sh.note,
        }
        for sh in shifts
    ]

    qa_queue = [
        {
            "message_id": msg.id,
            "conversation_id": msg.conversation_id,
            "customer_name": msg.conversation.customer.full_name if (msg.conversation and msg.conversation.customer) else "Khách",
            "sender_type": msg.sender_type,
            "content": msg.content,
            "ai_confidence": msg.ai_confidence,
            "tool_calls": msg.tool_calls_json,
            "created_at": msg.created_at.isoformat(),
        }
        for msg in pending_qa_msgs
    ]

    audit_queue = []
    if include_audit_queue:
        for rev in reviews[:30]:
            audit_queue.append(
                {
                    "review_id": rev.id,
                    "message_id": rev.message_id,
                    "reviewer_name": staff_name_map.get(rev.reviewer_staff_id, f"NV #{rev.reviewer_staff_id}"),
                    "customer_name": rev.message.conversation.customer.full_name
                    if (rev.message and rev.message.conversation and rev.message.conversation.customer)
                    else "Khách",
                    "ai_content": rev.message.content if rev.message else "",
                    "tool_calls": rev.message.tool_calls_json if rev.message else [],
                    "qa_verdict": rev.verdict,
                    "error_category": rev.error_category,
                    "corrected_reply": rev.corrected_reply,
                    "audit_status": rev.audit_status,
                    "audit_penalty_vnd": rev.audit_penalty_vnd,
                    "audit_note": rev.audit_note,
                    "reviewed_at": rev.reviewed_at.isoformat(),
                }
            )

    return {
        "selected_month": selected_month,
        "available_months": avail_months,
        "is_self_only": staff_filter_id is not None,
        "config": {
            "default_hourly_rate": cfg.default_hourly_rate,
            "weekend_multiplier": cfg.weekend_multiplier,
            "holiday_tet_multiplier": cfg.holiday_tet_multiplier,
            "qa_review_bonus": cfg.qa_review_bonus,
            "critical_bug_bonus": cfg.critical_bug_bonus,
            "audit_penalty_amount": cfg.audit_penalty_amount,
            "manual_order_commission": cfg.manual_order_commission,
            "hybrid_unlock_accuracy": cfg.hybrid_unlock_accuracy,
        },
        "summary": {
            "total_payroll_vnd": total_payroll_vnd,
            "total_staff": len(staff_list),
            "total_reviewed_ai_messages": len(reviews),
            "pending_qa_count": len(qa_queue),
            "ai_accuracy_pct": ai_accuracy_pct,
            "hybrid_auto_unlocked": hybrid_auto_unlocked,
            "audit_passed_total": audit_passed_total,
            "audit_missed_total": audit_missed_total,
            "verdict_breakdown": dict(verdict_counts),
            "error_categories": dict(error_cat_counts),
        },
        "payroll_rows": payroll_rows,
        "shift_logs": shift_grid,
        "qa_queue": qa_queue,
        "audit_queue": audit_queue,
    }


async def submit_ai_qa_review(
    session: AsyncSession,
    message_id: int,
    reviewer_staff_id: int,
    verdict: str,
    error_category: str = "none",
    corrected_reply: str | None = None,
    add_to_kb: bool = False,
    notes: str = "",
) -> dict[str, Any]:
    msg = (await session.execute(select(Message).where(Message.id == message_id))).scalar_one_or_none()
    if not msg:
        raise ValueError(f"Không tìm thấy tin nhắn #{message_id}")

    existing = (await session.execute(select(AIQAReview).where(AIQAReview.message_id == message_id))).scalar_one_or_none()
    if existing:
        existing.reviewer_staff_id = reviewer_staff_id
        existing.verdict = verdict
        existing.error_category = error_category
        existing.corrected_reply = corrected_reply
        existing.added_to_kb = add_to_kb
        existing.notes = notes
        existing.reviewed_at = datetime.utcnow()
        review = existing
    else:
        review = AIQAReview(
            message_id=message_id,
            reviewer_staff_id=reviewer_staff_id,
            verdict=verdict,
            error_category=error_category,
            corrected_reply=corrected_reply,
            added_to_kb=add_to_kb,
            notes=notes,
            audit_status="pending",
        )
        session.add(review)
        await session.flush()

    msg.needs_qa = False
    if corrected_reply and msg.draft_status == "pending_approval":
        msg.content = corrected_reply
        msg.draft_status = "edited_and_sent"
    elif msg.draft_status == "pending_approval" and verdict == "accurate":
        msg.draft_status = "sent"

    kb_created = False
    if add_to_kb and corrected_reply:
        session.add(
            KnowledgeArticle(
                title=f"Mẫu QA đã chuẩn hóa (#{msg.id})",
                category="qa_learned",
                keywords=f"qa,{error_category}",
                content=corrected_reply,
                source_qa_review_id=review.id,
            )
        )
        kb_created = True

    await session.flush()
    payload = {
        "review_id": review.id,
        "message_id": message_id,
        "verdict": verdict,
        "error_category": error_category,
        "kb_created": kb_created,
    }
    await realtime_hub.broadcast("qa_reviewed", payload)
    return payload


async def submit_admin_qa_audit(
    session: AsyncSession,
    review_id: int,
    admin_staff_id: int,
    audit_status: str,  # passed | missed_error
    audit_note: str = "",
) -> dict[str, Any]:
    """Admin kiểm tra chéo ngẫu nhiên kết quả QA để tránh bấm ẩu (bỏ sót lỗi nghiêm trọng -> trừ thưởng)."""
    rev = (await session.execute(select(AIQAReview).where(AIQAReview.id == review_id))).scalar_one_or_none()
    if not rev:
        raise ValueError(f"Không tìm thấy lượt QA #{review_id}")
    cfg = (await session.execute(select(SystemConfig))).scalar_one_or_none()
    penalty_amt = (cfg.audit_penalty_amount if cfg else 5000) if audit_status == "missed_error" else 0

    rev.audit_status = audit_status
    rev.audit_penalty_vnd = penalty_amt
    rev.audited_by_id = admin_staff_id
    rev.audit_note = audit_note
    rev.audited_at = datetime.utcnow()
    await session.flush()

    payload = {
        "review_id": rev.id,
        "audit_status": rev.audit_status,
        "audit_penalty_vnd": rev.audit_penalty_vnd,
        "audit_note": rev.audit_note,
    }
    await realtime_hub.broadcast("qa_audited", payload)
    return payload


async def log_staff_shift(
    session: AsyncSession,
    staff_id: int,
    work_date: date,
    slot_label: str,
    hours: float = 1.0,
    day_type: str = "normal",
    note: str = "",
) -> dict[str, Any]:
    cfg = (await session.execute(select(SystemConfig))).scalar_one_or_none()
    mult = 1.0
    if day_type == "weekend":
        mult = cfg.weekend_multiplier if cfg else 1.5
    elif day_type == "holiday_tet":
        mult = cfg.holiday_tet_multiplier if cfg else 3.0

    existing = (
        await session.execute(
            select(ShiftLog).where(
                ShiftLog.staff_id == staff_id,
                ShiftLog.work_date == work_date,
                ShiftLog.slot_label == slot_label,
            )
        )
    ).scalar_one_or_none()
    if existing:
        await session.delete(existing)
        await session.flush()
        return {"action": "removed", "staff_id": staff_id, "work_date": work_date.isoformat(), "slot_label": slot_label}

    sh = ShiftLog(
        staff_id=staff_id,
        work_date=work_date,
        slot_label=slot_label,
        hours=hours,
        day_type=day_type,
        multiplier=mult,
        note=note,
    )
    session.add(sh)
    await session.flush()
    return {
        "action": "added",
        "id": sh.id,
        "staff_id": staff_id,
        "work_date": work_date.isoformat(),
        "slot_label": slot_label,
        "hours": hours,
        "multiplier": mult,
    }

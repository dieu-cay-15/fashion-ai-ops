from __future__ import annotations

import csv
import io
import random
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.bi_analyst_agent import run_bi_analyst_agent
from app.db.database import get_db
from app.db.models import Product, ProductVariant, Staff, SystemConfig
from app.services.analytics_service import get_monthly_pnl_dashboard, upsert_daily_ad_spend
from app.services.audit_service import log_audit
from app.services.auth_service import get_current_user, require_roles
from app.services.excel_sync_service import export_monthly_pnl_xlsx, import_ad_spend_csv
from app.services.order_service import create_order_and_optionally_push_ghtk
from app.services.payroll_service import (
    get_payroll_and_qa_dashboard,
    log_staff_shift,
    submit_admin_qa_audit,
    submit_ai_qa_review,
)

router = APIRouter(tags=["Analytics, BI Chatbot, Payroll & Settings"])


class AdSpendRequest(BaseModel):
    spend_date: date
    ads_cost_vnd: int
    product_id: int | None = None
    note: str = ""


class BIChatRequest(BaseModel):
    question: str
    month: str = "2023-05"


class ShiftToggleRequest(BaseModel):
    staff_id: int | None = None
    work_date: date
    slot_label: str
    hours: float = 1.0
    day_type: str = "normal"
    note: str = ""


class QAReviewRequest(BaseModel):
    message_id: int
    reviewer_staff_id: int | None = None
    verdict: str  # accurate | minor_edit | critical_error
    error_category: str = "none"
    corrected_reply: str | None = None
    add_to_kb: bool = False
    notes: str = ""


class QAAuditRequest(BaseModel):
    review_id: int
    audit_status: str  # passed | missed_error
    audit_note: str = ""


class SettingsUpdateRequest(BaseModel):
    default_hourly_rate: int | None = None
    weekend_multiplier: float | None = None
    holiday_tet_multiplier: float | None = None
    qa_review_bonus: int | None = None
    critical_bug_bonus: int | None = None
    audit_penalty_amount: int | None = None
    manual_order_commission: int | None = None
    estimated_return_rate: float | None = None
    default_ship_fee: int | None = None
    auto_hide_phone_comment: bool | None = None
    auto_inbox_comment: bool | None = None
    debounce_seconds: int | None = None
    default_ai_mode: str | None = None
    hybrid_unlock_accuracy: float | None = None
    llm_provider: str | None = None
    llm_model: str | None = None
    google_sheet_sync_folder_id: str | None = None
    daily_openai_budget_usd: float | None = None
    default_marketplace_safety_stock: int | None = None
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None
    telegram_daily_report_hour: int | None = None
    demo_mode: bool | None = None


@router.get("/api/analytics/monthly")
async def api_monthly_analytics(
    month: str | None = None,
    return_rate_override: float | None = None,
    sales_channel_id: int | None = None,
    platform: str | None = None,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin")),
) -> dict[str, Any]:
    """Bảo mật RBAC: chỉ Chủ shop (Admin) mới được xem tổng hợp Doanh thu, Giá vốn & Lợi nhuận ròng đa kênh."""
    return await get_monthly_pnl_dashboard(
        db,
        month=month,
        return_rate_override=return_rate_override,
        sales_channel_id=sales_channel_id,
        platform=platform,
    )


@router.post("/api/analytics/ad-spend")
async def api_upsert_ad_spend(
    body: AdSpendRequest,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin")),
) -> dict[str, Any]:
    res = await upsert_daily_ad_spend(db, body.spend_date, body.ads_cost_vnd, body.product_id, body.note)
    await log_audit(db, action="ad_spend_update", entity_type="daily_ad_spend", entity_id=str(body.spend_date), details={"ads_cost_vnd": body.ads_cost_vnd}, actor=user)
    await db.commit()
    return res


@router.post("/api/analytics/ad-spend-csv")
async def api_import_ad_spend_csv(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin")),
) -> dict[str, Any]:
    raw = (await file.read()).decode("utf-8", errors="ignore")
    res = await import_ad_spend_csv(db, raw)
    await db.commit()
    return res


@router.get("/api/excel/monthly-pnl-export")
async def api_export_monthly_pnl_xlsx(
    month: str = "2023-05",
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin")),
):
    data = await export_monthly_pnl_xlsx(db, month=month)
    fname = f"TONG_HOP_THANG_{month}.xlsx"
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.post("/api/analytics/demo-live-event")
async def api_demo_live_event(
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin")),
) -> dict[str, Any]:
    prods = (await db.execute(select(Product).limit(12))).scalars().all()
    if not prods:
        raise HTTPException(status_code=400, detail="Chưa có sản phẩm trong kho")
    prod = random.choice(prods)
    var = (
        await db.execute(select(ProductVariant).where(ProductVariant.product_id == prod.id, ProductVariant.current_stock > 1))
    ).scalars().first()
    color = var.color if var else "Đen"
    size = var.size if var else "31"
    qty = random.choice([1, 2, 2])
    prov = random.choice(["Hà Nội", "Hồ Chí Minh", "Đà Nẵng", "Hải Phòng", "Đồng Nai", "Bình Dương"])
    res = await create_order_and_optionally_push_ghtk(
        db,
        recipient_name=f"Khách Live #{random.randint(100,999)}",
        recipient_phone=f"098{random.randint(1000000,9999999)}",
        recipient_address=f"Đơn mô phỏng Real-time, {prov}",
        province=prov,
        items=[{"product_id": prod.id, "color": color, "size": size, "qty": qty}],
        source="ai_bot",
        staff_code_raw="AI",
        push_ghtk_now=True,
    )
    await db.commit()
    return res


@router.post("/api/chatbots/bi-analyst")
async def api_bi_chatbot(
    body: BIChatRequest,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin")),
) -> dict[str, Any]:
    return await run_bi_analyst_agent(db, question=body.question, month=body.month)


@router.get("/api/payroll/dashboard")
async def api_payroll_dashboard(
    month: str | None = None,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(get_current_user),
) -> dict[str, Any]:
    """Admin xem toàn bộ nhân sự + hàng đợi Audit QA; nhân viên khác CHỈ xem bảng công & lương cá nhân."""
    is_admin = user.role == "admin"
    return await get_payroll_and_qa_dashboard(
        db,
        month=month,
        staff_filter_id=None if is_admin else user.id,
        include_audit_queue=is_admin,
    )


@router.post("/api/payroll/shifts/toggle")
async def api_toggle_shift(
    body: ShiftToggleRequest,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(get_current_user),
) -> dict[str, Any]:
    target_staff_id = body.staff_id if (user.role == "admin" and body.staff_id) else user.id
    res = await log_staff_shift(
        db,
        staff_id=target_staff_id,
        work_date=body.work_date,
        slot_label=body.slot_label,
        hours=body.hours,
        day_type=body.day_type,
        note=body.note,
    )
    await db.commit()
    return res


@router.post("/api/payroll/qa-review")
async def api_submit_qa_review(
    body: QAReviewRequest,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin", "qa_reviewer", "sale")),
) -> dict[str, Any]:
    try:
        reviewer_id = body.reviewer_staff_id if (user.role == "admin" and body.reviewer_staff_id) else user.id
        res = await submit_ai_qa_review(
            db,
            message_id=body.message_id,
            reviewer_staff_id=reviewer_id,
            verdict=body.verdict,
            error_category=body.error_category,
            corrected_reply=body.corrected_reply,
            add_to_kb=body.add_to_kb,
            notes=body.notes,
        )
        await db.commit()
        return res
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/api/payroll/qa-audit")
async def api_submit_qa_audit(
    body: QAAuditRequest,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin")),
) -> dict[str, Any]:
    """Admin kiểm tra chéo mẫu QA ngẫu nhiên: đạt hoặc bỏ sót lỗi (trừ thưởng tự động)."""
    try:
        res = await submit_admin_qa_audit(
            db,
            review_id=body.review_id,
            admin_staff_id=user.id,
            audit_status=body.audit_status,
            audit_note=body.audit_note,
        )
        await log_audit(db, action="qa_audit", entity_type="ai_qa_review", entity_id=body.review_id, details={"audit_status": body.audit_status, "note": body.audit_note}, actor=user)
        await db.commit()
        return res
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/api/payroll/export-csv")
async def api_export_payroll_csv(
    month: str | None = None,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin")),
):
    data = await get_payroll_and_qa_dashboard(db, month=month)
    buf = io.StringIO()
    buf.write("\ufeff")
    writer = csv.writer(buf)
    writer.writerow(
        [
            "Mã NV",
            "Họ tên",
            "Vai trò",
            "Đơn giá giờ",
            "Giờ thường",
            "Giờ cuối tuần",
            "Giờ Lễ/Tết",
            "Lương giờ (VNĐ)",
            "Lượt QA AI",
            "Lỗi AI chặn được",
            "Thưởng QA (VNĐ)",
            "Số lần Audit bỏ sót",
            "Trừ thưởng Audit (VNĐ)",
            "Đơn chốt tay",
            "Hoa hồng (VNĐ)",
            "TỔNG LƯƠNG (VNĐ)",
        ]
    )
    for r in data["payroll_rows"]:
        writer.writerow(
            [
                r["staff_code"],
                r["full_name"],
                r["role"],
                r["hourly_rate"],
                r["normal_hours"],
                r["weekend_hours"],
                r["holiday_tet_hours"],
                r["base_pay"],
                r["qa_review_count"],
                r["critical_bugs_caught"],
                r["qa_bonus"],
                r["audit_missed_count"],
                r["audit_penalty"],
                r["manual_orders_count"],
                r["manual_commission"],
                r["total_salary"],
            ]
        )
    buf.seek(0)
    filename = f"bang_luong_qa_{data['selected_month']}.csv"
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/api/settings")
async def api_get_settings(
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin")),
) -> dict[str, Any]:
    cfg = (await db.execute(select(SystemConfig))).scalar_one_or_none()
    if not cfg:
        cfg = SystemConfig()
        db.add(cfg)
        await db.commit()
    return {
        "default_hourly_rate": cfg.default_hourly_rate,
        "weekend_multiplier": cfg.weekend_multiplier,
        "holiday_tet_multiplier": cfg.holiday_tet_multiplier,
        "qa_review_bonus": cfg.qa_review_bonus,
        "critical_bug_bonus": cfg.critical_bug_bonus,
        "audit_penalty_amount": cfg.audit_penalty_amount,
        "manual_order_commission": cfg.manual_order_commission,
        "estimated_return_rate": cfg.estimated_return_rate,
        "default_ship_fee": cfg.default_ship_fee,
        "auto_hide_phone_comment": cfg.auto_hide_phone_comment,
        "auto_inbox_comment": cfg.auto_inbox_comment,
        "debounce_seconds": cfg.debounce_seconds,
        "default_ai_mode": cfg.default_ai_mode,
        "hybrid_unlock_accuracy": cfg.hybrid_unlock_accuracy,
        "llm_provider": cfg.llm_provider,
        "llm_model": cfg.llm_model,
        "google_sheet_sync_folder_id": cfg.google_sheet_sync_folder_id,
        "daily_openai_budget_usd": cfg.daily_openai_budget_usd,
        "default_marketplace_safety_stock": cfg.default_marketplace_safety_stock,
        "telegram_bot_token": ("***" + cfg.telegram_bot_token[-4:]) if cfg.telegram_bot_token else "",
        "telegram_chat_id": cfg.telegram_chat_id,
        "telegram_daily_report_hour": cfg.telegram_daily_report_hour,
        "demo_mode": cfg.demo_mode,
    }


@router.patch("/api/settings")
async def api_update_settings(
    body: SettingsUpdateRequest,
    db: AsyncSession = Depends(get_db),
    user: Staff = Depends(require_roles("admin")),
) -> dict[str, Any]:
    cfg = (await db.execute(select(SystemConfig))).scalar_one_or_none()
    if not cfg:
        cfg = SystemConfig()
        db.add(cfg)
    updates = body.model_dump(exclude_none=True)
    # Ignore masked placeholder token if UI sends "***xxxx"
    if "telegram_bot_token" in updates and str(updates["telegram_bot_token"]).startswith("***"):
        updates.pop("telegram_bot_token")
    for k, v in updates.items():
        setattr(cfg, k, v)
    safe_details = {k: ("***" if "token" in k else v) for k, v in updates.items()}
    await log_audit(db, action="settings_update", entity_type="system_config", entity_id="1", details=safe_details, actor=user)
    await db.commit()
    return await api_get_settings(db, user)

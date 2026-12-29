from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.database import get_db
from app.db.models import Staff
from app.services.auth_service import (
    ROLE_PERMISSIONS,
    create_access_token,
    get_current_user,
    get_role_group,
    verify_password,
)

router = APIRouter(tags=["Authentication & RBAC"])


class LoginRequest(BaseModel):
    staff_code: str
    password: str


@router.post("/api/auth/login")
async def login(body: LoginRequest, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    code = body.staff_code.strip().lower()
    staff = (
        await db.execute(select(Staff).where(Staff.staff_code == code, Staff.is_active.is_(True)))
    ).scalar_one_or_none()
    if not staff or not verify_password(body.password, staff.password_hash):
        raise HTTPException(status_code=401, detail="Sai tài khoản hoặc mật khẩu")

    token = create_access_token(staff)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": staff.id,
            "staff_code": staff.staff_code,
            "full_name": staff.full_name,
            "role": staff.role,
            "role_group": get_role_group(staff.role),
            "permissions": sorted(ROLE_PERMISSIONS.get(staff.role, set())),
        },
    }


@router.get("/api/auth/me")
async def get_me(user: Staff = Depends(get_current_user)) -> dict[str, Any]:
    return {
        "id": user.id,
        "staff_code": user.staff_code,
        "full_name": user.full_name,
        "role": user.role,
        "role_group": get_role_group(user.role),
        "permissions": sorted(ROLE_PERMISSIONS.get(user.role, set())),
    }


@router.get("/api/auth/demo-accounts")
async def list_demo_accounts() -> list[dict[str, str]]:
    """Tiện lợi đăng nhập nhanh trên môi trường Pilot/Demo để test 3 nhóm quyền."""
    return [
        {
            "staff_code": "admin",
            "password_hint": "admin123",
            "role_label": "Chủ shop (Admin)",
            "scope": "Toàn quyền: Giá vốn, P&L, BI Bot #3, Admin Audit QA, Bảng lương & Cấu hình",
        },
        {
            "staff_code": "gia",
            "password_hint": "qa123",
            "role_label": "Nhân viên QA / Sale",
            "scope": "Livechat Pancake, Rà soát QA AI, Tạo đơn, Chấm công & Lương cá nhân (ẩn giá vốn/P&L)",
        },
        {
            "staff_code": "hang",
            "password_hint": "kho123",
            "role_label": "Nhân viên Kho vận",
            "scope": "Tồn kho, Sổ kho, Toa xưởng, GHTK & Chatbot #2 (ẩn giá vốn & P&L tổng)",
        },
    ]

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from fastapi import Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.database import get_db
from app.db.models import Staff


ROLE_PERMISSIONS: dict[str, set[str]] = {
    "admin": {
        "inbox",
        "qa_review",
        "qa_audit",
        "orders",
        "inventory",
        "cost_price",
        "analytics",
        "bi_chatbot",
        "payroll_all",
        "payroll_self",
        "settings",
        "excel_sync",
    },
    "qa_reviewer": {
        "inbox",
        "qa_review",
        "orders",
        "inventory_read",
        "payroll_self",
    },
    "sale": {
        "inbox",
        "qa_review",
        "orders",
        "inventory_read",
        "payroll_self",
    },
    "warehouse": {
        "inventory",
        "inventory_read",
        "orders",
        "ghtk",
        "logistics_chatbot",
        "payroll_self",
        "excel_sync",
    },
}


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1)
    return f"scrypt${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    if not stored_hash:
        return False
    if stored_hash.startswith("scrypt$"):
        parts = stored_hash.split("$")
        if len(parts) != 3:
            return False
        _, salt, expected_hex = parts
        dk = hashlib.scrypt(password.encode("utf-8"), salt=salt.encode("utf-8"), n=16384, r=8, p=1)
        return hmac.compare_digest(dk.hex(), expected_hex)
    return hmac.compare_digest(password, stored_hash)


def create_access_token(staff: Staff) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(staff.id),
        "staff_code": staff.staff_code,
        "full_name": staff.full_name,
        "role": staff.role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=settings.jwt_expire_hours)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_access_token(token: str) -> dict[str, Any]:
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="Phiên đăng nhập không hợp lệ hoặc đã hết hạn") from exc


def get_role_group(role: str) -> str:
    if role == "admin":
        return "admin"
    if role == "warehouse":
        return "warehouse"
    return "qa_sale"


async def get_current_user(request: Request, db: AsyncSession = Depends(get_db)) -> Staff:
    auth_header = request.headers.get("Authorization", "")
    token = ""
    if auth_header.startswith("Bearer "):
        token = auth_header.split(" ", 1)[1].strip()
    elif request.query_params.get("token"):
        token = request.query_params["token"].strip()

    if not token:
        raise HTTPException(status_code=401, detail="Vui lòng đăng nhập để truy cập hệ thống")

    payload = decode_access_token(token)
    staff_id = int(payload["sub"])
    staff = (await db.execute(select(Staff).where(Staff.id == staff_id, Staff.is_active.is_(True)))).scalar_one_or_none()
    if not staff:
        raise HTTPException(status_code=401, detail="Tài khoản không tồn tại hoặc đã bị khóa")
    return staff


def require_roles(*allowed_roles: str):
    async def _dep(user: Staff = Depends(get_current_user)) -> Staff:
        if user.role not in allowed_roles:
            raise HTTPException(
                status_code=403,
                detail=f"Tài khoản vai trò '{user.role}' không có quyền thực hiện thao tác này.",
            )
        return user

    return _dep


def can_view_cost_and_profit(user: Staff) -> bool:
    return user.role == "admin"

from __future__ import annotations

from typing import Any
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Staff, SystemAuditLog


async def log_audit(
    session: AsyncSession,
    action: str,
    entity_type: str = "",
    entity_id: str | int = "",
    details: dict[str, Any] | None = None,
    actor: Staff | None = None,
    actor_code: str = "system",
) -> SystemAuditLog:
    entry = SystemAuditLog(
        actor_staff_id=actor.id if actor else None,
        actor_code=actor.staff_code if actor else actor_code,
        action=action,
        entity_type=entity_type,
        entity_id=str(entity_id),
        details_json=details or {},
    )
    session.add(entry)
    await session.flush()
    return entry


async def list_audit_logs(
    session: AsyncSession,
    action: str | None = None,
    limit: int = 80,
) -> list[dict[str, Any]]:
    stmt = select(SystemAuditLog).order_by(desc(SystemAuditLog.id)).limit(limit)
    if action and action != "all":
        stmt = stmt.where(SystemAuditLog.action == action)
    rows = (await session.execute(stmt)).scalars().all()
    return [
        {
            "id": r.id,
            "actor_code": r.actor_code,
            "action": r.action,
            "entity_type": r.entity_type,
            "entity_id": r.entity_id,
            "details": r.details_json,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]

# routers/notifications.py
"""In-app notifications endpoints (database-backed, no FCM)."""

import json
from fastapi import APIRouter, Depends, HTTPException

from database import get_db, db_fetch, db_fetchval, db_fetchrow, db_execute
from services.auth_service import verify_token

router = APIRouter(prefix="/notifications", tags=["Notifications"])


@router.get("")
async def list_notifications(
    unread_only: bool = False,
    limit: int = 50,
    user_id: str = Depends(verify_token),
):
    async with get_db() as conn:
        if unread_only:
            rows = await db_fetch(
                conn,
                """SELECT * FROM notifications
                   WHERE user_id = $1 AND is_read = 0
                   ORDER BY created_at DESC LIMIT $2""",
                user_id,
                limit,
            )
        else:
            rows = await db_fetch(
                conn,
                """SELECT * FROM notifications
                   WHERE user_id = $1
                   ORDER BY created_at DESC LIMIT $2""",
                user_id,
                limit,
            )

        for r in rows:
            r["is_read"] = bool(r.get("is_read"))
            if isinstance(r.get("data"), str):
                try:
                    r["data"] = json.loads(r["data"])
                except Exception:
                    r["data"] = {}
            if hasattr(r.get("created_at"), "isoformat"):
                r["created_at"] = r["created_at"].isoformat()

        unread_count = await db_fetchval(
            conn,
            "SELECT COUNT(*) FROM notifications WHERE user_id = $1 AND is_read = 0",
            user_id,
            default=0,
        )

    return {"success": True, "notifications": rows, "unread_count": int(unread_count)}


@router.get("/unread-count")
async def get_unread_count(user_id: str = Depends(verify_token)):
    async with get_db() as conn:
        count = await db_fetchval(
            conn,
            "SELECT COUNT(*) FROM notifications WHERE user_id = $1 AND is_read = 0",
            user_id,
            default=0,
        )
    return {"success": True, "unread_count": int(count)}


@router.patch("/{notification_id}/read")
async def mark_notification_read(notification_id: str, user_id: str = Depends(verify_token)):
    async with get_db() as conn:
        existing = await db_fetchrow(
            conn,
            "SELECT id FROM notifications WHERE id = $1 AND user_id = $2",
            notification_id,
            user_id,
        )
        if not existing:
            raise HTTPException(status_code=404, detail="Notification not found")
        await db_execute(
            conn,
            "UPDATE notifications SET is_read = 1 WHERE id = $1 AND user_id = $2",
            notification_id,
            user_id,
        )
    return {"success": True, "message": "Notification marked as read"}


@router.patch("/read-all")
async def mark_all_notifications_read(user_id: str = Depends(verify_token)):
    async with get_db() as conn:
        await db_execute(
            conn,
            "UPDATE notifications SET is_read = 1 WHERE user_id = $1 AND is_read = 0",
            user_id,
        )
    return {"success": True, "message": "All notifications marked as read"}

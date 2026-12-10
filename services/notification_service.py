# services/notification_service.py
"""Database-backed in-app notification service (no FCM)."""

import json
import uuid
from typing import Any, Dict, Optional

from database import db_execute, db_fetch


async def create_notification(
    conn: Any,
    user_id: str,
    title: str,
    message: str,
    notif_type: str = "info",
    data: Optional[Dict[str, Any]] = None,
) -> str:
    notif_id = str(uuid.uuid4())
    await db_execute(
        conn,
        """INSERT INTO notifications (id, user_id, title, message, type, is_read, data)
           VALUES ($1, $2, $3, $4, $5, 0, $6)""",
        notif_id,
        user_id,
        title,
        message,
        notif_type,
        json.dumps(data or {}),
    )
    return notif_id


async def notify_admins(
    conn: Any,
    title: str,
    message: str,
    notif_type: str = "admin_alert",
    data: Optional[Dict[str, Any]] = None,
) -> None:
    admins = await db_fetch(conn, "SELECT id FROM users WHERE role = 'admin'")
    for admin in admins:
        await create_notification(conn, admin["id"], title, message, notif_type, data)

from typing import Dict, Any
from fastapi import APIRouter, Depends, HTTPException
from app.auth import require_user
from app.database import get_db_connection

router = APIRouter(prefix="/api/notifications", tags=["Notifications"])


@router.get("/my")
def get_my_notifications(current_user: Dict[str, Any] = Depends(require_user)):
    """Return in-app notifications for the authenticated user."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT * FROM notifications
        WHERE user_id = ?
        ORDER BY created_at DESC
        LIMIT 50
        """,
        (current_user["id"],),
    )
    rows = []
    for r in cursor.fetchall():
        d = dict(r)
        d["is_read"] = bool(d.get("is_read"))
        rows.append(d)
    conn.close()
    return {"notifications": rows}


@router.post("/{notification_id}/read")
def mark_notification_read(notification_id: str, current_user: Dict[str, Any] = Depends(require_user)):
    """Mark a notification owned by the user as read."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, user_id FROM notifications WHERE id = ?",
        (notification_id,),
    )
    row = cursor.fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Notification not found.")
    if row["user_id"] != current_user["id"]:
        conn.close()
        raise HTTPException(status_code=403, detail="Access denied.")
    cursor.execute("UPDATE notifications SET is_read = TRUE WHERE id = ?", (notification_id,))
    conn.commit()
    conn.close()
    return {"status": "success"}

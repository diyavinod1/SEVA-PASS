from typing import Dict, Any, Optional
from fastapi import APIRouter, Depends, Query
from app.database import get_db_connection
from app.auth import require_admin

router = APIRouter(prefix="/api/audit", tags=["Audit Logs"])


@router.get("", include_in_schema=False)
@router.get("/")
def get_audit_logs(
    event_type: Optional[str] = None,
    outcome: Optional[str] = None,
    limit: int = Query(50, le=200),
    current_user: Dict[str, Any] = Depends(require_admin),
):
    """Returns platform immutable audit trail (Central Admin only)."""
    conn = get_db_connection()
    cursor = conn.cursor()

    query = """
        SELECT al.*
        FROM audit_logs al
        WHERE 1=1
    """
    params = []

    if event_type:
        query += " AND al.event_type = ?"
        params.append(event_type.upper())

    if outcome:
        query += " AND al.outcome = ?"
        params.append(outcome.upper())

    query += " ORDER BY al.created_at DESC LIMIT ?"
    params.append(limit)

    cursor.execute(query, params)
    logs = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return {"audit_logs": logs}

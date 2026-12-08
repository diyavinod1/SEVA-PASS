from datetime import datetime, timezone
from typing import Dict, Any
from fastapi import APIRouter, Depends
from app.database import get_db_connection
from app.auth import require_admin
from app.crypto import signer
from app.config import settings

router = APIRouter(prefix="/api/stats", tags=["Statistics & Analytics"])


@router.get("/admin-overview")
def get_admin_overview_stats(current_user: Dict[str, Any] = Depends(require_admin)):
    """
    Computes real, database-derived statistics for the Central Administrator dashboard.
    Never hardcodes metrics.
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    now_iso = datetime.now(timezone.utc).isoformat()

    cursor.execute("SELECT COUNT(*) as c FROM profiles WHERE role = 'USER' AND is_active = TRUE")
    total_users = cursor.fetchone()["c"]

    cursor.execute("SELECT COUNT(*) as c FROM exemption_categories")
    total_categories = cursor.fetchone()["c"]

    cursor.execute("SELECT COUNT(*) as c FROM exemption_categories WHERE is_active = TRUE AND authority_verified = TRUE")
    active_categories = cursor.fetchone()["c"]

    cursor.execute("SELECT COUNT(*) as c FROM exemption_applications WHERE status != 'DRAFT'")
    total_applications = cursor.fetchone()["c"]

    cursor.execute("SELECT COUNT(*) as c FROM exemption_applications WHERE status IN ('SUBMITTED', 'UNDER_REVIEW', 'RESUBMITTED')")
    pending_applications = cursor.fetchone()["c"]

    cursor.execute("SELECT COUNT(*) as c FROM exemption_applications WHERE status = 'NEEDS_INFORMATION'")
    needs_info_applications = cursor.fetchone()["c"]

    cursor.execute("SELECT COUNT(*) as c FROM exemption_applications WHERE status = 'APPROVED'")
    approved_applications = cursor.fetchone()["c"]

    cursor.execute("SELECT COUNT(*) as c FROM exemption_applications WHERE status = 'REJECTED'")
    rejected_applications = cursor.fetchone()["c"]

    cursor.execute("SELECT COUNT(*) as c FROM long_term_credentials")
    total_credentials = cursor.fetchone()["c"]

    cursor.execute("SELECT COUNT(*) as c FROM long_term_credentials WHERE status = 'active' AND (is_non_expiring = TRUE OR valid_until >= ?)", (now_iso,))
    active_credentials = cursor.fetchone()["c"]

    cursor.execute("SELECT COUNT(*) as c FROM long_term_credentials WHERE status = 'revoked'")
    revoked_credentials = cursor.fetchone()["c"]

    cursor.execute("SELECT COUNT(*) as c FROM application_review_flags WHERE is_resolved = FALSE")
    unresolved_flags = cursor.fetchone()["c"]

    cursor.execute("SELECT COUNT(*) as c FROM verification_logs")
    total_verifications = cursor.fetchone()["c"]

    cursor.execute("SELECT COUNT(*) as c FROM verification_logs WHERE verification_result = 'VALID'")
    successful_verifications = cursor.fetchone()["c"]

    cursor.execute("SELECT COUNT(*) as c FROM verification_logs WHERE verification_result != 'VALID'")
    failed_verifications = cursor.fetchone()["c"]

    cursor.execute(
        """
        SELECT verification_result, COUNT(*) as count
        FROM verification_logs
        GROUP BY verification_result
        ORDER BY count DESC
        """
    )
    verification_breakdown = [dict(r) for r in cursor.fetchall()]

    cursor.execute(
        """
        SELECT ea.id, ea.application_number, ea.applicant_full_name, ea.status,
               ea.manual_assessment_required, ea.created_at, ec.name AS category_name
        FROM exemption_applications ea
        JOIN exemption_categories ec ON ea.category_id = ec.id
        WHERE ea.status != 'DRAFT'
        ORDER BY ea.created_at DESC
        LIMIT 8
        """
    )
    recent_applications = [dict(r) for r in cursor.fetchall()]

    conn.close()

    return {
        "metrics": {
            "total_users": total_users,
            "total_categories": total_categories,
            "active_categories": active_categories,
            "total_applications": total_applications,
            "pending_applications": pending_applications,
            "needs_info_applications": needs_info_applications,
            "approved_applications": approved_applications,
            "rejected_applications": rejected_applications,
            "total_credentials": total_credentials,
            "active_credentials": active_credentials,
            "revoked_credentials": revoked_credentials,
            "unresolved_flags": unresolved_flags,
            "total_verifications": total_verifications,
            "successful_verifications": successful_verifications,
            "failed_verifications": failed_verifications,
        },
        "verification_breakdown": verification_breakdown,
        "recent_applications": recent_applications,
        "security_info": {
            "key_id": signer.key_id,
            "algorithm": "Ed25519 (RFC 8032)",
            "environment": settings.ENVIRONMENT,
        },
    }

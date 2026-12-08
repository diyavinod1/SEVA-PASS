import uuid
from datetime import datetime, timezone
from typing import Dict, Any, List

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.auth import require_admin, require_user
from app.crypto import signer
from app.database import get_db_connection, log_audit
from app.models import CredentialRevocationRequest

router = APIRouter(prefix="/api/credentials", tags=["Long-Term Exemption Credentials"])


def _enrich_credential(row: Dict[str, Any]) -> Dict[str, Any]:
    d = dict(row)
    d["qr_data_url"] = signer.generate_qr_data_url(d["qr_payload_encoded"])
    if hasattr(d.get("valid_from"), "isoformat"):
        d["valid_from"] = d["valid_from"].isoformat()
    if hasattr(d.get("valid_until"), "isoformat"):
        d["valid_until"] = d["valid_until"].isoformat()
    if hasattr(d.get("issued_at"), "isoformat"):
        d["issued_at"] = d["issued_at"].isoformat()
    if hasattr(d.get("revoked_at"), "isoformat"):
        d["revoked_at"] = d["revoked_at"].isoformat()
    return d


@router.get("/my")
def get_my_credentials(current_user: Dict[str, Any] = Depends(require_user)):
    """
    Returns all Long-Term Exemption Credentials issued to the logged-in applicant.
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT ltc.*, ec.name AS category_name, ec.code AS category_code, ec.rule_reference,
               cr.revocation_reason, cr.revocation_category, cr.revoked_at
        FROM long_term_credentials ltc
        JOIN exemption_categories ec ON ltc.category_id = ec.id
        LEFT JOIN credential_revocations cr ON ltc.id = cr.credential_id
        WHERE ltc.applicant_id = ?
        ORDER BY ltc.issued_at DESC
    """, (current_user["id"],))
    creds = [_enrich_credential(r) for r in cursor.fetchall()]
    conn.close()
    return {"credentials": creds}


@router.get("", include_in_schema=False)
@router.get("/")
def list_credentials(current_user: Dict[str, Any] = Depends(require_admin)):
    """Central Admin lists all issued long-term credentials."""
    conn = get_db_connection()
    cursor = conn.cursor()
    query = """
        SELECT ltc.*, ec.name AS category_name, ec.code AS category_code, ec.rule_reference,
               p.full_name AS applicant_name, p.username AS applicant_username,
               cr.revocation_reason, cr.revocation_category, cr.revoked_at
        FROM long_term_credentials ltc
        JOIN exemption_categories ec ON ltc.category_id = ec.id
        JOIN profiles p ON ltc.applicant_id = p.id
        LEFT JOIN credential_revocations cr ON ltc.id = cr.credential_id
        ORDER BY ltc.issued_at DESC
    """
    cursor.execute(query)
    creds = [_enrich_credential(r) for r in cursor.fetchall()]
    conn.close()
    return {"credentials": creds}


@router.post("/revoke")
def revoke_credential(
    req: CredentialRevocationRequest,
    current_user: Dict[str, Any] = Depends(require_admin),
    request: Request = None,
):
    """Revokes an active Long-Term Exemption Credential (Central Admin only)."""
    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        cursor.execute(
            "SELECT ltc.* FROM long_term_credentials ltc WHERE ltc.id = ?",
            (req.credential_id,),
        )
        cred = cursor.fetchone()
        if not cred:
            raise HTTPException(status_code=404, detail="Credential not found.")

        cred_dict = dict(cred)

        if cred_dict["status"] == "revoked":
            raise HTTPException(status_code=400, detail="Credential is already revoked.")

        now_iso = datetime.now(timezone.utc).isoformat()
        rev_id = str(uuid.uuid4())

        cursor.execute("UPDATE long_term_credentials SET status = 'revoked' WHERE id = ?", (req.credential_id,))
        cursor.execute("""
            INSERT INTO credential_revocations
            (id, credential_id, revoked_by, revocation_reason, revocation_category, revoked_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            rev_id,
            req.credential_id,
            current_user["id"],
            req.reason.strip(),
            req.category or "Administrative Cancellation",
            now_iso,
        ))
        conn.commit()
    except HTTPException:
        conn.rollback()
        raise
    except Exception as exc:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Revocation failed: {str(exc)}")
    finally:
        conn.close()

    log_audit(
        event_type="LONG_TERM_CREDENTIAL_REVOKED",
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        department_id=cred_dict.get("issuing_department_id"),
        entity_type="LONG_TERM_CREDENTIAL",
        entity_id=req.credential_id,
        outcome="SUCCESS",
        details={"credential_code": cred_dict["credential_code"], "reason": req.reason.strip()},
        ip_address=request.client.host if request and request.client else "127.0.0.1",
    )

    return {"status": "success", "message": f"Credential {cred_dict['credential_code']} revoked."}

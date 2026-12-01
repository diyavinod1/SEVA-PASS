import json
import uuid
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Request

from app.database import get_db_connection, log_audit
from app.auth import get_current_user, require_admin
from app.models import ExemptionCategoryCreate, ExemptionCategoryUpdate

router = APIRouter(prefix="/api/exemption-categories", tags=["Exemption Categories"])


def _parse_docs_json(raw: Any) -> List[Dict[str, Any]]:
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return []
    return []


def _format_category_row(row: Dict[str, Any]) -> Dict[str, Any]:
    d = dict(row)
    d["required_documents"] = _parse_docs_json(d.pop("required_documents_json", "[]"))
    d["is_active"] = bool(d.get("is_active"))
    d["authority_verified"] = bool(d.get("authority_verified"))
    return d


@router.get("/active")
def list_active_categories():
    """
    Lists active, authority-verified exemption categories available for application.
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT ec.*, d.name AS authorized_department_name, d.code AS authorized_department_code,
               p.full_name AS authorized_reviewer_name
        FROM exemption_categories ec
        LEFT JOIN departments d ON ec.authorized_department_id = d.id
        LEFT JOIN profiles p ON ec.authorized_reviewer_id = p.id
        WHERE ec.is_active = TRUE AND ec.authority_verified = TRUE
        ORDER BY ec.name ASC
    """)
    rows = [_format_category_row(r) for r in cursor.fetchall()]
    conn.close()
    return {"categories": rows}


@router.get("", include_in_schema=False)
@router.get("/")
def list_all_categories(current_user: Dict[str, Any] = Depends(get_current_user)):
    """
    Central Admin sees all categories (active & inactive).
    Department Heads see categories assigned to their department or themselves.
    """
    role = current_user.get("role", "").upper()
    if role not in ("CENTRAL_ADMIN", "ADMIN", "DEPARTMENT_HEAD"):
        raise HTTPException(status_code=403, detail="Unauthorized to manage or view category configurations.")

    conn = get_db_connection()
    cursor = conn.cursor()
    if role in ("CENTRAL_ADMIN", "ADMIN"):
        cursor.execute("""
            SELECT ec.*, d.name AS authorized_department_name, d.code AS authorized_department_code,
                   p.full_name AS authorized_reviewer_name
            FROM exemption_categories ec
            LEFT JOIN departments d ON ec.authorized_department_id = d.id
            LEFT JOIN profiles p ON ec.authorized_reviewer_id = p.id
            ORDER BY ec.created_at DESC
        """)
    else:
        cursor.execute("""
            SELECT ec.*, d.name AS authorized_department_name, d.code AS authorized_department_code,
                   p.full_name AS authorized_reviewer_name
            FROM exemption_categories ec
            LEFT JOIN departments d ON ec.authorized_department_id = d.id
            LEFT JOIN profiles p ON ec.authorized_reviewer_id = p.id
            WHERE ec.authorized_department_id = ? OR ec.authorized_reviewer_id = ?
            ORDER BY ec.created_at DESC
        """, (current_user.get("assigned_department_id"), current_user["id"]))

    rows = [_format_category_row(r) for r in cursor.fetchall()]
    conn.close()
    return {"categories": rows}


@router.post("", include_in_schema=False)
@router.post("/")
def create_exemption_category(
    req: ExemptionCategoryCreate,
    current_user: Dict[str, Any] = Depends(require_admin),
    request: Request = None,
):
    """
    Central Admin creates a configurable exemption category.
    Cannot be activated unless authority_verified is True AND an authorised
    reviewing department or reviewer is assigned.
    """
    code = req.code.strip().upper()
    if req.is_active:
        if not req.authority_verified:
            raise HTTPException(
                status_code=400,
                detail="Category cannot be activated until authority verification is confirmed."
            )
        if not req.authorized_department_id and not req.authorized_reviewer_id:
            raise HTTPException(
                status_code=400,
                detail="Category cannot be activated without an authorised reviewing department or reviewer."
            )

    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        cursor.execute("SELECT id FROM exemption_categories WHERE UPPER(code) = ?", (code,))
        if cursor.fetchone():
            raise HTTPException(status_code=400, detail=f"Category code '{code}' already exists.")

        if req.authorized_department_id:
            cursor.execute("SELECT id FROM departments WHERE id = ? AND is_active = TRUE", (req.authorized_department_id,))
            if not cursor.fetchone():
                raise HTTPException(status_code=400, detail="Specified authorised department does not exist or is inactive.")

        if req.authorized_reviewer_id:
            cursor.execute("SELECT id FROM profiles WHERE id = ? AND is_active = TRUE", (req.authorized_reviewer_id,))
            if not cursor.fetchone():
                raise HTTPException(status_code=400, detail="Specified authorised reviewer profile does not exist or is inactive.")

        cat_id = f"cat-{uuid.uuid4().hex[:8]}"
        now_iso = datetime.now(timezone.utc).isoformat()
        docs_json = json.dumps([d.model_dump() for d in req.required_documents], ensure_ascii=False)

        cursor.execute("""
            INSERT INTO exemption_categories
            (id, code, name, description, eligibility_requirements, required_documents_json,
             validity_policy_type, validity_days, rule_reference, applicant_instructions,
             authorized_department_id, authorized_reviewer_id, authority_verified, is_active,
             created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            cat_id,
            code,
            req.name.strip(),
            req.description.strip(),
            req.eligibility_requirements.strip(),
            docs_json,
            req.validity_policy_type.strip().upper(),
            req.validity_days or 365,
            req.rule_reference.strip(),
            (req.applicant_instructions or "").strip(),
            req.authorized_department_id or None,
            req.authorized_reviewer_id or None,
            bool(req.authority_verified),
            bool(req.is_active),
            current_user["id"],
            now_iso,
            now_iso,
        ))
        conn.commit()
    except HTTPException:
        conn.rollback()
        raise
    except Exception as exc:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to create exemption category: {str(exc)}")
    finally:
        conn.close()

    log_audit(
        event_type="EXEMPTION_CATEGORY_CREATED",
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        entity_type="EXEMPTION_CATEGORY",
        entity_id=cat_id,
        outcome="SUCCESS",
        details={"code": code, "name": req.name.strip(), "is_active": req.is_active},
        ip_address=request.client.host if request and request.client else "127.0.0.1",
    )

    return {"status": "success", "category_id": cat_id, "code": code}


@router.patch("/{category_id}")
def update_exemption_category(
    category_id: str,
    req: ExemptionCategoryUpdate,
    current_user: Dict[str, Any] = Depends(require_admin),
    request: Request = None,
):
    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        cursor.execute("SELECT * FROM exemption_categories WHERE id = ?", (category_id,))
        existing = cursor.fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Exemption category not found.")
        ex = dict(existing)

        new_verified = req.authority_verified if req.authority_verified is not None else bool(ex.get("authority_verified"))
        new_active = req.is_active if req.is_active is not None else bool(ex.get("is_active"))
        new_dept = req.authorized_department_id if req.authorized_department_id is not None else ex.get("authorized_department_id")
        new_rev = req.authorized_reviewer_id if req.authorized_reviewer_id is not None else ex.get("authorized_reviewer_id")

        if new_active:
            if not new_verified:
                raise HTTPException(
                    status_code=400,
                    detail="Category cannot be activated until authority verification is confirmed."
                )
            if not new_dept and not new_rev:
                raise HTTPException(
                    status_code=400,
                    detail="Category cannot be activated without an authorised reviewing department or reviewer."
                )

        if req.authorized_department_id:
            cursor.execute("SELECT id FROM departments WHERE id = ? AND is_active = TRUE", (req.authorized_department_id,))
            if not cursor.fetchone():
                raise HTTPException(status_code=400, detail="Specified authorised department does not exist or is inactive.")

        if req.authorized_reviewer_id:
            cursor.execute("SELECT id FROM profiles WHERE id = ? AND is_active = TRUE", (req.authorized_reviewer_id,))
            if not cursor.fetchone():
                raise HTTPException(status_code=400, detail="Specified authorised reviewer profile does not exist or is inactive.")

        now_iso = datetime.now(timezone.utc).isoformat()
        docs_json = (
            json.dumps([d.model_dump() for d in req.required_documents], ensure_ascii=False)
            if req.required_documents is not None
            else ex["required_documents_json"]
        )

        cursor.execute("""
            UPDATE exemption_categories
            SET name = ?, description = ?, eligibility_requirements = ?, required_documents_json = ?,
                validity_policy_type = ?, validity_days = ?, rule_reference = ?, applicant_instructions = ?,
                authorized_department_id = ?, authorized_reviewer_id = ?, authority_verified = ?,
                is_active = ?, updated_at = ?
            WHERE id = ?
        """, (
            req.name.strip() if req.name is not None else ex["name"],
            req.description.strip() if req.description is not None else ex["description"],
            req.eligibility_requirements.strip() if req.eligibility_requirements is not None else ex["eligibility_requirements"],
            docs_json,
            req.validity_policy_type.strip().upper() if req.validity_policy_type is not None else ex["validity_policy_type"],
            req.validity_days if req.validity_days is not None else ex["validity_days"],
            req.rule_reference.strip() if req.rule_reference is not None else ex["rule_reference"],
            req.applicant_instructions.strip() if req.applicant_instructions is not None else ex["applicant_instructions"],
            new_dept or None,
            new_rev or None,
            bool(new_verified),
            bool(new_active),
            now_iso,
            category_id,
        ))
        conn.commit()
    except HTTPException:
        conn.rollback()
        raise
    except Exception as exc:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to update category: {str(exc)}")
    finally:
        conn.close()

    log_audit(
        event_type="EXEMPTION_CATEGORY_UPDATED",
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        entity_type="EXEMPTION_CATEGORY",
        entity_id=category_id,
        outcome="SUCCESS",
        details={"is_active": new_active, "authority_verified": new_verified},
        ip_address=request.client.host if request and request.client else "127.0.0.1",
    )

    return {"status": "success", "category_id": category_id}

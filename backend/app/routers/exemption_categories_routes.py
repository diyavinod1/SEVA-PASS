import json
import uuid
from datetime import datetime, timezone
from typing import Dict, Any, List
from fastapi import APIRouter, Depends, HTTPException, Request

from app.database import get_db_connection, log_audit
from app.auth import require_admin
from app.models import ExemptionCategoryCreate, ExemptionCategoryUpdate, CategoryFormFieldSpec

router = APIRouter(prefix="/api/exemption-categories", tags=["Exemption Categories"])


def _parse_json_list(raw: Any) -> List[Any]:
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return []
    return []


def _load_form_fields(cursor, category_id: str) -> List[Dict[str, Any]]:
    cursor.execute(
        """
        SELECT id, category_id, field_key, label, field_type, is_required,
               options_json, validation_regex, placeholder, help_text, sort_order
        FROM category_form_fields
        WHERE category_id = ?
        ORDER BY sort_order ASC, created_at ASC
        """,
        (category_id,),
    )
    fields: List[Dict[str, Any]] = []
    for r in cursor.fetchall():
        f = dict(r)
        f["is_required"] = bool(f.get("is_required"))
        f["options"] = _parse_json_list(f.pop("options_json", "[]"))
        fields.append(f)
    return fields


def _format_category_row(row: Dict[str, Any], cursor=None) -> Dict[str, Any]:
    d = dict(row)
    d["required_documents"] = _parse_json_list(d.pop("required_documents_json", "[]"))
    d["required_declarations"] = _parse_json_list(d.pop("required_declarations_json", "[]"))
    d["is_active"] = bool(d.get("is_active"))
    d["authority_verified"] = bool(d.get("authority_verified"))
    d["requires_vehicle"] = bool(d.get("requires_vehicle"))
    d["allow_renewal"] = bool(d.get("allow_renewal", True))
    d["is_other_category"] = bool(d.get("is_other_category"))
    d["approval_status"] = d.get("approval_status") or ("VERIFIED" if d["authority_verified"] else "PENDING_VERIFICATION")
    if cursor is not None:
        d["form_fields"] = _load_form_fields(cursor, d["id"])
    return d


def _replace_form_fields(cursor, category_id: str, form_fields: List[CategoryFormFieldSpec], now_iso: str) -> None:
    cursor.execute("DELETE FROM category_form_fields WHERE category_id = ?", (category_id,))
    for idx, field in enumerate(form_fields):
        cursor.execute(
            """
            INSERT INTO category_form_fields (
                id, category_id, field_key, label, field_type, is_required,
                options_json, validation_regex, placeholder, help_text, sort_order,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"cff-{uuid.uuid4().hex[:10]}",
                category_id,
                field.field_key.strip(),
                field.label.strip(),
                field.field_type.strip(),
                bool(field.is_required),
                json.dumps(field.options or [], ensure_ascii=False),
                field.validation_regex,
                (field.placeholder or "").strip(),
                (field.help_text or "").strip(),
                field.sort_order if field.sort_order else idx,
                now_iso,
                now_iso,
            ),
        )


def _validate_activation_requirements(
    is_active: bool,
    authority_verified: bool,
    approval_status: str,
    legal_reference: str,
    rule_reference: str,
    required_documents: List[Any],
) -> None:
    if not is_active:
        return
    if not authority_verified or (approval_status or "").upper() != "VERIFIED":
        raise HTTPException(
            status_code=400,
            detail="Category cannot be activated until Central Admin completes authority verification (approval_status='VERIFIED').",
        )
    if not (legal_reference or "").strip() and not (rule_reference or "").strip():
        raise HTTPException(
            status_code=400,
            detail="Category cannot be activated without a validated legal_reference / rule_reference.",
        )
    if not required_documents:
        raise HTTPException(
            status_code=400,
            detail="Category cannot be activated without at least one configured evidence/document requirement.",
        )


@router.get("/active")
def list_active_categories():
    """Lists active, authority-verified exemption categories with their dynamic form fields."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT ec.*
        FROM exemption_categories ec
        WHERE ec.is_active = TRUE
          AND ec.authority_verified = TRUE
          AND COALESCE(ec.approval_status, 'PENDING_VERIFICATION') = 'VERIFIED'
        ORDER BY ec.is_other_category ASC, ec.name ASC
        """
    )
    raw_rows = cursor.fetchall()
    rows = [_format_category_row(r, cursor) for r in raw_rows]
    conn.close()
    return {"categories": rows}


@router.get("", include_in_schema=False)
@router.get("/")
def list_all_categories(current_user: Dict[str, Any] = Depends(require_admin)):
    """Central Admin lists all categories (active, pending verification, and inactive)."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM exemption_categories ORDER BY created_at DESC")
    raw_rows = cursor.fetchall()
    rows = [_format_category_row(r, cursor) for r in raw_rows]
    conn.close()
    return {"categories": rows}


@router.get("/{category_id}/fields")
def get_category_form_fields(category_id: str):
    """Fetch dynamic form field schema for a category."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, code, name FROM exemption_categories WHERE id = ?", (category_id,))
    cat = cursor.fetchone()
    if not cat:
        conn.close()
        raise HTTPException(status_code=404, detail="Exemption category not found.")
    fields = _load_form_fields(cursor, category_id)
    conn.close()
    return {"category_id": category_id, "form_fields": fields}


@router.put("/{category_id}/fields")
def replace_category_form_fields(
    category_id: str,
    fields: List[CategoryFormFieldSpec],
    current_user: Dict[str, Any] = Depends(require_admin),
    request: Request = None,
):
    """Central Admin configures dynamic form fields for an exemption category."""
    conn = get_db_connection()
    cursor = conn.cursor()
    now_iso = datetime.now(timezone.utc).isoformat()
    try:
        cursor.execute("SELECT id FROM exemption_categories WHERE id = ?", (category_id,))
        if not cursor.fetchone():
            raise HTTPException(status_code=404, detail="Exemption category not found.")
        _replace_form_fields(cursor, category_id, fields, now_iso)
        cursor.execute("UPDATE exemption_categories SET updated_at = ? WHERE id = ?", (now_iso, category_id))
        conn.commit()
    except HTTPException:
        conn.rollback()
        raise
    except Exception as exc:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to save form fields: {str(exc)}")
    finally:
        conn.close()

    log_audit(
        event_type="EXEMPTION_CATEGORY_FIELDS_UPDATED",
        actor_id=current_user["id"],
        actor_email=current_user.get("email"),
        actor_role=current_user["role"],
        entity_type="EXEMPTION_CATEGORY",
        entity_id=category_id,
        outcome="SUCCESS",
        details={"field_count": len(fields)},
        ip_address=request.client.host if request and request.client else "127.0.0.1",
    )
    return {"status": "success", "category_id": category_id, "field_count": len(fields)}


@router.post("", include_in_schema=False)
@router.post("/")
def create_exemption_category(
    req: ExemptionCategoryCreate,
    current_user: Dict[str, Any] = Depends(require_admin),
    request: Request = None,
):
    """
    Central Admin creates a configurable exemption category.
    All new categories default to PENDING_VERIFICATION unless explicitly verified with legal reference and evidence.
    """
    code = req.code.strip().upper()
    docs_list = [d.model_dump() for d in req.required_documents]
    legal_ref = (req.legal_reference or req.rule_reference or "").strip()
    approval_status = "VERIFIED" if req.authority_verified else "PENDING_VERIFICATION"

    _validate_activation_requirements(
        is_active=bool(req.is_active),
        authority_verified=bool(req.authority_verified),
        approval_status=approval_status,
        legal_reference=legal_ref,
        rule_reference=req.rule_reference,
        required_documents=docs_list,
    )

    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT id FROM exemption_categories WHERE UPPER(code) = ?", (code,))
        if cursor.fetchone():
            raise HTTPException(status_code=400, detail=f"Category code '{code}' already exists.")

        cat_id = f"cat-{uuid.uuid4().hex[:8]}"
        now_iso = datetime.now(timezone.utc).isoformat()
        docs_json = json.dumps(docs_list, ensure_ascii=False)
        decls_json = json.dumps(req.required_declarations or [], ensure_ascii=False)

        cursor.execute(
            """
            INSERT INTO exemption_categories (
                id, code, name, description, eligibility_requirements, required_documents_json,
                validity_policy_type, validity_days, rule_reference, applicant_instructions,
                authorized_department_id, authorized_reviewer_id, authority_verified, is_active,
                legal_reference, source_url, last_verified_date, verified_by, approval_status,
                requires_vehicle, required_declarations_json, allow_renewal, is_other_category,
                additional_conditions, created_by, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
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
                None,
                None,
                bool(req.authority_verified),
                bool(req.is_active),
                legal_ref,
                (req.source_url or "").strip(),
                now_iso if req.authority_verified else None,
                current_user["id"] if req.authority_verified else None,
                approval_status,
                bool(req.requires_vehicle),
                decls_json,
                bool(req.allow_renewal),
                bool(req.is_other_category),
                (req.additional_conditions or "").strip(),
                current_user["id"],
                now_iso,
                now_iso,
            ),
        )
        if req.form_fields:
            _replace_form_fields(cursor, cat_id, req.form_fields, now_iso)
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
        actor_email=current_user.get("email"),
        actor_role=current_user["role"],
        entity_type="EXEMPTION_CATEGORY",
        entity_id=cat_id,
        outcome="SUCCESS",
        details={"code": code, "name": req.name.strip(), "is_active": req.is_active, "approval_status": approval_status},
        ip_address=request.client.host if request and request.client else "127.0.0.1",
    )

    return {"status": "success", "category_id": cat_id, "code": code, "approval_status": approval_status}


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
        new_approval_status = (
            req.approval_status.strip().upper()
            if req.approval_status is not None
            else ("VERIFIED" if new_verified else (ex.get("approval_status") or "PENDING_VERIFICATION"))
        )
        if req.authority_verified is True and req.approval_status is None:
            new_approval_status = "VERIFIED"
        elif req.authority_verified is False and req.approval_status is None:
            new_approval_status = "PENDING_VERIFICATION"

        new_legal_ref = req.legal_reference.strip() if req.legal_reference is not None else (ex.get("legal_reference") or "")
        new_rule_ref = req.rule_reference.strip() if req.rule_reference is not None else (ex.get("rule_reference") or "")
        docs_list = (
            [d.model_dump() for d in req.required_documents]
            if req.required_documents is not None
            else _parse_json_list(ex.get("required_documents_json", "[]"))
        )

        _validate_activation_requirements(
            is_active=bool(new_active),
            authority_verified=bool(new_verified),
            approval_status=new_approval_status,
            legal_reference=new_legal_ref,
            rule_reference=new_rule_ref,
            required_documents=docs_list,
        )

        now_iso = datetime.now(timezone.utc).isoformat()
        docs_json = json.dumps(docs_list, ensure_ascii=False)
        decls_json = (
            json.dumps(req.required_declarations, ensure_ascii=False)
            if req.required_declarations is not None
            else (ex.get("required_declarations_json") or "[]")
        )
        last_verified_date = now_iso if new_verified and not bool(ex.get("authority_verified")) else ex.get("last_verified_date")
        verified_by = current_user["id"] if new_verified and not bool(ex.get("authority_verified")) else ex.get("verified_by")

        cursor.execute(
            """
            UPDATE exemption_categories
            SET name = ?, description = ?, eligibility_requirements = ?, required_documents_json = ?,
                validity_policy_type = ?, validity_days = ?, rule_reference = ?, applicant_instructions = ?,
                authority_verified = ?, is_active = ?, legal_reference = ?, source_url = ?,
                last_verified_date = ?, verified_by = ?, approval_status = ?,
                requires_vehicle = ?, required_declarations_json = ?, allow_renewal = ?,
                is_other_category = ?, additional_conditions = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                req.name.strip() if req.name is not None else ex["name"],
                req.description.strip() if req.description is not None else ex["description"],
                req.eligibility_requirements.strip() if req.eligibility_requirements is not None else ex["eligibility_requirements"],
                docs_json,
                req.validity_policy_type.strip().upper() if req.validity_policy_type is not None else ex["validity_policy_type"],
                req.validity_days if req.validity_days is not None else ex["validity_days"],
                new_rule_ref,
                req.applicant_instructions.strip() if req.applicant_instructions is not None else ex["applicant_instructions"],
                bool(new_verified),
                bool(new_active),
                new_legal_ref,
                req.source_url.strip() if req.source_url is not None else (ex.get("source_url") or ""),
                last_verified_date,
                verified_by,
                new_approval_status,
                bool(req.requires_vehicle) if req.requires_vehicle is not None else bool(ex.get("requires_vehicle")),
                decls_json,
                bool(req.allow_renewal) if req.allow_renewal is not None else bool(ex.get("allow_renewal", True)),
                bool(req.is_other_category) if req.is_other_category is not None else bool(ex.get("is_other_category")),
                req.additional_conditions.strip() if req.additional_conditions is not None else (ex.get("additional_conditions") or ""),
                now_iso,
                category_id,
            ),
        )
        if req.form_fields is not None:
            _replace_form_fields(cursor, category_id, req.form_fields, now_iso)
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
        actor_email=current_user.get("email"),
        actor_role=current_user["role"],
        entity_type="EXEMPTION_CATEGORY",
        entity_id=category_id,
        outcome="SUCCESS",
        details={"is_active": new_active, "authority_verified": new_verified, "approval_status": new_approval_status},
        ip_address=request.client.host if request and request.client else "127.0.0.1",
    )

    return {"status": "success", "category_id": category_id, "approval_status": new_approval_status}

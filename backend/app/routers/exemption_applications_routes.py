import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import Response

from app.auth import get_current_user, require_personnel
from app.crypto import signer
from app.database import get_db_connection, log_audit
from app.models import (
    ExemptionApplicationCreate,
    ExemptionApplicationRespondRequest,
    ExemptionApplicationReviewRequest,
)
from app.storage import (
    fetch_private_document,
    store_private_document,
    validate_upload_bytes,
)

router = APIRouter(prefix="/api/exemption-applications", tags=["Long-Term Exemption Applications"])


def _parse_json_safe(raw: Any, default: Any):
    if isinstance(raw, (dict, list)):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            return json.loads(raw)
        except Exception:
            return default
    return default


def _check_reviewer_authorization(user: Dict[str, Any], cat_row: Dict[str, Any]) -> None:
    """
    Enforces category-specific reviewer authorisation:
    - If neither authorized_department_id nor authorized_reviewer_id is configured,
      NO ONE (including unrelated Department Heads or Admins) may approve.
    - DEPARTMENT_HEAD must match authorized_department_id or authorized_reviewer_id.
    - CENTRAL_ADMIN is permitted only when a category reviewing authority is configured.
    """
    auth_dept = cat_row.get("authorized_department_id")
    auth_rev = cat_row.get("authorized_reviewer_id")

    if not auth_dept and not auth_rev:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No authorised reviewing department or reviewer is configured for this category."
        )

    role = user.get("role", "").upper()
    if role in ("CENTRAL_ADMIN", "ADMIN"):
        return

    if role == "DEPARTMENT_HEAD":
        if auth_rev and auth_rev == user["id"]:
            return
        if auth_dept and user.get("assigned_department_id") == auth_dept:
            return

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Access denied. You are not the authorised reviewer for this exemption category."
    )


def _record_review_history(
    cursor,
    application_id: str,
    actor: Dict[str, Any],
    action: str,
    from_status: Optional[str],
    to_status: str,
    comment: Optional[str],
    now_iso: str,
) -> None:
    cursor.execute("""
        INSERT INTO exemption_application_reviews
        (id, application_id, actor_id, actor_role, action, from_status, to_status, comment, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        str(uuid.uuid4()),
        application_id,
        actor["id"],
        actor["role"],
        action,
        from_status,
        to_status,
        comment or "",
        now_iso,
    ))


def _enrich_application(cursor, app_row: Dict[str, Any]) -> Dict[str, Any]:
    app_dict = dict(app_row)
    app_dict["additional_details"] = _parse_json_safe(app_dict.pop("additional_details_json", "{}"), {})
    app_dict["required_documents"] = _parse_json_safe(app_dict.pop("required_documents_json", "[]"), [])

    cursor.execute("""
        SELECT id, application_id, document_type_key, document_label, original_filename,
               content_type, file_size_bytes, sha256_checksum, created_at
        FROM exemption_application_documents
        WHERE application_id = ?
        ORDER BY created_at ASC
    """, (app_dict["id"],))
    app_dict["documents"] = [dict(d) for d in cursor.fetchall()]

    cursor.execute("""
        SELECT r.*, p.full_name AS actor_name
        FROM exemption_application_reviews r
        LEFT JOIN profiles p ON r.actor_id = p.id
        WHERE r.application_id = ?
        ORDER BY r.created_at ASC
    """, (app_dict["id"],))
    app_dict["review_history"] = [dict(rv) for rv in cursor.fetchall()]

    cursor.execute("""
        SELECT id, credential_code, status, valid_from, valid_until, issued_at
        FROM long_term_credentials
        WHERE application_id = ?
    """, (app_dict["id"],))
    cred = cursor.fetchone()
    app_dict["issued_credential"] = dict(cred) if cred else None
    return app_dict


@router.post("", include_in_schema=False)
@router.post("/")
def create_exemption_application(
    req: ExemptionApplicationCreate,
    current_user: Dict[str, Any] = Depends(require_personnel),
    request: Request = None,
):
    """
    Creates a new Long-Term Exemption Credential application (DRAFT by default,
    or SUBMITTED immediately only if the category has no required documents).
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        cursor.execute("""
            SELECT * FROM exemption_categories
            WHERE id = ? AND is_active = TRUE AND authority_verified = TRUE
        """, (req.category_id,))
        cat = cursor.fetchone()
        if not cat:
            raise HTTPException(
                status_code=400,
                detail="Selected exemption category is not active or has not been verified by the competent authority."
            )

        req_docs = _parse_json_safe(cat["required_documents_json"], [])
        has_required_docs = any(bool(d.get("required", True)) for d in req_docs)

        if req.submit_immediately and has_required_docs:
            raise HTTPException(
                status_code=400,
                detail="Please save draft and upload all required supporting documents before submitting."
            )

        app_id = str(uuid.uuid4())
        now_iso = datetime.now(timezone.utc).isoformat()
        app_number = f"LTC-APP-{datetime.now(timezone.utc).year}-{secrets.token_hex(2).upper()}"
        initial_status = "SUBMITTED" if req.submit_immediately else "DRAFT"

        cursor.execute("""
            INSERT INTO exemption_applications
            (id, application_number, applicant_id, category_id, applicant_full_name,
             contact_phone, contact_email, residential_address, identity_reference,
             additional_details_json, status, submitted_at, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            app_id,
            app_number,
            current_user["id"],
            req.category_id,
            req.applicant_full_name.strip(),
            req.contact_phone.strip(),
            req.contact_email.strip(),
            (req.residential_address or "").strip(),
            req.identity_reference.strip(),
            json.dumps(req.additional_details or {}, ensure_ascii=False),
            initial_status,
            now_iso if initial_status == "SUBMITTED" else None,
            now_iso,
            now_iso,
        ))

        _record_review_history(
            cursor,
            app_id,
            current_user,
            "SUBMITTED" if initial_status == "SUBMITTED" else "CREATED_DRAFT",
            None,
            initial_status,
            "Application initialised by applicant.",
            now_iso,
        )
        conn.commit()
    except HTTPException:
        conn.rollback()
        raise
    except Exception as exc:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to create application: {str(exc)}")
    finally:
        conn.close()

    log_audit(
        event_type="EXEMPTION_APP_CREATED",
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        entity_type="EXEMPTION_APPLICATION",
        entity_id=app_id,
        outcome="SUCCESS",
        details={"application_number": app_number, "category_id": req.category_id, "status": initial_status},
        ip_address=request.client.host if request and request.client else "127.0.0.1",
    )

    return {
        "status": "success",
        "application_id": app_id,
        "application_number": app_number,
        "application_status": initial_status,
    }


@router.post("/{application_id}/documents")
async def upload_exemption_document(
    application_id: str,
    document_type_key: str = Form(...),
    file: UploadFile = File(...),
    current_user: Dict[str, Any] = Depends(require_personnel),
    request: Request = None,
):
    """
    Uploads a validated supporting document to private storage for an owned
    application in DRAFT or NEEDS_INFORMATION status.
    """
    raw_bytes = await file.read()
    safe_filename, mime_type, sha256_hex = validate_upload_bytes(
        file.filename or "document",
        file.content_type or "",
        raw_bytes,
    )

    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        cursor.execute("""
            SELECT ea.*, ec.required_documents_json
            FROM exemption_applications ea
            JOIN exemption_categories ec ON ea.category_id = ec.id
            WHERE ea.id = ?
        """, (application_id,))
        app_row = cursor.fetchone()
        if not app_row:
            raise HTTPException(status_code=404, detail="Exemption application not found.")

        if app_row["applicant_id"] != current_user["id"]:
            raise HTTPException(
                status_code=403,
                detail="Access denied. You may only upload documents to your own application."
            )

        if app_row["status"] not in ("DRAFT", "NEEDS_INFORMATION"):
            raise HTTPException(
                status_code=400,
                detail=f"Documents cannot be uploaded when application status is '{app_row['status']}'."
            )

        req_docs = _parse_json_safe(app_row["required_documents_json"], [])
        matched_spec = next((d for d in req_docs if d.get("key") == document_type_key), None)
        doc_label = matched_spec.get("label") if matched_spec else document_type_key

        doc_id = str(uuid.uuid4())
        storage_backend, storage_path = store_private_document(
            application_id,
            doc_id,
            safe_filename,
            mime_type,
            raw_bytes,
        )
        now_iso = datetime.now(timezone.utc).isoformat()

        cursor.execute("""
            INSERT INTO exemption_application_documents
            (id, application_id, uploader_id, document_type_key, document_label,
             original_filename, content_type, file_size_bytes, sha256_checksum,
             storage_backend, storage_path, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            doc_id,
            application_id,
            current_user["id"],
            document_type_key.strip(),
            doc_label,
            safe_filename,
            mime_type,
            len(raw_bytes),
            sha256_hex,
            storage_backend,
            storage_path,
            now_iso,
        ))
        conn.commit()
    except HTTPException:
        conn.rollback()
        raise
    except Exception as exc:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Document upload failed: {str(exc)}")
    finally:
        conn.close()

    log_audit(
        event_type="EXEMPTION_DOC_UPLOADED",
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        entity_type="EXEMPTION_DOCUMENT",
        entity_id=doc_id,
        outcome="SUCCESS",
        details={
            "application_id": application_id,
            "document_type_key": document_type_key,
            "size_bytes": len(raw_bytes),
            "sha256": sha256_hex,
        },
        ip_address=request.client.host if request and request.client else "127.0.0.1",
    )

    return {
        "status": "success",
        "document": {
            "id": doc_id,
            "document_type_key": document_type_key,
            "document_label": doc_label,
            "original_filename": safe_filename,
            "content_type": mime_type,
            "file_size_bytes": len(raw_bytes),
            "sha256_checksum": sha256_hex,
        },
    }


@router.post("/{application_id}/submit")
def submit_exemption_application(
    application_id: str,
    current_user: Dict[str, Any] = Depends(require_personnel),
    request: Request = None,
):
    """
    Validates that all required category documents are uploaded and transitions
    the application from DRAFT to SUBMITTED.
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        cursor.execute("""
            SELECT ea.*, ec.required_documents_json, ec.is_active, ec.authority_verified
            FROM exemption_applications ea
            JOIN exemption_categories ec ON ea.category_id = ec.id
            WHERE ea.id = ?
        """, (application_id,))
        app_row = cursor.fetchone()
        if not app_row:
            raise HTTPException(status_code=404, detail="Exemption application not found.")

        if app_row["applicant_id"] != current_user["id"]:
            raise HTTPException(status_code=403, detail="Access denied. Only the applicant can submit this application.")

        if app_row["status"] not in ("DRAFT", "NEEDS_INFORMATION"):
            raise HTTPException(status_code=400, detail=f"Application cannot be submitted from status '{app_row['status']}'.")

        if not app_row["is_active"] or not app_row["authority_verified"]:
            raise HTTPException(status_code=400, detail="Exemption category is currently inactive or unverified.")

        req_docs = _parse_json_safe(app_row["required_documents_json"], [])
        cursor.execute("SELECT document_type_key FROM exemption_application_documents WHERE application_id = ?", (application_id,))
        uploaded_keys = {r["document_type_key"] for r in cursor.fetchall()}

        missing = [
            d.get("label") or d.get("key")
            for d in req_docs
            if d.get("required", True) and d.get("key") not in uploaded_keys
        ]
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"Missing required supporting documents: {', '.join(missing)}"
            )

        now_iso = datetime.now(timezone.utc).isoformat()
        prev_status = app_row["status"]
        cursor.execute("""
            UPDATE exemption_applications
            SET status = 'SUBMITTED', submitted_at = COALESCE(submitted_at, ?), updated_at = ?
            WHERE id = ?
        """, (now_iso, now_iso, application_id))

        _record_review_history(
            cursor,
            application_id,
            current_user,
            "SUBMITTED",
            prev_status,
            "SUBMITTED",
            "Submitted with required supporting documents for review.",
            now_iso,
        )
        conn.commit()
    except HTTPException:
        conn.rollback()
        raise
    except Exception as exc:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to submit application: {str(exc)}")
    finally:
        conn.close()

    log_audit(
        event_type="EXEMPTION_APP_SUBMITTED",
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        entity_type="EXEMPTION_APPLICATION",
        entity_id=application_id,
        outcome="SUCCESS",
        details={"application_number": app_row["application_number"]},
        ip_address=request.client.host if request and request.client else "127.0.0.1",
    )

    return {"status": "success", "application_id": application_id, "application_status": "SUBMITTED"}


@router.post("/{application_id}/respond")
def respond_to_info_request(
    application_id: str,
    req: ExemptionApplicationRespondRequest,
    current_user: Dict[str, Any] = Depends(require_personnel),
    request: Request = None,
):
    """
    Applicant responds to a reviewer's request for additional information.
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        cursor.execute("SELECT * FROM exemption_applications WHERE id = ?", (application_id,))
        app_row = cursor.fetchone()
        if not app_row:
            raise HTTPException(status_code=404, detail="Exemption application not found.")
        if app_row["applicant_id"] != current_user["id"]:
            raise HTTPException(status_code=403, detail="Access denied. Only the applicant can respond.")
        if app_row["status"] != "NEEDS_INFORMATION":
            raise HTTPException(status_code=400, detail="Application is not awaiting additional information.")

        now_iso = datetime.now(timezone.utc).isoformat()
        existing_details = _parse_json_safe(app_row["additional_details_json"], {})
        if req.additional_details:
            existing_details.update(req.additional_details)

        cursor.execute("""
            UPDATE exemption_applications
            SET applicant_response = ?,
                residential_address = COALESCE(?, residential_address),
                identity_reference = COALESCE(?, identity_reference),
                additional_details_json = ?,
                status = 'SUBMITTED',
                updated_at = ?
            WHERE id = ?
        """, (
            req.applicant_response.strip(),
            req.residential_address.strip() if req.residential_address is not None else None,
            req.identity_reference.strip() if req.identity_reference is not None else None,
            json.dumps(existing_details, ensure_ascii=False),
            now_iso,
            application_id,
        ))

        _record_review_history(
            cursor,
            application_id,
            current_user,
            "APPLICANT_RESPONDED",
            "NEEDS_INFORMATION",
            "SUBMITTED",
            req.applicant_response.strip(),
            now_iso,
        )
        conn.commit()
    except HTTPException:
        conn.rollback()
        raise
    except Exception as exc:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to submit response: {str(exc)}")
    finally:
        conn.close()

    log_audit(
        event_type="EXEMPTION_APP_INFO_PROVIDED",
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        entity_type="EXEMPTION_APPLICATION",
        entity_id=application_id,
        outcome="SUCCESS",
        details={"application_number": app_row["application_number"]},
        ip_address=request.client.host if request and request.client else "127.0.0.1",
    )

    return {"status": "success", "application_id": application_id, "application_status": "SUBMITTED"}


@router.get("/my")
def get_my_exemption_applications(current_user: Dict[str, Any] = Depends(require_personnel)):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT ea.*, ec.name AS category_name, ec.code AS category_code,
               ec.rule_reference, ec.validity_policy_type, ec.validity_days,
               ec.required_documents_json
        FROM exemption_applications ea
        JOIN exemption_categories ec ON ea.category_id = ec.id
        WHERE ea.applicant_id = ?
        ORDER BY ea.created_at DESC
    """, (current_user["id"],))
    rows = cursor.fetchall()
    apps = [_enrich_application(cursor, r) for r in rows]
    conn.close()
    return {"applications": apps}


@router.get("/review-queue")
def get_reviewer_applications(
    status_filter: Optional[str] = None,
    category_id: Optional[str] = None,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Lists non-draft exemption applications authorised for review by the current user.
    - CENTRAL_ADMIN sees all non-draft applications.
    - DEPARTMENT_HEAD sees ONLY applications for categories assigned to their department or themselves.
    """
    role = current_user.get("role", "").upper()
    if role not in ("CENTRAL_ADMIN", "ADMIN", "DEPARTMENT_HEAD"):
        raise HTTPException(status_code=403, detail="Unauthorized to access review queue.")

    conn = get_db_connection()
    cursor = conn.cursor()

    query = """
        SELECT ea.*, ec.name AS category_name, ec.code AS category_code,
               ec.rule_reference, ec.validity_policy_type, ec.validity_days,
               ec.required_documents_json, ec.authorized_department_id, ec.authorized_reviewer_id,
               p.username AS applicant_username, p.rank AS applicant_rank
        FROM exemption_applications ea
        JOIN exemption_categories ec ON ea.category_id = ec.id
        JOIN profiles p ON ea.applicant_id = p.id
        WHERE ea.status != 'DRAFT'
    """
    params: List[Any] = []

    if role == "DEPARTMENT_HEAD":
        query += " AND (ec.authorized_department_id = ? OR ec.authorized_reviewer_id = ?)"
        params.extend([current_user.get("assigned_department_id"), current_user["id"]])

    if status_filter and status_filter.upper() != "ALL":
        query += " AND ea.status = ?"
        params.append(status_filter.upper())

    if category_id and category_id != "all":
        query += " AND ea.category_id = ?"
        params.append(category_id)

    query += " ORDER BY ea.created_at DESC"
    cursor.execute(query, params)
    rows = cursor.fetchall()
    apps = [_enrich_application(cursor, r) for r in rows]
    conn.close()
    return {"applications": apps}


@router.get("/{application_id}/documents/{document_id}/download")
def download_exemption_document(
    application_id: str,
    document_id: str,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """
    Streams a privately stored document ONLY to the applicant owner or an
    authorised category reviewer / Central Admin.
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT d.*, ea.applicant_id, ec.authorized_department_id, ec.authorized_reviewer_id
        FROM exemption_application_documents d
        JOIN exemption_applications ea ON d.application_id = ea.id
        JOIN exemption_categories ec ON ea.category_id = ec.id
        WHERE d.id = ? AND d.application_id = ?
    """, (document_id, application_id))
    doc = cursor.fetchone()
    conn.close()

    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    role = current_user.get("role", "").upper()
    is_owner = doc["applicant_id"] == current_user["id"]
    if not is_owner:
        if role not in ("CENTRAL_ADMIN", "ADMIN"):
            _check_reviewer_authorization(current_user, dict(doc))

    file_bytes = fetch_private_document(doc["storage_backend"], doc["storage_path"])
    return Response(
        content=file_bytes,
        media_type=doc["content_type"],
        headers={
            "Content-Disposition": f'inline; filename="{doc["original_filename"]}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.post("/{application_id}/review")
def review_exemption_application(
    application_id: str,
    req: ExemptionApplicationReviewRequest,
    current_user: Dict[str, Any] = Depends(get_current_user),
    request: Request = None,
):
    """
    Authorised reviewer decides an exemption application:
    - under_review
    - request_info (transitions to NEEDS_INFORMATION)
    - reject (transitions to REJECTED, no credential generated)
    - approve (atomic transaction: issues Ed25519 signed Long-Term Credential, prevents duplicate issuance)
    """
    action = req.action.strip().lower()
    if action not in ("under_review", "request_info", "approve", "reject"):
        raise HTTPException(status_code=400, detail="Invalid review action.")

    if action == "request_info" and not (req.info_request_reason and req.info_request_reason.strip()):
        raise HTTPException(status_code=400, detail="A reason is required when requesting additional information.")

    if action == "reject" and not (req.rejection_reason and req.rejection_reason.strip()):
        raise HTTPException(status_code=400, detail="A rejection reason is strictly required.")

    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        cursor.execute("""
            SELECT ea.*, ec.code AS category_code, ec.name AS category_name,
                   ec.validity_policy_type, ec.validity_days, ec.rule_reference,
                   ec.authorized_department_id, ec.authorized_reviewer_id,
                   d.name AS authorized_department_name
            FROM exemption_applications ea
            JOIN exemption_categories ec ON ea.category_id = ec.id
            LEFT JOIN departments d ON ec.authorized_department_id = d.id
            WHERE ea.id = ?
        """, (application_id,))
        app_row = cursor.fetchone()
        if not app_row:
            raise HTTPException(status_code=404, detail="Exemption application not found.")

        app_dict = dict(app_row)
        _check_reviewer_authorization(current_user, app_dict)

        current_status = app_dict["status"]
        if current_status == "DRAFT":
            raise HTTPException(status_code=400, detail="Cannot review an application that has not been submitted.")
        if current_status in ("APPROVED", "REJECTED"):
            raise HTTPException(
                status_code=409 if current_status == "APPROVED" else 400,
                detail=f"Application has already been finalized with status '{current_status}'."
            )

        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        ip_addr = request.client.host if request and request.client else "127.0.0.1"

        if action == "under_review":
            cursor.execute("""
                UPDATE exemption_applications
                SET status = 'UNDER_REVIEW', reviewer_notes = COALESCE(?, reviewer_notes),
                    reviewed_by = ?, reviewed_at = ?, updated_at = ?
                WHERE id = ?
            """, (req.comment, current_user["id"], now_iso, now_iso, application_id))
            _record_review_history(cursor, application_id, current_user, "UNDER_REVIEW", current_status, "UNDER_REVIEW", req.comment or "Marked under review.", now_iso)
            conn.commit()
            return {"status": "success", "application_status": "UNDER_REVIEW"}

        if action == "request_info":
            reason = req.info_request_reason.strip()
            cursor.execute("""
                UPDATE exemption_applications
                SET status = 'NEEDS_INFORMATION', info_request_reason = ?,
                    reviewer_notes = COALESCE(?, reviewer_notes),
                    reviewed_by = ?, reviewed_at = ?, updated_at = ?
                WHERE id = ?
            """, (reason, req.comment, current_user["id"], now_iso, now_iso, application_id))
            _record_review_history(cursor, application_id, current_user, "REQUESTED_INFO", current_status, "NEEDS_INFORMATION", reason, now_iso)
            conn.commit()

            log_audit(
                event_type="EXEMPTION_APP_INFO_REQUESTED",
                actor_id=current_user["id"],
                actor_email=current_user["email"],
                actor_role=current_user["role"],
                department_id=app_dict.get("authorized_department_id"),
                entity_type="EXEMPTION_APPLICATION",
                entity_id=application_id,
                outcome="SUCCESS",
                details={"reason": reason},
                ip_address=ip_addr,
            )
            return {"status": "success", "application_status": "NEEDS_INFORMATION"}

        if action == "reject":
            reason = req.rejection_reason.strip()
            cursor.execute("""
                UPDATE exemption_applications
                SET status = 'REJECTED', rejection_reason = ?,
                    reviewer_notes = COALESCE(?, reviewer_notes),
                    reviewed_by = ?, reviewed_at = ?, updated_at = ?
                WHERE id = ?
            """, (reason, req.comment, current_user["id"], now_iso, now_iso, application_id))
            _record_review_history(cursor, application_id, current_user, "REJECTED", current_status, "REJECTED", reason, now_iso)
            conn.commit()

            log_audit(
                event_type="EXEMPTION_APP_REJECTED",
                actor_id=current_user["id"],
                actor_email=current_user["email"],
                actor_role=current_user["role"],
                department_id=app_dict.get("authorized_department_id"),
                entity_type="EXEMPTION_APPLICATION",
                entity_id=application_id,
                outcome="SUCCESS",
                details={"reason": reason},
                ip_address=ip_addr,
            )
            return {"status": "success", "application_status": "REJECTED"}

        # action == "approve" -> Atomic issuance with duplicate prevention
        cursor.execute("SELECT id, credential_code FROM long_term_credentials WHERE application_id = ?", (application_id,))
        existing_cred = cursor.fetchone()
        if existing_cred:
            raise HTTPException(
                status_code=409,
                detail=f"Credential '{existing_cred['credential_code']}' has already been issued for this application."
            )

        # Compute validity window
        def _to_utc_iso(val: Any) -> str:
            if isinstance(val, datetime):
                dt = val if val.tzinfo else val.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc).isoformat()
            dt = datetime.fromisoformat(str(val).strip().replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).isoformat()

        valid_from_iso = _to_utc_iso(req.valid_from) if req.valid_from else now_iso
        if req.valid_until:
            valid_until_iso = _to_utc_iso(req.valid_until)
        else:
            days = int(app_dict.get("validity_days") or 365)
            start_dt = datetime.fromisoformat(valid_from_iso)
            valid_until_iso = (start_dt + timedelta(days=days)).isoformat()

        if datetime.fromisoformat(valid_until_iso) <= datetime.fromisoformat(valid_from_iso):
            raise HTTPException(status_code=400, detail="valid_until must be after valid_from.")

        cred_id = str(uuid.uuid4())
        cat_short = app_dict["category_code"].split("-")[0][:6]
        cred_code = f"SEVA-LTC-{now.year}-{cat_short}-{secrets.token_hex(2).upper()}"
        issuing_authority = app_dict.get("authorized_department_name") or "SEVA PASS Competent Authority"
        validity_policy = f"{app_dict['validity_policy_type']} ({app_dict.get('validity_days') or 365}d)"

        cred_payload_for_signing = {
            "credential_code": cred_code,
            "category_code": app_dict["category_code"],
            "issuing_authority_name": issuing_authority,
            "valid_from": valid_from_iso,
            "valid_until": valid_until_iso,
            "validity_policy": validity_policy,
            "rule_reference": app_dict["rule_reference"],
        }
        signed_cred = signer.build_long_term_credential(cred_payload_for_signing)

        cursor.execute("""
            INSERT INTO long_term_credentials
            (id, credential_code, application_id, applicant_id, category_id,
             issuing_department_id, issuing_authority_name, issued_by, validity_policy,
             valid_from, valid_until, status, signature_algorithm, key_id,
             signature_hex, canonical_payload_json, qr_payload_encoded, issued_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', 'Ed25519', ?, ?, ?, ?, ?, ?)
        """, (
            cred_id,
            cred_code,
            application_id,
            app_dict["applicant_id"],
            app_dict["category_id"],
            app_dict.get("authorized_department_id"),
            issuing_authority,
            current_user["id"],
            validity_policy,
            valid_from_iso,
            valid_until_iso,
            signer.key_id,
            signed_cred["signature"],
            signed_cred["canonical"],
            signed_cred["opaque_qr_token"],
            now_iso,
            now_iso,
        ))

        cursor.execute("""
            UPDATE exemption_applications
            SET status = 'APPROVED', reviewer_notes = COALESCE(?, reviewer_notes),
                reviewed_by = ?, reviewed_at = ?, updated_at = ?
            WHERE id = ?
        """, (req.comment or "Approved and credential issued.", current_user["id"], now_iso, now_iso, application_id))

        _record_review_history(
            cursor,
            application_id,
            current_user,
            "APPROVED",
            current_status,
            "APPROVED",
            req.comment or f"Approved. Issued credential {cred_code}.",
            now_iso,
        )
        conn.commit()
    except HTTPException:
        conn.rollback()
        raise
    except Exception as exc:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Review transaction failed: {str(exc)}")
    finally:
        conn.close()

    log_audit(
        event_type="LONG_TERM_CREDENTIAL_ISSUED",
        actor_id=current_user["id"],
        actor_email=current_user["email"],
        actor_role=current_user["role"],
        department_id=app_dict.get("authorized_department_id"),
        entity_type="LONG_TERM_CREDENTIAL",
        entity_id=cred_id,
        outcome="SUCCESS",
        details={"credential_code": cred_code, "application_id": application_id, "category_code": app_dict["category_code"]},
        ip_address=ip_addr,
    )

    return {
        "status": "success",
        "application_status": "APPROVED",
        "credential_id": cred_id,
        "credential_code": cred_code,
    }

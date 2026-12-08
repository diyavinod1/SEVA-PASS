import json
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import Response

from app.auth import get_current_user, require_admin, require_user
from app.crypto import signer
from app.database import get_db_connection, log_audit
from app.models import (
    ExemptionApplicationCreate,
    ExemptionApplicationRespondRequest,
    ExemptionApplicationReviewRequest,
)
from app.storage import (
    create_signed_doc_token,
    fetch_private_document,
    store_private_document,
    validate_upload_bytes,
    verify_signed_doc_token,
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


def _create_notification(
    cursor,
    user_id: str,
    title: str,
    message: str,
    notification_type: str,
    entity_type: str,
    entity_id: str,
    now_iso: str,
) -> None:
    cursor.execute(
        """
        INSERT INTO notifications (
            id, user_id, title, message, notification_type,
            related_entity_type, related_entity_id, is_read, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, FALSE, ?)
        """,
        (
            f"notif-{uuid.uuid4().hex[:10]}",
            user_id,
            title,
            message,
            notification_type,
            entity_type,
            entity_id,
            now_iso,
        ),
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
    cursor.execute(
        """
        INSERT INTO exemption_application_reviews
        (id, application_id, actor_id, actor_role, action, from_status, to_status, comment, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(uuid.uuid4()),
            application_id,
            actor["id"],
            actor["role"],
            action,
            from_status,
            to_status,
            comment or "",
            now_iso,
        ),
    )
    cursor.execute(
        """
        INSERT INTO application_status_history
        (id, application_id, from_status, to_status, actor_id, actor_role, reason, notes, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            str(uuid.uuid4()),
            application_id,
            from_status,
            to_status,
            actor["id"],
            actor["role"],
            action,
            comment or "",
            now_iso,
        ),
    )


def _validate_and_save_dynamic_fields(
    cursor,
    application_id: str,
    category_id: str,
    values: Optional[Dict[str, Any]],
    enforce_required: bool,
    now_iso: str,
) -> None:
    cursor.execute(
        "SELECT * FROM category_form_fields WHERE category_id = ? ORDER BY sort_order ASC",
        (category_id,),
    )
    schema_fields = [dict(r) for r in cursor.fetchall()]
    provided = values or {}

    for field in schema_fields:
        key = field["field_key"]
        label = field["label"]
        ftype = field["field_type"]
        if ftype == "file":
            continue
        raw_val = provided.get(key)
        val_str = "" if raw_val is None else str(raw_val).strip()

        if enforce_required and bool(field.get("is_required")) and not val_str:
            raise HTTPException(status_code=400, detail=f"Missing required field: {label}")

        if val_str:
            if ftype in ("dropdown", "radio"):
                options = _parse_json_safe(field.get("options_json"), [])
                if options and val_str not in options:
                    raise HTTPException(status_code=400, detail=f"Invalid option '{val_str}' for field '{label}'.")
            if ftype == "vehicle_reg":
                if not re.match(r"^[A-Z0-9\-\s]{4,20}$", val_str.upper()):
                    raise HTTPException(status_code=400, detail=f"Invalid vehicle registration format for '{label}'.")
            if field.get("validation_regex"):
                if not re.match(field["validation_regex"], val_str):
                    raise HTTPException(status_code=400, detail=f"Field '{label}' does not match required format.")

    for key, raw_val in provided.items():
        val_str = "" if raw_val is None else (json.dumps(raw_val) if isinstance(raw_val, (dict, list)) else str(raw_val))
        cursor.execute(
            "SELECT id FROM application_field_values WHERE application_id = ? AND field_key = ?",
            (application_id, key),
        )
        existing = cursor.fetchone()
        if existing:
            cursor.execute(
                "UPDATE application_field_values SET field_value = ?, updated_at = ? WHERE id = ?",
                (val_str, now_iso, existing["id"]),
            )
        else:
            cursor.execute(
                """
                INSERT INTO application_field_values (id, application_id, field_key, field_value, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (f"afv-{uuid.uuid4().hex[:10]}", application_id, key, val_str, now_iso, now_iso),
            )


def _enrich_application(cursor, app_row: Dict[str, Any]) -> Dict[str, Any]:
    app_dict = dict(app_row)
    app_dict["additional_details"] = _parse_json_safe(app_dict.pop("additional_details_json", "{}"), {})
    app_dict["required_documents"] = _parse_json_safe(app_dict.pop("required_documents_json", "[]"), [])
    app_dict["manual_assessment_required"] = bool(app_dict.get("manual_assessment_required"))

    cursor.execute(
        """
        SELECT id, application_id, document_type_key, document_label, original_filename,
               content_type, file_size_bytes, sha256_checksum, is_current, replaced_by_doc_id, created_at
        FROM exemption_application_documents
        WHERE application_id = ?
        ORDER BY created_at ASC
        """,
        (app_dict["id"],),
    )
    docs = []
    for d in cursor.fetchall():
        doc_d = dict(d)
        doc_d["is_current"] = bool(doc_d.get("is_current", True))
        docs.append(doc_d)
    app_dict["documents"] = docs

    cursor.execute(
        "SELECT field_key, field_value FROM application_field_values WHERE application_id = ?",
        (app_dict["id"],),
    )
    app_dict["dynamic_field_values"] = {r["field_key"]: r["field_value"] for r in cursor.fetchall()}

    cursor.execute(
        """
        SELECT r.*, p.full_name AS actor_name
        FROM exemption_application_reviews r
        LEFT JOIN profiles p ON r.actor_id = p.id
        WHERE r.application_id = ?
        ORDER BY r.created_at ASC
        """,
        (app_dict["id"],),
    )
    app_dict["review_history"] = [dict(rv) for rv in cursor.fetchall()]

    cursor.execute(
        "SELECT * FROM application_review_flags WHERE application_id = ? ORDER BY created_at DESC",
        (app_dict["id"],),
    )
    flags = []
    for f in cursor.fetchall():
        fd = dict(f)
        fd["is_resolved"] = bool(fd.get("is_resolved"))
        flags.append(fd)
    app_dict["review_flags"] = flags

    cursor.execute(
        """
        SELECT id, credential_code, status, valid_from, valid_until, vehicle_registration_number,
               conditions, is_non_expiring, issued_at
        FROM long_term_credentials
        WHERE application_id = ?
        """,
        (app_dict["id"],),
    )
    cred = cursor.fetchone()
    app_dict["issued_credential"] = dict(cred) if cred else None
    return app_dict


@router.post("", include_in_schema=False)
@router.post("/")
def create_exemption_application(
    req: ExemptionApplicationCreate,
    current_user: Dict[str, Any] = Depends(require_user),
    request: Request = None,
):
    """
    Creates a new Exemption Credential application (DRAFT by default,
    or SUBMITTED immediately only if the category has no required documents).
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        cursor.execute(
            """
            SELECT * FROM exemption_categories
            WHERE id = ?
              AND is_active = TRUE
              AND authority_verified = TRUE
              AND COALESCE(approval_status, 'PENDING_VERIFICATION') = 'VERIFIED'
            """,
            (req.category_id,),
        )
        cat = cursor.fetchone()
        if not cat:
            raise HTTPException(
                status_code=400,
                detail="Selected exemption category is not active or has not been verified by Central Administration.",
            )

        req_docs = _parse_json_safe(cat["required_documents_json"], [])
        has_required_docs = any(bool(d.get("required", True)) for d in req_docs)

        if req.submit_immediately and has_required_docs:
            raise HTTPException(
                status_code=400,
                detail="Please save draft and upload all required supporting documents before submitting.",
            )
        if req.submit_immediately and bool(cat["requires_vehicle"]) and not (req.vehicle_registration_number or "").strip():
            raise HTTPException(
                status_code=400,
                detail="Vehicle registration number is required for this exemption category.",
            )

        app_id = str(uuid.uuid4())
        now_iso = datetime.now(timezone.utc).isoformat()
        app_number = f"SEVA-APP-{datetime.now(timezone.utc).year}-{secrets.token_hex(2).upper()}"
        initial_status = "SUBMITTED" if req.submit_immediately else "DRAFT"
        manual_assessment = bool(cat["is_other_category"])
        vehicle_reg = (req.vehicle_registration_number or "").strip().upper() or None

        cursor.execute(
            """
            INSERT INTO exemption_applications (
                id, application_number, applicant_id, category_id, applicant_full_name,
                contact_phone, contact_email, residential_address, identity_reference,
                vehicle_registration_number, manual_assessment_required,
                additional_details_json, status, submitted_at, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                app_id,
                app_number,
                current_user["id"],
                req.category_id,
                req.applicant_full_name.strip(),
                req.contact_phone.strip(),
                req.contact_email.strip(),
                (req.residential_address or "").strip(),
                req.identity_reference.strip(),
                vehicle_reg,
                manual_assessment,
                json.dumps(req.additional_details or {}, ensure_ascii=False),
                initial_status,
                now_iso if initial_status == "SUBMITTED" else None,
                now_iso,
                now_iso,
            ),
        )

        _validate_and_save_dynamic_fields(
            cursor,
            app_id,
            req.category_id,
            req.dynamic_field_values,
            enforce_required=req.submit_immediately,
            now_iso=now_iso,
        )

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
        actor_email=current_user.get("email"),
        actor_role=current_user["role"],
        entity_type="EXEMPTION_APPLICATION",
        entity_id=app_id,
        outcome="SUCCESS",
        details={
            "application_number": app_number,
            "category_id": req.category_id,
            "status": initial_status,
            "manual_assessment_required": manual_assessment,
        },
        ip_address=request.client.host if request and request.client else "127.0.0.1",
    )

    return {
        "status": "success",
        "application_id": app_id,
        "application_number": app_number,
        "application_status": initial_status,
        "manual_assessment_required": manual_assessment,
    }


@router.post("/{application_id}/documents")
async def upload_exemption_document(
    application_id: str,
    document_type_key: str = Form(...),
    replaces_doc_id: Optional[str] = Form(None),
    file: UploadFile = File(...),
    current_user: Dict[str, Any] = Depends(require_user),
    request: Request = None,
):
    """
    Uploads a validated supporting document to private storage for an owned
    application in DRAFT or NEEDS_INFORMATION status.
    Detects duplicate SHA-256 hashes across unrelated applicants and tracks replacement history.
    """
    raw_bytes = await file.read()
    safe_filename, mime_type, sha256_hex = validate_upload_bytes(
        file.filename or "document",
        file.content_type or "",
        raw_bytes,
    )

    conn = get_db_connection()
    cursor = conn.cursor()
    duplicate_detected = False

    try:
        cursor.execute(
            """
            SELECT ea.*, ec.required_documents_json
            FROM exemption_applications ea
            JOIN exemption_categories ec ON ea.category_id = ec.id
            WHERE ea.id = ?
            """,
            (application_id,),
        )
        app_row = cursor.fetchone()
        if not app_row:
            raise HTTPException(status_code=404, detail="Exemption application not found.")

        if app_row["applicant_id"] != current_user["id"]:
            raise HTTPException(
                status_code=403,
                detail="Access denied. You may only upload documents to your own application.",
            )

        if app_row["status"] not in ("DRAFT", "NEEDS_INFORMATION"):
            raise HTTPException(
                status_code=400,
                detail=f"Documents cannot be uploaded when application status is '{app_row['status']}'.",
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

        if replaces_doc_id:
            cursor.execute(
                "SELECT id FROM exemption_application_documents WHERE id = ? AND application_id = ?",
                (replaces_doc_id, application_id),
            )
            if not cursor.fetchone():
                raise HTTPException(status_code=404, detail="Document to replace not found on this application.")
            cursor.execute(
                "UPDATE exemption_application_documents SET is_current = FALSE, replaced_by_doc_id = ? WHERE id = ?",
                (doc_id, replaces_doc_id),
            )

        cursor.execute(
            """
            INSERT INTO exemption_application_documents
            (id, application_id, uploader_id, document_type_key, document_label,
             original_filename, content_type, file_size_bytes, sha256_checksum,
             storage_backend, storage_path, is_current, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, TRUE, ?)
            """,
            (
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
            ),
        )

        # Cross-applicant SHA-256 duplicate detection
        cursor.execute(
            """
            SELECT d.application_id, ea.applicant_id
            FROM exemption_application_documents d
            JOIN exemption_applications ea ON d.application_id = ea.id
            WHERE d.sha256_checksum = ? AND ea.applicant_id != ?
            LIMIT 1
            """,
            (sha256_hex, current_user["id"]),
        )
        dup_row = cursor.fetchone()
        if dup_row:
            duplicate_detected = True
            cursor.execute(
                """
                INSERT INTO application_review_flags (
                    id, application_id, flag_code, severity, reason, is_resolved, created_at
                ) VALUES (?, ?, 'DUPLICATE_DOCUMENT_HASH', 'HIGH', ?, FALSE, ?)
                """,
                (
                    f"flg-{uuid.uuid4().hex[:10]}",
                    application_id,
                    f"Uploaded document '{safe_filename}' matches SHA-256 checksum of a document submitted by another applicant.",
                    now_iso,
                ),
            )

        conn.commit()
    except HTTPException:
        conn.rollback()
        raise
    except Exception as exc:
        conn.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to store document: {str(exc)}")
    finally:
        conn.close()

    log_audit(
        event_type="EXEMPTION_DOCUMENT_UPLOADED",
        actor_id=current_user["id"],
        actor_email=current_user.get("email"),
        actor_role=current_user["role"],
        entity_type="EXEMPTION_DOCUMENT",
        entity_id=doc_id,
        outcome="SUCCESS",
        details={
            "application_id": application_id,
            "document_type_key": document_type_key,
            "sha256": sha256_hex,
            "duplicate_detected": duplicate_detected,
            "replaces_doc_id": replaces_doc_id,
        },
        ip_address=request.client.host if request and request.client else "127.0.0.1",
    )

    return {
        "status": "success",
        "document_id": doc_id,
        "sha256_checksum": sha256_hex,
        "duplicate_detected": duplicate_detected,
    }


@router.post("/{application_id}/submit")
def submit_exemption_application(
    application_id: str,
    current_user: Dict[str, Any] = Depends(require_user),
    request: Request = None,
):
    """
    Validates that all required category documents and dynamic form fields are present
    and transitions the application from DRAFT to SUBMITTED (or NEEDS_INFORMATION to RESUBMITTED).
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        cursor.execute(
            """
            SELECT ea.*, ec.required_documents_json, ec.is_active, ec.authority_verified,
                   ec.approval_status, ec.requires_vehicle
            FROM exemption_applications ea
            JOIN exemption_categories ec ON ea.category_id = ec.id
            WHERE ea.id = ?
            """,
            (application_id,),
        )
        app_row = cursor.fetchone()
        if not app_row:
            raise HTTPException(status_code=404, detail="Exemption application not found.")

        if app_row["applicant_id"] != current_user["id"]:
            raise HTTPException(status_code=403, detail="Access denied. Only the applicant can submit this application.")

        if app_row["status"] not in ("DRAFT", "NEEDS_INFORMATION"):
            raise HTTPException(status_code=400, detail=f"Application cannot be submitted from status '{app_row['status']}'.")

        if not app_row["is_active"] or not app_row["authority_verified"] or (app_row["approval_status"] or "") != "VERIFIED":
            raise HTTPException(status_code=400, detail="Exemption category is currently inactive or unverified.")

        if bool(app_row["requires_vehicle"]) and not (app_row["vehicle_registration_number"] or "").strip():
            raise HTTPException(status_code=400, detail="Vehicle registration number is required for this category.")

        req_docs = _parse_json_safe(app_row["required_documents_json"], [])
        cursor.execute(
            "SELECT document_type_key FROM exemption_application_documents WHERE application_id = ? AND COALESCE(is_current, TRUE) = TRUE",
            (application_id,),
        )
        uploaded_keys = {r["document_type_key"] for r in cursor.fetchall()}

        missing = [
            d.get("label") or d.get("key")
            for d in req_docs
            if d.get("required", True) and d.get("key") not in uploaded_keys
        ]
        if missing:
            raise HTTPException(
                status_code=400,
                detail=f"Missing required supporting documents: {', '.join(missing)}",
            )

        cursor.execute(
            "SELECT field_key, field_value FROM application_field_values WHERE application_id = ?",
            (application_id,),
        )
        saved_fields = {r["field_key"]: r["field_value"] for r in cursor.fetchall()}
        now_iso = datetime.now(timezone.utc).isoformat()
        _validate_and_save_dynamic_fields(
            cursor,
            application_id,
            app_row["category_id"],
            saved_fields,
            enforce_required=True,
            now_iso=now_iso,
        )

        prev_status = app_row["status"]
        target_status = "RESUBMITTED" if prev_status == "NEEDS_INFORMATION" else "SUBMITTED"

        cursor.execute(
            """
            UPDATE exemption_applications
            SET status = ?,
                submitted_at = COALESCE(submitted_at, ?),
                resubmitted_at = CASE WHEN ? = 'RESUBMITTED' THEN ? ELSE resubmitted_at END,
                updated_at = ?
            WHERE id = ?
            """,
            (target_status, now_iso, target_status, now_iso, now_iso, application_id),
        )

        _record_review_history(
            cursor,
            application_id,
            current_user,
            target_status,
            prev_status,
            target_status,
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
        actor_email=current_user.get("email"),
        actor_role=current_user["role"],
        entity_type="EXEMPTION_APPLICATION",
        entity_id=application_id,
        outcome="SUCCESS",
        details={"application_number": app_row["application_number"], "target_status": target_status},
        ip_address=request.client.host if request and request.client else "127.0.0.1",
    )

    return {"status": "success", "application_id": application_id, "application_status": target_status}


@router.post("/{application_id}/respond")
def respond_to_info_request(
    application_id: str,
    req: ExemptionApplicationRespondRequest,
    current_user: Dict[str, Any] = Depends(require_user),
    request: Request = None,
):
    """Applicant responds to a reviewer's request for additional information, transitioning to RESUBMITTED."""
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

        cursor.execute(
            """
            UPDATE exemption_applications
            SET applicant_response = ?,
                residential_address = COALESCE(?, residential_address),
                identity_reference = COALESCE(?, identity_reference),
                vehicle_registration_number = COALESCE(?, vehicle_registration_number),
                additional_details_json = ?,
                status = 'RESUBMITTED',
                resubmitted_at = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                req.applicant_response.strip(),
                req.residential_address.strip() if req.residential_address is not None else None,
                req.identity_reference.strip() if req.identity_reference is not None else None,
                req.vehicle_registration_number.strip().upper() if req.vehicle_registration_number is not None else None,
                json.dumps(existing_details, ensure_ascii=False),
                now_iso,
                now_iso,
                application_id,
            ),
        )

        if req.dynamic_field_values is not None:
            _validate_and_save_dynamic_fields(
                cursor,
                application_id,
                app_row["category_id"],
                req.dynamic_field_values,
                enforce_required=True,
                now_iso=now_iso,
            )

        _record_review_history(
            cursor,
            application_id,
            current_user,
            "APPLICANT_RESUBMITTED",
            "NEEDS_INFORMATION",
            "RESUBMITTED",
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
        event_type="EXEMPTION_APP_RESUBMITTED",
        actor_id=current_user["id"],
        actor_email=current_user.get("email"),
        actor_role=current_user["role"],
        entity_type="EXEMPTION_APPLICATION",
        entity_id=application_id,
        outcome="SUCCESS",
        details={"application_number": app_row["application_number"]},
        ip_address=request.client.host if request and request.client else "127.0.0.1",
    )

    return {"status": "success", "application_id": application_id, "application_status": "RESUBMITTED"}


@router.get("/my")
def get_my_exemption_applications(current_user: Dict[str, Any] = Depends(require_user)):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT ea.*, ec.name AS category_name, ec.code AS category_code,
               ec.rule_reference, ec.legal_reference, ec.validity_policy_type, ec.validity_days,
               ec.required_documents_json
        FROM exemption_applications ea
        JOIN exemption_categories ec ON ea.category_id = ec.id
        WHERE ea.applicant_id = ?
        ORDER BY ea.created_at DESC
        """,
        (current_user["id"],),
    )
    rows = cursor.fetchall()
    apps = [_enrich_application(cursor, r) for r in rows]
    conn.close()
    return {"applications": apps}


@router.get("/review-queue")
def get_reviewer_applications(
    status_filter: Optional[str] = None,
    category_id: Optional[str] = None,
    current_user: Dict[str, Any] = Depends(require_admin),
):
    """Central Admin lists non-draft exemption applications for verification and decision."""
    conn = get_db_connection()
    cursor = conn.cursor()

    query = """
        SELECT ea.*, ec.name AS category_name, ec.code AS category_code,
               ec.rule_reference, ec.legal_reference, ec.validity_policy_type, ec.validity_days,
               ec.required_documents_json, ec.is_other_category,
               p.username AS applicant_username
        FROM exemption_applications ea
        JOIN exemption_categories ec ON ea.category_id = ec.id
        JOIN profiles p ON ea.applicant_id = p.id
        WHERE ea.status != 'DRAFT'
    """
    params: List[Any] = []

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
    """Streams a privately stored document ONLY to the applicant owner or Central Admin."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT d.*, ea.applicant_id
        FROM exemption_application_documents d
        JOIN exemption_applications ea ON d.application_id = ea.id
        WHERE d.id = ? AND d.application_id = ?
        """,
        (document_id, application_id),
    )
    doc = cursor.fetchone()
    conn.close()

    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    role = (current_user.get("role") or "").upper()
    if doc["applicant_id"] != current_user["id"] and role != "CENTRAL_ADMIN":
        raise HTTPException(status_code=403, detail="Access denied to private supporting document.")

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


@router.post("/{application_id}/documents/{document_id}/signed-url")
def generate_signed_document_url(
    application_id: str,
    document_id: str,
    ttl_seconds: int = 120,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """Generates a short-lived HMAC-signed URL for the applicant owner or Central Admin."""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT d.id, ea.applicant_id
        FROM exemption_application_documents d
        JOIN exemption_applications ea ON d.application_id = ea.id
        WHERE d.id = ? AND d.application_id = ?
        """,
        (document_id, application_id),
    )
    doc = cursor.fetchone()
    conn.close()

    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    role = (current_user.get("role") or "").upper()
    if doc["applicant_id"] != current_user["id"] and role != "CENTRAL_ADMIN":
        raise HTTPException(status_code=403, detail="Access denied to private supporting document.")

    clamped_ttl = max(15, min(ttl_seconds, 300))
    token = create_signed_doc_token(application_id, document_id, current_user["id"], ttl_seconds=clamped_ttl)
    return {
        "signed_url": f"/api/exemption-applications/{application_id}/documents/{document_id}/signed?token={token}",
        "expires_in": clamped_ttl,
    }


@router.get("/{application_id}/documents/{document_id}/signed")
def download_signed_exemption_document(
    application_id: str,
    document_id: str,
    token: str = Query(...),
):
    """Streams a privately stored document via a short-lived HMAC-signed token."""
    requester_id = verify_signed_doc_token(token, application_id, document_id)

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        SELECT d.*, ea.applicant_id
        FROM exemption_application_documents d
        JOIN exemption_applications ea ON d.application_id = ea.id
        WHERE d.id = ? AND d.application_id = ?
        """,
        (document_id, application_id),
    )
    doc = cursor.fetchone()
    cursor.execute("SELECT role, is_active FROM profiles WHERE id = ?", (requester_id,))
    req_profile = cursor.fetchone()
    conn.close()

    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    if not req_profile or not bool(req_profile["is_active"]):
        raise HTTPException(status_code=403, detail="Requester account is inactive.")
    if doc["applicant_id"] != requester_id and (req_profile["role"] or "").upper() != "CENTRAL_ADMIN":
        raise HTTPException(status_code=403, detail="Access denied to private supporting document.")

    file_bytes = fetch_private_document(doc["storage_backend"], doc["storage_path"])
    return Response(
        content=file_bytes,
        media_type=doc["content_type"],
        headers={
            "Content-Disposition": f'attachment; filename="{doc["original_filename"]}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.post("/{application_id}/review")
def review_exemption_application(
    application_id: str,
    req: ExemptionApplicationReviewRequest,
    current_user: Dict[str, Any] = Depends(require_admin),
    request: Request = None,
):
    """
    Central Admin decides an exemption application:
    - under_review
    - request_info (transitions to NEEDS_INFORMATION)
    - reject (transitions to REJECTED, no credential generated)
    - approve (atomic transaction: issues Ed25519 signed Credential, prevents duplicate issuance)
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
        cursor.execute(
            """
            SELECT ea.*, ec.code AS category_code, ec.name AS category_name,
                   ec.validity_policy_type, ec.validity_days, ec.rule_reference,
                   ec.legal_reference, ec.is_other_category
            FROM exemption_applications ea
            JOIN exemption_categories ec ON ea.category_id = ec.id
            WHERE ea.id = ?
            """,
            (application_id,),
        )
        app_row = cursor.fetchone()
        if not app_row:
            raise HTTPException(status_code=404, detail="Exemption application not found.")

        app_dict = dict(app_row)
        current_status = app_dict["status"]
        if current_status == "DRAFT":
            raise HTTPException(status_code=400, detail="Cannot review an application that has not been submitted.")
        if current_status in ("APPROVED", "REJECTED"):
            raise HTTPException(
                status_code=409 if current_status == "APPROVED" else 400,
                detail=f"Application has already been finalized with status '{current_status}'.",
            )

        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()
        ip_addr = request.client.host if request and request.client else "127.0.0.1"

        if action == "under_review":
            cursor.execute(
                """
                UPDATE exemption_applications
                SET status = 'UNDER_REVIEW', reviewer_notes = COALESCE(?, reviewer_notes),
                    reviewed_by = ?, reviewed_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (req.comment, current_user["id"], now_iso, now_iso, application_id),
            )
            _record_review_history(cursor, application_id, current_user, "UNDER_REVIEW", current_status, "UNDER_REVIEW", req.comment or "Marked under review.", now_iso)
            conn.commit()
            return {"status": "success", "application_status": "UNDER_REVIEW"}

        if action == "request_info":
            reason = req.info_request_reason.strip()
            cursor.execute(
                """
                UPDATE exemption_applications
                SET status = 'NEEDS_INFORMATION', info_request_reason = ?,
                    reviewer_notes = COALESCE(?, reviewer_notes),
                    reviewed_by = ?, reviewed_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (reason, req.comment, current_user["id"], now_iso, now_iso, application_id),
            )
            _record_review_history(cursor, application_id, current_user, "REQUESTED_INFO", current_status, "NEEDS_INFORMATION", reason, now_iso)
            _create_notification(
                cursor,
                app_dict["applicant_id"],
                "Additional Information Requested",
                f"Application {app_dict['application_number']} requires additional information: {reason}",
                "INFO_REQUESTED",
                "EXEMPTION_APPLICATION",
                application_id,
                now_iso,
            )
            conn.commit()

            log_audit(
                event_type="EXEMPTION_APP_INFO_REQUESTED",
                actor_id=current_user["id"],
                actor_email=current_user.get("email"),
                actor_role=current_user["role"],
                entity_type="EXEMPTION_APPLICATION",
                entity_id=application_id,
                outcome="SUCCESS",
                details={"reason": reason},
                ip_address=ip_addr,
            )
            return {"status": "success", "application_status": "NEEDS_INFORMATION"}

        if action == "reject":
            reason = req.rejection_reason.strip()
            cursor.execute(
                """
                UPDATE exemption_applications
                SET status = 'REJECTED', rejection_reason = ?,
                    reviewer_notes = COALESCE(?, reviewer_notes),
                    reviewed_by = ?, reviewed_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (reason, req.comment, current_user["id"], now_iso, now_iso, application_id),
            )
            _record_review_history(cursor, application_id, current_user, "REJECTED", current_status, "REJECTED", reason, now_iso)
            _create_notification(
                cursor,
                app_dict["applicant_id"],
                "Application Rejected",
                f"Application {app_dict['application_number']} was rejected: {reason}",
                "APPLICATION_REJECTED",
                "EXEMPTION_APPLICATION",
                application_id,
                now_iso,
            )
            conn.commit()

            log_audit(
                event_type="EXEMPTION_APP_REJECTED",
                actor_id=current_user["id"],
                actor_email=current_user.get("email"),
                actor_role=current_user["role"],
                entity_type="EXEMPTION_APPLICATION",
                entity_id=application_id,
                outcome="SUCCESS",
                details={"reason": reason},
                ip_address=ip_addr,
            )
            return {"status": "success", "application_status": "REJECTED"}

        # action == "approve"
        if bool(app_dict.get("manual_assessment_required")) or bool(app_dict.get("is_other_category")):
            if not (req.comment and req.comment.strip()):
                raise HTTPException(
                    status_code=400,
                    detail="Manual assessment categories ('Other / Not Listed') require explicit Central Admin decision notes before credential issuance.",
                )

        cursor.execute("SELECT id, credential_code FROM long_term_credentials WHERE application_id = ?", (application_id,))
        existing_cred = cursor.fetchone()
        if existing_cred:
            raise HTTPException(
                status_code=409,
                detail=f"Credential '{existing_cred['credential_code']}' has already been issued for this application.",
            )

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
        cred_code = f"SEVA-CRED-{now.year}-{cat_short}-{secrets.token_hex(2).upper()}"
        issuing_authority = "SEVA PASS Central Administration"
        validity_policy = f"{app_dict['validity_policy_type']} ({app_dict.get('validity_days') or 365}d)"
        rule_ref = app_dict.get("legal_reference") or app_dict["rule_reference"]
        vehicle_reg = app_dict.get("vehicle_registration_number")
        conditions = (req.conditions or "").strip()

        cred_payload_for_signing = {
            "credential_code": cred_code,
            "category_code": app_dict["category_code"],
            "issuing_authority_name": issuing_authority,
            "valid_from": valid_from_iso,
            "valid_until": valid_until_iso,
            "validity_policy": validity_policy,
            "rule_reference": rule_ref,
        }
        if vehicle_reg:
            cred_payload_for_signing["vehicle_registration_number"] = vehicle_reg
        if conditions:
            cred_payload_for_signing["conditions"] = conditions

        signed_cred = signer.build_long_term_credential(cred_payload_for_signing)

        cursor.execute(
            """
            INSERT INTO long_term_credentials
            (id, credential_code, application_id, applicant_id, category_id,
             issuing_department_id, issuing_authority_name, issued_by, validity_policy,
             valid_from, valid_until, vehicle_registration_number, conditions, is_non_expiring,
             status, signature_algorithm, key_id,
             signature_hex, canonical_payload_json, qr_payload_encoded, issued_at, created_at)
            VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, 'active', 'Ed25519', ?, ?, ?, ?, ?, ?)
            """,
            (
                cred_id,
                cred_code,
                application_id,
                app_dict["applicant_id"],
                app_dict["category_id"],
                issuing_authority,
                current_user["id"],
                validity_policy,
                valid_from_iso,
                valid_until_iso,
                vehicle_reg,
                conditions,
                bool(req.is_non_expiring),
                signer.key_id,
                signed_cred["signature"],
                signed_cred["canonical"],
                signed_cred["opaque_qr_token"],
                now_iso,
                now_iso,
            ),
        )

        cursor.execute(
            """
            UPDATE exemption_applications
            SET status = 'APPROVED', reviewer_notes = COALESCE(?, reviewer_notes),
                reviewed_by = ?, reviewed_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (req.comment or "Approved and credential issued.", current_user["id"], now_iso, now_iso, application_id),
        )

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
        _create_notification(
            cursor,
            app_dict["applicant_id"],
            "Exemption Credential Issued",
            f"Application {app_dict['application_number']} was approved. Credential {cred_code} is now active in your wallet.",
            "CREDENTIAL_ISSUED",
            "LONG_TERM_CREDENTIAL",
            cred_id,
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
        actor_email=current_user.get("email"),
        actor_role=current_user["role"],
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

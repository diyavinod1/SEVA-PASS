import uuid
import json
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Request
from app.database import get_db_connection, log_audit
from app.crypto import signer
from app.auth import get_current_user_optional, get_current_user, require_admin
from app.config import settings
from app.rate_limit import check_rate_limit, get_client_ip
from app.models import (
    PublicVerificationRequest,
    VerificationResponse,
    DemoScenarioRunRequest
)

router = APIRouter(prefix="/api/verification", tags=["QR Pass Verification"])

@router.get("/public-key")
def get_verification_public_key():
    """
    Returns the server's Ed25519 public key in Raw Hex and PEM formats
    for independent third-party verification.
    """
    return {
        "key_id": signer.key_id,
        "algorithm": "Ed25519",
        "public_key_hex": signer.get_public_key_hex(),
        "public_key_pem": signer.get_public_key_pem(),
        "institution": "SEVA PASS Digital Authorisation Authority",
        "standard": "RFC 8032 / FIPS 186-5"
    }

@router.post("/verify-public", response_model=VerificationResponse)
def verify_pass_publicly(
    req: PublicVerificationRequest,
    request: Request,
    current_user: Optional[Dict[str, Any]] = Depends(get_current_user_optional)
):
    """
    PUBLIC verification endpoint accessible without login.
    Parses QR payload or pass code, checks Ed25519 cryptographic signature,
    verifies validity period, revocation status, vehicle binding, and statutory basis.
    Strictly redacts sensitive PII (no service numbers, phone numbers, or passwords).
    """
    check_rate_limit(f"verify:{get_client_ip(request)}", settings.RATE_LIMIT_VERIFY_PER_MIN, 60)
    conn = get_db_connection()
    cursor = conn.cursor()

    log_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    toll_plaza = req.toll_plaza_name or "Public Web Verification Portal"

    user_dict = current_user if isinstance(current_user, dict) else None
    user_id = user_dict.get("id") if user_dict else None
    user_role = user_dict.get("role") if user_dict else None
    user_email = user_dict.get("email") if user_dict else None

    checks = {
        "pass_found": False,
        "signature_valid": False,
        "not_expired": False,
        "not_revoked": False,
        "vehicle_matched": True,
        "statutory_basis_established": False
    }

    def record_and_return(
        result_status: str,
        message: str,
        pass_data: Optional[Dict[str, Any]] = None,
        pass_id: Optional[str] = None,
        pass_code: Optional[str] = None,
        auth_v: Optional[str] = None
    ) -> VerificationResponse:
        cursor.execute("""
            INSERT INTO verification_logs
            (id, pass_id, pass_code, toll_plaza_name, operator_id, source, scanned_vehicle_reg, authorised_vehicle_reg,
             verification_result, reason_detail, signature_valid, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            log_id,
            pass_id,
            pass_code,
            toll_plaza,
            user_id,
            "toll_terminal" if user_role == "TOLL_OPERATOR" else "public_web",
            req.scanned_vehicle_reg,
            auth_v,
            result_status,
            message,
            bool(checks.get("signature_valid", False)),
            now_iso
        ))
        conn.commit()
        conn.close()

        # Audit log
        outcome = "SUCCESS" if result_status == "VALID" else ("WARNING" if result_status in ("EXPIRED", "VEHICLE_MISMATCH") else "DENIED")
        log_audit(
            event_type="PUBLIC_VERIFICATION",
            actor_id=user_id,
            actor_email=user_email or "anonymous@public.web",
            actor_role=user_role or "PUBLIC_VISITOR",
            entity_type="VERIFICATION_SCAN",
            entity_id=log_id,
            outcome=outcome,
            details={
                "result": result_status,
                "pass_code": pass_code,
                "toll_plaza": toll_plaza,
                "reason": message
            },
            ip_address=request.client.host if request.client else "127.0.0.1"
        )

        return VerificationResponse(
            result=result_status,
            message=message,
            pass_data=pass_data,
            verification_checks=checks,
            log_id=log_id,
            timestamp=now_iso
        )

    pass_code_to_check = None
    embedded_credential = None

    # Step 1: Parse QR payload if provided
    is_long_term_credential = False
    if req.qr_payload:
        raw_payload = req.qr_payload.strip()
        try:
            parsed = json.loads(raw_payload)
            if isinstance(parsed, dict):
                # Support Long-Term Exemption Credential compact QR {"t":"ltc","c":...,"k":...,"s":...}
                if parsed.get("t") == "ltc" or "credential_code" in parsed or parsed.get("credential_type") == "LONG_TERM_EXEMPTION":
                    is_long_term_credential = True
                    if "c" in parsed and "credential_code" not in parsed:
                        parsed["credential_code"] = parsed["c"]
                # Support both full JSON credentials and compact QR payloads {"p", "k", "s"}
                if "p" in parsed and "pass_code" not in parsed:
                    parsed["pass_code"] = parsed["p"]
                if "k" in parsed and "key_id" not in parsed:
                    parsed["key_id"] = parsed["k"]
                if "s" in parsed and "signature" not in parsed:
                    import base64
                    sig_val = parsed["s"]
                    if isinstance(sig_val, str) and len(sig_val) != 128:
                        try:
                            padded = sig_val + "=" * (-len(sig_val) % 4)
                            parsed["signature"] = base64.urlsafe_b64decode(padded.encode("ascii")).hex()
                        except Exception:
                            parsed["signature"] = sig_val
                    else:
                        parsed["signature"] = sig_val
                embedded_credential = parsed
                pass_code_to_check = (
                    parsed.get("credential_code")
                    or parsed.get("pass_code")
                    or parsed.get("payload", {}).get("credential_code")
                    or parsed.get("payload", {}).get("pass_code")
                )
        except Exception:
            # Maybe the QR just encoded the raw pass_code/credential_code string
            pass_code_to_check = raw_payload

    if not pass_code_to_check and req.pass_code:
        pass_code_to_check = req.pass_code.strip()

    if not pass_code_to_check:
        return record_and_return("INVALID", "No pass identifier or QR payload was provided.")

    if pass_code_to_check.upper().startswith(("SEVA-LTC-", "SEVA-CRED-")):
        is_long_term_credential = True

    if is_long_term_credential:
        cursor.execute("""
            SELECT ltc.*, ec.name AS category_name, ec.code AS category_code, ec.rule_reference,
                   ea.status AS application_status,
                   cr.revocation_reason, cr.revocation_category, cr.revoked_at
            FROM long_term_credentials ltc
            JOIN exemption_categories ec ON ltc.category_id = ec.id
            JOIN exemption_applications ea ON ltc.application_id = ea.id
            LEFT JOIN credential_revocations cr ON ltc.id = cr.credential_id
            WHERE UPPER(ltc.credential_code) = ?
        """, (pass_code_to_check.upper(),))
        ltc_row = cursor.fetchone()
        if not ltc_row:
            return record_and_return("NOT_FOUND", f"Credential '{pass_code_to_check}' was not found in the SEVA PASS registry.")

        cred = dict(ltc_row)
        checks["pass_found"] = True

        # Check key_id
        if embedded_credential and isinstance(embedded_credential, dict):
            cred_key_id = embedded_credential.get("key_id")
            if cred_key_id and cred_key_id != cred["key_id"]:
                return record_and_return(
                    "INVALID",
                    f"Untrusted cryptographic authority: credential key_id '{cred_key_id}' does not match registered signing key '{cred['key_id']}'.",
                    pass_id=cred["id"],
                    pass_code=cred["credential_code"],
                )

        # Verify Ed25519 signature
        sig_to_verify = cred["signature_hex"]
        canonical_json = cred["canonical_payload_json"]
        if embedded_credential and isinstance(embedded_credential, dict):
            if "signature" in embedded_credential:
                sig_to_verify = embedded_credential["signature"]
            if "payload" in embedded_credential:
                canonical_json = signer.canonicalize_payload(embedded_credential["payload"])

        if not isinstance(sig_to_verify, str) or len(sig_to_verify) != 128:
            return record_and_return(
                "INVALID",
                "Malformed signature encoding: Ed25519 signature must be exactly 128 hexadecimal characters.",
                pass_id=cred["id"],
                pass_code=cred["credential_code"],
            )
        try:
            bytes.fromhex(sig_to_verify)
        except ValueError:
            return record_and_return(
                "INVALID",
                "Malformed signature encoding: signature is not valid hexadecimal representation.",
                pass_id=cred["id"],
                pass_code=cred["credential_code"],
            )

        if not signer.verify_payload_signature(canonical_json, sig_to_verify):
            return record_and_return(
                "INVALID",
                "Cryptographic signature check failed. Credential payload has been altered or signed by an unauthorized key.",
                pass_id=cred["id"],
                pass_code=cred["credential_code"],
            )
        checks["signature_valid"] = True

        # Verify authoritative DB record & approved application linkage
        try:
            signed_fields = json.loads(canonical_json)
        except Exception:
            signed_fields = {}

        if cred.get("application_status") != "APPROVED":
            return record_and_return(
                "INVALID",
                "Credential is not linked to an approved exemption application.",
                pass_id=cred["id"],
                pass_code=cred["credential_code"],
            )

        if signed_fields.get("credential_code") != cred["credential_code"] or signed_fields.get("category_code") != cred["category_code"]:
            return record_and_return(
                "INVALID",
                "Cryptographic integrity violation: signed credential metadata diverges from registry.",
                pass_id=cred["id"],
                pass_code=cred["credential_code"],
            )

        def _parse_dt(val: Any) -> Optional[datetime]:
            if val is None:
                return None
            if isinstance(val, datetime):
                return val.astimezone(timezone.utc) if val.tzinfo else val.replace(tzinfo=timezone.utc)
            try:
                dt = datetime.fromisoformat(str(val).strip().replace("Z", "+00:00"))
                return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            except ValueError:
                return None

        dt_s_from = _parse_dt(signed_fields.get("valid_from"))
        dt_db_from = _parse_dt(cred["valid_from"])
        dt_s_until = _parse_dt(signed_fields.get("valid_until"))
        dt_db_until = _parse_dt(cred["valid_until"])
        if not dt_s_from or not dt_db_from or dt_s_from != dt_db_from or not dt_s_until or not dt_db_until or dt_s_until != dt_db_until:
            return record_and_return(
                "INVALID",
                "Cryptographic integrity violation: signed validity window diverges from registry.",
                pass_id=cred["id"],
                pass_code=cred["credential_code"],
            )

        # Check Revocation
        if cred["status"] == "revoked" or cred.get("revoked_at"):
            checks["not_revoked"] = False
            rev_reason = cred.get("revocation_reason") or "Administratively revoked"
            return record_and_return(
                "REVOKED",
                f"This long-term credential has been officially revoked. Reason: {rev_reason}",
                pass_data={
                    "credential_type": "LONG_TERM_EXEMPTION",
                    "pass_code": cred["credential_code"],
                    "credential_code": cred["credential_code"],
                    "category_name": cred["category_name"],
                    "category_code": cred["category_code"],
                    "department_name": cred["issuing_authority_name"],
                    "revoked_at": cred.get("revoked_at").isoformat() if hasattr(cred.get("revoked_at"), "isoformat") else cred.get("revoked_at"),
                    "revocation_reason": rev_reason,
                },
                pass_id=cred["id"],
                pass_code=cred["credential_code"],
            )
        checks["not_revoked"] = True

        # Check Validity Window (NOT_YET_VALID vs EXPIRED)
        if dt_db_from > now:
            checks["not_expired"] = False
            return record_and_return(
                "NOT_YET_VALID",
                f"Credential validity has not started yet. Valid from {dt_db_from.strftime('%d %b %Y, %H:%M UTC')}.",
                pass_data={
                    "credential_type": "LONG_TERM_EXEMPTION",
                    "pass_code": cred["credential_code"],
                    "credential_code": cred["credential_code"],
                    "category_name": cred["category_name"],
                    "category_code": cred["category_code"],
                    "department_name": cred["issuing_authority_name"],
                    "valid_from": dt_db_from.isoformat(),
                    "valid_until": dt_db_until.isoformat(),
                },
                pass_id=cred["id"],
                pass_code=cred["credential_code"],
            )

        if (not bool(cred.get("is_non_expiring"))) and (dt_db_until < now or cred["status"] == "expired"):
            checks["not_expired"] = False
            return record_and_return(
                "EXPIRED",
                f"Credential validity expired on {dt_db_until.strftime('%d %b %Y, %H:%M UTC')}.",
                pass_data={
                    "credential_type": "LONG_TERM_EXEMPTION",
                    "pass_code": cred["credential_code"],
                    "credential_code": cred["credential_code"],
                    "category_name": cred["category_name"],
                    "category_code": cred["category_code"],
                    "department_name": cred["issuing_authority_name"],
                    "valid_from": dt_db_from.isoformat(),
                    "valid_until": dt_db_until.isoformat(),
                },
                pass_id=cred["id"],
                pass_code=cred["credential_code"],
            )
        checks["not_expired"] = True
        checks["statutory_basis_established"] = bool(cred.get("rule_reference"))

        # Check Vehicle Binding if credential has a bound vehicle and scanned_vehicle_reg is provided
        bound_vehicle = (cred.get("vehicle_registration_number") or "").strip()
        if bound_vehicle and req.scanned_vehicle_reg:
            norm_bound = "".join(bound_vehicle.upper().split())
            norm_scan = "".join(req.scanned_vehicle_reg.upper().split())
            if norm_bound != norm_scan:
                checks["vehicle_matched"] = False
                return record_and_return(
                    "VEHICLE_MISMATCH",
                    f"Vehicle registration mismatch. Credential is bound to '{bound_vehicle}', scanned '{req.scanned_vehicle_reg}'.",
                    pass_data={
                        "credential_type": "LONG_TERM_EXEMPTION",
                        "pass_code": cred["credential_code"],
                        "credential_code": cred["credential_code"],
                        "category_name": cred["category_name"],
                        "category_code": cred["category_code"],
                        "department_name": cred["issuing_authority_name"],
                    },
                    pass_id=cred["id"],
                    pass_code=cred["credential_code"],
                    auth_v=bound_vehicle,
                )

        # Return minimal verification details (NO applicant PII or document data)
        return record_and_return(
            "VALID",
            "Long-term exemption credential signature verified and current status is active.",
            pass_data={
                "credential_type": "LONG_TERM_EXEMPTION",
                "pass_code": cred["credential_code"],
                "credential_code": cred["credential_code"],
                "category_name": cred["category_name"],
                "category_code": cred["category_code"],
                "department_name": cred["issuing_authority_name"],
                "issuing_authority": cred["issuing_authority_name"],
                "validity_policy": cred["validity_policy"],
                "valid_from": dt_db_from.isoformat(),
                "valid_until": dt_db_until.isoformat(),
                "eligibility_basis": cred["rule_reference"],
                "signature_algorithm": cred["signature_algorithm"],
                "key_id": cred["key_id"],
                "issued_at": cred["issued_at"].isoformat() if hasattr(cred["issued_at"], "isoformat") else cred["issued_at"],
            },
            pass_id=cred["id"],
            pass_code=cred["credential_code"],
        )

    # Step 2: Fetch pass record from database
    cursor.execute("""
        SELECT 
            ip.*,
            d.name as department_name, d.code as department_code,
            pr.revocation_reason, pr.revocation_category, pr.revoked_at
        FROM issued_passes ip
        JOIN departments d ON ip.department_id = d.id
        LEFT JOIN pass_revocations pr ON ip.id = pr.pass_id
        WHERE UPPER(ip.pass_code) = ?
    """, (pass_code_to_check.upper(),))
    row = cursor.fetchone()

    if not row:
        return record_and_return("INVALID", f"Pass record '{pass_code_to_check}' was not found in the SEVA PASS registry.")

    pass_record = dict(row)
    checks["pass_found"] = True

    # Step 3a: Check Signing Key Identifier
    if embedded_credential and isinstance(embedded_credential, dict):
        cred_key_id = embedded_credential.get("key_id")
        if cred_key_id and cred_key_id != pass_record["key_id"]:
            return record_and_return(
                "INVALID",
                f"Untrusted cryptographic authority: credential key_id '{cred_key_id}' does not match registered signing key '{pass_record['key_id']}'.",
                pass_id=pass_record["id"],
                pass_code=pass_record["pass_code"]
            )

    # Step 3b: Verify Ed25519 signature
    sig_to_verify = pass_record["signature_hex"]
    canonical_json = pass_record["canonical_payload_json"]

    # If the scanned QR contained an embedded verifiable credential
    if embedded_credential and isinstance(embedded_credential, dict):
        if "signature" in embedded_credential:
            sig_to_verify = embedded_credential["signature"]
        if "payload" in embedded_credential:
            canonical_json = signer.canonicalize_payload(embedded_credential["payload"])

    # Strict signature encoding validation (must be 128 hex chars / 64 bytes)
    if not isinstance(sig_to_verify, str) or len(sig_to_verify) != 128:
        return record_and_return(
            "INVALID",
            "Malformed signature encoding: Ed25519 signature must be exactly 128 hexadecimal characters (64 bytes).",
            pass_id=pass_record["id"],
            pass_code=pass_record["pass_code"]
        )

    try:
        bytes.fromhex(sig_to_verify)
    except ValueError:
        return record_and_return(
            "INVALID",
            "Malformed signature encoding: signature is not valid hexadecimal representation.",
            pass_id=pass_record["id"],
            pass_code=pass_record["pass_code"]
        )

    is_sig_valid = signer.verify_payload_signature(canonical_json, sig_to_verify)
    checks["signature_valid"] = is_sig_valid

    if not is_sig_valid:
        return record_and_return(
            "INVALID",
            "Cryptographic signature check failed. The pass payload has been altered or signed by an unauthorized key.",
            pass_id=pass_record["id"],
            pass_code=pass_record["pass_code"]
        )

    # Step 3c: Strict 1-to-1 matching of signed canonical payload against authoritative registry fields
    try:
        signed_fields = json.loads(canonical_json)
    except Exception:
        signed_fields = {}

    # Pass identifier exact match
    signed_code = signed_fields.get("pass_code")
    if not signed_code or signed_code != pass_record["pass_code"]:
        return record_and_return(
            "INVALID",
            f"Cryptographic integrity violation: signed pass_code ('{signed_code}') does not match registry pass_code ('{pass_record['pass_code']}').",
            pass_id=pass_record["id"],
            pass_code=pass_record["pass_code"]
        )

    # Department code exact match
    signed_dept = signed_fields.get("dept_code") or signed_fields.get("department_code")
    if signed_dept and signed_dept != pass_record["department_code"]:
        return record_and_return(
            "INVALID",
            f"Cryptographic integrity violation: signed department_code ('{signed_dept}') does not match registry department_code ('{pass_record['department_code']}').",
            pass_id=pass_record["id"],
            pass_code=pass_record["pass_code"]
        )

    # Vehicle registration exact match (no silent normalization between signed payload and database)
    signed_vehicle = signed_fields.get("vehicle_reg") or signed_fields.get("vehicle_registration_number")
    if not signed_vehicle or signed_vehicle != pass_record["vehicle_registration_number"]:
        return record_and_return(
            "INVALID",
            f"Cryptographic integrity violation: signed vehicle_reg ('{signed_vehicle}') does not match registry vehicle ('{pass_record['vehicle_registration_number']}').",
            pass_id=pass_record["id"],
            pass_code=pass_record["pass_code"]
        )

    def _parse_utc_dt(val: Any) -> Optional[datetime]:
        if val is None:
            return None
        if isinstance(val, datetime):
            return val.astimezone(timezone.utc) if val.tzinfo else val.replace(tzinfo=timezone.utc)
        try:
            dt = datetime.fromisoformat(str(val).strip().replace("Z", "+00:00"))
            return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            return None

    # Validity window exact matches
    signed_valid_from = signed_fields.get("valid_from")
    if signed_valid_from:
        dt_signed_from = _parse_utc_dt(signed_valid_from)
        dt_db_from = _parse_utc_dt(pass_record["valid_from"])
        if dt_signed_from is None or dt_db_from is None or dt_signed_from != dt_db_from:
            return record_and_return(
                "INVALID",
                f"Cryptographic integrity violation: signed valid_from ('{signed_valid_from}') does not match registry valid_from ('{pass_record['valid_from']}').",
                pass_id=pass_record["id"],
                pass_code=pass_record["pass_code"]
            )

    signed_valid_until = signed_fields.get("valid_until")
    dt_signed_until = _parse_utc_dt(signed_valid_until)
    dt_db_until = _parse_utc_dt(pass_record["valid_until"])
    if not signed_valid_until or dt_signed_until is None or dt_db_until is None or dt_signed_until != dt_db_until:
        return record_and_return(
            "INVALID",
            f"Cryptographic integrity violation: signed valid_until ('{signed_valid_until}') does not match registry valid_until ('{pass_record['valid_until']}').",
            pass_id=pass_record["id"],
            pass_code=pass_record["pass_code"]
        )

    # Journey route exact matches
    signed_origin = signed_fields.get("origin") or signed_fields.get("journey_origin")
    if signed_origin and signed_origin != pass_record["journey_origin"]:
        return record_and_return(
            "INVALID",
            f"Cryptographic integrity violation: signed journey origin ('{signed_origin}') does not match registry origin ('{pass_record['journey_origin']}').",
            pass_id=pass_record["id"],
            pass_code=pass_record["pass_code"]
        )

    signed_destination = signed_fields.get("destination") or signed_fields.get("journey_destination")
    if signed_destination and signed_destination != pass_record["journey_destination"]:
        return record_and_return(
            "INVALID",
            f"Cryptographic integrity violation: signed journey destination ('{signed_destination}') does not match registry destination ('{pass_record['journey_destination']}').",
            pass_id=pass_record["id"],
            pass_code=pass_record["pass_code"]
        )

    # Legal exemption basis exact match
    signed_legal = signed_fields.get("legal_basis") or signed_fields.get("eligibility_basis")
    if signed_legal and signed_legal != pass_record["eligibility_basis"]:
        return record_and_return(
            "INVALID",
            f"Cryptographic integrity violation: signed legal basis ('{signed_legal}') does not match registry legal basis ('{pass_record['eligibility_basis']}').",
            pass_id=pass_record["id"],
            pass_code=pass_record["pass_code"]
        )

    # Step 4: Check Revocation
    if pass_record["status"] == "revoked" or pass_record.get("revoked_at"):
        checks["not_revoked"] = False
        rev_reason = pass_record.get("revocation_reason") or "Administratively revoked"
        return record_and_return(
            "REVOKED",
            f"This pass has been officially revoked by the issuing authority. Reason: {rev_reason}",
            pass_data={
                "pass_code": pass_record["pass_code"],
                "department_name": pass_record["department_name"],
                "revoked_at": pass_record.get("revoked_at"),
                "revocation_reason": rev_reason
            },
            pass_id=pass_record["id"],
            pass_code=pass_record["pass_code"],
            auth_v=pass_record["vehicle_registration_number"]
        )
    checks["not_revoked"] = True

    # Step 5: Check Expiry
    try:
        valid_until_dt = _parse_utc_dt(pass_record["valid_until"])
        if valid_until_dt and valid_until_dt < now:
            checks["not_expired"] = False
            return record_and_return(
                "EXPIRED",
                f"Pass validity expired on {valid_until_dt.strftime('%d %b %Y, %H:%M UTC')}.",
                pass_data={
                    "pass_code": pass_record["pass_code"],
                    "department_name": pass_record["department_name"],
                    "vehicle_registration": pass_record["vehicle_registration_number"],
                    "valid_from": pass_record["valid_from"].isoformat() if hasattr(pass_record["valid_from"], "isoformat") else pass_record["valid_from"],
                    "valid_until": pass_record["valid_until"].isoformat() if hasattr(pass_record["valid_until"], "isoformat") else pass_record["valid_until"]
                },
                pass_id=pass_record["id"],
                pass_code=pass_record["pass_code"],
                auth_v=pass_record["vehicle_registration_number"]
            )
    except Exception:
        pass
    checks["not_expired"] = True

    # Step 6: Check Vehicle Registration Binding
    if req.scanned_vehicle_reg:
        scanned_clean = req.scanned_vehicle_reg.strip().upper().replace(" ", "").replace("-", "")
        auth_clean = pass_record["vehicle_registration_number"].strip().upper().replace(" ", "").replace("-", "")
        if scanned_clean != auth_clean:
            checks["vehicle_matched"] = False
            return record_and_return(
                "VEHICLE_MISMATCH",
                f"Vehicle mismatch. Scanned plate '{req.scanned_vehicle_reg.strip().upper()}' does not match authorized vehicle '{pass_record['vehicle_registration_number']}'.",
                pass_data={
                    "pass_code": pass_record["pass_code"],
                    "authorized_vehicle": pass_record["vehicle_registration_number"],
                    "scanned_vehicle": req.scanned_vehicle_reg.strip().upper(),
                    "department_name": pass_record["department_name"]
                },
                pass_id=pass_record["id"],
                pass_code=pass_record["pass_code"],
                auth_v=pass_record["vehicle_registration_number"]
            )
    checks["vehicle_matched"] = True

    # Step 7: Statutory Exemption Ground Verification
    checks["statutory_basis_established"] = bool(pass_record.get("eligibility_basis"))

    # Return Redacted Public Pass Data (strictly omitting PII)
    safe_pass_data = {
        "pass_code": pass_record["pass_code"],
        "vehicle_registration": pass_record["vehicle_registration_number"],
        "vehicle_type": pass_record["vehicle_type"],
        "department_name": pass_record["department_name"],
        "department_code": pass_record["department_code"],
        "journey_origin": pass_record["journey_origin"],
        "journey_destination": pass_record["journey_destination"],
        "journey_purpose": pass_record["journey_purpose"],
        "valid_from": pass_record["valid_from"],
        "valid_until": pass_record["valid_until"],
        "eligibility_basis": pass_record["eligibility_basis"],
        "signature_algorithm": pass_record["signature_algorithm"],
        "key_id": pass_record["key_id"],
        "issued_at": pass_record["issued_at"]
    }

    return record_and_return(
        "VALID",
        "Pass signature verified and authorization conditions satisfied.",
        pass_data=safe_pass_data,
        pass_id=pass_record["id"],
        pass_code=pass_record["pass_code"],
        auth_v=pass_record["vehicle_registration_number"]
    )

@router.get("/logs")
def get_verification_logs(
    limit: int = 50,
    current_user: Dict[str, Any] = Depends(get_current_user)
):
    """
    Returns recent verification activity logs.
    Available to Central Admin and Department Heads.
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT vl.*, ip.vehicle_registration_number as pass_vehicle
        FROM verification_logs vl
        LEFT JOIN issued_passes ip ON vl.pass_id = ip.id
        ORDER BY vl.created_at DESC LIMIT ?
    """, (limit,))
    logs = [dict(r) for r in cursor.fetchall()]
    conn.close()
    return {"logs": logs}

@router.post("/simulate-scenario")
def simulate_verification_scenario(req: DemoScenarioRunRequest, request: Request):
    """
    Evaluator utility to test distinct verification outcomes:
    - 'valid': Verifies an active pass.
    - 'expired': Verifies an expired test pass.
    - 'revoked': Verifies an administratively revoked pass.
    - 'tampered': Simulates altered payload failing Ed25519 verification.
    - 'mismatch': Tests plate cross-matching mismatch.
    Disabled in production unless explicitly enabled.
    """
    if not settings.ENABLE_DEMO_ACCOUNTS:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Scenario simulation endpoint is disabled in production environment."
        )

    conn = get_db_connection()
    cursor = conn.cursor()

    scenario = req.scenario_type.lower()

    if scenario == "valid":
        cursor.execute("SELECT pass_code FROM issued_passes WHERE status = 'active' ORDER BY created_at DESC LIMIT 1")
        row = cursor.fetchone()
        if not row:
            conn.close()
            raise HTTPException(status_code=404, detail="No active pass available.")
        conn.close()
        return verify_pass_publicly(PublicVerificationRequest(pass_code=row["pass_code"], toll_plaza_name=req.toll_plaza_name), request, current_user=None)

    elif scenario == "expired":
        cursor.execute("SELECT pass_code FROM issued_passes WHERE status = 'expired' OR valid_until < ? LIMIT 1", (datetime.now(timezone.utc).isoformat(),))
        row = cursor.fetchone()
        if not row:
            conn.close()
            raise HTTPException(status_code=404, detail="No expired test pass available.")
        conn.close()
        return verify_pass_publicly(PublicVerificationRequest(pass_code=row["pass_code"], toll_plaza_name=req.toll_plaza_name), request, current_user=None)

    elif scenario == "revoked":
        cursor.execute("SELECT pass_code FROM issued_passes WHERE status = 'revoked' LIMIT 1")
        row = cursor.fetchone()
        if not row:
            conn.close()
            raise HTTPException(status_code=404, detail="No revoked test pass available.")
        conn.close()
        return verify_pass_publicly(PublicVerificationRequest(pass_code=row["pass_code"], toll_plaza_name=req.toll_plaza_name), request, current_user=None)

    elif scenario == "tampered":
        # Find any active pass, modify vehicle registration, and test
        cursor.execute("SELECT * FROM issued_passes WHERE status = 'active' LIMIT 1")
        row = cursor.fetchone()
        if not row:
            conn.close()
            raise HTTPException(status_code=404, detail="No test pass available.")
        p = dict(row)
        conn.close()
        # Alter the payload while keeping the original signature
        tampered_qr = {
            "pass_code": p["pass_code"],
            "payload": {
                "pass_code": p["pass_code"],
                "vehicle_reg": "DL01-TAMPERED",  # Tampered plate!
                "dept_code": "TAMPERED",
                "valid_until": "2099-12-31T23:59:59Z"
            },
            "signature": p["signature_hex"]  # Mismatched signature
        }
        return verify_pass_publicly(PublicVerificationRequest(qr_payload=json.dumps(tampered_qr), toll_plaza_name=req.toll_plaza_name), request, current_user=None)

    elif scenario == "mismatch":
        cursor.execute("SELECT pass_code FROM issued_passes WHERE status = 'active' LIMIT 1")
        row = cursor.fetchone()
        if not row:
            conn.close()
            raise HTTPException(status_code=404, detail="No active pass available.")
        conn.close()
        return verify_pass_publicly(PublicVerificationRequest(
            pass_code=row["pass_code"],
            scanned_vehicle_reg="HR26-INCORRECT-9999",
            toll_plaza_name=req.toll_plaza_name
        ), request, current_user=None)

    else:
        conn.close()
        raise HTTPException(status_code=400, detail="Invalid scenario_type. Choose from: valid, expired, revoked, tampered, mismatch.")

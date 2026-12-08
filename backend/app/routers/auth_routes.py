import json
import uuid
from datetime import datetime, timezone
from typing import Dict, Any
from fastapi import APIRouter, HTTPException, Depends, Request, status

from app.models import (
    LoginRequest,
    UserRegisterRequest,
    UserProfileUpdate,
    ApplicantRegisterRequest,
    MFASetupVerifyRequest,
    MFALoginVerifyRequest,
    MFADisableRequest,
)
from app.auth import (
    verify_password,
    hash_password,
    create_access_token,
    create_mfa_challenge_token,
    decode_access_token,
    get_current_user,
    require_admin,
)
from app.config import settings
from app.database import get_db, log_audit
from app.rate_limit import check_rate_limit, get_client_ip
from app.mfa import (
    generate_totp_secret,
    encrypt_mfa_secret,
    decrypt_mfa_secret,
    get_provisioning_uri,
    verify_totp_code,
    generate_recovery_codes,
    verify_and_consume_recovery_code,
)

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


def _build_user_payload(user: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": user["id"],
        "username": user["username"],
        "full_name": user["full_name"],
        "email": user.get("email"),
        "phone": user.get("phone"),
        "role": user["role"],
        "must_change_password": bool(user.get("must_change_password")),
    }


@router.post("/login")
def login(payload: LoginRequest, request: Request):
    """Authenticate a USER or CENTRAL_ADMIN account with DB-backed rate limiting and optional Admin TOTP MFA."""
    client_ip = get_client_ip(request)
    check_rate_limit(f"login:{client_ip}", settings.RATE_LIMIT_LOGIN_PER_MIN, 60)

    identifier = (payload.username_or_email or payload.username or "").strip()
    if not identifier:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="username_or_email is required.")

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM profiles WHERE LOWER(username) = LOWER(?) OR LOWER(email) = LOWER(?)",
            (identifier, identifier),
        )
        row = cursor.fetchone()

        if not row:
            log_audit(
                event_type="LOGIN_FAILED",
                actor_id=None,
                actor_email=identifier,
                actor_role=None,
                entity_type="PROFILE",
                entity_id=identifier,
                outcome="FAILURE",
                details={"reason": "User not found", "ip": client_ip},
                ip_address=client_ip,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid username or password.",
            )

        user = dict(row)
        role = (user.get("role") or "").upper()

        if role in ("LEGACY_DISABLED", "DEPARTMENT_HEAD", "TOLL_OPERATOR") or role not in ("USER", "CENTRAL_ADMIN"):
            log_audit(
                event_type="LOGIN_REJECTED_LEGACY_ROLE",
                actor_id=user["id"],
                actor_email=user.get("email"),
                actor_role=role,
                entity_type="PROFILE",
                entity_id=user["id"],
                outcome="FAILURE",
                details={"reason": "Legacy military/operator roles are disabled"},
                ip_address=client_ip,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This account's legacy role has been disabled on the unified SEVA PASS platform.",
            )

        if not user.get("is_active"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This account has been deactivated. Contact Central Administration.",
            )

        if not verify_password(payload.password, user["password_hash"]):
            log_audit(
                event_type="LOGIN_FAILED",
                actor_id=user["id"],
                actor_email=user.get("email"),
                actor_role=role,
                entity_type="PROFILE",
                entity_id=user["id"],
                outcome="FAILURE",
                details={"reason": "Invalid password", "ip": client_ip},
                ip_address=client_ip,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid username or password.",
            )

        # Check Admin TOTP MFA
        mfa_enabled = False
        if role == "CENTRAL_ADMIN":
            cursor.execute(
                "SELECT is_enabled FROM admin_mfa_settings WHERE user_id = ?",
                (user["id"],),
            )
            mfa_row = cursor.fetchone()
            mfa_enabled = bool(mfa_row and mfa_row["is_enabled"])

    if mfa_enabled:
        challenge_token = create_mfa_challenge_token(user["id"])
        log_audit(
            event_type="LOGIN_MFA_CHALLENGE_ISSUED",
            actor_id=user["id"],
            actor_email=user.get("email"),
            actor_role=role,
            entity_type="PROFILE",
            entity_id=user["id"],
            ip_address=client_ip,
        )
        return {
            "mfa_required": True,
            "mfa_challenge_token": challenge_token,
            "token_type": "mfa_challenge",
        }

    access_token = create_access_token(
        data={"sub": user["id"], "username": user["username"], "role": role}
    )

    log_audit(
        event_type="USER_LOGIN",
        actor_id=user["id"],
        actor_email=user.get("email"),
        actor_role=role,
        entity_type="PROFILE",
        entity_id=user["id"],
        details={"ip": client_ip},
        ip_address=client_ip,
    )

    return {
        "mfa_required": False,
        "access_token": access_token,
        "token_type": "bearer",
        "user": _build_user_payload(user),
    }


@router.post("/register", status_code=status.HTTP_201_CREATED)
def register_user(payload: UserRegisterRequest, request: Request):
    """Unified applicant registration endpoint creating a standard USER account."""
    client_ip = get_client_ip(request)
    check_rate_limit(f"register:{client_ip}", settings.RATE_LIMIT_REGISTER_PER_MIN, 60)

    now = datetime.now(timezone.utc).isoformat()
    user_id = f"user-{uuid.uuid4().hex[:10]}"
    username = payload.username.strip()

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT id FROM profiles WHERE LOWER(username) = LOWER(?) OR LOWER(email) = LOWER(?)",
            (username, payload.email.strip()),
        )
        if cursor.fetchone():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this username or email already exists.",
            )

        pw_hash = hash_password(payload.password)
        cursor.execute(
            """
            INSERT INTO profiles (
                id, username, password_hash, full_name, role,
                service_category, service_number,
                email, phone, is_active, must_change_password, created_at, updated_at
            ) VALUES (?, ?, ?, ?, 'USER', 'General', ?, ?, ?, TRUE, FALSE, ?, ?)
            """,
            (
                user_id,
                username,
                pw_hash,
                payload.full_name.strip(),
                user_id,
                payload.email.strip(),
                payload.phone.strip(),
                now,
                now,
            ),
        )

    log_audit(
        event_type="USER_REGISTERED",
        actor_id=user_id,
        actor_email=payload.email.strip(),
        actor_role="USER",
        entity_type="PROFILE",
        entity_id=user_id,
        details={"email": payload.email.strip(), "ip": client_ip},
        ip_address=client_ip,
    )

    access_token = create_access_token(
        data={"sub": user_id, "username": username, "role": "USER"}
    )
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": {
            "id": user_id,
            "username": username,
            "full_name": payload.full_name.strip(),
            "email": payload.email.strip(),
            "phone": payload.phone.strip(),
            "role": "USER",
            "must_change_password": False,
        },
    }


@router.post("/register-applicant", status_code=status.HTTP_201_CREATED)
def register_applicant_alias(payload: ApplicantRegisterRequest, request: Request):
    """Backward-compatible applicant registration alias that creates a USER account."""
    mapped = UserRegisterRequest(
        username=payload.username,
        password=payload.password,
        full_name=payload.full_name,
        email=payload.email or f"{payload.username.strip()}@example.invalid",
        phone=payload.phone or "0000000000",
        residential_address=getattr(payload, "residential_address", "") or "",
    )
    return register_user(mapped, request)


@router.post("/register-personnel")
def register_personnel_retired():
    """Retired legacy military registration endpoint."""
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Legacy military personnel registration has been retired. Use /api/auth/register.",
    )


@router.get("/me")
def get_current_user_profile(current_user: Dict[str, Any] = Depends(get_current_user)):
    """Return the authenticated user's profile."""
    return _build_user_payload(current_user)


@router.patch("/me")
def update_current_user_profile(
    payload: UserProfileUpdate,
    current_user: Dict[str, Any] = Depends(get_current_user),
):
    """Update the authenticated user's profile details."""
    now = datetime.now(timezone.utc).isoformat()
    with get_db() as conn:
        cursor = conn.cursor()
        if payload.email is not None:
            cursor.execute(
                "SELECT id FROM profiles WHERE LOWER(email) = LOWER(?) AND id != ?",
                (payload.email.strip(), current_user["id"]),
            )
            if cursor.fetchone():
                raise HTTPException(status_code=409, detail="Email is already in use by another account.")

        cursor.execute(
            """
            UPDATE profiles
            SET full_name = COALESCE(?, full_name),
                email = COALESCE(?, email),
                phone = COALESCE(?, phone),
                updated_at = ?
            WHERE id = ?
            """,
            (
                payload.full_name.strip() if payload.full_name is not None else None,
                payload.email.strip() if payload.email is not None else None,
                payload.phone.strip() if payload.phone is not None else None,
                now,
                current_user["id"],
            ),
        )
        cursor.execute("SELECT * FROM profiles WHERE id = ?", (current_user["id"],))
        updated = dict(cursor.fetchone())

    log_audit(
        event_type="PROFILE_UPDATED",
        actor_id=current_user["id"],
        actor_email=updated.get("email"),
        actor_role=current_user["role"],
        entity_type="PROFILE",
        entity_id=current_user["id"],
    )
    return _build_user_payload(updated)


# ==============================================================================
# Central Admin TOTP MFA Endpoints
# ==============================================================================

@router.get("/mfa/status")
def get_admin_mfa_status(current_user: Dict[str, Any] = Depends(require_admin)):
    """Check whether TOTP MFA is enabled for the current Central Admin."""
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT is_enabled, enabled_at, updated_at FROM admin_mfa_settings WHERE user_id = ?",
            (current_user["id"],),
        )
        row = cursor.fetchone()
    if not row:
        return {"is_enabled": False, "enabled_at": None}
    return {
        "is_enabled": bool(row["is_enabled"]),
        "enabled_at": row["enabled_at"],
    }


@router.post("/mfa/setup")
def setup_admin_mfa(current_user: Dict[str, Any] = Depends(require_admin)):
    """Generate a new TOTP secret and one-time recovery codes for the Central Admin."""
    now = datetime.now(timezone.utc).isoformat()
    secret = generate_totp_secret()
    encrypted_secret = encrypt_mfa_secret(secret)
    plaintext_codes, hashed_codes = generate_recovery_codes(8)
    uri = get_provisioning_uri(secret, current_user["username"])

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT user_id FROM admin_mfa_settings WHERE user_id = ?",
            (current_user["id"],),
        )
        if cursor.fetchone():
            cursor.execute(
                """
                UPDATE admin_mfa_settings
                SET totp_secret_encrypted = ?, recovery_codes_hashes_json = ?, is_enabled = FALSE, updated_at = ?
                WHERE user_id = ?
                """,
                (encrypted_secret, json.dumps(hashed_codes), now, current_user["id"]),
            )
        else:
            cursor.execute(
                """
                INSERT INTO admin_mfa_settings (
                    user_id, totp_secret_encrypted, recovery_codes_hashes_json, is_enabled, updated_at
                ) VALUES (?, ?, ?, FALSE, ?)
                """,
                (current_user["id"], encrypted_secret, json.dumps(hashed_codes), now),
            )

    log_audit(
        event_type="MFA_SETUP_INITIATED",
        actor_id=current_user["id"],
        actor_email=current_user.get("email"),
        actor_role=current_user["role"],
        entity_type="PROFILE",
        entity_id=current_user["id"],
    )
    return {
        "secret": secret,
        "provisioning_uri": uri,
        "recovery_codes": plaintext_codes,
    }


@router.post("/mfa/enable")
def enable_admin_mfa(payload: MFASetupVerifyRequest, current_user: Dict[str, Any] = Depends(require_admin)):
    """Verify initial TOTP code and activate MFA for the Central Admin."""
    now = datetime.now(timezone.utc).isoformat()
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM admin_mfa_settings WHERE user_id = ?",
            (current_user["id"],),
        )
        row = cursor.fetchone()
        if not row:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="MFA setup has not been initiated.",
            )
        secret = decrypt_mfa_secret(row["totp_secret_encrypted"])
        if not verify_totp_code(secret, payload.code):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid verification code.",
            )
        cursor.execute(
            "UPDATE admin_mfa_settings SET is_enabled = TRUE, enabled_at = ?, updated_at = ? WHERE user_id = ?",
            (now, now, current_user["id"]),
        )

    log_audit(
        event_type="MFA_ENABLED",
        actor_id=current_user["id"],
        actor_email=current_user.get("email"),
        actor_role=current_user["role"],
        entity_type="PROFILE",
        entity_id=current_user["id"],
    )
    return {"is_enabled": True, "message": "TOTP MFA enabled successfully."}


@router.post("/mfa/verify")
def verify_admin_mfa_login(payload: MFALoginVerifyRequest, request: Request):
    """Exchange an MFA challenge token + TOTP or recovery code for a full access token."""
    client_ip = get_client_ip(request)
    check_rate_limit(f"login:{client_ip}", settings.RATE_LIMIT_LOGIN_PER_MIN, 60)

    decoded = decode_access_token(payload.mfa_challenge_token)
    if not decoded or decoded.get("token_type") != "mfa_challenge":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired MFA challenge token.",
        )

    user_id = decoded.get("sub")
    now = datetime.now(timezone.utc).isoformat()

    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM profiles WHERE id = ? AND is_active = TRUE", (user_id,))
        user_row = cursor.fetchone()
        if not user_row or (user_row["role"] or "").upper() != "CENTRAL_ADMIN":
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Admin account unavailable.")

        cursor.execute("SELECT * FROM admin_mfa_settings WHERE user_id = ?", (user_id,))
        mfa_row = cursor.fetchone()
        if not mfa_row or not bool(mfa_row["is_enabled"]):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="MFA is not enabled.")

        if payload.use_recovery_code:
            hashes_raw = mfa_row["recovery_codes_hashes_json"]
            stored_hashes = json.loads(hashes_raw) if isinstance(hashes_raw, str) else (hashes_raw or [])
            matched, remaining = verify_and_consume_recovery_code(payload.code, stored_hashes)
            if not matched:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid recovery code.")
            cursor.execute(
                "UPDATE admin_mfa_settings SET recovery_codes_hashes_json = ?, updated_at = ? WHERE user_id = ?",
                (json.dumps(remaining), now, user_id),
            )
            method = "recovery_code"
        else:
            secret = decrypt_mfa_secret(mfa_row["totp_secret_encrypted"])
            if not verify_totp_code(secret, payload.code):
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid TOTP code.")
            method = "totp"

        user = dict(user_row)
        access_token = create_access_token(
            data={"sub": user["id"], "username": user["username"], "role": user["role"]}
        )

        log_audit(
            event_type="USER_LOGIN_MFA_VERIFIED",
            actor_id=user["id"],
            actor_email=user.get("email"),
            actor_role=user["role"],
            entity_type="PROFILE",
            entity_id=user["id"],
            details={"method": method, "ip": client_ip},
            ip_address=client_ip,
        )
        return {
            "mfa_required": False,
            "access_token": access_token,
            "token_type": "bearer",
            "user": _build_user_payload(user),
        }


@router.post("/mfa/disable")
def disable_admin_mfa(payload: MFADisableRequest, current_user: Dict[str, Any] = Depends(require_admin)):
    """Disable TOTP MFA after verifying a valid TOTP code."""
    now = datetime.now(timezone.utc).isoformat()
    with get_db() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM admin_mfa_settings WHERE user_id = ?", (current_user["id"],))
        mfa_row = cursor.fetchone()
        if not mfa_row or not bool(mfa_row["is_enabled"]):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="MFA is not currently enabled.")

        secret = decrypt_mfa_secret(mfa_row["totp_secret_encrypted"])
        if not verify_totp_code(secret, payload.code):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid TOTP code.")

        cursor.execute(
            "UPDATE admin_mfa_settings SET is_enabled = FALSE, updated_at = ? WHERE user_id = ?",
            (now, current_user["id"]),
        )

    log_audit(
        event_type="MFA_DISABLED",
        actor_id=current_user["id"],
        actor_email=current_user.get("email"),
        actor_role=current_user["role"],
        entity_type="PROFILE",
        entity_id=current_user["id"],
    )
    return {"is_enabled": False, "message": "TOTP MFA disabled."}

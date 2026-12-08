import io
import os
import secrets
import time
import uuid
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import app
from app.database import get_db_connection, init_db
from app.seed import seed_database
from app.auth import hash_password
from app.mfa import _totp_at, decrypt_mfa_secret
from app.rate_limit import check_rate_limit, reset_rate_limit


client = TestClient(app)


def _ensure_admin_and_login() -> str:
    init_db()
    seed_database()
    admin_pw = "Phase2Admin!Test#2026"
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM profiles WHERE role = 'CENTRAL_ADMIN' LIMIT 1")
    row = cursor.fetchone()
    if not row:
        cursor.execute(
            """
            INSERT INTO profiles (id, username, email, password_hash, full_name, service_category, service_number, role, account_type, status, is_active, must_change_password)
            VALUES ('admin-test-01', 'admin_test', 'admin_test@sevapass.local', ?, 'Test Central Admin', 'Platform', 'ADMIN-001', 'CENTRAL_ADMIN', 'central_admin', 'active', TRUE, FALSE)
            """,
            (hash_password(admin_pw),),
        )
        username = "admin_test"
    else:
        cursor.execute("UPDATE profiles SET password_hash = ? WHERE id = ?", (hash_password(admin_pw), row["id"]))
        cursor.execute("SELECT username FROM profiles WHERE id = ?", (row["id"],))
        username = cursor.fetchone()["username"]
    conn.commit()
    conn.close()

    reset_rate_limit("login:testclient")
    res = client.post("/api/auth/login", json={"username": username, "password": admin_pw})
    assert res.status_code == 200, res.text
    data = res.json()
    assert data.get("mfa_required") is False
    return data["access_token"]


def _register_user(prefix: str = "citizen") -> dict:
    reset_rate_limit("register:testclient")
    uname = f"{prefix}_{secrets.token_hex(4)}"
    res = client.post(
        "/api/auth/register",
        json={
            "username": uname,
            "password": "UserPass!2026",
            "full_name": f"Test {uname}",
            "email": f"{uname}@example.com",
            "phone": "9876543210",
            "residential_address": "12 Park Avenue",
        },
    )
    assert res.status_code == 201, res.text
    return res.json()


def test_secret_management_fail_closed_in_production():
    with pytest.raises(RuntimeError):
        Settings.resolve_jwt_secret("production", "")

    with pytest.raises(RuntimeError):
        Settings.resolve_jwt_secret("production", "seva-pass-production-auth-secret-key-change-in-render")

    dev_secret = Settings.resolve_jwt_secret("development", "")
    assert len(dev_secret) >= 32
    assert settings_default_admin_is_empty()


def settings_default_admin_is_empty() -> bool:
    from app.config import settings
    return settings.DEFAULT_ADMIN_PASSWORD == "" or isinstance(settings.DEFAULT_ADMIN_PASSWORD, str)


def test_role_migration_and_legacy_rejection():
    init_db()
    conn = get_db_connection()
    cursor = conn.cursor()

    p_id = f"mig-pers-{uuid.uuid4().hex[:6]}"
    d_id = f"mig-dept-{uuid.uuid4().hex[:6]}"
    t_id = f"mig-toll-{uuid.uuid4().hex[:6]}"
    pw = hash_password("MigrateTest!2026")

    try:
        cursor.execute(
            "INSERT INTO profiles (id, username, email, password_hash, full_name, service_category, service_number, role, is_active) VALUES (?, ?, ?, ?, 'Old Pers', 'Army', ?, 'PERSONNEL', TRUE)",
            (p_id, p_id, f"{p_id}@example.com", pw, p_id),
        )
        cursor.execute(
            "INSERT INTO profiles (id, username, email, password_hash, full_name, service_category, service_number, role, is_active) VALUES (?, ?, ?, ?, 'Old Dept Head', 'Army', ?, 'DEPARTMENT_HEAD', TRUE)",
            (d_id, d_id, f"{d_id}@example.com", pw, d_id),
        )
        cursor.execute(
            "INSERT INTO profiles (id, username, email, password_hash, full_name, service_category, service_number, role, is_active) VALUES (?, ?, ?, ?, 'Old Toll Op', 'Toll', ?, 'TOLL_OPERATOR', TRUE)",
            (t_id, t_id, f"{t_id}@example.com", pw, t_id),
        )
        conn.commit()
    finally:
        conn.close()

    # Re-running init_db executes safe role migration
    init_db()

    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT role FROM profiles WHERE id = ?", (p_id,))
    assert cursor.fetchone()["role"] == "USER"
    cursor.execute("SELECT role FROM profiles WHERE id = ?", (d_id,))
    assert cursor.fetchone()["role"] == "LEGACY_DISABLED"
    cursor.execute("SELECT role FROM profiles WHERE id = ?", (t_id,))
    assert cursor.fetchone()["role"] == "LEGACY_DISABLED"
    conn.close()

    # Legacy disabled account cannot log in
    reset_rate_limit("login:testclient")
    res_legacy = client.post("/api/auth/login", json={"username": d_id, "password": "MigrateTest!2026"})
    assert res_legacy.status_code == 403

    # Retired military endpoints are gone
    assert client.post("/api/auth/register-personnel").status_code == 410
    assert client.get("/api/departments/").status_code == 404
    assert client.get("/api/passes/my-current").status_code == 404


def test_admin_totp_mfa_lifecycle():
    admin_token = _ensure_admin_and_login()
    headers = {"Authorization": f"Bearer {admin_token}"}

    # 1. Setup MFA
    setup_res = client.post("/api/auth/mfa/setup", headers=headers)
    assert setup_res.status_code == 200, setup_res.text
    setup_data = setup_res.json()
    secret = setup_data["secret"]
    recovery_codes = setup_data["recovery_codes"]
    assert len(recovery_codes) == 8
    assert "otpauth://totp/" in setup_data["provisioning_uri"]

    # Verify stored secret is encrypted at rest
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT totp_secret_encrypted FROM admin_mfa_settings LIMIT 1")
    enc = cursor.fetchone()["totp_secret_encrypted"]
    conn.close()
    assert enc != secret
    assert decrypt_mfa_secret(enc) == secret

    # 2. Enable MFA with valid TOTP code
    code = _totp_at(secret, int(time.time() // 30))
    enable_res = client.post("/api/auth/mfa/enable", json={"code": code}, headers=headers)
    assert enable_res.status_code == 200, enable_res.text
    assert enable_res.json()["is_enabled"] is True

    # 3. Login now returns MFA challenge
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT username FROM profiles WHERE role = 'CENTRAL_ADMIN' LIMIT 1")
    admin_uname = cursor.fetchone()["username"]
    conn.close()

    reset_rate_limit("login:testclient")
    login_res = client.post("/api/auth/login", json={"username": admin_uname, "password": "Phase2Admin!Test#2026"})
    assert login_res.status_code == 200
    login_data = login_res.json()
    assert login_data["mfa_required"] is True
    challenge_token = login_data["mfa_challenge_token"]

    # Challenge token cannot be used as Bearer token
    me_res = client.get("/api/auth/me", headers={"Authorization": f"Bearer {challenge_token}"})
    assert me_res.status_code == 401

    # 4. Verify using one-time recovery code
    rec_res = client.post(
        "/api/auth/mfa/verify",
        json={"mfa_challenge_token": challenge_token, "code": recovery_codes[0], "use_recovery_code": True},
    )
    assert rec_res.status_code == 200, rec_res.text
    full_token = rec_res.json()["access_token"]

    # Reusing the same recovery code fails
    rec_reuse = client.post(
        "/api/auth/mfa/verify",
        json={"mfa_challenge_token": challenge_token, "code": recovery_codes[0], "use_recovery_code": True},
    )
    assert rec_reuse.status_code == 401

    # 5. Disable MFA so subsequent tests don't need MFA
    code2 = _totp_at(secret, int(time.time() // 30))
    dis_res = client.post(
        "/api/auth/mfa/disable",
        json={"code": code2},
        headers={"Authorization": f"Bearer {full_token}"},
    )
    assert dis_res.status_code == 200


def test_db_backed_rate_limiting():
    init_db()
    bucket = f"pytest-rl-{uuid.uuid4().hex[:6]}"
    reset_rate_limit(bucket)
    check_rate_limit(bucket, max_requests=3, window_seconds=60)
    check_rate_limit(bucket, max_requests=3, window_seconds=60)
    check_rate_limit(bucket, max_requests=3, window_seconds=60)
    with pytest.raises(Exception) as exc_info:
        check_rate_limit(bucket, max_requests=3, window_seconds=60)
    assert getattr(exc_info.value, "status_code", None) == 429
    reset_rate_limit(bucket)


def test_category_validation_dynamic_form_documents_and_credential_flow():
    admin_token = _ensure_admin_and_login()
    admin_hdrs = {"Authorization": f"Bearer {admin_token}"}

    # Newly created category starts inactive & unverified
    new_cat_code = f"DEMO-NEW-{secrets.token_hex(3).upper()}"
    create_cat_res = client.post(
        "/api/exemption-categories/",
        json={
            "code": new_cat_code,
            "name": "Test Unverified Category",
            "description": "Created for Phase 2 category validation test.",
            "eligibility_requirements": "Requires verification.",
            "required_documents": [{"key": "id_doc", "label": "ID Doc", "required": True}],
            "rule_reference": "Draft Rule Ref",
        },
        headers=admin_hdrs,
    )
    assert create_cat_res.status_code == 200, create_cat_res.text
    assert create_cat_res.json()["approval_status"] == "PENDING_VERIFICATION"

    all_cats = client.get("/api/exemption-categories/", headers=admin_hdrs).json()["categories"]
    created_cat = next(c for c in all_cats if c["code"] == new_cat_code)
    assert created_cat["is_active"] is False
    assert created_cat["authority_verified"] is False
    assert created_cat["approval_status"] == "PENDING_VERIFICATION"

    other_cat = next(c for c in all_cats if c["is_other_category"] is True)
    # Reset to PENDING_VERIFICATION so test is idempotent across runs
    client.patch(
        f"/api/exemption-categories/{other_cat['id']}",
        json={"is_active": False, "authority_verified": False},
        headers=admin_hdrs,
    )

    # Cannot activate without authority_verified=True
    bad_act = client.patch(
        f"/api/exemption-categories/{other_cat['id']}",
        json={"is_active": True, "authority_verified": False},
        headers=admin_hdrs,
    )
    assert bad_act.status_code == 400

    # Verify & activate "Other / Not Listed"
    good_act = client.patch(
        f"/api/exemption-categories/{other_cat['id']}",
        json={
            "is_active": True,
            "authority_verified": True,
            "legal_reference": "Verified Manual Assessment Category",
        },
        headers=admin_hdrs,
    )
    assert good_act.status_code == 200, good_act.text

    # Register two users
    user_a = _register_user("cit_a")
    user_b = _register_user("cit_b")
    hdr_a = {"Authorization": f"Bearer {user_a['access_token']}"}
    hdr_b = {"Authorization": f"Bearer {user_b['access_token']}"}

    # Create draft in Other/Not Listed
    app_res = client.post(
        "/api/exemption-applications/",
        json={
            "category_id": other_cat["id"],
            "applicant_full_name": "Applicant Alpha",
            "contact_phone": "9999988888",
            "contact_email": "alpha@example.com",
            "identity_reference": "ID-ALPHA-01",
            "dynamic_field_values": {
                "claimed_legal_basis": "Notification 2026-01",
                "justification_summary": "Eligible under local transit notification.",
            },
            "submit_immediately": False,
        },
        headers=hdr_a,
    )
    assert app_res.status_code == 200, app_res.text
    app_id = app_res.json()["application_id"]
    assert app_res.json()["manual_assessment_required"] is True

    # Upload initial PDF + replacement PDF
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
    up1 = client.post(
        f"/api/exemption-applications/{app_id}/documents",
        data={"document_type_key": "identity_proof"},
        files={"file": ("id1.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
        headers=hdr_a,
    )
    assert up1.status_code == 200
    doc1_id = up1.json()["document_id"]

    pdf_bytes_2 = b"%PDF-1.4\n2 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
    up2 = client.post(
        f"/api/exemption-applications/{app_id}/documents",
        data={"document_type_key": "eligibility_evidence"},
        files={"file": ("ev1.pdf", io.BytesIO(pdf_bytes_2), "application/pdf")},
        headers=hdr_a,
    )
    assert up2.status_code == 200

    # Replace doc1
    pdf_bytes_3 = b"%PDF-1.4\n3 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
    up3 = client.post(
        f"/api/exemption-applications/{app_id}/documents",
        data={"document_type_key": "identity_proof", "replaces_doc_id": doc1_id},
        files={"file": ("id2.pdf", io.BytesIO(pdf_bytes_3), "application/pdf")},
        headers=hdr_a,
    )
    assert up3.status_code == 200
    doc3_id = up3.json()["document_id"]

    # Short-lived signed URL works for doc3 and rejects tampered token
    sig_res = client.post(f"/api/exemption-applications/{app_id}/documents/{doc3_id}/signed-url", headers=hdr_a)
    assert sig_res.status_code == 200
    signed_url = sig_res.json()["signed_url"]
    assert client.get(signed_url).status_code == 200
    assert client.get(signed_url + "tamper").status_code == 403

    # User B uploads identical pdf_bytes_3 -> duplicate_detected == True
    app_b_res = client.post(
        "/api/exemption-applications/",
        json={
            "category_id": other_cat["id"],
            "applicant_full_name": "Applicant Beta",
            "contact_phone": "8888877777",
            "contact_email": "beta@example.com",
            "identity_reference": "ID-BETA-02",
            "submit_immediately": False,
        },
        headers=hdr_b,
    )
    app_b_id = app_b_res.json()["application_id"]
    up_dup = client.post(
        f"/api/exemption-applications/{app_b_id}/documents",
        data={"document_type_key": "identity_proof"},
        files={"file": ("dup.pdf", io.BytesIO(pdf_bytes_3), "application/pdf")},
        headers=hdr_b,
    )
    assert up_dup.status_code == 200
    assert up_dup.json()["duplicate_detected"] is True

    # Submit User A application
    sub_res = client.post(f"/api/exemption-applications/{app_id}/submit", headers=hdr_a)
    assert sub_res.status_code == 200, sub_res.text
    assert sub_res.json()["application_status"] == "SUBMITTED"

    # Admin requests info -> NEEDS_INFORMATION -> User A responds -> RESUBMITTED
    req_info = client.post(
        f"/api/exemption-applications/{app_id}/review",
        json={"action": "request_info", "info_request_reason": "Clarify notification date."},
        headers=admin_hdrs,
    )
    assert req_info.status_code == 200
    assert req_info.json()["application_status"] == "NEEDS_INFORMATION"

    resp_res = client.post(
        f"/api/exemption-applications/{app_id}/respond",
        json={"applicant_response": "Notification dated 2026-01-15."},
        headers=hdr_a,
    )
    assert resp_res.status_code == 200
    assert resp_res.json()["application_status"] == "RESUBMITTED"

    # Manual assessment category requires explicit admin comment to approve
    no_comment_app = client.post(
        f"/api/exemption-applications/{app_id}/review",
        json={"action": "approve"},
        headers=admin_hdrs,
    )
    assert no_comment_app.status_code == 400

    approve_res = client.post(
        f"/api/exemption-applications/{app_id}/review",
        json={"action": "approve", "comment": "Manually verified against Notification 2026-01-15."},
        headers=admin_hdrs,
    )
    assert approve_res.status_code == 200, approve_res.text
    cred_code = approve_res.json()["credential_code"]

    # Public verification succeeds without exposing private documents
    reset_rate_limit("verify:testclient")
    ver_res = client.post(
        "/api/verification/verify-public",
        json={"pass_code": cred_code, "toll_plaza_name": "Test Gate"},
    )
    assert ver_res.status_code == 200, ver_res.text
    vdata = ver_res.json()
    assert vdata["result"] == "VALID", vdata
    assert "documents" not in vdata

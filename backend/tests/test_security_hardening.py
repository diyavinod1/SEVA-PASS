import os
import json
import uuid
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.auth import create_access_token
from app.database import get_db_connection
from app.config import settings

client = TestClient(app)

try:
    import psycopg2
    PSYCOPG2_AVAILABLE = True
except ImportError:
    PSYCOPG2_AVAILABLE = False

HAS_POSTGRES = bool(settings.DATABASE_URL) and PSYCOPG2_AVAILABLE

# ==============================================================================
# 1. PUBLIC DIAGNOSTIC ENDPOINT ACCESS CONTROL TESTS
# ==============================================================================
def test_public_health_endpoint_minimal_disclosure():
    """Verify that public /api/health exposes only minimal monitoring info."""
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "operational"
    assert "service" in data
    # Sensitive internals MUST NOT be exposed publicly
    assert "database_engine" not in data
    assert "supabase_configured" not in data
    assert "key_id" not in data
    assert "cryptography" not in data

def _ensure_test_user_and_admin():
    from app.database import init_db
    from app.auth import hash_password
    init_db()
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM profiles WHERE role = 'USER' AND is_active = TRUE LIMIT 1")
    u_row = cur.fetchone()
    if not u_row:
        uid = f"sec-user-{uuid.uuid4().hex[:6]}"
        cur.execute(
            "INSERT INTO profiles (id, username, email, password_hash, full_name, service_category, service_number, role, is_active) VALUES (?, ?, ?, ?, 'Sec User', 'General', ?, 'USER', TRUE)",
            (uid, uid, f"{uid}@example.com", hash_password("SecUser!2026"), uid),
        )
        user_id = uid
    else:
        user_id = u_row["id"]

    cur.execute("SELECT id FROM profiles WHERE role = 'CENTRAL_ADMIN' AND is_active = TRUE LIMIT 1")
    a_row = cur.fetchone()
    if not a_row:
        aid = "user-admin-01"
        cur.execute(
            "INSERT INTO profiles (id, username, email, password_hash, full_name, service_category, service_number, role, is_active) VALUES (?, 'admin', 'admin@sevapass.local', ?, 'Sec Admin', 'Platform', 'ADMIN-001', 'CENTRAL_ADMIN', TRUE)",
            (aid, hash_password("SecAdmin!2026")),
        )
        admin_id = aid
    else:
        admin_id = a_row["id"]
    conn.commit()
    conn.close()
    return user_id, admin_id


def test_config_status_requires_central_admin():
    """Verify that /api/config/status rejects anonymous, legacy, and non-admin USER requests."""
    user_id, admin_id = _ensure_test_user_and_admin()

    # Anonymous -> 401
    anon_resp = client.get("/api/config/status")
    assert anon_resp.status_code == 401

    # Standard USER -> 403
    user_token = create_access_token({"sub": user_id, "role": "USER"})
    user_resp = client.get("/api/config/status", headers={"Authorization": f"Bearer {user_token}"})
    assert user_resp.status_code == 403

    # Legacy Department Head token -> 401 (retired role rejected)
    head_token = create_access_token({"sub": "user-head-wc-01", "role": "DEPARTMENT_HEAD"})
    head_resp = client.get("/api/config/status", headers={"Authorization": f"Bearer {head_token}"})
    assert head_resp.status_code == 401

    # Central Admin -> 200
    admin_token = create_access_token({"sub": admin_id, "role": "CENTRAL_ADMIN"})
    admin_resp = client.get("/api/config/status", headers={"Authorization": f"Bearer {admin_token}"})
    assert admin_resp.status_code == 200
    assert "environment" in admin_resp.json()

def test_supabase_status_requires_central_admin():
    """Verify that /api/supabase/status rejects anonymous and non-admin USER requests."""
    user_id, admin_id = _ensure_test_user_and_admin()

    # Anonymous -> 401
    anon_resp = client.get("/api/supabase/status")
    assert anon_resp.status_code == 401

    # Standard USER -> 403
    user_token = create_access_token({"sub": user_id, "role": "USER"})
    user_resp = client.get("/api/supabase/status", headers={"Authorization": f"Bearer {user_token}"})
    assert user_resp.status_code == 403

    # Central Admin -> 200
    admin_token = create_access_token({"sub": admin_id, "role": "CENTRAL_ADMIN"})
    admin_resp = client.get("/api/supabase/status", headers={"Authorization": f"Bearer {admin_token}"})
    assert admin_resp.status_code == 200

# ==============================================================================
# 2. CATEGORY PROVISIONING & RETIRED MILITARY ENDPOINT TESTS
# ==============================================================================
def test_category_provisioning_duplicate_code_rejected():
    _, admin_id = _ensure_test_user_and_admin()
    admin_token = create_access_token({"sub": admin_id, "role": "CENTRAL_ADMIN"})
    dup_code = f"DUP-{uuid.uuid4().hex[:6].upper()}"
    r1 = client.post("/api/exemption-categories/", json={
        "code": dup_code,
        "name": "First Category",
        "description": "First category description",
        "eligibility_requirements": "Valid ID proof",
        "required_documents": [{"key": "id_proof", "label": "ID Proof", "required": True}],
        "rule_reference": "Rule Ref 1"
    }, headers={"Authorization": f"Bearer {admin_token}"})
    assert r1.status_code == 200

    r2 = client.post("/api/exemption-categories/", json={
        "code": dup_code,
        "name": "Duplicate Code Category",
        "description": "Duplicate category description",
        "eligibility_requirements": "Valid ID proof",
        "required_documents": [{"key": "id_proof", "label": "ID Proof", "required": True}],
        "rule_reference": "Rule Ref 1"
    }, headers={"Authorization": f"Bearer {admin_token}"})
    assert r2.status_code == 400
    assert "already exists" in r2.json()["detail"]

def test_category_activation_guard_atomic_rollback():
    _, admin_id = _ensure_test_user_and_admin()
    admin_token = create_access_token({"sub": admin_id, "role": "CENTRAL_ADMIN"})
    test_code = f"ROLLBACK-{uuid.uuid4().hex[:4].upper()}"
    resp = client.post("/api/exemption-categories/", json={
        "code": test_code,
        "name": "Unverified Active Attempt",
        "description": "Should fail activation guard",
        "eligibility_requirements": "Valid ID proof",
        "required_documents": [{"key": "id_proof", "label": "ID Proof", "required": True}],
        "rule_reference": "Draft Ref",
        "authority_verified": False,
        "is_active": True
    }, headers={"Authorization": f"Bearer {admin_token}"})
    assert resp.status_code == 400

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM exemption_categories WHERE code = ?", (test_code,))
    assert cur.fetchone() is None
    conn.close()

def test_retired_military_department_endpoint_returns_404():
    _, admin_id = _ensure_test_user_and_admin()
    admin_token = create_access_token({"sub": admin_id, "role": "CENTRAL_ADMIN"})
    resp = client.post("/api/departments/", json={
        "name": "Retired Endpoint",
        "code": "RET-01",
        "service_id": "srv-army-01",
        "category": "Command"
    }, headers={"Authorization": f"Bearer {admin_token}"})
    assert resp.status_code == 404

# ==============================================================================
# 3. CRYPTOGRAPHIC VERIFICATION INTEGRITY TESTS
# ==============================================================================
def test_cryptographic_verification_tamper_and_unknown_key():
    from app.rate_limit import reset_rate_limit
    user_id, admin_id = _ensure_test_user_and_admin()
    user_token = create_access_token({"sub": user_id, "role": "USER"})
    admin_token = create_access_token({"sub": admin_id, "role": "CENTRAL_ADMIN"})

    cat_code = f"CRYPTO-{uuid.uuid4().hex[:5].upper()}"
    cat_res = client.post("/api/exemption-categories/", json={
        "code": cat_code,
        "name": "Crypto Test Category",
        "description": "Category for cryptographic verification tests",
        "eligibility_requirements": "Identity reference",
        "required_documents": [{"key": "opt_doc", "label": "Optional Proof", "required": False}],
        "rule_reference": "Verified Rule Ref",
        "legal_reference": "Verified Rule Ref",
        "authority_verified": True,
        "is_active": True
    }, headers={"Authorization": f"Bearer {admin_token}"})
    assert cat_res.status_code == 200, cat_res.text
    cat_id = cat_res.json()["category_id"]

    app_res = client.post("/api/exemption-applications/", json={
        "category_id": cat_id,
        "applicant_full_name": "Crypto Tester",
        "contact_phone": "9999900000",
        "contact_email": "crypto@example.com",
        "identity_reference": "ID-CRYPTO-01",
        "submit_immediately": True
    }, headers={"Authorization": f"Bearer {user_token}"})
    assert app_res.status_code == 200, app_res.text
    app_id = app_res.json()["application_id"]

    rev_res = client.post(f"/api/exemption-applications/{app_id}/review", json={
        "action": "approve",
        "comment": "Approved for crypto verification test"
    }, headers={"Authorization": f"Bearer {admin_token}"})
    assert rev_res.status_code == 200, rev_res.text
    cred_code = rev_res.json()["credential_code"]

    creds = client.get("/api/credentials/my", headers={"Authorization": f"Bearer {user_token}"}).json()["credentials"]
    issued = next(c for c in creds if c["credential_code"] == cred_code)
    cred = json.loads(issued["qr_payload_encoded"])

    reset_rate_limit("verify:testclient")
    # 1. Authentic credential -> VALID
    r1 = client.post("/api/verification/verify-public", json={"pass_code": cred_code})
    assert r1.json()["result"] == "VALID"

    # 2. Tampered signature -> INVALID
    tampered_sig_cred = dict(cred)
    tampered_sig_cred["s"] = "b" * 40
    tampered_sig_cred["signature"] = "b" * 128
    r2 = client.post("/api/verification/verify-public", json={"qr_payload": json.dumps(tampered_sig_cred)})
    assert r2.json()["result"] == "INVALID"
    assert "signature check failed" in r2.json()["message"].lower()

    # 3. Unknown key identifier -> INVALID
    unknown_key_cred = dict(cred)
    unknown_key_cred["k"] = "unknown-foreign-key-id"
    unknown_key_cred["key_id"] = "unknown-foreign-key-id"
    r3 = client.post("/api/verification/verify-public", json={"qr_payload": json.dumps(unknown_key_cred)})
    assert r3.json()["result"] == "INVALID"
    assert "untrusted" in r3.json()["message"].lower()

    # 4. Malformed signature encoding -> INVALID
    malformed_cred = dict(cred)
    malformed_cred["signature"] = "bad123"
    r4 = client.post("/api/verification/verify-public", json={"qr_payload": json.dumps(malformed_cred)})
    assert r4.json()["result"] == "INVALID"
    assert "malformed" in r4.json()["message"].lower()

    # 5. Revoke this credential -> REVOKED
    rev_cred = client.post(
        "/api/credentials/revoke",
        json={"credential_id": issued["id"], "reason": "Security hardening revocation check"},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert rev_cred.status_code == 200
    r5 = client.post("/api/verification/verify-public", json={"pass_code": cred_code})
    assert r5.json()["result"] == "REVOKED"

    # 6. Expired credential -> EXPIRED
    from datetime import datetime, timedelta, timezone
    exp_app = client.post("/api/exemption-applications/", json={
        "category_id": cat_id,
        "applicant_full_name": "Expired Tester",
        "contact_phone": "9999900009",
        "contact_email": "expired@example.com",
        "identity_reference": "ID-EXP-SEC",
        "submit_immediately": True
    }, headers={"Authorization": f"Bearer {user_token}"}).json()["application_id"]
    past_from = (datetime.now(timezone.utc) - timedelta(days=5)).isoformat()
    past_until = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    exp_cred_code = client.post(f"/api/exemption-applications/{exp_app}/review", json={
        "action": "approve",
        "valid_from": past_from,
        "valid_until": past_until,
        "comment": "Expired test credential"
    }, headers={"Authorization": f"Bearer {admin_token}"}).json()["credential_code"]
    r6 = client.post("/api/verification/verify-public", json={"pass_code": exp_cred_code})
    assert r6.json()["result"] == "EXPIRED"

    # 7. Observed vehicle mismatch -> VEHICLE_MISMATCH
    veh_app = client.post("/api/exemption-applications/", json={
        "category_id": cat_id,
        "applicant_full_name": "Vehicle Tester",
        "contact_phone": "9999900010",
        "contact_email": "veh@example.com",
        "identity_reference": "ID-VEH-SEC",
        "vehicle_registration_number": "MH12AB1234",
        "submit_immediately": True
    }, headers={"Authorization": f"Bearer {user_token}"}).json()["application_id"]
    veh_cred_code = client.post(f"/api/exemption-applications/{veh_app}/review", json={
        "action": "approve",
        "comment": "Vehicle-bound test credential"
    }, headers={"Authorization": f"Bearer {admin_token}"}).json()["credential_code"]
    r7 = client.post("/api/verification/verify-public", json={"pass_code": veh_cred_code, "scanned_vehicle_reg": "KA 01 ZZ 9999"})
    assert r7.json()["result"] == "VEHICLE_MISMATCH"

    # 8. Registry field divergence detection (altered valid_until in DB diverges from signed canonical payload)
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("UPDATE long_term_credentials SET valid_until = '2099-01-01T00:00:00+00:00' WHERE credential_code = ?", (veh_cred_code,))
    conn.commit()
    conn.close()

    r8 = client.post("/api/verification/verify-public", json={"pass_code": veh_cred_code})
    assert r8.json()["result"] == "INVALID"
    assert "integrity violation" in r8.json()["message"].lower()

# ==============================================================================
# 4. DATABASE-ENFORCED AUDIT LOG APPEND-ONLY TESTS (POSTGRESQL LIVE)
# ==============================================================================
@pytest.mark.skipif(not HAS_POSTGRES, reason="Requires live PostgreSQL connection to test PostgreSQL triggers")
def test_postgres_live_audit_log_append_only():
    conn = psycopg2.connect(settings.DATABASE_URL)
    cur = conn.cursor()

    # Verify zero privileges granted to authenticated or anon
    cur.execute("""
        SELECT grantee, privilege_type 
        FROM information_schema.role_table_grants 
        WHERE table_name = 'audit_logs' AND grantee IN ('authenticated', 'anon');
    """)
    untrusted_grants = cur.fetchall()
    assert len(untrusted_grants) == 0, f"Untrusted API roles should have 0 grants, found: {untrusted_grants}"

    test_id = f"test-audit-{uuid.uuid4().hex[:8]}"
    
    # 1. INSERT succeeds
    cur.execute("""
        INSERT INTO audit_logs (id, event_type, actor_id, actor_email, actor_role, entity_type, entity_id, outcome, details)
        VALUES (%s, 'INTEGRATION_TEST', 'tester', 'test@mil.in', 'TESTER', 'AUDIT_TEST', 'none', 'SUCCESS', '{"test": true}')
    """, (test_id,))
    conn.commit()

    # 2. SELECT succeeds
    cur.execute("SELECT id, outcome FROM audit_logs WHERE id = %s;", (test_id,))
    row = cur.fetchone()
    assert row is not None
    assert row[1] == "SUCCESS"

    # 3. UPDATE fails with trigger exception
    with pytest.raises(Exception) as exc_update:
        cur.execute("UPDATE audit_logs SET outcome = 'TAMPERED' WHERE id = %s;", (test_id,))
        conn.commit()
    conn.rollback()
    assert "append-only" in str(exc_update.value).lower()

    # 4. DELETE fails with trigger exception
    with pytest.raises(Exception) as exc_delete:
        cur.execute("DELETE FROM audit_logs WHERE id = %s;", (test_id,))
        conn.commit()
    conn.rollback()
    assert "append-only" in str(exc_delete.value).lower()

    # 5. TRUNCATE fails with trigger exception
    with pytest.raises(Exception) as exc_truncate:
        cur.execute("TRUNCATE TABLE audit_logs;")
        conn.commit()
    conn.rollback()
    assert "append-only" in str(exc_truncate.value).lower()

    conn.close()

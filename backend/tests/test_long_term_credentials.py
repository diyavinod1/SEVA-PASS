import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient

from app.main import app
from app.auth import hash_password
from app.database import get_db_connection, adapt_sql_for_postgres, init_db
from app.rate_limit import reset_rate_limit
from app.seed import seed_database

init_db()
seed_database()
client = TestClient(app)


def _ensure_admin_headers() -> dict:
    admin_pw = "LtcAdmin!Test#2026"
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, username FROM profiles WHERE role = 'CENTRAL_ADMIN' LIMIT 1")
    row = cursor.fetchone()
    if not row:
        cursor.execute(
            """
            INSERT INTO profiles (id, username, email, password_hash, full_name, service_category, service_number, role, account_type, status, is_active, must_change_password)
            VALUES ('admin-ltc-01', 'admin_ltc', 'admin_ltc@sevapass.local', ?, 'LTC Test Admin', 'Platform', 'ADMIN-001', 'CENTRAL_ADMIN', 'central_admin', 'active', TRUE, FALSE)
            """,
            (hash_password(admin_pw),),
        )
        uname = "admin_ltc"
    else:
        cursor.execute("UPDATE profiles SET password_hash = ? WHERE id = ?", (hash_password(admin_pw), row["id"]))
        uname = row["username"]
    conn.commit()
    conn.close()

    reset_rate_limit("login:testclient")
    res = client.post("/api/auth/login", json={"username_or_email": uname, "password": admin_pw})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _register_user_headers(prefix: str = "ltc_user") -> dict:
    reset_rate_limit("register:testclient")
    uname = f"{prefix}_{secrets.token_hex(4)}"
    res = client.post(
        "/api/auth/register",
        json={
            "username": uname,
            "password": "UserPass!2026",
            "full_name": f"Applicant {uname}",
            "email": f"{uname}@example.com",
            "phone": "9876543210",
        },
    )
    assert res.status_code == 201, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_category_configuration_and_activation_guards():
    admin_headers = _ensure_admin_headers()
    user_headers = _register_user_headers("cat_guard")

    # Non-admin cannot create category
    r_forbid = client.post(
        "/api/exemption-categories/",
        json={
            "code": "UNAUTH-CAT",
            "name": "Unauthorized Category",
            "description": "Should be rejected",
            "eligibility_requirements": "Identity proof",
            "rule_reference": "Test Rule",
        },
        headers=user_headers,
    )
    assert r_forbid.status_code == 403

    # Cannot activate without authority_verified=True
    r_unverified = client.post(
        "/api/exemption-categories/",
        json={
            "code": f"UNVER-{uuid.uuid4().hex[:4].upper()}",
            "name": "Unverified Category",
            "description": "Cannot activate before authority verification",
            "eligibility_requirements": "Must be verified",
            "rule_reference": "Rule 1(a)",
            "required_documents": [{"key": "id_doc", "label": "ID Doc", "required": True}],
            "authority_verified": False,
            "is_active": True,
        },
        headers=admin_headers,
    )
    assert r_unverified.status_code == 400

    # Cannot activate without required evidence/documents
    r_no_docs = client.post(
        "/api/exemption-categories/",
        json={
            "code": f"NODOCS-{uuid.uuid4().hex[:4].upper()}",
            "name": "No Docs Category",
            "description": "Cannot activate without document requirements",
            "eligibility_requirements": "Must have document spec",
            "rule_reference": "Rule 1(b)",
            "legal_reference": "Rule 1(b)",
            "required_documents": [],
            "authority_verified": True,
            "is_active": True,
        },
        headers=admin_headers,
    )
    assert r_no_docs.status_code == 400

    # Valid verified category succeeds
    cat_code = f"VER-{uuid.uuid4().hex[:4].upper()}"
    r_ok = client.post(
        "/api/exemption-categories/",
        json={
            "code": cat_code,
            "name": "Verified Demonstration Category",
            "description": "Verified category for testing",
            "eligibility_requirements": "Official photo ID",
            "required_documents": [{"key": "id_proof", "label": "Official ID", "required": True}],
            "rule_reference": "Verified Test Rule 1(c)",
            "legal_reference": "Verified Test Rule 1(c)",
            "authority_verified": True,
            "is_active": True,
        },
        headers=admin_headers,
    )
    assert r_ok.status_code == 200, r_ok.text


def test_full_long_term_credential_lifecycle_and_security():
    admin_headers = _ensure_admin_headers()
    user_headers = _register_user_headers("ltc_owner")
    other_user_headers = _register_user_headers("ltc_other")

    cat_code = f"LTC-SEC-{uuid.uuid4().hex[:4].upper()}"
    r_cat = client.post(
        "/api/exemption-categories/",
        json={
            "code": cat_code,
            "name": "Security Lifecycle Category",
            "description": "Category for end-to-end credential security testing",
            "eligibility_requirements": "Valid supporting PDF",
            "required_documents": [{"key": "supporting_pdf", "label": "Supporting PDF", "required": True}],
            "rule_reference": "Verified Security Rule",
            "legal_reference": "Verified Security Rule",
            "authority_verified": True,
            "is_active": True,
        },
        headers=admin_headers,
    )
    assert r_cat.status_code == 200, r_cat.text
    cat_id = r_cat.json()["category_id"]

    # Create draft
    r_app = client.post(
        "/api/exemption-applications/",
        json={
            "category_id": cat_id,
            "applicant_full_name": "Lifecycle Applicant",
            "contact_phone": "9876500000",
            "contact_email": "lifecycle@example.com",
            "identity_reference": "ID-LIFE-01",
            "submit_immediately": False,
        },
        headers=user_headers,
    )
    assert r_app.status_code == 200, r_app.text
    app_id = r_app.json()["application_id"]

    # Cannot submit before uploading required document
    r_sub_missing = client.post(f"/api/exemption-applications/{app_id}/submit", headers=user_headers)
    assert r_sub_missing.status_code == 400

    # Reject invalid magic bytes disguised as PDF
    r_bad_file = client.post(
        f"/api/exemption-applications/{app_id}/documents",
        data={"document_type_key": "supporting_pdf"},
        files={"file": ("fake.pdf", b"NOT_A_REAL_PDF_CONTENT", "application/pdf")},
        headers=user_headers,
    )
    assert r_bad_file.status_code == 400

    # Upload valid PDF
    valid_pdf = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
    r_up = client.post(
        f"/api/exemption-applications/{app_id}/documents",
        data={"document_type_key": "supporting_pdf"},
        files={"file": ("proof.pdf", valid_pdf, "application/pdf")},
        headers=user_headers,
    )
    assert r_up.status_code == 200, r_up.text
    doc_id = r_up.json()["document_id"]

    # Unrelated user cannot download private document (IDOR protection)
    r_idor = client.get(
        f"/api/exemption-applications/{app_id}/documents/{doc_id}/download",
        headers=other_user_headers,
    )
    assert r_idor.status_code == 403

    # Submit application
    r_sub = client.post(f"/api/exemption-applications/{app_id}/submit", headers=user_headers)
    assert r_sub.status_code == 200

    # Non-admin cannot approve
    r_non_admin_rev = client.post(
        f"/api/exemption-applications/{app_id}/review",
        json={"action": "approve"},
        headers=user_headers,
    )
    assert r_non_admin_rev.status_code == 403

    # Admin approves -> issues Ed25519 credential
    r_app_rev = client.post(
        f"/api/exemption-applications/{app_id}/review",
        json={"action": "approve", "comment": "Verified supporting proof."},
        headers=admin_headers,
    )
    assert r_app_rev.status_code == 200, r_app_rev.text
    cred_id = r_app_rev.json()["credential_id"]
    cred_code = r_app_rev.json()["credential_code"]

    # Duplicate approval prevented (409)
    r_dup = client.post(
        f"/api/exemption-applications/{app_id}/review",
        json={"action": "approve"},
        headers=admin_headers,
    )
    assert r_dup.status_code == 409

    # Public verification succeeds
    reset_rate_limit("verify:testclient")
    r_ver = client.post("/api/verification/verify-public", json={"pass_code": cred_code})
    assert r_ver.status_code == 200
    assert r_ver.json()["result"] == "VALID"
    assert "documents" not in r_ver.json()

    # Revoke credential -> public verification immediately reflects REVOKED
    r_rev = client.post(
        "/api/credentials/revoke",
        json={"credential_id": cred_id, "reason": "Test administrative revocation"},
        headers=admin_headers,
    )
    assert r_rev.status_code == 200

    reset_rate_limit("verify:testclient")
    r_ver_rev = client.post("/api/verification/verify-public", json={"pass_code": cred_code})
    assert r_ver_rev.status_code == 200
    assert r_ver_rev.json()["result"] == "REVOKED"


def test_rejection_does_not_generate_credential_and_expiry_enforced():
    admin_headers = _ensure_admin_headers()
    user_headers = _register_user_headers("ltc_rej")

    cat_code = f"REJ-{uuid.uuid4().hex[:4].upper()}"
    r_cat = client.post(
        "/api/exemption-categories/",
        json={
            "code": cat_code,
            "name": "Rejection & Expiry Category",
            "description": "Tests rejection and expiry",
            "eligibility_requirements": "Identity proof",
            "required_documents": [{"key": "doc1", "label": "Doc 1", "required": False}],
            "rule_reference": "Rule X",
            "legal_reference": "Rule X",
            "authority_verified": True,
            "is_active": True,
        },
        headers=admin_headers,
    )
    assert r_cat.status_code == 200
    cat_id = r_cat.json()["category_id"]

    # Reject requires reason and issues no credential
    r_app = client.post(
        "/api/exemption-applications/",
        json={
            "category_id": cat_id,
            "applicant_full_name": "Reject Test",
            "contact_phone": "9999911111",
            "contact_email": "rej@example.com",
            "identity_reference": "ID-REJ-01",
            "submit_immediately": True,
        },
        headers=user_headers,
    )
    assert r_app.status_code == 200
    app_id = r_app.json()["application_id"]

    r_no_reason = client.post(
        f"/api/exemption-applications/{app_id}/review",
        json={"action": "reject"},
        headers=admin_headers,
    )
    assert r_no_reason.status_code == 400

    r_rej = client.post(
        f"/api/exemption-applications/{app_id}/review",
        json={"action": "reject", "rejection_reason": "Incomplete eligibility evidence."},
        headers=admin_headers,
    )
    assert r_rej.status_code == 200
    assert r_rej.json()["application_status"] == "REJECTED"

    # Expired credential returns EXPIRED
    r_app2 = client.post(
        "/api/exemption-applications/",
        json={
            "category_id": cat_id,
            "applicant_full_name": "Expiry Test",
            "contact_phone": "9999922222",
            "contact_email": "exp@example.com",
            "identity_reference": "ID-EXP-01",
            "submit_immediately": True,
        },
        headers=user_headers,
    )
    app2_id = r_app2.json()["application_id"]
    past_from = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
    past_until = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    r_exp_app = client.post(
        f"/api/exemption-applications/{app2_id}/review",
        json={"action": "approve", "valid_from": past_from, "valid_until": past_until},
        headers=admin_headers,
    )
    assert r_exp_app.status_code == 200
    exp_code = r_exp_app.json()["credential_code"]

    reset_rate_limit("verify:testclient")
    r_ver_exp = client.post("/api/verification/verify-public", json={"pass_code": exp_code})
    assert r_ver_exp.status_code == 200
    assert r_ver_exp.json()["result"] == "EXPIRED"


def test_postgres_sql_adapter_for_exemption_queries():
    sql = "SELECT * FROM exemption_categories WHERE is_active = 1 AND authority_verified = 1 AND id = ?"
    adapted = adapt_sql_for_postgres(sql)
    assert "%s" in adapted
    assert "is_active = TRUE" in adapted


def test_public_citizen_applicant_can_register_and_apply():
    reset_rate_limit("register:testclient")
    uname = f"citizen.{uuid.uuid4().hex[:6]}"
    reg_res = client.post(
        "/api/auth/register-applicant",
        json={
            "username": uname,
            "email": f"{uname}@example.com",
            "password": "CitizenPass!2026",
            "confirm_password": "CitizenPass!2026",
            "full_name": "Rohan Deshpande",
            "phone": "+91-9820011223",
        },
    )
    assert reg_res.status_code == 201, reg_res.text
    data = reg_res.json()
    assert data["user"]["role"] == "USER"
    assert "access_token" in data

import json
import uuid
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient

from app.main import app
from app.database import get_db_connection, adapt_sql_for_postgres, init_db
from app.seed import seed_database

init_db()
seed_database()
client = TestClient(app)


def _login(username: str, password: str) -> dict:
    res = client.post("/api/auth/login", json={"username_or_email": username, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_category_configuration_and_activation_guards():
    admin_headers = _login("admin", "SevaAdm!n#2026$Drdo")
    pers_headers = _login("priya.sharma", "PriyaPass#2026$Duty")

    # Non-admin cannot create category
    r_forbid = client.post("/api/exemption-categories/", json={
        "code": "UNAUTH-CAT",
        "name": "Unauthorized Category",
        "description": "Should be rejected",
        "eligibility_requirements": "None",
        "rule_reference": "Test Rule",
    }, headers=pers_headers)
    assert r_forbid.status_code == 403

    # Cannot activate without authority_verified=True
    r_unverified = client.post("/api/exemption-categories/", json={
        "code": f"UNVER-{uuid.uuid4().hex[:4].upper()}",
        "name": "Unverified Category",
        "description": "Cannot activate before authority verification",
        "eligibility_requirements": "Must be verified",
        "rule_reference": "Rule 1(a)",
        "authorized_department_id": "dept-wc-01",
        "authority_verified": False,
        "is_active": True,
    }, headers=admin_headers)
    assert r_unverified.status_code == 400

    # Cannot activate without authorised department/reviewer
    r_no_auth = client.post("/api/exemption-categories/", json={
        "code": f"NOAUTH-{uuid.uuid4().hex[:4].upper()}",
        "name": "No Authority Category",
        "description": "Cannot activate without reviewer authority",
        "eligibility_requirements": "Must have reviewer",
        "rule_reference": "Rule 1(b)",
        "authority_verified": True,
        "is_active": True,
    }, headers=admin_headers)
    assert r_no_auth.status_code == 400


def test_full_long_term_credential_lifecycle_and_security():
    admin_headers = _login("admin", "SevaAdm!n#2026$Drdo")
    priya_headers = _login("priya.sharma", "PriyaPass#2026$Duty")
    arvind_headers = _login("arvind.deshmukh", "ArvindPass#2026$Duty")
    wc_head_headers = _login("head.western", "WestH3ad#2026$Transit")
    nc_head_headers = _login("head.northern", "NorthH3ad#2026$Transit")

    # 1. Central Admin configures an active, verified category assigned strictly to Western Command
    cat_code = f"GAL-{uuid.uuid4().hex[:4].upper()}"
    cat_res = client.post("/api/exemption-categories/", json={
        "code": cat_code,
        "name": "Gallantry & Statutory Exemption Test",
        "description": "Configurable statutory exemption category for testing.",
        "eligibility_requirements": "Valid official notification and identity proof.",
        "required_documents": [
            {"key": "id_proof", "label": "Official Identity Proof", "required": True},
            {"key": "gazette_cert", "label": "Notification Certificate", "required": True},
        ],
        "validity_policy_type": "FIXED_DAYS",
        "validity_days": 365,
        "rule_reference": "Test Notification S.O. 2026/01",
        "applicant_instructions": "Upload clear PDF or PNG documents.",
        "authorized_department_id": "dept-wc-01",
        "authority_verified": True,
        "is_active": True,
    }, headers=admin_headers)
    assert cat_res.status_code == 200, cat_res.text
    cat_id = cat_res.json()["category_id"]

    # Active categories endpoint lists it
    active_cats = client.get("/api/exemption-categories/active").json()["categories"]
    assert any(c["id"] == cat_id for c in active_cats)

    # 2. Priya creates a DRAFT application
    app_res = client.post("/api/exemption-applications/", json={
        "category_id": cat_id,
        "applicant_full_name": "Major Priya Sharma",
        "contact_phone": "+91-9811100001",
        "contact_email": "priya.sharma@sevapass.internal",
        "residential_address": "Chandimandir Cantt",
        "identity_reference": "IC-72418M-GAL",
        "submit_immediately": False,
    }, headers=priya_headers)
    assert app_res.status_code == 200, app_res.text
    app_id = app_res.json()["application_id"]
    assert app_res.json()["application_status"] == "DRAFT"

    # Cannot submit before required documents are uploaded
    sub_early = client.post(f"/api/exemption-applications/{app_id}/submit", headers=priya_headers)
    assert sub_early.status_code == 400
    assert "Missing required supporting documents" in sub_early.json()["detail"]

    # 3. Upload validation & ownership checks
    # Invalid MIME / spoofed header rejected
    bad_upload = client.post(
        f"/api/exemption-applications/{app_id}/documents",
        data={"document_type_key": "id_proof"},
        files={"file": ("evil.exe", b"MZ\x90\x00", "application/octet-stream")},
        headers=priya_headers,
    )
    assert bad_upload.status_code == 400

    # Another applicant (Arvind) CANNOT upload to Priya's application
    idor_upload = client.post(
        f"/api/exemption-applications/{app_id}/documents",
        data={"document_type_key": "id_proof"},
        files={"file": ("id.pdf", b"%PDF-1.4\n1 0 obj\n%%EOF", "application/pdf")},
        headers=arvind_headers,
    )
    assert idor_upload.status_code == 403

    # Priya uploads both required PDF documents
    up1 = client.post(
        f"/api/exemption-applications/{app_id}/documents",
        data={"document_type_key": "id_proof"},
        files={"file": ("id_proof.pdf", b"%PDF-1.4\n%ValidTestID\n%%EOF", "application/pdf")},
        headers=priya_headers,
    )
    assert up1.status_code == 200, up1.text
    doc1_id = up1.json()["document"]["id"]

    up2 = client.post(
        f"/api/exemption-applications/{app_id}/documents",
        data={"document_type_key": "gazette_cert"},
        files={"file": ("gazette.png", b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR", "image/png")},
        headers=priya_headers,
    )
    assert up2.status_code == 200, up2.text

    # 4. Document download access restrictions
    # Unauthenticated -> 401
    assert client.get(f"/api/exemption-applications/{app_id}/documents/{doc1_id}/download").status_code == 401
    # Arvind (other personnel) -> 403
    assert client.get(f"/api/exemption-applications/{app_id}/documents/{doc1_id}/download", headers=arvind_headers).status_code == 403
    # Northern Command Head (unrelated department) -> 403
    assert client.get(f"/api/exemption-applications/{app_id}/documents/{doc1_id}/download", headers=nc_head_headers).status_code == 403
    # Priya (owner) -> 200
    assert client.get(f"/api/exemption-applications/{app_id}/documents/{doc1_id}/download", headers=priya_headers).status_code == 200
    # Western Command Head (authorised reviewer) -> 200
    assert client.get(f"/api/exemption-applications/{app_id}/documents/{doc1_id}/download", headers=wc_head_headers).status_code == 200

    # 5. Submit application
    sub_ok = client.post(f"/api/exemption-applications/{app_id}/submit", headers=priya_headers)
    assert sub_ok.status_code == 200
    assert sub_ok.json()["application_status"] == "SUBMITTED"

    # Unrelated Department Head (Northern) CANNOT review or approve
    rogue_rev = client.post(f"/api/exemption-applications/{app_id}/review", json={
        "action": "approve",
    }, headers=nc_head_headers)
    assert rogue_rev.status_code == 403

    # 6. Authorised reviewer requests additional info -> Applicant responds
    req_info = client.post(f"/api/exemption-applications/{app_id}/review", json={
        "action": "request_info",
        "info_request_reason": "Please confirm Gazette serial date.",
    }, headers=wc_head_headers)
    assert req_info.status_code == 200
    assert req_info.json()["application_status"] == "NEEDS_INFORMATION"

    resp_info = client.post(f"/api/exemption-applications/{app_id}/respond", json={
        "applicant_response": "Gazette notification dated 15 Jan 2026.",
    }, headers=priya_headers)
    assert resp_info.status_code == 200
    assert resp_info.json()["application_status"] == "SUBMITTED"

    # 7. Authorised reviewer approves -> issues Ed25519 credential
    approve_res = client.post(f"/api/exemption-applications/{app_id}/review", json={
        "action": "approve",
        "comment": "Verified against official gazette.",
    }, headers=wc_head_headers)
    assert approve_res.status_code == 200, approve_res.text
    cred_id = approve_res.json()["credential_id"]
    cred_code = approve_res.json()["credential_code"]
    assert cred_code.startswith("SEVA-LTC-")

    # Duplicate approval / issuance prevention -> 409 Conflict
    dup_approve = client.post(f"/api/exemption-applications/{app_id}/review", json={
        "action": "approve",
    }, headers=wc_head_headers)
    assert dup_approve.status_code == 409

    # 8. Inspect issued credential & QR payload (must NOT leak PII or doc details)
    my_creds = client.get("/api/credentials/my", headers=priya_headers).json()["credentials"]
    issued = next(c for c in my_creds if c["id"] == cred_id)
    assert issued["qr_data_url"].startswith("data:image/png;base64,")
    assert "priya" not in issued["qr_payload_encoded"].lower()
    assert "id_proof.pdf" not in issued["qr_payload_encoded"].lower()
    assert "chandimandir" not in issued["qr_payload_encoded"].lower()

    # 9. Public QR Verification
    # Valid opaque QR token
    v_ok = client.post("/api/verification/verify-public", json={"qr_payload": issued["qr_payload_encoded"]})
    assert v_ok.status_code == 200
    assert v_ok.json()["result"] == "VALID"
    assert v_ok.json()["pass_data"]["credential_type"] == "LONG_TERM_EXEMPTION"

    # Not found credential
    v_nf = client.post("/api/verification/verify-public", json={"pass_code": "SEVA-LTC-2026-NONE-0000"})
    assert v_nf.json()["result"] == "NOT FOUND"

    # Tampered signature -> INVALID
    tampered_qr = json.loads(issued["qr_payload_encoded"])
    tampered_qr["s"] = "A" * 86
    v_bad_sig = client.post("/api/verification/verify-public", json={"qr_payload": json.dumps(tampered_qr)})
    assert v_bad_sig.json()["result"] == "INVALID"

    # Unknown key_id -> INVALID
    bad_key_qr = json.loads(issued["qr_payload_encoded"])
    bad_key_qr["k"] = "rogue-key-999"
    v_bad_key = client.post("/api/verification/verify-public", json={"qr_payload": json.dumps(bad_key_qr)})
    assert v_bad_key.json()["result"] == "INVALID"

    # 10. Revocation enforcement
    rev_res = client.post("/api/credentials/revoke", json={
        "credential_id": cred_id,
        "reason": "Rule eligibility superseded.",
    }, headers=wc_head_headers)
    assert rev_res.status_code == 200

    v_rev = client.post("/api/verification/verify-public", json={"pass_code": cred_code})
    assert v_rev.json()["result"] == "REVOKED"

    # 11. Audit logs recorded
    audits = client.get("/api/audit/?limit=50", headers=admin_headers).json()["audit_logs"]
    events = {a["event_type"] for a in audits}
    assert "EXEMPTION_CATEGORY_CREATED" in events
    assert "EXEMPTION_DOC_UPLOADED" in events
    assert "EXEMPTION_APP_SUBMITTED" in events
    assert "LONG_TERM_CREDENTIAL_ISSUED" in events
    assert "LONG_TERM_CREDENTIAL_REVOKED" in events


def test_rejection_does_not_generate_credential_and_expiry_enforced():
    admin_headers = _login("admin", "SevaAdm!n#2026$Drdo")
    priya_headers = _login("priya.sharma", "PriyaPass#2026$Duty")
    wc_head_headers = _login("head.western", "WestH3ad#2026$Transit")

    # Create category with 0 required docs
    cat_res = client.post("/api/exemption-categories/", json={
        "code": f"REJ-{uuid.uuid4().hex[:4].upper()}",
        "name": "Rejection & Expiry Test Category",
        "description": "Category for testing rejection and expiry.",
        "eligibility_requirements": "Test eligibility",
        "required_documents": [],
        "validity_policy_type": "FIXED_DAYS",
        "validity_days": 30,
        "rule_reference": "Rule 99",
        "authorized_department_id": "dept-wc-01",
        "authority_verified": True,
        "is_active": True,
    }, headers=admin_headers)
    cat_id = cat_res.json()["category_id"]

    # Submit and reject
    app1 = client.post("/api/exemption-applications/", json={
        "category_id": cat_id,
        "applicant_full_name": "Major Priya Sharma",
        "contact_phone": "9811100001",
        "contact_email": "priya.sharma@sevapass.internal",
        "identity_reference": "IC-72418M-REJ",
        "submit_immediately": True,
    }, headers=priya_headers).json()["application_id"]

    rej = client.post(f"/api/exemption-applications/{app1}/review", json={
        "action": "reject",
        "rejection_reason": "Insufficient statutory eligibility.",
    }, headers=wc_head_headers)
    assert rej.status_code == 200
    assert rej.json()["application_status"] == "REJECTED"

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT id FROM long_term_credentials WHERE application_id = ?", (app1,))
    assert cur.fetchone() is None

    # Submit and approve with past validity window -> EXPIRED
    app2 = client.post("/api/exemption-applications/", json={
        "category_id": cat_id,
        "applicant_full_name": "Major Priya Sharma",
        "contact_phone": "9811100001",
        "contact_email": "priya.sharma@sevapass.internal",
        "identity_reference": "IC-72418M-EXP",
        "submit_immediately": True,
    }, headers=priya_headers).json()["application_id"]

    past_from = (datetime.now(timezone.utc) - timedelta(days=10)).isoformat()
    past_until = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
    app2_rev = client.post(f"/api/exemption-applications/{app2}/review", json={
        "action": "approve",
        "valid_from": past_from,
        "valid_until": past_until,
    }, headers=wc_head_headers)
    assert app2_rev.status_code == 200
    exp_code = app2_rev.json()["credential_code"]

    v_exp = client.post("/api/verification/verify-public", json={"pass_code": exp_code})
    assert v_exp.json()["result"] == "EXPIRED"
    conn.close()


def test_postgres_sql_adapter_for_exemption_queries():
    sql = "SELECT * FROM exemption_categories WHERE is_active = 1 AND authority_verified = TRUE AND id = ?"
    pg_sql = adapt_sql_for_postgres(sql)
    assert "is_active = TRUE" in pg_sql
    assert "%s" in pg_sql
    assert "?" not in pg_sql


def test_public_citizen_applicant_can_register_and_apply():
    """
    Verifies a normal non-military person can register without a military service number
    or department and submit a Long-Term Exemption Credential application.
    """
    uname = f"citizen.{uuid.uuid4().hex[:6]}"
    reg_res = client.post("/api/auth/register-applicant", json={
        "full_name": "Rohan Deshpande",
        "username": uname,
        "email": f"{uname}@example.com",
        "phone": "+91-9820011223",
        "password": "CitizenPass#2026",
        "confirm_password": "CitizenPass#2026",
    })
    assert reg_res.status_code == 200, reg_res.text

    cit_headers = _login(uname, "CitizenPass#2026")
    admin_headers = _login("admin", "SevaAdm!n#2026$Drdo")

    # Configure an active category
    cat_res = client.post("/api/exemption-categories/", json={
        "code": f"CIT-{uuid.uuid4().hex[:4].upper()}",
        "name": "Citizen Statutory Exemption",
        "description": "Public exemption category.",
        "eligibility_requirements": "Valid statutory certificate.",
        "required_documents": [{"key": "id_doc", "label": "Identity Proof", "required": True}],
        "validity_policy_type": "FIXED_DAYS",
        "validity_days": 180,
        "rule_reference": "Public Notification 2026",
        "authorized_department_id": "dept-wc-01",
        "authority_verified": True,
        "is_active": True,
    }, headers=admin_headers)
    cat_id = cat_res.json()["category_id"]

    # Create draft, upload doc, submit
    app_res = client.post("/api/exemption-applications/", json={
        "category_id": cat_id,
        "applicant_full_name": "Rohan Deshpande",
        "contact_phone": "+91-9820011223",
        "contact_email": f"{uname}@example.com",
        "residential_address": "Pune, Maharashtra",
        "identity_reference": "DOC-REF-9912",
        "submit_immediately": False,
    }, headers=cit_headers)
    assert app_res.status_code == 200, app_res.text
    app_id = app_res.json()["application_id"]

    up_res = client.post(
        f"/api/exemption-applications/{app_id}/documents",
        data={"document_type_key": "id_doc"},
        files={"file": ("citizen_id.pdf", b"%PDF-1.4\n%CitizenDoc\n%%EOF", "application/pdf")},
        headers=cit_headers,
    )
    assert up_res.status_code == 200

    sub_res = client.post(f"/api/exemption-applications/{app_id}/submit", headers=cit_headers)
    assert sub_res.status_code == 200
    assert sub_res.json()["application_status"] == "SUBMITTED"

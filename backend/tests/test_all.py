import io
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient

from app.main import app
from app.auth import hash_password
from app.database import get_db_connection, init_db
from app.rate_limit import reset_rate_limit
from app.seed import seed_database

init_db()
seed_database()
client = TestClient(app)


def _get_admin_headers() -> dict:
    admin_pw = "AllSuiteAdmin!2026"
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, username FROM profiles WHERE role = 'CENTRAL_ADMIN' LIMIT 1")
    row = cursor.fetchone()
    if not row:
        cursor.execute(
            """
            INSERT INTO profiles (id, username, email, password_hash, full_name, service_category, service_number, role, account_type, status, is_active, must_change_password)
            VALUES ('admin-all-01', 'admin_all', 'admin_all@sevapass.local', ?, 'Central Admin', 'Platform', 'ADMIN-001', 'CENTRAL_ADMIN', 'central_admin', 'active', TRUE, FALSE)
            """,
            (hash_password(admin_pw),),
        )
        uname = "admin_all"
    else:
        cursor.execute("UPDATE profiles SET password_hash = ? WHERE id = ?", (hash_password(admin_pw), row["id"]))
        uname = row["username"]
    conn.commit()
    conn.close()

    reset_rate_limit("login:testclient")
    res = client.post("/api/auth/login", json={"username_or_email": uname, "password": admin_pw})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _register_user(prefix: str = "u_all") -> dict:
    reset_rate_limit("register:testclient")
    uname = f"{prefix}_{secrets.token_hex(4)}"
    res = client.post(
        "/api/auth/register",
        json={
            "username": uname,
            "password": "UserPass!2026",
            "full_name": f"User {uname}",
            "email": f"{uname}@example.com",
            "phone": "9876543210",
            "residential_address": "100 Civic Lane",
        },
    )
    assert res.status_code == 201, res.text
    return res.json()


def _create_verified_category(admin_headers: dict, with_docs: bool = False) -> str:
    code = f"ALL-{uuid.uuid4().hex[:5].upper()}"
    docs = [{"key": "id_doc", "label": "Identity Proof", "required": True}] if with_docs else []
    if not with_docs:
        docs = [{"key": "optional_doc", "label": "Optional Proof", "required": False}]
    res = client.post(
        "/api/exemption-categories/",
        json={
            "code": code,
            "name": f"Test Category {code}",
            "description": "Verified category for automated suite",
            "eligibility_requirements": "Valid identity reference",
            "required_documents": docs,
            "rule_reference": "Verified Suite Rule",
            "legal_reference": "Verified Suite Rule",
            "authority_verified": True,
            "is_active": True,
            "form_fields": [
                {
                    "field_key": "vehicle_class",
                    "label": "Vehicle Class",
                    "field_type": "dropdown",
                    "is_required": True,
                    "options": ["LMV", "Adapted Vehicle", "Ambulance"],
                    "sort_order": 0,
                }
            ],
        },
        headers=admin_headers,
    )
    assert res.status_code == 200, res.text
    return res.json()["category_id"]


def test_universal_login_all_roles():
    admin_headers = _get_admin_headers()
    me_admin = client.get("/api/auth/me", headers=admin_headers)
    assert me_admin.status_code == 200
    assert me_admin.json()["role"] == "CENTRAL_ADMIN"

    user_data = _register_user("login_u")
    assert user_data["user"]["role"] == "USER"
    me_user = client.get("/api/auth/me", headers={"Authorization": f"Bearer {user_data['access_token']}"})
    assert me_user.status_code == 200
    assert me_user.json()["role"] == "USER"


def test_user_registration_and_profile_update():
    user_data = _register_user("prof_u")
    hdrs = {"Authorization": f"Bearer {user_data['access_token']}"}
    upd = client.patch(
        "/api/auth/me",
        json={"full_name": "Updated Citizen Name", "phone": "9123456789"},
        headers=hdrs,
    )
    assert upd.status_code == 200
    assert upd.json()["full_name"] == "Updated Citizen Name"
    assert upd.json()["phone"] == "9123456789"


def test_user_exemption_application_lifecycle():
    admin_headers = _get_admin_headers()
    cat_id = _create_verified_category(admin_headers, with_docs=True)
    user_data = _register_user("life_u")
    hdrs = {"Authorization": f"Bearer {user_data['access_token']}"}

    # Missing required dynamic field on immediate/submit
    draft_res = client.post(
        "/api/exemption-applications/",
        json={
            "category_id": cat_id,
            "applicant_full_name": "Lifecycle User",
            "contact_phone": "9876543210",
            "contact_email": "life@example.com",
            "identity_reference": "ID-LIFE-100",
            "dynamic_field_values": {"vehicle_class": "LMV"},
            "submit_immediately": False,
        },
        headers=hdrs,
    )
    assert draft_res.status_code == 200
    app_id = draft_res.json()["application_id"]

    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
    up_res = client.post(
        f"/api/exemption-applications/{app_id}/documents",
        data={"document_type_key": "id_doc"},
        files={"file": ("id.pdf", io.BytesIO(pdf_bytes), "application/pdf")},
        headers=hdrs,
    )
    assert up_res.status_code == 200

    sub_res = client.post(f"/api/exemption-applications/{app_id}/submit", headers=hdrs)
    assert sub_res.status_code == 200
    assert sub_res.json()["application_status"] == "SUBMITTED"

    my_apps = client.get("/api/exemption-applications/my", headers=hdrs).json()["applications"]
    assert any(a["id"] == app_id and a["status"] == "SUBMITTED" for a in my_apps)


def test_central_admin_approval_and_ed25519_issuance():
    admin_headers = _get_admin_headers()
    cat_id = _create_verified_category(admin_headers, with_docs=False)
    user_data = _register_user("app_u")
    hdrs = {"Authorization": f"Bearer {user_data['access_token']}"}

    app_res = client.post(
        "/api/exemption-applications/",
        json={
            "category_id": cat_id,
            "applicant_full_name": "Approval User",
            "contact_phone": "9876543210",
            "contact_email": "app@example.com",
            "identity_reference": "ID-APP-1",
            "dynamic_field_values": {"vehicle_class": "Ambulance"},
            "submit_immediately": True,
        },
        headers=hdrs,
    )
    assert app_res.status_code == 200, app_res.text
    app_id = app_res.json()["application_id"]

    rev_res = client.post(
        f"/api/exemption-applications/{app_id}/review",
        json={"action": "approve", "comment": "Verified."},
        headers=admin_headers,
    )
    assert rev_res.status_code == 200, rev_res.text
    cred_code = rev_res.json()["credential_code"]

    # Wallet & notification check
    creds = client.get("/api/credentials/my", headers=hdrs).json()["credentials"]
    assert any(c["credential_code"] == cred_code and c["status"] == "active" for c in creds)

    notifs = client.get("/api/notifications/my", headers=hdrs).json()["notifications"]
    assert any(n["notification_type"] == "CREDENTIAL_ISSUED" for n in notifs)


def test_cross_user_isolation():
    admin_headers = _get_admin_headers()
    cat_id = _create_verified_category(admin_headers, with_docs=False)
    u1 = _register_user("iso1")
    u2 = _register_user("iso2")
    h1 = {"Authorization": f"Bearer {u1['access_token']}"}
    h2 = {"Authorization": f"Bearer {u2['access_token']}"}

    app_res = client.post(
        "/api/exemption-applications/",
        json={
            "category_id": cat_id,
            "applicant_full_name": "Owner One",
            "contact_phone": "9999900001",
            "contact_email": "o1@example.com",
            "identity_reference": "ID-O1",
            "dynamic_field_values": {"vehicle_class": "LMV"},
            "submit_immediately": False,
        },
        headers=h1,
    )
    app_id = app_res.json()["application_id"]

    # User 2 cannot access admin review queue, approve, or submit User 1's application
    assert client.get("/api/exemption-applications/review-queue", headers=h2).status_code == 403
    assert client.post(f"/api/exemption-applications/{app_id}/submit", headers=h2).status_code == 403
    assert client.post(f"/api/exemption-applications/{app_id}/review", json={"action": "approve"}, headers=h2).status_code == 403


def test_rejection_requires_reason():
    admin_headers = _get_admin_headers()
    cat_id = _create_verified_category(admin_headers, with_docs=False)
    u = _register_user("rej_u")
    hdrs = {"Authorization": f"Bearer {u['access_token']}"}

    app_res = client.post(
        "/api/exemption-applications/",
        json={
            "category_id": cat_id,
            "applicant_full_name": "Rej User",
            "contact_phone": "9999900003",
            "contact_email": "rej@example.com",
            "identity_reference": "ID-REJ",
            "dynamic_field_values": {"vehicle_class": "LMV"},
            "submit_immediately": True,
        },
        headers=hdrs,
    )
    app_id = app_res.json()["application_id"]

    no_reason = client.post(f"/api/exemption-applications/{app_id}/review", json={"action": "reject"}, headers=admin_headers)
    assert no_reason.status_code == 400

    with_reason = client.post(
        f"/api/exemption-applications/{app_id}/review",
        json={"action": "reject", "rejection_reason": "Missing valid authority proof."},
        headers=admin_headers,
    )
    assert with_reason.status_code == 200
    assert with_reason.json()["application_status"] == "REJECTED"


def test_public_qr_verification_scenarios():
    admin_headers = _get_admin_headers()
    cat_id = _create_verified_category(admin_headers, with_docs=False)
    u = _register_user("ver_u")
    hdrs = {"Authorization": f"Bearer {u['access_token']}"}

    # 1. NOT_YET_VALID credential
    future_from = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    future_until = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    a1 = client.post(
        "/api/exemption-applications/",
        json={
            "category_id": cat_id,
            "applicant_full_name": "Future User",
            "contact_phone": "9999900004",
            "contact_email": "fut@example.com",
            "identity_reference": "ID-FUT",
            "dynamic_field_values": {"vehicle_class": "LMV"},
            "submit_immediately": True,
        },
        headers=hdrs,
    ).json()["application_id"]
    c1 = client.post(
        f"/api/exemption-applications/{a1}/review",
        json={"action": "approve", "valid_from": future_from, "valid_until": future_until},
        headers=admin_headers,
    ).json()["credential_code"]

    reset_rate_limit("verify:testclient")
    r_nyv = client.post("/api/verification/verify-public", json={"pass_code": c1})
    assert r_nyv.status_code == 200
    assert r_nyv.json()["result"] == "NOT_YET_VALID"

    # 2. NOT_FOUND credential
    reset_rate_limit("verify:testclient")
    r_nf = client.post("/api/verification/verify-public", json={"pass_code": "SEVA-CRED-9999-NONE-0000"})
    assert r_nf.status_code == 200
    assert r_nf.json()["result"] == "NOT_FOUND"


def test_credential_revocation_lifecycle():
    admin_headers = _get_admin_headers()
    cat_id = _create_verified_category(admin_headers, with_docs=False)
    u = _register_user("rev_u")
    hdrs = {"Authorization": f"Bearer {u['access_token']}"}

    a_id = client.post(
        "/api/exemption-applications/",
        json={
            "category_id": cat_id,
            "applicant_full_name": "Revoke User",
            "contact_phone": "9999900005",
            "contact_email": "rev@example.com",
            "identity_reference": "ID-REV",
            "dynamic_field_values": {"vehicle_class": "LMV"},
            "submit_immediately": True,
        },
        headers=hdrs,
    ).json()["application_id"]
    app_rev = client.post(
        f"/api/exemption-applications/{a_id}/review",
        json={"action": "approve"},
        headers=admin_headers,
    ).json()

    r_rev = client.post(
        "/api/credentials/revoke",
        json={"credential_id": app_rev["credential_id"], "reason": "Eligibility expired early."},
        headers=admin_headers,
    )
    assert r_rev.status_code == 200

    reset_rate_limit("verify:testclient")
    r_ver = client.post("/api/verification/verify-public", json={"pass_code": app_rev["credential_code"]})
    assert r_ver.json()["result"] == "REVOKED"


def test_central_admin_metrics_and_audit_logs():
    admin_headers = _get_admin_headers()
    stats_res = client.get("/api/stats/admin-overview", headers=admin_headers)
    assert stats_res.status_code == 200
    metrics = stats_res.json()["metrics"]
    assert "total_users" in metrics
    assert "total_categories" in metrics
    assert "active_credentials" in metrics

    audit_res = client.get("/api/audit/", headers=admin_headers)
    assert audit_res.status_code == 200
    assert "audit_logs" in audit_res.json()

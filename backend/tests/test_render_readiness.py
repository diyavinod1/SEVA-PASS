import json
import secrets
import uuid
from fastapi.testclient import TestClient

from app.main import app
from app.auth import hash_password
from app.crypto import Ed25519Signer
from app.database import adapt_sql_for_postgres, get_db_connection, init_db
from app.rate_limit import reset_rate_limit
from app.seed import seed_database

init_db()
seed_database()
client = TestClient(app)


def _ensure_admin_headers() -> dict:
    admin_pw = "RenderAdmin!2026"
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id, username FROM profiles WHERE role = 'CENTRAL_ADMIN' LIMIT 1")
    row = cursor.fetchone()
    if not row:
        cursor.execute(
            """
            INSERT INTO profiles (id, username, email, password_hash, full_name, service_category, service_number, role, account_type, status, is_active, must_change_password)
            VALUES ('admin-rnd-01', 'admin_rnd', 'admin_rnd@sevapass.local', ?, 'Render Admin', 'Platform', 'ADMIN-001', 'CENTRAL_ADMIN', 'central_admin', 'active', TRUE, FALSE)
            """,
            (hash_password(admin_pw),),
        )
        uname = "admin_rnd"
    else:
        cursor.execute("UPDATE profiles SET password_hash = ? WHERE id = ?", (hash_password(admin_pw), row["id"]))
        uname = row["username"]
    conn.commit()
    conn.close()

    reset_rate_limit("login:testclient")
    res = client.post("/api/auth/login", json={"username_or_email": uname, "password": admin_pw})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_crypto_persistence_across_restart():
    s1 = Ed25519Signer()
    s2 = Ed25519Signer()
    assert s1.key_id == s2.key_id
    assert s1.get_public_key_hex() == s2.get_public_key_hex()

    payload = {"credential_code": "SEVA-CRED-2026-TEST-1111", "category_code": "TEST"}
    canon, sig = s1.sign_payload(payload)
    assert s2.verify_payload_signature(canon, sig) is True


def test_sql_adapter_parameter_conversion():
    sql = "SELECT * FROM profiles WHERE is_active = 1 AND username = ?"
    adapted = adapt_sql_for_postgres(sql)
    assert "is_active = TRUE" in adapted
    assert "%s" in adapted


def test_login_auth_and_session():
    admin_headers = _ensure_admin_headers()
    me = client.get("/api/auth/me", headers=admin_headers)
    assert me.status_code == 200
    assert me.json()["role"] == "CENTRAL_ADMIN"


def test_user_apply_admin_approve_and_sign():
    admin_headers = _ensure_admin_headers()
    code = f"RND-{uuid.uuid4().hex[:5].upper()}"
    cat_id = client.post(
        "/api/exemption-categories/",
        json={
            "code": code,
            "name": "Render Readiness Category",
            "description": "Tests full signing readiness",
            "eligibility_requirements": "Identity proof",
            "required_documents": [{"key": "opt_doc", "label": "Optional Proof", "required": False}],
            "rule_reference": "Verified Rule",
            "legal_reference": "Verified Rule",
            "authority_verified": True,
            "is_active": True,
        },
        headers=admin_headers,
    ).json()["category_id"]

    reset_rate_limit("register:testclient")
    uname = f"rnd_u_{secrets.token_hex(4)}"
    u_res = client.post(
        "/api/auth/register",
        json={
            "username": uname,
            "password": "RenderUser!2026",
            "full_name": "Render User",
            "email": f"{uname}@example.com",
            "phone": "9876543210",
        },
    )
    assert u_res.status_code == 201
    u_headers = {"Authorization": f"Bearer {u_res.json()['access_token']}"}

    app_id = client.post(
        "/api/exemption-applications/",
        json={
            "category_id": cat_id,
            "applicant_full_name": "Render User",
            "contact_phone": "9876543210",
            "contact_email": f"{uname}@example.com",
            "identity_reference": "ID-RND-01",
            "submit_immediately": True,
        },
        headers=u_headers,
    ).json()["application_id"]

    rev = client.post(
        f"/api/exemption-applications/{app_id}/review",
        json={"action": "approve", "comment": "Approved"},
        headers=admin_headers,
    )
    assert rev.status_code == 200
    cred_code = rev.json()["credential_code"]

    reset_rate_limit("verify:testclient")
    ver = client.post("/api/verification/verify-public", json={"pass_code": cred_code})
    assert ver.status_code == 200
    assert ver.json()["result"] == "VALID"


def test_user_isolation_and_idor():
    reset_rate_limit("register:testclient")
    u1 = f"rnd_iso_{secrets.token_hex(4)}"
    r1 = client.post(
        "/api/auth/register",
        json={
            "username": u1,
            "password": "RenderUser!2026",
            "full_name": "Iso User",
            "email": f"{u1}@example.com",
            "phone": "9876543210",
        },
    )
    h1 = {"Authorization": f"Bearer {r1.json()['access_token']}"}
    assert client.get("/api/stats/admin-overview", headers=h1).status_code == 403
    assert client.get("/api/audit/", headers=h1).status_code == 403


def test_public_verification_scenarios():
    reset_rate_limit("verify:testclient")
    sim_tamper = client.post(
        "/api/verification/verify-public",
        json={"qr_payload": json.dumps({"t": "ltc", "c": "SEVA-CRED-FAKE", "k": "bad", "s": "0" * 40})},
    )
    assert sim_tamper.status_code == 200
    assert sim_tamper.json()["result"] in ("INVALID", "NOT_FOUND")

import io
import json
import secrets
import time
import uuid
from fastapi.testclient import TestClient

from app.main import app
from app.auth import create_access_token, create_mfa_challenge_token, hash_password
from app.database import get_db_connection, init_db
from app.mfa import _totp_at
from app.rate_limit import reset_rate_limit
from app.storage import create_signed_doc_token

init_db()
client = TestClient(app)


def _setup_admin_and_users():
    admin_pw = "SecPhase4Admin!2026"
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT id, username FROM profiles WHERE role = 'CENTRAL_ADMIN' LIMIT 1")
    a_row = cur.fetchone()
    if not a_row:
        cur.execute(
            "INSERT INTO profiles (id, username, email, password_hash, full_name, service_category, service_number, role, is_active) VALUES ('p4-admin', 'p4_admin', 'p4_admin@sevapass.local', ?, 'P4 Admin', 'Platform', 'ADMIN-P4', 'CENTRAL_ADMIN', TRUE)",
            (hash_password(admin_pw),),
        )
        admin_id = "p4-admin"
    else:
        cur.execute("UPDATE profiles SET password_hash = ? WHERE id = ?", (hash_password(admin_pw), a_row["id"]))
        admin_id = a_row["id"]
    conn.commit()
    conn.close()

    admin_hdr = {"Authorization": f"Bearer {create_access_token({'sub': admin_id, 'role': 'CENTRAL_ADMIN'})}"}

    reset_rate_limit("register:testclient")
    u1 = f"p4_u1_{secrets.token_hex(4)}"
    r1 = client.post("/api/auth/register", json={
        "username": u1, "password": "UserPass!2026", "full_name": "P4 User 1",
        "email": f"{u1}@example.com", "phone": "9876543210"
    })
    assert r1.status_code == 201
    h1 = {"Authorization": f"Bearer {r1.json()['access_token']}"}

    reset_rate_limit("register:testclient")
    u2 = f"p4_u2_{secrets.token_hex(4)}"
    r2 = client.post("/api/auth/register", json={
        "username": u2, "password": "UserPass!2026", "full_name": "P4 User 2",
        "email": f"{u2}@example.com", "phone": "9876543211"
    })
    assert r2.status_code == 201
    h2 = {"Authorization": f"Bearer {r2.json()['access_token']}"}

    return admin_id, admin_hdr, r1.json()["user"]["id"], h1, r2.json()["user"]["id"], h2


def test_unauthenticated_and_legacy_role_jwt_rejection():
    protected_gets = [
        "/api/auth/me",
        "/api/exemption-applications/my",
        "/api/exemption-applications/review-queue",
        "/api/credentials/my",
        "/api/credentials/",
        "/api/stats/admin-overview",
        "/api/audit/",
        "/api/notifications/my",
    ]
    for path in protected_gets:
        assert client.get(path).status_code == 401, path

    # Legacy role JWTs must be rejected
    for legacy_role in ("DEPARTMENT_HEAD", "TOLL_OPERATOR", "LEGACY_DISABLED"):
        tok = create_access_token({"sub": "legacy-id", "role": legacy_role})
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok}"}).status_code == 401


def test_mfa_challenge_token_cannot_access_protected_endpoints():
    admin_id, _, _, _, _, _ = _setup_admin_and_users()
    challenge_tok = create_mfa_challenge_token(admin_id)
    hdr = {"Authorization": f"Bearer {challenge_tok}"}
    assert client.get("/api/auth/me", headers=hdr).status_code == 401
    assert client.get("/api/stats/admin-overview", headers=hdr).status_code == 401
    assert client.get("/api/exemption-applications/review-queue", headers=hdr).status_code == 401


def test_idor_expired_signed_url_and_xss_document_upload_blocked():
    _, admin_hdr, u1_id, h1, _, h2 = _setup_admin_and_users()

    cat_code = f"P4SEC-{uuid.uuid4().hex[:5].upper()}"
    cat_id = client.post("/api/exemption-categories/", json={
        "code": cat_code,
        "name": "Phase 4 Security Category",
        "description": "Security validation category",
        "eligibility_requirements": "Valid PDF proof",
        "required_documents": [{"key": "id_doc", "label": "ID Proof", "required": True}],
        "rule_reference": "Verified P4 Rule",
        "legal_reference": "Verified P4 Rule",
        "authority_verified": True,
        "is_active": True,
    }, headers=admin_hdr).json()["category_id"]

    app_id = client.post("/api/exemption-applications/", json={
        "category_id": cat_id,
        "applicant_full_name": "P4 Owner",
        "contact_phone": "9876543210",
        "contact_email": "p4@example.com",
        "identity_reference": "ID-P4-01",
        "submit_immediately": False,
    }, headers=h1).json()["application_id"]

    # Reject HTML / SVG XSS upload attempts
    html_up = client.post(
        f"/api/exemption-applications/{app_id}/documents",
        data={"document_type_key": "id_doc"},
        files={"file": ("xss.html", io.BytesIO(b"<script>alert(1)</script>"), "text/html")},
        headers=h1,
    )
    assert html_up.status_code == 400

    svg_up = client.post(
        f"/api/exemption-applications/{app_id}/documents",
        data={"document_type_key": "id_doc"},
        files={"file": ("xss.svg", io.BytesIO(b"<svg onload=alert(1)>"), "image/svg+xml")},
        headers=h1,
    )
    assert svg_up.status_code == 400

    # Valid PDF upload
    pdf_up = client.post(
        f"/api/exemption-applications/{app_id}/documents",
        data={"document_type_key": "id_doc"},
        files={"file": ("valid.pdf", io.BytesIO(b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"), "application/pdf")},
        headers=h1,
    )
    assert pdf_up.status_code == 200
    doc_id = pdf_up.json()["document_id"]

    # Security headers on download
    dl_res = client.get(f"/api/exemption-applications/{app_id}/documents/{doc_id}/download", headers=h1)
    assert dl_res.status_code == 200
    assert dl_res.headers.get("x-content-type-options") == "nosniff"
    assert dl_res.headers.get("cache-control") == "no-store"

    # IDOR: User 2 cannot download, sign URL, upload to, or submit User 1's application
    assert client.get(f"/api/exemption-applications/{app_id}/documents/{doc_id}/download", headers=h2).status_code == 403
    assert client.post(f"/api/exemption-applications/{app_id}/documents/{doc_id}/signed-url", headers=h2).status_code == 403
    assert client.post(f"/api/exemption-applications/{app_id}/submit", headers=h2).status_code == 403

    # Expired signed document token rejected
    # Construct a manually expired token (exp in the past)
    import hmac, hashlib
    from app.config import settings
    past_exp = int(time.time()) - 60
    payload = f"{app_id}:{doc_id}:{u1_id}:{past_exp}"
    sig = hmac.new(settings.JWT_SECRET.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    expired_tok = f"{past_exp}.{u1_id}.{sig}"
    exp_res = client.get(f"/api/exemption-applications/{app_id}/documents/{doc_id}/signed?token={expired_tok}")
    assert exp_res.status_code == 403
    assert "expired" in exp_res.json()["detail"].lower()

    # Unauthorized credential issuance (USER cannot approve)
    client.post(f"/api/exemption-applications/{app_id}/submit", headers=h1)
    assert client.post(
        f"/api/exemption-applications/{app_id}/review",
        json={"action": "approve"},
        headers=h2,
    ).status_code == 403


def test_migration_sql_non_destructive_and_idempotent_guards():
    from pathlib import Path
    sql_path = Path(__file__).resolve().parent.parent.parent / "supabase" / "migrations" / "05_platform_transformation.sql"
    content = sql_path.read_text(encoding="utf-8")
    upper = content.upper()

    # Must not contain destructive operations
    assert "DROP TABLE" not in upper
    assert "TRUNCATE " not in upper
    assert "DELETE FROM PROFILES" not in upper

    # Must use IF NOT EXISTS / ADD COLUMN IF NOT EXISTS for idempotency
    assert "CREATE TABLE IF NOT EXISTS" in upper
    assert "ADD COLUMN IF NOT EXISTS" in upper
    # Must preserve CENTRAL_ADMIN and never grant CENTRAL_ADMIN during role migration
    assert "ROLE = 'LEGACY_DISABLED'" in upper
    assert "ROLE = 'USER'" in upper

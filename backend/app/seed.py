import json
import uuid
from datetime import datetime, timezone
from app.config import settings
from app.database import get_db_connection, init_db
from app.auth import hash_password
from app.crypto import signer


def seed_database():
    """
    Initializes schema, records active signing key metadata, safely bootstraps
    Central Admin only when SEVA_ADMIN_PASS is explicitly provided, and seeds
    unverified demonstration exemption categories (initially inactive & unverified).
    """
    init_db()

    conn = get_db_connection()
    cursor = conn.cursor()

    now_iso = datetime.now(timezone.utc).isoformat()

    # 1. Record active Ed25519 signing key metadata
    cursor.execute(
        """
        INSERT OR IGNORE INTO signing_key_metadata (key_id, algorithm, public_key_hex, status, created_at)
        VALUES (?, 'Ed25519 (RFC 8032)', ?, 'active', ?)
        """,
        (signer.key_id, signer.get_public_key_hex(), now_iso),
    )

    # 2. Central Admin Account (never uses a hardcoded/predictable fallback password)
    cursor.execute("SELECT id FROM profiles WHERE role = 'CENTRAL_ADMIN' LIMIT 1")
    existing_admin = cursor.fetchone()
    if not existing_admin:
        admin_pass = (settings.DEFAULT_ADMIN_PASSWORD or "").strip()
        if not admin_pass:
            if settings.ENVIRONMENT.lower() == "production":
                conn.close()
                raise RuntimeError(
                    "SEVA_ADMIN_PASS must be set in production when no CENTRAL_ADMIN account exists."
                )
            print("[Seed] Skipping initial CENTRAL_ADMIN bootstrap (SEVA_ADMIN_PASS not set).")
        else:
            admin_id = "user-admin-01"
            admin_pw_hash = hash_password(admin_pass)
            cursor.execute(
                """
                INSERT OR IGNORE INTO profiles
                (id, username, email, password_hash, full_name, service_category, service_number,
                 role, account_type, status, must_change_password, is_active, created_at, updated_at)
                VALUES (?, ?, ?, ?, 'Central Platform Administrator', 'Platform', 'ADMIN-001',
                 'CENTRAL_ADMIN', 'central_admin', 'active', FALSE, TRUE, ?, ?)
                """,
                (
                    admin_id,
                    settings.DEFAULT_ADMIN_USERNAME,
                    settings.DEFAULT_ADMIN_EMAIL,
                    admin_pw_hash,
                    now_iso,
                    now_iso,
                ),
            )

    # 3. Demonstration Exemption Categories (ALL start inactive & unverified: PENDING_VERIFICATION)
    demo_categories = [
        {
            "id": "cat-demo-pwd",
            "code": "DEMO-PWD-ADAPTED",
            "name": "Specially Designed Vehicle for Persons with Disabilities (Demo)",
            "description": "Demonstration category for mechanical vehicles specially adapted for use by persons with disabilities.",
            "eligibility_requirements": "Valid disability certificate (UDID) and vehicle registration reflecting adapted vehicle class.",
            "docs": [
                {"key": "disability_certificate", "label": "Disability Certificate / UDID", "required": True, "description": "Valid government-issued disability certificate"},
                {"key": "vehicle_rc", "label": "Adapted Vehicle RC", "required": True, "description": "Registration Certificate showing adapted vehicle"},
            ],
            "policy": "FIXED_DAYS",
            "days": 365,
            "rule": "Demonstration Reference — Requires Central Admin Legal Verification",
            "legal_reference": "Pending Central Admin verification against applicable toll rules",
            "requires_vehicle": True,
            "is_other": False,
            "instructions": "Upload clear scans of your disability certificate and adapted vehicle RC.",
            "fields": [
                {"key": "udid_number", "label": "UDID / Certificate Number", "type": "text", "required": True, "placeholder": "e.g., UDID-2026-XXXX"},
                {"key": "issuing_medical_board", "label": "Issuing Medical Authority", "type": "text", "required": True, "placeholder": "District Medical Board"},
            ],
        },
        {
            "id": "cat-demo-emergency",
            "code": "DEMO-EMERGENCY-SVC",
            "name": "Emergency & Essential Services Vehicle (Demo)",
            "description": "Demonstration category for ambulances, fire-fighting vehicles, and essential emergency response vehicles.",
            "eligibility_requirements": "Vehicle must be registered and actively deployed for emergency medical, fire, or rescue operations.",
            "docs": [
                {"key": "vehicle_rc", "label": "Vehicle Registration Certificate (RC)", "required": True, "description": "RC specifying emergency vehicle class"},
                {"key": "service_permit", "label": "Operating Authority / Deployment Letter", "required": True, "description": "Official deployment authorization"},
            ],
            "policy": "FIXED_DAYS",
            "days": 365,
            "rule": "Demonstration Reference — Requires Central Admin Legal Verification",
            "legal_reference": "Pending Central Admin verification against applicable toll rules",
            "requires_vehicle": True,
            "is_other": False,
            "instructions": "Ensure the vehicle registration number matches the uploaded RC.",
            "fields": [
                {"key": "service_type", "label": "Emergency Service Type", "type": "dropdown", "required": True, "options": ["Ambulance", "Fire-Fighting", "Disaster Response", "Funeral Van"]},
                {"key": "operating_agency", "label": "Operating Hospital / Agency", "type": "text", "required": True, "placeholder": "Agency or hospital name"},
            ],
        },
        {
            "id": "cat-demo-citation",
            "code": "DEMO-AWARD-CITATION",
            "name": "Recognised Award / Citation Holder (Demo)",
            "description": "Demonstration category for holders of recognised national citations or statutory photo identity cards.",
            "eligibility_requirements": "Valid official photo identity card and formal citation/gazette notification.",
            "docs": [
                {"key": "identity_proof", "label": "Official Photo Identity Card", "required": True, "description": "Government-issued photo ID"},
                {"key": "award_citation", "label": "Official Citation / Gazette Document", "required": True, "description": "Supporting citation record"},
            ],
            "policy": "FIXED_DAYS",
            "days": 365,
            "rule": "Demonstration Reference — Requires Central Admin Legal Verification",
            "legal_reference": "Pending Central Admin verification against applicable toll rules",
            "requires_vehicle": False,
            "is_other": False,
            "instructions": "Upload clear scans of your photo ID and official citation.",
            "fields": [
                {"key": "citation_reference", "label": "Citation / Notification Reference", "type": "text", "required": True, "placeholder": "Gazette / Citation No."},
            ],
        },
        {
            "id": "cat-other-manual",
            "code": "OTHER-NOT-LISTED",
            "name": "Other / Not Listed (Manual Assessment)",
            "description": "For applicants claiming eligibility under an applicable rule not yet listed. Always requires manual Central Admin assessment and never issues credentials automatically.",
            "eligibility_requirements": "Applicant must state the applicable rule or legal basis and upload supporting documentary evidence for manual Central Admin review.",
            "docs": [
                {"key": "identity_proof", "label": "Applicant Photo Identity Proof", "required": True, "description": "Official photo ID"},
                {"key": "eligibility_evidence", "label": "Supporting Eligibility Evidence", "required": True, "description": "Official letter, permit, or statutory basis document"},
            ],
            "policy": "AUTHORITY_DEFINED",
            "days": 180,
            "rule": "Manual Case-by-Case Assessment (No Automatic Issuance)",
            "legal_reference": "Requires manual Central Admin legal verification per application",
            "requires_vehicle": False,
            "is_other": True,
            "instructions": "Describe the rule or legal ground under which you are requesting exemption and upload all supporting documents.",
            "fields": [
                {"key": "claimed_legal_basis", "label": "Claimed Rule / Legal Basis", "type": "textarea", "required": True, "placeholder": "Specify the exact rule, notification, or order"},
                {"key": "justification_summary", "label": "Eligibility Justification", "type": "textarea", "required": True, "placeholder": "Explain why this application qualifies"},
            ],
        },
    ]

    for cat in demo_categories:
        cursor.execute(
            """
            INSERT OR IGNORE INTO exemption_categories
            (id, code, name, description, eligibility_requirements, required_documents_json,
             validity_policy_type, validity_days, rule_reference, applicant_instructions,
             authorized_department_id, authorized_reviewer_id, authority_verified, is_active,
             legal_reference, approval_status, requires_vehicle, allow_renewal, is_other_category,
             created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, FALSE, FALSE, ?, 'PENDING_VERIFICATION', ?, TRUE, ?, 'system-seed', ?, ?)
            """,
            (
                cat["id"],
                cat["code"],
                cat["name"],
                cat["description"],
                cat["eligibility_requirements"],
                json.dumps(cat["docs"], ensure_ascii=False),
                cat["policy"],
                cat["days"],
                cat["rule"],
                cat["instructions"],
                cat["legal_reference"],
                bool(cat["requires_vehicle"]),
                bool(cat["is_other"]),
                now_iso,
                now_iso,
            ),
        )

        for idx, field in enumerate(cat.get("fields", [])):
            cursor.execute(
                """
                INSERT OR IGNORE INTO category_form_fields
                (id, category_id, field_key, label, field_type, is_required,
                 options_json, placeholder, help_text, sort_order, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?)
                """,
                (
                    f"cff-{cat['id']}-{field['key']}",
                    cat["id"],
                    field["key"],
                    field["label"],
                    field["type"],
                    bool(field.get("required", True)),
                    json.dumps(field.get("options", []), ensure_ascii=False),
                    field.get("placeholder", ""),
                    idx,
                    now_iso,
                    now_iso,
                ),
            )

    conn.commit()
    conn.close()
    print("[Seed] SEVA PASS unified platform database initialized successfully.")

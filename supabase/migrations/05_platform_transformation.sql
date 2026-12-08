-- ============================================================================
-- SEVA PASS: Phase 2 Platform Transformation Migration
-- File: supabase/migrations/05_platform_transformation.sql
--
-- PURPOSE:
-- 1. Safely migrates active roles to USER and CENTRAL_ADMIN while preserving
--    all historical tables (services, departments, pass_applications, issued_passes,
--    pass_revocations) without destructive drops.
-- 2. Disables legacy DEPARTMENT_HEAD / TOLL_OPERATOR roles from active access
--    without ever granting CENTRAL_ADMIN privileges.
-- 3. Adds dynamic form engine, document replacement & SHA-256 anomaly flags,
--    OCR extraction metadata, notifications, renewals, Admin TOTP MFA,
--    signing key metadata, and DB-backed shared rate limiting.
-- ============================================================================

BEGIN;

-- 1. Safe Role Migration on public.profiles
ALTER TABLE public.profiles DROP CONSTRAINT IF EXISTS profiles_role_check;
ALTER TABLE public.profiles DROP CONSTRAINT IF EXISTS profiles_account_type_check;

-- Migrate existing PERSONNEL -> USER (never granting CENTRAL_ADMIN)
UPDATE public.profiles
SET role = 'USER', account_type = 'user'
WHERE UPPER(role) = 'PERSONNEL';

-- Preserve CENTRAL_ADMIN accounts; normalize ADMIN -> CENTRAL_ADMIN
UPDATE public.profiles
SET role = 'CENTRAL_ADMIN', account_type = 'central_admin'
WHERE UPPER(role) IN ('CENTRAL_ADMIN', 'ADMIN', 'SUPER_ADMIN');

-- Disable legacy military Department Head / Toll Operator roles from active login
UPDATE public.profiles
SET role = 'LEGACY_DISABLED', account_type = 'legacy_disabled'
WHERE UPPER(role) IN ('DEPARTMENT_HEAD', 'DEPT_HEAD', 'DEPARTMENT_ADMIN', 'TOLL_OPERATOR', 'MEMBER');

ALTER TABLE public.profiles
    ADD CONSTRAINT profiles_role_check
    CHECK (UPPER(role) IN ('USER', 'CENTRAL_ADMIN', 'LEGACY_DISABLED'));

ALTER TABLE public.profiles
    ADD CONSTRAINT profiles_account_type_check
    CHECK (LOWER(account_type) IN ('user', 'central_admin', 'legacy_disabled', 'personnel', 'department_head', 'toll_operator'));

-- 2. Extend exemption_categories for strict legal & authority verification
ALTER TABLE public.exemption_categories ADD COLUMN IF NOT EXISTS legal_reference TEXT DEFAULT '';
ALTER TABLE public.exemption_categories ADD COLUMN IF NOT EXISTS source_url TEXT DEFAULT '';
ALTER TABLE public.exemption_categories ADD COLUMN IF NOT EXISTS last_verified_date TIMESTAMPTZ;
ALTER TABLE public.exemption_categories ADD COLUMN IF NOT EXISTS verified_by VARCHAR(64);
ALTER TABLE public.exemption_categories ADD COLUMN IF NOT EXISTS approval_status VARCHAR(32) NOT NULL DEFAULT 'PENDING_VERIFICATION';
ALTER TABLE public.exemption_categories ADD COLUMN IF NOT EXISTS requires_vehicle BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE public.exemption_categories ADD COLUMN IF NOT EXISTS required_declarations_json JSONB NOT NULL DEFAULT '[]'::jsonb;
ALTER TABLE public.exemption_categories ADD COLUMN IF NOT EXISTS allow_renewal BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE public.exemption_categories ADD COLUMN IF NOT EXISTS is_other_category BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE public.exemption_categories ADD COLUMN IF NOT EXISTS additional_conditions TEXT DEFAULT '';

-- 3. Extend exemption_applications for RESUBMITTED lifecycle & manual assessment
ALTER TABLE public.exemption_applications DROP CONSTRAINT IF EXISTS exemption_applications_status_check;
ALTER TABLE public.exemption_applications
    ADD CONSTRAINT exemption_applications_status_check
    CHECK (status IN ('DRAFT', 'SUBMITTED', 'UNDER_REVIEW', 'NEEDS_INFORMATION', 'RESUBMITTED', 'APPROVED', 'REJECTED'));

ALTER TABLE public.exemption_applications ADD COLUMN IF NOT EXISTS manual_assessment_required BOOLEAN NOT NULL DEFAULT FALSE;
ALTER TABLE public.exemption_applications ADD COLUMN IF NOT EXISTS vehicle_registration_number VARCHAR(64);
ALTER TABLE public.exemption_applications ADD COLUMN IF NOT EXISTS resubmitted_at TIMESTAMPTZ;

-- 4. Extend exemption_application_documents for replacement history
ALTER TABLE public.exemption_application_documents ADD COLUMN IF NOT EXISTS is_current BOOLEAN NOT NULL DEFAULT TRUE;
ALTER TABLE public.exemption_application_documents ADD COLUMN IF NOT EXISTS replaced_by_doc_id VARCHAR(64);

-- 5. Extend long_term_credentials for optional vehicle binding & conditions
ALTER TABLE public.long_term_credentials ADD COLUMN IF NOT EXISTS vehicle_registration_number VARCHAR(64);
ALTER TABLE public.long_term_credentials ADD COLUMN IF NOT EXISTS conditions TEXT DEFAULT '';
ALTER TABLE public.long_term_credentials ADD COLUMN IF NOT EXISTS is_non_expiring BOOLEAN NOT NULL DEFAULT FALSE;

-- 6. Dynamic Form Engine: category_form_fields
CREATE TABLE IF NOT EXISTS public.category_form_fields (
    id VARCHAR(64) PRIMARY KEY,
    category_id VARCHAR(64) NOT NULL REFERENCES public.exemption_categories(id) ON DELETE CASCADE,
    field_key VARCHAR(64) NOT NULL,
    label VARCHAR(255) NOT NULL,
    field_type VARCHAR(32) NOT NULL CHECK (
        field_type IN ('text', 'textarea', 'date', 'dropdown', 'radio', 'checkbox', 'vehicle_reg', 'file', 'number', 'email', 'phone')
    ),
    is_required BOOLEAN NOT NULL DEFAULT TRUE,
    options_json JSONB DEFAULT '[]'::jsonb,
    validation_regex VARCHAR(255),
    placeholder VARCHAR(255) DEFAULT '',
    help_text TEXT DEFAULT '',
    sort_order INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (category_id, field_key)
);

-- 7. Category Document Requirements (structured relational table)
CREATE TABLE IF NOT EXISTS public.category_document_requirements (
    id VARCHAR(64) PRIMARY KEY,
    category_id VARCHAR(64) NOT NULL REFERENCES public.exemption_categories(id) ON DELETE CASCADE,
    doc_key VARCHAR(64) NOT NULL,
    label VARCHAR(255) NOT NULL,
    description TEXT DEFAULT '',
    is_required BOOLEAN NOT NULL DEFAULT TRUE,
    allowed_mime_types_json JSONB DEFAULT '["application/pdf","image/jpeg","image/png","image/webp"]'::jsonb,
    max_size_bytes INT NOT NULL DEFAULT 5242880,
    sort_order INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (category_id, doc_key)
);

-- 8. Dynamic Application Field Values
CREATE TABLE IF NOT EXISTS public.application_field_values (
    id VARCHAR(64) PRIMARY KEY,
    application_id VARCHAR(64) NOT NULL REFERENCES public.exemption_applications(id) ON DELETE CASCADE,
    field_key VARCHAR(64) NOT NULL,
    field_value TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (application_id, field_key)
);

-- 9. Application Status History
CREATE TABLE IF NOT EXISTS public.application_status_history (
    id VARCHAR(64) PRIMARY KEY,
    application_id VARCHAR(64) NOT NULL REFERENCES public.exemption_applications(id) ON DELETE CASCADE,
    from_status VARCHAR(32),
    to_status VARCHAR(32) NOT NULL,
    actor_id VARCHAR(64) NOT NULL REFERENCES public.profiles(id) ON DELETE RESTRICT,
    actor_role VARCHAR(32) NOT NULL,
    reason TEXT DEFAULT '',
    notes TEXT DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 10. Rule-Based Anomaly & Review Flags
CREATE TABLE IF NOT EXISTS public.application_review_flags (
    id VARCHAR(64) PRIMARY KEY,
    application_id VARCHAR(64) NOT NULL REFERENCES public.exemption_applications(id) ON DELETE CASCADE,
    flag_code VARCHAR(64) NOT NULL,
    severity VARCHAR(16) NOT NULL DEFAULT 'MEDIUM',
    reason TEXT NOT NULL,
    is_resolved BOOLEAN NOT NULL DEFAULT FALSE,
    resolved_by VARCHAR(64) REFERENCES public.profiles(id) ON DELETE SET NULL,
    resolution_note TEXT DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at TIMESTAMPTZ
);

-- 11. AI-Assisted OCR Document Extractions (Untrusted assistive outputs)
CREATE TABLE IF NOT EXISTS public.document_extractions (
    id VARCHAR(64) PRIMARY KEY,
    document_id VARCHAR(64) NOT NULL REFERENCES public.exemption_application_documents(id) ON DELETE CASCADE,
    application_id VARCHAR(64) NOT NULL REFERENCES public.exemption_applications(id) ON DELETE CASCADE,
    provider_name VARCHAR(64) NOT NULL,
    model_version VARCHAR(64) NOT NULL,
    extracted_fields_json JSONB DEFAULT '{}'::jsonb,
    confidence_score DOUBLE PRECISION DEFAULT 0.0,
    mismatches_json JSONB DEFAULT '[]'::jsonb,
    missing_fields_json JSONB DEFAULT '[]'::jsonb,
    review_recommendation TEXT DEFAULT '',
    admin_corrected_fields_json JSONB,
    reviewed_by VARCHAR(64) REFERENCES public.profiles(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 12. Credential Renewals
CREATE TABLE IF NOT EXISTS public.credential_renewals (
    id VARCHAR(64) PRIMARY KEY,
    previous_credential_id VARCHAR(64) NOT NULL REFERENCES public.long_term_credentials(id) ON DELETE RESTRICT,
    renewal_application_id VARCHAR(64) NOT NULL REFERENCES public.exemption_applications(id) ON DELETE RESTRICT,
    applicant_id VARCHAR(64) NOT NULL REFERENCES public.profiles(id) ON DELETE RESTRICT,
    status VARCHAR(32) NOT NULL DEFAULT 'PENDING',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 13. In-App Notifications
CREATE TABLE IF NOT EXISTS public.notifications (
    id VARCHAR(64) PRIMARY KEY,
    user_id VARCHAR(64) NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    title VARCHAR(255) NOT NULL,
    message TEXT NOT NULL,
    notification_type VARCHAR(64) NOT NULL,
    related_entity_type VARCHAR(64),
    related_entity_id VARCHAR(64),
    is_read BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 14. Signing Key Metadata (Versioned Key Rotation Support)
CREATE TABLE IF NOT EXISTS public.signing_key_metadata (
    key_id VARCHAR(64) PRIMARY KEY,
    algorithm VARCHAR(64) NOT NULL DEFAULT 'Ed25519 (RFC 8032)',
    public_key_hex VARCHAR(128) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'active',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    retired_at TIMESTAMPTZ
);

-- 15. Admin TOTP MFA Settings (Encrypted TOTP Secret + Hashed Recovery Codes)
CREATE TABLE IF NOT EXISTS public.admin_mfa_settings (
    user_id VARCHAR(64) PRIMARY KEY REFERENCES public.profiles(id) ON DELETE CASCADE,
    totp_secret_encrypted TEXT NOT NULL,
    recovery_codes_hashes_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    is_enabled BOOLEAN NOT NULL DEFAULT FALSE,
    enabled_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 16. Shared DB-Backed Rate Limit Table (Multi-Instance Safe)
CREATE TABLE IF NOT EXISTS public.rate_limit_entries (
    bucket_key VARCHAR(255) PRIMARY KEY,
    request_count INT NOT NULL DEFAULT 1,
    window_start TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_cat_form_fields_cat ON public.category_form_fields(category_id);
CREATE INDEX IF NOT EXISTS idx_app_field_vals_app ON public.application_field_values(application_id);
CREATE INDEX IF NOT EXISTS idx_app_status_hist_app ON public.application_status_history(application_id);
CREATE INDEX IF NOT EXISTS idx_app_flags_app ON public.application_review_flags(application_id);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON public.notifications(user_id, is_read);
CREATE INDEX IF NOT EXISTS idx_exemption_docs_sha256 ON public.exemption_application_documents(sha256_checksum);

-- Row Level Security (RLS) & Least Privilege
ALTER TABLE public.category_form_fields ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.category_document_requirements ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.application_field_values ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.application_status_history ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.application_review_flags ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.document_extractions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.credential_renewals ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.notifications ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.signing_key_metadata ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.admin_mfa_settings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.rate_limit_entries ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON public.category_form_fields, public.category_document_requirements,
    public.application_field_values, public.application_status_history,
    public.application_review_flags, public.document_extractions,
    public.credential_renewals, public.notifications,
    public.signing_key_metadata, public.admin_mfa_settings,
    public.rate_limit_entries FROM anon, authenticated, PUBLIC;

GRANT ALL ON public.category_form_fields, public.category_document_requirements,
    public.application_field_values, public.application_status_history,
    public.application_review_flags, public.document_extractions,
    public.credential_renewals, public.notifications,
    public.signing_key_metadata, public.admin_mfa_settings,
    public.rate_limit_entries TO service_role;

-- 6. Update verification_logs constraints for unified credential verification
ALTER TABLE verification_logs DROP CONSTRAINT IF EXISTS verification_logs_pass_id_fkey;
ALTER TABLE verification_logs DROP CONSTRAINT IF EXISTS verification_logs_verification_result_check;
ALTER TABLE verification_logs
    ADD CONSTRAINT verification_logs_verification_result_check
    CHECK (verification_result IN (
        'VALID', 'INVALID', 'INVALID SIGNATURE', 'EXPIRED', 'REVOKED',
        'NOT_FOUND', 'NOT FOUND', 'NOT_YET_VALID',
        'VEHICLE MISMATCH', 'VEHICLE_MISMATCH', 'REPLAY DETECTED', 'MANUAL REVIEW REQUIRED'
    ));

COMMIT;

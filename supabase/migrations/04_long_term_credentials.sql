-- ============================================================================
-- SEVA PASS: Multi-Category Applications & Long-Term Digital Credentials
-- File: supabase/migrations/04_long_term_credentials.sql
--
-- PURPOSE:
-- Adds repeatable, foreign-key-enforced PostgreSQL tables for:
--   1. exemption_categories
--   2. exemption_applications
--   3. exemption_application_documents
--   4. exemption_application_reviews
--   5. long_term_credentials
--   6. credential_revocations
--
-- SECURITY:
-- - Enables Row Level Security (RLS) on all new tables.
-- - Grants least-privilege access strictly to service_role (FastAPI backend).
-- - Revokes direct public/authenticated PostgREST access to private documents and credentials.
-- - Prevents duplicate credential issuance via UNIQUE constraint on application_id.
-- - Enforces ON DELETE RESTRICT on issued credentials and revocations.
-- ============================================================================

BEGIN;

-- 1. Exemption Categories (Configurable by Central Admin, activated only after authority verification)
CREATE TABLE IF NOT EXISTS public.exemption_categories (
    id VARCHAR(64) PRIMARY KEY,
    code VARCHAR(64) UNIQUE NOT NULL,
    name VARCHAR(255) NOT NULL,
    description TEXT NOT NULL,
    eligibility_requirements TEXT NOT NULL,
    required_documents_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    validity_policy_type VARCHAR(32) NOT NULL DEFAULT 'FIXED_DAYS',
    validity_days INT DEFAULT 365 CHECK (validity_days IS NULL OR validity_days > 0),
    rule_reference TEXT NOT NULL,
    applicant_instructions TEXT DEFAULT '',
    authorized_department_id VARCHAR(64) REFERENCES public.departments(id) ON DELETE SET NULL,
    authorized_reviewer_id VARCHAR(64) REFERENCES public.profiles(id) ON DELETE SET NULL,
    authority_verified BOOLEAN NOT NULL DEFAULT FALSE,
    is_active BOOLEAN NOT NULL DEFAULT FALSE,
    created_by VARCHAR(64) REFERENCES public.profiles(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Exemption Applications
CREATE TABLE IF NOT EXISTS public.exemption_applications (
    id VARCHAR(64) PRIMARY KEY,
    application_number VARCHAR(64) UNIQUE NOT NULL,
    applicant_id VARCHAR(64) NOT NULL REFERENCES public.profiles(id) ON DELETE RESTRICT,
    category_id VARCHAR(64) NOT NULL REFERENCES public.exemption_categories(id) ON DELETE RESTRICT,
    applicant_full_name VARCHAR(255) NOT NULL,
    contact_phone VARCHAR(32) NOT NULL,
    contact_email VARCHAR(255) NOT NULL,
    residential_address TEXT DEFAULT '',
    identity_reference VARCHAR(128) NOT NULL,
    additional_details_json JSONB DEFAULT '{}'::jsonb,
    status VARCHAR(32) NOT NULL DEFAULT 'DRAFT'
        CHECK (status IN ('DRAFT', 'SUBMITTED', 'UNDER_REVIEW', 'NEEDS_INFORMATION', 'APPROVED', 'REJECTED')),
    reviewer_notes TEXT,
    info_request_reason TEXT,
    applicant_response TEXT,
    rejection_reason TEXT,
    reviewed_by VARCHAR(64) REFERENCES public.profiles(id) ON DELETE SET NULL,
    reviewed_at TIMESTAMPTZ,
    submitted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 3. Exemption Application Supporting Documents (Metadata for Private Bucket / Private Store)
CREATE TABLE IF NOT EXISTS public.exemption_application_documents (
    id VARCHAR(64) PRIMARY KEY,
    application_id VARCHAR(64) NOT NULL REFERENCES public.exemption_applications(id) ON DELETE CASCADE,
    uploader_id VARCHAR(64) NOT NULL REFERENCES public.profiles(id) ON DELETE RESTRICT,
    document_type_key VARCHAR(64) NOT NULL,
    document_label VARCHAR(255) NOT NULL,
    original_filename VARCHAR(255) NOT NULL,
    content_type VARCHAR(128) NOT NULL,
    file_size_bytes INT NOT NULL CHECK (file_size_bytes > 0),
    sha256_checksum VARCHAR(64) NOT NULL,
    storage_backend VARCHAR(32) NOT NULL,
    storage_path TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 4. Exemption Application Review & Decision History
CREATE TABLE IF NOT EXISTS public.exemption_application_reviews (
    id VARCHAR(64) PRIMARY KEY,
    application_id VARCHAR(64) NOT NULL REFERENCES public.exemption_applications(id) ON DELETE CASCADE,
    actor_id VARCHAR(64) NOT NULL REFERENCES public.profiles(id) ON DELETE RESTRICT,
    actor_role VARCHAR(32) NOT NULL,
    action VARCHAR(32) NOT NULL,
    from_status VARCHAR(32),
    to_status VARCHAR(32) NOT NULL,
    comment TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 5. Long-Term Digital Credentials
CREATE TABLE IF NOT EXISTS public.long_term_credentials (
    id VARCHAR(64) PRIMARY KEY,
    credential_code VARCHAR(64) UNIQUE NOT NULL,
    application_id VARCHAR(64) UNIQUE NOT NULL REFERENCES public.exemption_applications(id) ON DELETE RESTRICT,
    applicant_id VARCHAR(64) NOT NULL REFERENCES public.profiles(id) ON DELETE RESTRICT,
    category_id VARCHAR(64) NOT NULL REFERENCES public.exemption_categories(id) ON DELETE RESTRICT,
    issuing_department_id VARCHAR(64) REFERENCES public.departments(id) ON DELETE SET NULL,
    issuing_authority_name VARCHAR(255) NOT NULL,
    issued_by VARCHAR(64) NOT NULL REFERENCES public.profiles(id) ON DELETE RESTRICT,
    validity_policy VARCHAR(64) NOT NULL,
    valid_from TIMESTAMPTZ NOT NULL,
    valid_until TIMESTAMPTZ NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked', 'expired')),
    signature_algorithm VARCHAR(32) NOT NULL DEFAULT 'Ed25519',
    key_id VARCHAR(64) NOT NULL DEFAULT 'seva-ed25519-v1',
    signature_hex TEXT NOT NULL,
    canonical_payload_json TEXT NOT NULL,
    qr_payload_encoded TEXT NOT NULL,
    issued_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 6. Long-Term Credential Revocations
CREATE TABLE IF NOT EXISTS public.credential_revocations (
    id VARCHAR(64) PRIMARY KEY,
    credential_id VARCHAR(64) NOT NULL REFERENCES public.long_term_credentials(id) ON DELETE RESTRICT,
    revoked_by VARCHAR(64) NOT NULL REFERENCES public.profiles(id) ON DELETE RESTRICT,
    revocation_reason TEXT NOT NULL,
    revocation_category VARCHAR(64) DEFAULT 'Administrative Cancellation',
    revoked_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_exemption_cat_active ON public.exemption_categories(is_active);
CREATE INDEX IF NOT EXISTS idx_exemption_apps_applicant ON public.exemption_applications(applicant_id);
CREATE INDEX IF NOT EXISTS idx_exemption_apps_cat ON public.exemption_applications(category_id);
CREATE INDEX IF NOT EXISTS idx_exemption_apps_status ON public.exemption_applications(status);
CREATE INDEX IF NOT EXISTS idx_exemption_docs_app ON public.exemption_application_documents(application_id);
CREATE INDEX IF NOT EXISTS idx_exemption_reviews_app ON public.exemption_application_reviews(application_id);
CREATE INDEX IF NOT EXISTS idx_ltc_code ON public.long_term_credentials(credential_code);
CREATE INDEX IF NOT EXISTS idx_ltc_applicant ON public.long_term_credentials(applicant_id);

-- Row Level Security (RLS) & Least-Privilege Grants
ALTER TABLE public.exemption_categories ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.exemption_applications ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.exemption_application_documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.exemption_application_reviews ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.long_term_credentials ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.credential_revocations ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON public.exemption_categories FROM anon, authenticated, PUBLIC;
REVOKE ALL ON public.exemption_applications FROM anon, authenticated, PUBLIC;
REVOKE ALL ON public.exemption_application_documents FROM anon, authenticated, PUBLIC;
REVOKE ALL ON public.exemption_application_reviews FROM anon, authenticated, PUBLIC;
REVOKE ALL ON public.long_term_credentials FROM anon, authenticated, PUBLIC;
REVOKE ALL ON public.credential_revocations FROM anon, authenticated, PUBLIC;

GRANT SELECT, INSERT, UPDATE, DELETE ON public.exemption_categories TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.exemption_applications TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.exemption_application_documents TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.exemption_application_reviews TO service_role;
GRANT SELECT, INSERT, UPDATE, DELETE ON public.long_term_credentials TO service_role;
GRANT SELECT, INSERT ON public.credential_revocations TO service_role;

COMMIT;

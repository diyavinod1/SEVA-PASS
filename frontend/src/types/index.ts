export type UserRole = 'USER' | 'CENTRAL_ADMIN';

export interface UserProfile {
  id: string;
  username: string;
  full_name: string;
  email?: string;
  phone?: string;
  role: UserRole;
  must_change_password?: boolean;
}

export interface DocumentRequirementSpec {
  key: string;
  label: string;
  required: boolean;
  description?: string;
}

export type DynamicFieldType =
  | 'text'
  | 'textarea'
  | 'date'
  | 'dropdown'
  | 'radio'
  | 'checkbox'
  | 'vehicle_reg'
  | 'file'
  | 'number'
  | 'email'
  | 'phone';

export interface CategoryFormField {
  id?: string;
  category_id?: string;
  field_key: string;
  label: string;
  field_type: DynamicFieldType;
  is_required: boolean;
  options: string[];
  validation_regex?: string;
  placeholder?: string;
  help_text?: string;
  sort_order: number;
}

export interface ExemptionCategory {
  id: string;
  code: string;
  name: string;
  description: string;
  eligibility_requirements: string;
  required_documents: DocumentRequirementSpec[];
  required_declarations?: string[];
  validity_policy_type: 'FIXED_DAYS' | 'AUTHORITY_DEFINED' | 'ANNUAL';
  validity_days: number;
  rule_reference: string;
  legal_reference?: string;
  source_url?: string;
  approval_status: 'PENDING_VERIFICATION' | 'VERIFIED' | string;
  applicant_instructions?: string;
  additional_conditions?: string;
  authority_verified: boolean;
  is_active: boolean;
  requires_vehicle: boolean;
  allow_renewal: boolean;
  is_other_category: boolean;
  form_fields?: CategoryFormField[];
  created_at?: string;
  updated_at?: string;
}

export interface ApplicationDocument {
  id: string;
  application_id: string;
  document_type_key: string;
  document_label: string;
  original_filename: string;
  content_type: string;
  file_size_bytes: number;
  sha256_checksum: string;
  is_current?: boolean;
  replaced_by_doc_id?: string | null;
  created_at: string;
}

export interface ApplicationReviewHistoryItem {
  id: string;
  application_id: string;
  actor_id: string;
  actor_name?: string;
  actor_role: string;
  action: string;
  from_status?: string;
  to_status: string;
  comment?: string;
  created_at: string;
}

export interface ApplicationReviewFlag {
  id: string;
  application_id: string;
  flag_code: string;
  severity: string;
  reason: string;
  is_resolved: boolean;
  created_at: string;
}

export interface LongTermCredential {
  id: string;
  credential_code: string;
  application_id: string;
  applicant_id: string;
  applicant_name?: string;
  applicant_username?: string;
  category_id: string;
  category_name?: string;
  category_code?: string;
  rule_reference?: string;
  issuing_authority_name: string;
  validity_policy: string;
  valid_from: string;
  valid_until: string;
  vehicle_registration_number?: string;
  conditions?: string;
  is_non_expiring?: boolean;
  status: 'active' | 'revoked' | 'expired';
  signature_algorithm: string;
  key_id: string;
  qr_payload_encoded: string;
  qr_data_url?: string;
  issued_at: string;
  revocation_reason?: string;
  revocation_category?: string;
  revoked_at?: string;
}

export interface ExemptionApplication {
  id: string;
  application_number: string;
  applicant_id: string;
  applicant_username?: string;
  category_id: string;
  category_name: string;
  category_code: string;
  rule_reference: string;
  legal_reference?: string;
  applicant_full_name: string;
  contact_phone: string;
  contact_email: string;
  residential_address?: string;
  identity_reference: string;
  vehicle_registration_number?: string;
  manual_assessment_required?: boolean;
  additional_details?: Record<string, unknown>;
  dynamic_field_values?: Record<string, string>;
  status:
    | 'DRAFT'
    | 'SUBMITTED'
    | 'UNDER_REVIEW'
    | 'NEEDS_INFORMATION'
    | 'RESUBMITTED'
    | 'APPROVED'
    | 'REJECTED';
  reviewer_notes?: string;
  info_request_reason?: string;
  applicant_response?: string;
  rejection_reason?: string;
  submitted_at?: string;
  resubmitted_at?: string;
  reviewed_at?: string;
  created_at: string;
  required_documents?: DocumentRequirementSpec[];
  documents: ApplicationDocument[];
  review_history: ApplicationReviewHistoryItem[];
  review_flags?: ApplicationReviewFlag[];
  issued_credential?: {
    id: string;
    credential_code: string;
    status: string;
    valid_from: string;
    valid_until: string;
    issued_at: string;
  } | null;
}

export interface NotificationItem {
  id: string;
  user_id: string;
  title: string;
  message: string;
  notification_type: string;
  related_entity_type?: string;
  related_entity_id?: string;
  is_read: boolean;
  created_at: string;
}

export interface VerificationResponse {
  result: 'VALID' | 'EXPIRED' | 'REVOKED' | 'INVALID' | 'NOT_FOUND' | 'NOT_YET_VALID' | string;
  message: string;
  pass_data?: {
    credential_type?: string;
    pass_code?: string;
    credential_code?: string;
    category_name?: string;
    category_code?: string;
    department_name?: string;
    issuing_authority?: string;
    validity_policy?: string;
    valid_from?: string;
    valid_until?: string;
    eligibility_basis?: string;
    signature_algorithm?: string;
    key_id?: string;
    issued_at?: string;
    revoked_at?: string;
    revocation_reason?: string;
  } | null;
  verification_checks: Record<string, boolean>;
  log_id: string;
  timestamp: string;
}

export interface AuditLogItem {
  id: string;
  event_type: string;
  actor_id?: string;
  actor_email?: string;
  actor_role?: string;
  entity_type: string;
  entity_id?: string;
  outcome: string;
  details?: string;
  ip_address?: string;
  created_at: string;
}

export interface AdminOverviewStats {
  metrics: {
    total_users: number;
    total_categories: number;
    active_categories: number;
    total_applications: number;
    pending_applications: number;
    needs_info_applications: number;
    approved_applications: number;
    rejected_applications: number;
    total_credentials: number;
    active_credentials: number;
    revoked_credentials: number;
    unresolved_flags: number;
    total_verifications: number;
    successful_verifications: number;
    failed_verifications: number;
  };
  verification_breakdown: Array<{ verification_result: string; count: number }>;
  recent_applications: Array<{
    id: string;
    application_number: string;
    applicant_full_name: string;
    status: string;
    manual_assessment_required: boolean;
    created_at: string;
    category_name: string;
  }>;
  security_info: {
    key_id: string;
    algorithm: string;
    environment: string;
  };
}

import type {
  AdminOverviewStats,
  AuditLogItem,
  CategoryFormField,
  ExemptionApplication,
  ExemptionCategory,
  LongTermCredential,
  NotificationItem,
  UserProfile,
  VerificationResponse,
} from '../types';

const API_BASE =
  (import.meta as unknown as { env?: { VITE_API_URL?: string } }).env?.VITE_API_URL?.replace(/\/$/, '') ||
  'http://127.0.0.1:8000';

const TOKEN_KEY = 'seva_pass_token';
const USER_KEY = 'seva_pass_user';

export function getStoredToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function getStoredUser(): UserProfile | null {
  const raw = localStorage.getItem(USER_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as UserProfile;
  } catch {
    return null;
  }
}

export function setAuthSession(token: string, user: UserProfile): void {
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
}

export function clearAuthSession(): void {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

async function apiFetch<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = getStoredToken();
  const headers: Record<string, string> = {
    ...(options.headers as Record<string, string> | undefined),
  };
  if (token && !headers['Authorization']) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  if (!(options.body instanceof FormData) && !headers['Content-Type']) {
    headers['Content-Type'] = 'application/json';
  }

  const res = await fetch(`${API_BASE}${path}`, { ...options, headers });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const err = await res.json();
      if (err?.detail) detail = typeof err.detail === 'string' ? err.detail : JSON.stringify(err.detail);
    } catch {
      // ignore JSON parse error
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export interface LoginResponse {
  mfa_required: boolean;
  mfa_challenge_token?: string;
  access_token?: string;
  token_type: string;
  user?: UserProfile;
}

export const authApi = {
  login: (username_or_email: string, password: string) =>
    apiFetch<LoginResponse>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username_or_email, password }),
    }),
  verifyMfaLogin: (mfa_challenge_token: string, code: string, use_recovery_code: boolean) =>
    apiFetch<LoginResponse>('/api/auth/mfa/verify', {
      method: 'POST',
      body: JSON.stringify({ mfa_challenge_token, code, use_recovery_code }),
    }),
  register: (payload: {
    username: string;
    password: string;
    full_name: string;
    email: string;
    phone: string;
    residential_address?: string;
  }) =>
    apiFetch<{ access_token: string; token_type: string; user: UserProfile }>('/api/auth/register', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  me: () => apiFetch<UserProfile>('/api/auth/me'),
  updateProfile: (payload: { full_name?: string; email?: string; phone?: string }) =>
    apiFetch<UserProfile>('/api/auth/me', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  mfaStatus: () => apiFetch<{ is_enabled: boolean; enabled_at?: string | null }>('/api/auth/mfa/status'),
  mfaSetup: () =>
    apiFetch<{ secret: string; provisioning_uri: string; recovery_codes: string[] }>('/api/auth/mfa/setup', {
      method: 'POST',
    }),
  mfaEnable: (code: string) =>
    apiFetch<{ is_enabled: boolean; message: string }>('/api/auth/mfa/enable', {
      method: 'POST',
      body: JSON.stringify({ code }),
    }),
  mfaDisable: (code: string) =>
    apiFetch<{ is_enabled: boolean; message: string }>('/api/auth/mfa/disable', {
      method: 'POST',
      body: JSON.stringify({ code }),
    }),
};

export const categoriesApi = {
  listActive: () => apiFetch<{ categories: ExemptionCategory[] }>('/api/exemption-categories/active'),
  listAll: () => apiFetch<{ categories: ExemptionCategory[] }>('/api/exemption-categories/'),
  create: (payload: Record<string, unknown>) =>
    apiFetch<{ status: string; category_id: string; code: string }>('/api/exemption-categories/', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  update: (categoryId: string, payload: Record<string, unknown>) =>
    apiFetch<{ status: string; category_id: string }>(`/api/exemption-categories/${categoryId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  replaceFields: (categoryId: string, fields: CategoryFormField[]) =>
    apiFetch<{ status: string; category_id: string; field_count: number }>(
      `/api/exemption-categories/${categoryId}/fields`,
      {
        method: 'PUT',
        body: JSON.stringify(fields),
      }
    ),
};

export const applicationsApi = {
  create: (payload: {
    category_id: string;
    applicant_full_name: string;
    contact_phone: string;
    contact_email: string;
    residential_address?: string;
    identity_reference: string;
    vehicle_registration_number?: string;
    dynamic_field_values?: Record<string, unknown>;
    additional_details?: Record<string, unknown>;
    submit_immediately?: boolean;
  }) =>
    apiFetch<{
      status: string;
      application_id: string;
      application_number: string;
      application_status: string;
      manual_assessment_required: boolean;
    }>('/api/exemption-applications/', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  uploadDocument: (
    applicationId: string,
    documentTypeKey: string,
    file: File,
    replacesDocId?: string
  ) => {
    const fd = new FormData();
    fd.append('document_type_key', documentTypeKey);
    if (replacesDocId) fd.append('replaces_doc_id', replacesDocId);
    fd.append('file', file);
    return apiFetch<{
      status: string;
      document_id: string;
      sha256_checksum: string;
      duplicate_detected: boolean;
    }>(`/api/exemption-applications/${applicationId}/documents`, {
      method: 'POST',
      body: fd,
    });
  },
  submit: (applicationId: string) =>
    apiFetch<{ status: string; application_id: string; application_status: string }>(
      `/api/exemption-applications/${applicationId}/submit`,
      { method: 'POST' }
    ),
  respond: (
    applicationId: string,
    payload: {
      applicant_response: string;
      residential_address?: string;
      identity_reference?: string;
      vehicle_registration_number?: string;
      dynamic_field_values?: Record<string, unknown>;
    }
  ) =>
    apiFetch<{ status: string; application_id: string; application_status: string }>(
      `/api/exemption-applications/${applicationId}/respond`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      }
    ),
  my: () => apiFetch<{ applications: ExemptionApplication[] }>('/api/exemption-applications/my'),
  reviewQueue: (statusFilter = 'ALL', categoryId = 'all') =>
    apiFetch<{ applications: ExemptionApplication[] }>(
      `/api/exemption-applications/review-queue?status_filter=${encodeURIComponent(statusFilter)}&category_id=${encodeURIComponent(categoryId)}`
    ),
  review: (
    applicationId: string,
    payload: {
      action: 'under_review' | 'request_info' | 'approve' | 'reject';
      comment?: string;
      info_request_reason?: string;
      rejection_reason?: string;
      valid_from?: string;
      valid_until?: string;
      conditions?: string;
      is_non_expiring?: boolean;
    }
  ) =>
    apiFetch<{
      status: string;
      application_status: string;
      credential_id?: string;
      credential_code?: string;
    }>(`/api/exemption-applications/${applicationId}/review`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  downloadDocumentBlob: async (applicationId: string, docId: string): Promise<Blob> => {
    const token = getStoredToken();
    const res = await fetch(
      `${API_BASE}/api/exemption-applications/${applicationId}/documents/${docId}/download`,
      {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      }
    );
    if (!res.ok) throw new Error('Unable to download private document.');
    return res.blob();
  },
};

export const credentialsApi = {
  my: () => apiFetch<{ credentials: LongTermCredential[] }>('/api/credentials/my'),
  listAll: () => apiFetch<{ credentials: LongTermCredential[] }>('/api/credentials/'),
  revoke: (credential_id: string, reason: string, category = 'Administrative Cancellation') =>
    apiFetch<{ status: string; message: string }>('/api/credentials/revoke', {
      method: 'POST',
      body: JSON.stringify({ credential_id, reason, category }),
    }),
};

export const verificationApi = {
  publicKey: () =>
    apiFetch<{ key_id: string; algorithm: string; public_key_hex: string; public_key_pem: string }>(
      '/api/verification/public-key'
    ),
  verifyPublic: (payload: { pass_code?: string; qr_payload?: string; toll_plaza_name?: string }) =>
    apiFetch<VerificationResponse>('/api/verification/verify-public', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
};

export const statsApi = {
  adminOverview: () => apiFetch<AdminOverviewStats>('/api/stats/admin-overview'),
};

export const auditApi = {
  list: (eventType = '', outcome = '', limit = 50) => {
    const params = new URLSearchParams();
    if (eventType) params.set('event_type', eventType);
    if (outcome) params.set('outcome', outcome);
    params.set('limit', String(limit));
    return apiFetch<{ audit_logs: AuditLogItem[] }>(`/api/audit/?${params.toString()}`);
  },
};

export const notificationsApi = {
  my: () => apiFetch<{ notifications: NotificationItem[] }>('/api/notifications/my'),
  markRead: (id: string) =>
    apiFetch<{ status: string }>(`/api/notifications/${id}/read`, { method: 'POST' }),
};

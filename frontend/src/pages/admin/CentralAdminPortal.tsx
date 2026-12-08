import React, { useState, useEffect, useCallback } from 'react';
import {
  BarChart3,
  ClipboardCheck,
  FolderCog,
  ShieldCheck,
  ScrollText,
  KeyRound,
  Loader2,
  AlertCircle,
  CheckCircle2,
  Download,
  Ban,
  Plus,
  Trash2,
  Flag,
  MessageSquare,
  Clock,
} from 'lucide-react';
import { SafeRichText } from '../../components/RichTextEditor';
import {
  applicationsApi,
  auditApi,
  authApi,
  categoriesApi,
  credentialsApi,
  statsApi,
} from '../../services/api';
import type {
  AdminOverviewStats,
  AuditLogItem,
  CategoryFormField,
  DynamicFieldType,
  ExemptionApplication,
  ExemptionCategory,
  LongTermCredential,
} from '../../types';

type AdminTab = 'overview' | 'queue' | 'categories' | 'credentials' | 'audit' | 'security';

export const CentralAdminPortal: React.FC = () => {
  const [tab, setTab] = useState<AdminTab>('overview');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);

  const [stats, setStats] = useState<AdminOverviewStats | null>(null);
  const [queue, setQueue] = useState<ExemptionApplication[]>([]);
  const [statusFilter, setStatusFilter] = useState('ALL');
  const [categories, setCategories] = useState<ExemptionCategory[]>([]);
  const [credentials, setCredentials] = useState<LongTermCredential[]>([]);
  const [auditLogs, setAuditLogs] = useState<AuditLogItem[]>([]);

  // Review modal state
  const [decisionApp, setDecisionApp] = useState<ExemptionApplication | null>(null);
  const [decisionAction, setDecisionAction] = useState<'approve' | 'reject' | 'request_info'>('approve');
  const [decisionComment, setDecisionComment] = useState('');
  const [decisionConditions, setDecisionConditions] = useState('');
  const [decisionNonExpiring, setDecisionNonExpiring] = useState(false);
  const [decisionBusy, setDecisionBusy] = useState(false);

  // Category creation / form field editor
  const [showNewCat, setShowNewCat] = useState(false);
  const [newCat, setNewCat] = useState({
    code: '',
    name: '',
    description: '',
    eligibility_requirements: '',
    rule_reference: '',
    legal_reference: '',
    source_url: '',
    validity_days: 365,
    requires_vehicle: false,
    is_other_category: false,
    doc_key: 'identity_proof',
    doc_label: 'Official Photo Identity Proof',
  });
  const [editingFieldsCat, setEditingFieldsCat] = useState<ExemptionCategory | null>(null);
  const [draftFields, setDraftFields] = useState<CategoryFormField[]>([]);

  // Revocation modal
  const [revokeCred, setRevokeCred] = useState<LongTermCredential | null>(null);
  const [revokeReason, setRevokeReason] = useState('');

  // MFA state
  const [mfaEnabled, setMfaEnabled] = useState(false);
  const [mfaSetupData, setMfaSetupData] = useState<{
    secret: string;
    provisioning_uri: string;
    recovery_codes: string[];
  } | null>(null);
  const [mfaCodeInput, setMfaCodeInput] = useState('');

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [sRes, qRes, cRes, crRes, aRes, mfaRes] = await Promise.all([
        statsApi.adminOverview(),
        applicationsApi.reviewQueue(statusFilter, 'all'),
        categoriesApi.listAll(),
        credentialsApi.listAll(),
        auditApi.list('', '', 50),
        authApi.mfaStatus(),
      ]);
      setStats(sRes);
      setQueue(qRes.applications || []);
      setCategories(cRes.categories || []);
      setCredentials(crRes.credentials || []);
      setAuditLogs(aRes.audit_logs || []);
      setMfaEnabled(Boolean(mfaRes.is_enabled));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load admin console data.');
    } finally {
      setLoading(false);
    }
  }, [statusFilter]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleDownloadDoc = async (appId: string, docId: string, filename: string) => {
    try {
      const blob = await applicationsApi.downloadDocumentBlob(appId, docId);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to download document.');
    }
  };

  const handleMarkUnderReview = async (appId: string) => {
    setError(null);
    try {
      await applicationsApi.review(appId, { action: 'under_review', comment: 'Marked under review.' });
      setSuccessMsg('Application marked under review.');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update status.');
    }
  };

  const handleSubmitDecision = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!decisionApp) return;
    setDecisionBusy(true);
    setError(null);
    setSuccessMsg(null);
    try {
      await applicationsApi.review(decisionApp.id, {
        action: decisionAction,
        comment: decisionAction === 'approve' ? decisionComment.trim() : undefined,
        rejection_reason: decisionAction === 'reject' ? decisionComment.trim() : undefined,
        info_request_reason: decisionAction === 'request_info' ? decisionComment.trim() : undefined,
        conditions: decisionAction === 'approve' ? decisionConditions.trim() || undefined : undefined,
        is_non_expiring: decisionAction === 'approve' ? decisionNonExpiring : false,
      });
      setDecisionApp(null);
      setDecisionComment('');
      setDecisionConditions('');
      setDecisionNonExpiring(false);
      setSuccessMsg(`Decision (${decisionAction}) recorded successfully.`);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Review decision failed.');
    } finally {
      setDecisionBusy(false);
    }
  };

  const handleCreateCategory = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await categoriesApi.create({
        code: newCat.code.trim().toUpperCase(),
        name: newCat.name.trim(),
        description: newCat.description.trim(),
        eligibility_requirements: newCat.eligibility_requirements.trim(),
        rule_reference: newCat.rule_reference.trim(),
        legal_reference: newCat.legal_reference.trim(),
        source_url: newCat.source_url.trim(),
        validity_days: Number(newCat.validity_days) || 365,
        requires_vehicle: newCat.requires_vehicle,
        is_other_category: newCat.is_other_category,
        required_documents: [
          { key: newCat.doc_key.trim() || 'identity_proof', label: newCat.doc_label.trim() || 'Supporting Document', required: true },
        ],
        authority_verified: false,
        is_active: false,
      });
      setShowNewCat(false);
      setSuccessMsg('Category created in PENDING_VERIFICATION state. Verify legal reference to activate.');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create category.');
    }
  };

  const handleVerifyAndToggleCategory = async (cat: ExemptionCategory, verify: boolean, active: boolean) => {
    setError(null);
    setSuccessMsg(null);
    try {
      await categoriesApi.update(cat.id, {
        authority_verified: verify,
        is_active: active,
        legal_reference: cat.legal_reference || cat.rule_reference,
      });
      setSuccessMsg(`Updated category ${cat.code}.`);
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Category update blocked.');
    }
  };

  const handleSaveFormFields = async () => {
    if (!editingFieldsCat) return;
    setError(null);
    try {
      await categoriesApi.replaceFields(editingFieldsCat.id, draftFields);
      setEditingFieldsCat(null);
      setSuccessMsg('Dynamic form schema saved.');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save form fields.');
    }
  };

  const handleRevokeCredential = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!revokeCred) return;
    setError(null);
    try {
      await credentialsApi.revoke(revokeCred.id, revokeReason.trim());
      setRevokeCred(null);
      setRevokeReason('');
      setSuccessMsg('Credential revoked immediately.');
      await loadAll();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Revocation failed.');
    }
  };

  const handleMfaSetup = async () => {
    setError(null);
    try {
      const data = await authApi.mfaSetup();
      setMfaSetupData(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'MFA setup failed.');
    }
  };

  const handleMfaEnable = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await authApi.mfaEnable(mfaCodeInput.trim());
      setMfaEnabled(true);
      setMfaSetupData(null);
      setMfaCodeInput('');
      setSuccessMsg('TOTP MFA enabled for your administrator account.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Invalid TOTP code.');
    }
  };

  const handleMfaDisable = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await authApi.mfaDisable(mfaCodeInput.trim());
      setMfaEnabled(false);
      setMfaCodeInput('');
      setSuccessMsg('TOTP MFA disabled.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Invalid TOTP code.');
    }
  };

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-[#0C1728]">Central Administration Console</h1>
        <p className="text-sm text-slate-600">
          Review exemption applications, verify category legal references, configure dynamic forms,
          manage credentials, and audit platform security.
        </p>
      </div>

      {error && (
        <div className="bg-rose-50 border border-rose-200 text-rose-800 rounded-xl px-4 py-3 text-xs flex items-start gap-2">
          <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
          <span>{error}</span>
        </div>
      )}

      {successMsg && (
        <div className="bg-emerald-50 border border-emerald-200 text-emerald-800 rounded-xl px-4 py-3 text-xs flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{successMsg}</span>
        </div>
      )}

      {/* Navigation Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
        {[
          { id: 'overview', label: 'Analytics', icon: BarChart3 },
          { id: 'queue', label: `Review Queue (${queue.length})`, icon: ClipboardCheck },
          { id: 'categories', label: `Categories & Forms (${categories.length})`, icon: FolderCog },
          { id: 'credentials', label: `Credentials (${credentials.length})`, icon: ShieldCheck },
          { id: 'audit', label: 'Audit Logs', icon: ScrollText },
          { id: 'security', label: 'MFA Security', icon: KeyRound },
        ].map((item) => {
          const Icon = item.icon;
          const active = tab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              onClick={() => setTab(item.id as AdminTab)}
              className={`inline-flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
                active
                  ? 'bg-[#0C1728] text-white'
                  : 'bg-white border border-slate-200 text-slate-700 hover:bg-slate-50'
              }`}
            >
              <Icon className="w-4 h-4" />
              {item.label}
            </button>
          );
        })}
      </div>

      {loading ? (
        <div className="py-12 text-center text-sm text-slate-500 inline-flex items-center justify-center gap-2 w-full">
          <Loader2 className="w-5 h-5 animate-spin" /> Loading administration data...
        </div>
      ) : (
        <>
          {/* Analytics Tab */}
          {tab === 'overview' && stats && (
            <div className="space-y-6">
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
                {[
                  { label: 'Active Applicants', value: stats.metrics.total_users },
                  { label: 'Verified Categories', value: `${stats.metrics.active_categories} / ${stats.metrics.total_categories}` },
                  { label: 'Pending Review', value: stats.metrics.pending_applications },
                  { label: 'Active Credentials', value: stats.metrics.active_credentials },
                  { label: 'Revoked Credentials', value: stats.metrics.revoked_credentials },
                  { label: 'Unresolved Flags', value: stats.metrics.unresolved_flags },
                  { label: 'Public Verifications', value: stats.metrics.total_verifications },
                  { label: 'Needs Info', value: stats.metrics.needs_info_applications },
                ].map((kpi) => (
                  <div key={kpi.label} className="bg-white rounded-xl border border-slate-200 p-4">
                    <div className="text-xs text-slate-500">{kpi.label}</div>
                    <div className="text-2xl font-bold text-[#0C1728] mt-1">{kpi.value}</div>
                  </div>
                ))}
              </div>

              <div className="bg-white rounded-xl border border-slate-200 p-5 text-xs text-slate-600 flex flex-wrap justify-between gap-2">
                <span>
                  Signing Key: <strong className="font-mono text-[#0C1728]">{stats.security_info.key_id}</strong>
                </span>
                <span>Algorithm: {stats.security_info.algorithm}</span>
                <span>Environment: {stats.security_info.environment}</span>
              </div>
            </div>
          )}

          {/* Review Queue Tab */}
          {tab === 'queue' && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center gap-2">
                <label className="text-xs font-semibold text-slate-600">Status Filter:</label>
                <select
                  value={statusFilter}
                  onChange={(e) => setStatusFilter(e.target.value)}
                  className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs bg-white"
                >
                  <option value="ALL">All Submitted</option>
                  <option value="SUBMITTED">SUBMITTED</option>
                  <option value="UNDER_REVIEW">UNDER_REVIEW</option>
                  <option value="RESUBMITTED">RESUBMITTED</option>
                  <option value="NEEDS_INFORMATION">NEEDS_INFORMATION</option>
                  <option value="APPROVED">APPROVED</option>
                  <option value="REJECTED">REJECTED</option>
                </select>
              </div>

              {queue.length === 0 ? (
                <div className="bg-white rounded-xl border border-slate-200 p-8 text-center text-sm text-slate-600">
                  No applications match the selected filter.
                </div>
              ) : (
                queue.map((app) => (
                  <div key={app.id} className="bg-white rounded-xl border border-slate-200 p-5 space-y-4">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-mono text-sm font-bold text-[#0C1728]">
                            {app.application_number}
                          </span>
                          <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-slate-100 text-slate-800 border border-slate-200">
                            {app.status}
                          </span>
                          {app.manual_assessment_required && (
                            <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-amber-50 text-amber-800 border border-amber-200">
                              Manual Assessment Required
                            </span>
                          )}
                        </div>
                        <div className="text-sm font-semibold text-slate-800 mt-1">
                          {app.applicant_full_name} — {app.category_name}
                        </div>
                        <div className="text-xs text-slate-500">
                          {app.contact_email} • {app.contact_phone} • ID Ref:{' '}
                          <span className="font-mono">{app.identity_reference}</span>
                        </div>
                      </div>

                      {!['APPROVED', 'REJECTED'].includes(app.status) && (
                        <div className="flex flex-wrap gap-2">
                          {app.status === 'SUBMITTED' && (
                            <button
                              type="button"
                              onClick={() => handleMarkUnderReview(app.id)}
                              className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                            >
                              Mark Under Review
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={() => {
                              setDecisionApp(app);
                              setDecisionAction('request_info');
                              setDecisionComment('');
                            }}
                            className="px-3 py-1.5 rounded-lg border border-amber-300 bg-amber-50 text-amber-900 text-xs font-semibold"
                          >
                            Request Info
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setDecisionApp(app);
                              setDecisionAction('approve');
                              setDecisionComment('');
                            }}
                            className="px-3 py-1.5 rounded-lg bg-emerald-700 text-white text-xs font-semibold hover:bg-emerald-800"
                          >
                            Approve &amp; Issue
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setDecisionApp(app);
                              setDecisionAction('reject');
                              setDecisionComment('');
                            }}
                            className="px-3 py-1.5 rounded-lg bg-rose-700 text-white text-xs font-semibold hover:bg-rose-800"
                          >
                            Reject
                          </button>
                        </div>
                      )}
                    </div>

                    {app.review_flags && app.review_flags.length > 0 && (
                      <div className="bg-rose-50 border border-rose-200 rounded-lg p-3 space-y-1">
                        {app.review_flags.map((flg) => (
                          <div key={flg.id} className="text-xs text-rose-800 flex items-center gap-2">
                            <Flag className="w-3.5 h-3.5 shrink-0" />
                            <span>
                              <strong>[{flg.severity}] {flg.flag_code}:</strong> {flg.reason}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}

                    {app.dynamic_field_values && Object.keys(app.dynamic_field_values).length > 0 && (
                      <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 bg-slate-50 p-3 rounded-lg border border-slate-200 text-xs">
                        {Object.entries(app.dynamic_field_values).map(([k, v]) => (
                          <div key={k}>
                            <span className="font-mono text-slate-500">{k}:</span>{' '}
                            <span className="text-slate-800 font-medium">{v}</span>
                          </div>
                        ))}
                      </div>
                    )}

                    {app.documents.length > 0 && (
                      <div className="flex flex-wrap gap-2">
                        {app.documents.map((doc) => (
                          <button
                            key={doc.id}
                            type="button"
                            onClick={() => handleDownloadDoc(app.id, doc.id, doc.original_filename)}
                            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 text-xs font-medium text-[#0C1728] hover:bg-slate-50"
                          >
                            <Download className="w-3.5 h-3.5" />
                            <span>
                              {doc.document_label}: {doc.original_filename}
                            </span>
                            {doc.is_current === false && (
                              <span className="text-[10px] text-slate-400">(Replaced)</span>
                            )}
                          </button>
                        ))}
                      </div>
                    )}

                    {(app.info_request_reason || app.applicant_response) && (
                      <div className="bg-sky-50/70 border border-sky-200 rounded-xl p-3.5 space-y-2">
                        <div className="text-xs font-bold text-sky-950 uppercase flex items-center gap-1.5">
                          <MessageSquare className="w-3.5 h-3.5" />
                          Clarification Thread
                        </div>
                        {app.info_request_reason && (
                          <div className="text-xs text-amber-900 bg-amber-50 border border-amber-200 rounded-lg p-2.5">
                            <strong>Admin Info Request:</strong> {app.info_request_reason}
                          </div>
                        )}
                        {app.applicant_response && (
                          <div className="bg-white border border-sky-200 rounded-lg p-2.5 space-y-1">
                            <div className="text-[11px] font-semibold text-sky-900">
                              Applicant Clarification Response:
                            </div>
                            <SafeRichText content={app.applicant_response} />
                          </div>
                        )}
                      </div>
                    )}

                    {app.review_history && app.review_history.length > 0 && (
                      <div className="pt-2 border-t border-slate-100 space-y-1">
                        <div className="text-[11px] font-semibold text-slate-500 uppercase flex items-center gap-1">
                          <Clock className="w-3 h-3" /> Status History
                        </div>
                        <div className="space-y-1">
                          {app.review_history.map((h) => (
                            <div key={h.id} className="text-xs text-slate-600 flex flex-wrap items-baseline gap-1.5">
                              <span className="font-mono text-[11px] text-slate-400">
                                {new Date(h.created_at).toLocaleString()}
                              </span>
                              <span className="font-semibold text-[#0C1728]">{h.to_status}</span>
                              {h.comment && (
                                <span className="inline-flex items-baseline gap-1">
                                  — <SafeRichText content={h.comment} className="inline" />
                                </span>
                              )}
                            </div>
                          ))}
                        </div>
                      </div>
                    )}
                  </div>
                ))
              )}
            </div>
          )}

          {/* Categories & Dynamic Forms Tab */}
          {tab === 'categories' && (
            <div className="space-y-4">
              <div className="flex justify-end">
                <button
                  type="button"
                  onClick={() => setShowNewCat(!showNewCat)}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-[#0C1728] text-white text-xs font-semibold"
                >
                  <Plus className="w-4 h-4" /> New Category
                </button>
              </div>

              {showNewCat && (
                <form
                  onSubmit={handleCreateCategory}
                  className="bg-white rounded-xl border border-slate-200 p-5 space-y-4"
                >
                  <div className="text-sm font-bold text-[#0C1728]">
                    Create Exemption Category (Starts Pending Verification)
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <input
                      type="text"
                      required
                      placeholder="Code (e.g., CAT-MEDICAL-01)"
                      value={newCat.code}
                      onChange={(e) => setNewCat({ ...newCat, code: e.target.value })}
                      className="px-3 py-2 rounded-lg border border-slate-300 text-xs font-mono"
                    />
                    <input
                      type="text"
                      required
                      placeholder="Category Name"
                      value={newCat.name}
                      onChange={(e) => setNewCat({ ...newCat, name: e.target.value })}
                      className="px-3 py-2 rounded-lg border border-slate-300 text-xs"
                    />
                    <input
                      type="text"
                      required
                      placeholder="Rule / Legal Reference"
                      value={newCat.legal_reference}
                      onChange={(e) =>
                        setNewCat({
                          ...newCat,
                          legal_reference: e.target.value,
                          rule_reference: e.target.value,
                        })
                      }
                      className="px-3 py-2 rounded-lg border border-slate-300 text-xs"
                    />
                    <input
                      type="text"
                      placeholder="Source URL (Optional)"
                      value={newCat.source_url}
                      onChange={(e) => setNewCat({ ...newCat, source_url: e.target.value })}
                      className="px-3 py-2 rounded-lg border border-slate-300 text-xs"
                    />
                    <input
                      type="text"
                      required
                      placeholder="Description"
                      value={newCat.description}
                      onChange={(e) => setNewCat({ ...newCat, description: e.target.value })}
                      className="px-3 py-2 rounded-lg border border-slate-300 text-xs sm:col-span-2"
                    />
                    <input
                      type="text"
                      required
                      placeholder="Eligibility Requirements"
                      value={newCat.eligibility_requirements}
                      onChange={(e) =>
                        setNewCat({ ...newCat, eligibility_requirements: e.target.value })
                      }
                      className="px-3 py-2 rounded-lg border border-slate-300 text-xs sm:col-span-2"
                    />
                    <label className="inline-flex items-center gap-2 text-xs text-slate-700">
                      <input
                        type="checkbox"
                        checked={newCat.requires_vehicle}
                        onChange={(e) =>
                          setNewCat({ ...newCat, requires_vehicle: e.target.checked })
                        }
                      />
                      Requires Vehicle Registration
                    </label>
                    <label className="inline-flex items-center gap-2 text-xs text-slate-700">
                      <input
                        type="checkbox"
                        checked={newCat.is_other_category}
                        onChange={(e) =>
                          setNewCat({ ...newCat, is_other_category: e.target.checked })
                        }
                      />
                      Manual Assessment (&quot;Other / Not Listed&quot;)
                    </label>
                  </div>
                  <button
                    type="submit"
                    className="px-4 py-2 rounded-lg bg-[#0C1728] text-white text-xs font-semibold"
                  >
                    Create Category
                  </button>
                </form>
              )}

              {categories.map((cat) => (
                <div key={cat.id} className="bg-white rounded-xl border border-slate-200 p-5 space-y-3">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-bold text-sm text-[#0C1728]">{cat.name}</span>
                        <span className="font-mono text-xs px-2 py-0.5 rounded bg-slate-100 text-slate-700">
                          {cat.code}
                        </span>
                        <span
                          className={`text-xs px-2 py-0.5 rounded-full font-semibold ${
                            cat.is_active && cat.authority_verified
                              ? 'bg-emerald-50 text-emerald-800 border border-emerald-200'
                              : 'bg-amber-50 text-amber-800 border border-amber-200'
                          }`}
                        >
                          {cat.is_active ? 'ACTIVE' : cat.approval_status}
                        </span>
                      </div>
                      <p className="text-xs text-slate-600 mt-1">{cat.description}</p>
                      <div className="text-xs text-slate-500 mt-1">
                        <strong>Legal Ref:</strong> {cat.legal_reference || cat.rule_reference}
                      </div>
                    </div>

                    <div className="flex flex-wrap gap-2">
                      <button
                        type="button"
                        onClick={() => {
                          setEditingFieldsCat(cat);
                          setDraftFields(cat.form_fields || []);
                        }}
                        className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs font-semibold text-[#0C1728]"
                      >
                        Form Fields ({(cat.form_fields || []).length})
                      </button>
                      {!cat.is_active ? (
                        <button
                          type="button"
                          onClick={() => handleVerifyAndToggleCategory(cat, true, true)}
                          className="px-3 py-1.5 rounded-lg bg-emerald-700 text-white text-xs font-semibold"
                        >
                          Verify &amp; Activate
                        </button>
                      ) : (
                        <button
                          type="button"
                          onClick={() =>
                            handleVerifyAndToggleCategory(cat, cat.authority_verified, false)
                          }
                          className="px-3 py-1.5 rounded-lg border border-rose-300 text-rose-700 text-xs font-semibold"
                        >
                          Deactivate
                        </button>
                      )}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* Issued Credentials Tab */}
          {tab === 'credentials' && (
            <div className="space-y-3">
              {credentials.map((cred) => (
                <div
                  key={cred.id}
                  className="bg-white rounded-xl border border-slate-200 p-4 flex flex-wrap items-center justify-between gap-3"
                >
                  <div className="space-y-1 text-xs">
                    <div className="font-mono font-bold text-sm text-[#0C1728]">
                      {cred.credential_code}
                    </div>
                    <div className="text-slate-700">
                      {cred.applicant_name} ({cred.applicant_username}) — {cred.category_name}
                    </div>
                    <div className="text-slate-500">
                      Status: <strong className="uppercase">{cred.status}</strong> • Valid until{' '}
                      {cred.is_non_expiring
                        ? 'Non-expiring'
                        : new Date(cred.valid_until).toLocaleDateString()}
                    </div>
                  </div>
                  {cred.status !== 'revoked' && (
                    <button
                      type="button"
                      onClick={() => {
                        setRevokeCred(cred);
                        setRevokeReason('');
                      }}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-rose-700 text-white text-xs font-semibold hover:bg-rose-800"
                    >
                      <Ban className="w-3.5 h-3.5" />
                      Revoke
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}

          {/* Audit Logs Tab */}
          {tab === 'audit' && (
            <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
              <div className="overflow-x-auto">
                <table className="min-w-full text-xs">
                  <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 uppercase">
                    <tr>
                      <th className="text-left px-4 py-3">Timestamp</th>
                      <th className="text-left px-4 py-3">Event</th>
                      <th className="text-left px-4 py-3">Actor</th>
                      <th className="text-left px-4 py-3">Entity</th>
                      <th className="text-left px-4 py-3">Outcome</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {auditLogs.map((log) => (
                      <tr key={log.id}>
                        <td className="px-4 py-2.5 font-mono text-slate-500 whitespace-nowrap">
                          {new Date(log.created_at).toLocaleString()}
                        </td>
                        <td className="px-4 py-2.5 font-semibold text-[#0C1728]">{log.event_type}</td>
                        <td className="px-4 py-2.5 text-slate-600">
                          {log.actor_email || log.actor_id || 'anonymous'}
                        </td>
                        <td className="px-4 py-2.5 font-mono text-slate-600">
                          {log.entity_type}:{log.entity_id}
                        </td>
                        <td className="px-4 py-2.5 font-semibold">{log.outcome}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Admin TOTP MFA Security Tab */}
          {tab === 'security' && (
            <div className="max-w-xl bg-white rounded-xl border border-slate-200 p-6 space-y-5">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-lg font-bold text-[#0C1728]">Administrator TOTP MFA</h2>
                  <p className="text-xs text-slate-500">
                    Protect Central Admin login with RFC 6238 TOTP and single-use recovery codes.
                  </p>
                </div>
                <span
                  className={`px-3 py-1 rounded-full text-xs font-semibold ${
                    mfaEnabled
                      ? 'bg-emerald-50 text-emerald-800 border border-emerald-200'
                      : 'bg-amber-50 text-amber-800 border border-amber-200'
                  }`}
                >
                  {mfaEnabled ? 'ENABLED' : 'NOT ENABLED'}
                </span>
              </div>

              {!mfaEnabled && !mfaSetupData && (
                <button
                  type="button"
                  onClick={handleMfaSetup}
                  className="px-4 py-2.5 rounded-lg bg-[#0C1728] text-white text-xs font-semibold"
                >
                  Configure TOTP MFA
                </button>
              )}

              {mfaSetupData && (
                <div className="space-y-4 border-t border-slate-200 pt-4">
                  <div className="text-xs space-y-2">
                    <div className="font-semibold text-[#0C1728]">
                      1. Add this secret to your Authenticator app:
                    </div>
                    <div className="p-2.5 rounded-lg bg-slate-100 font-mono text-xs break-all">
                      {mfaSetupData.secret}
                    </div>
                    <div className="font-semibold text-[#0C1728] pt-2">
                      2. Save your 8 single-use recovery codes securely:
                    </div>
                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                      {mfaSetupData.recovery_codes.map((rc) => (
                        <div
                          key={rc}
                          className="px-2 py-1.5 rounded bg-slate-50 border border-slate-200 font-mono text-xs text-center"
                        >
                          {rc}
                        </div>
                      ))}
                    </div>
                  </div>
                  <form onSubmit={handleMfaEnable} className="flex gap-2">
                    <input
                      type="text"
                      required
                      placeholder="Enter 6-digit code to enable"
                      value={mfaCodeInput}
                      onChange={(e) => setMfaCodeInput(e.target.value)}
                      className="flex-1 px-3 py-2 rounded-lg border border-slate-300 font-mono text-sm"
                    />
                    <button
                      type="submit"
                      className="px-4 py-2 rounded-lg bg-emerald-700 text-white text-xs font-semibold"
                    >
                      Verify &amp; Enable
                    </button>
                  </form>
                </div>
              )}

              {mfaEnabled && (
                <form onSubmit={handleMfaDisable} className="flex gap-2 border-t border-slate-200 pt-4">
                  <input
                    type="text"
                    required
                    placeholder="Enter 6-digit TOTP code to disable"
                    value={mfaCodeInput}
                    onChange={(e) => setMfaCodeInput(e.target.value)}
                    className="flex-1 px-3 py-2 rounded-lg border border-slate-300 font-mono text-sm"
                  />
                  <button
                    type="submit"
                    className="px-4 py-2 rounded-lg bg-rose-700 text-white text-xs font-semibold"
                  >
                    Disable MFA
                  </button>
                </form>
              )}
            </div>
          )}
        </>
      )}

      {/* Decision Modal */}
      {decisionApp && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 space-y-4 shadow-xl">
            <h3 className="text-lg font-bold text-[#0C1728] capitalize">
              {decisionAction.replace('_', ' ')} — {decisionApp.application_number}
            </h3>
            <form onSubmit={handleSubmitDecision} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  {decisionAction === 'approve'
                    ? decisionApp.manual_assessment_required
                      ? 'Manual Assessment Decision Notes *'
                      : 'Approval Comment (Optional)'
                    : 'Reason *'}
                </label>
                <textarea
                  rows={3}
                  required={decisionAction !== 'approve' || Boolean(decisionApp.manual_assessment_required)}
                  value={decisionComment}
                  onChange={(e) => setDecisionComment(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                />
              </div>

              {decisionAction === 'approve' && (
                <>
                  <div>
                    <label className="block text-xs font-semibold text-slate-700 mb-1">
                      Credential Conditions (Optional)
                    </label>
                    <input
                      type="text"
                      value={decisionConditions}
                      onChange={(e) => setDecisionConditions(e.target.value)}
                      className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                    />
                  </div>
                  <label className="inline-flex items-center gap-2 text-xs text-slate-700">
                    <input
                      type="checkbox"
                      checked={decisionNonExpiring}
                      onChange={(e) => setDecisionNonExpiring(e.target.checked)}
                    />
                    Non-expiring credential (valid until revoked)
                  </label>
                </>
              )}

              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setDecisionApp(null)}
                  className="px-4 py-2 rounded-lg border border-slate-300 text-xs font-semibold"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={decisionBusy}
                  className="px-4 py-2 rounded-lg bg-[#0C1728] text-white text-xs font-semibold inline-flex items-center gap-1.5"
                >
                  {decisionBusy && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  Confirm
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* Dynamic Form Fields Editor Modal */}
      {editingFieldsCat && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-2xl w-full p-6 space-y-4 shadow-xl max-h-[85vh] overflow-y-auto">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-bold text-[#0C1728]">
                Dynamic Form Fields — {editingFieldsCat.code}
              </h3>
              <button
                type="button"
                onClick={() =>
                  setDraftFields([
                    ...draftFields,
                    {
                      field_key: `field_${draftFields.length + 1}`,
                      label: 'New Field',
                      field_type: 'text',
                      is_required: true,
                      options: [],
                      sort_order: draftFields.length,
                    },
                  ])
                }
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-[#0C1728] text-white text-xs font-semibold"
              >
                <Plus className="w-3.5 h-3.5" /> Add Field
              </button>
            </div>

            <div className="space-y-3">
              {draftFields.map((f, idx) => (
                <div key={idx} className="p-3 rounded-xl border border-slate-200 grid grid-cols-1 sm:grid-cols-4 gap-2 items-center">
                  <input
                    type="text"
                    value={f.field_key}
                    onChange={(e) => {
                      const next = [...draftFields];
                      next[idx] = { ...f, field_key: e.target.value };
                      setDraftFields(next);
                    }}
                    placeholder="field_key"
                    className="px-2.5 py-1.5 rounded border border-slate-300 text-xs font-mono"
                  />
                  <input
                    type="text"
                    value={f.label}
                    onChange={(e) => {
                      const next = [...draftFields];
                      next[idx] = { ...f, label: e.target.value };
                      setDraftFields(next);
                    }}
                    placeholder="Label"
                    className="px-2.5 py-1.5 rounded border border-slate-300 text-xs"
                  />
                  <select
                    value={f.field_type}
                    onChange={(e) => {
                      const next = [...draftFields];
                      next[idx] = { ...f, field_type: e.target.value as DynamicFieldType };
                      setDraftFields(next);
                    }}
                    className="px-2.5 py-1.5 rounded border border-slate-300 text-xs"
                  >
                    {['text', 'textarea', 'date', 'dropdown', 'radio', 'checkbox', 'vehicle_reg', 'number', 'email', 'phone'].map((t) => (
                      <option key={t} value={t}>{t}</option>
                    ))}
                  </select>
                  <div className="flex items-center justify-between gap-2">
                    <label className="text-xs inline-flex items-center gap-1">
                      <input
                        type="checkbox"
                        checked={f.is_required}
                        onChange={(e) => {
                          const next = [...draftFields];
                          next[idx] = { ...f, is_required: e.target.checked };
                          setDraftFields(next);
                        }}
                      />
                      Req
                    </label>
                    <button
                      type="button"
                      onClick={() => setDraftFields(draftFields.filter((_, i) => i !== idx))}
                      className="text-rose-600 p-1"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </div>
              ))}
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setEditingFieldsCat(null)}
                className="px-4 py-2 rounded-lg border border-slate-300 text-xs font-semibold"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleSaveFormFields}
                className="px-4 py-2 rounded-lg bg-[#0C1728] text-white text-xs font-semibold"
              >
                Save Schema
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Revoke Credential Modal */}
      {revokeCred && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full p-6 space-y-4 shadow-xl">
            <h3 className="text-lg font-bold text-[#0C1728]">
              Revoke Credential ({revokeCred.credential_code})
            </h3>
            <form onSubmit={handleRevokeCredential} className="space-y-4">
              <textarea
                rows={3}
                required
                value={revokeReason}
                onChange={(e) => setRevokeReason(e.target.value)}
                placeholder="Enter mandatory revocation reason..."
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setRevokeCred(null)}
                  className="px-4 py-2 rounded-lg border border-slate-300 text-xs font-semibold"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="px-4 py-2 rounded-lg bg-rose-700 text-white text-xs font-semibold"
                >
                  Confirm Revocation
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

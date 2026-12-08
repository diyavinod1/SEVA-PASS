import React, { useState, useEffect, useCallback } from 'react';
import {
  FileText,
  Wallet,
  Bell,
  User,
  Plus,
  Loader2,
  AlertCircle,
  CheckCircle2,
  Download,
  MessageSquareReply,
  Clock,
  FileUp,
} from 'lucide-react';
import {
  applicationsApi,
  authApi,
  credentialsApi,
  notificationsApi,
} from '../../services/api';
import { LongTermCredentialCard } from '../../components/LongTermCredentialCard';
import { RichTextEditor, SafeRichText, stripHtmlToText } from '../../components/RichTextEditor';
import { ExemptionApplicationWizard } from './ExemptionApplicationWizard';
import type {
  ExemptionApplication,
  LongTermCredential,
  NotificationItem,
  UserProfile,
} from '../../types';

interface UserPortalProps {
  user: UserProfile;
  onUserUpdated: (user: UserProfile) => void;
}

type UserTab = 'applications' | 'wallet' | 'notifications' | 'profile';

export const UserPortal: React.FC<UserPortalProps> = ({ user, onUserUpdated }) => {
  const [tab, setTab] = useState<UserTab>('applications');
  const [showWizard, setShowWizard] = useState(false);

  const [applications, setApplications] = useState<ExemptionApplication[]>([]);
  const [credentials, setCredentials] = useState<LongTermCredential[]>([]);
  const [notifications, setNotifications] = useState<NotificationItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // Respond to NEEDS_INFORMATION modal state
  const [respondingApp, setRespondingApp] = useState<ExemptionApplication | null>(null);
  const [responseText, setResponseText] = useState('');
  const [respondingBusy, setRespondingBusy] = useState(false);
  const [modalDocKey, setModalDocKey] = useState('additional_clarification_doc');
  const [modalUploading, setModalUploading] = useState(false);

  // Profile form state
  const [profileForm, setProfileForm] = useState({
    full_name: user.full_name,
    email: user.email || '',
    phone: user.phone || '',
  });
  const [profileMsg, setProfileMsg] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [appsRes, credsRes, notifRes] = await Promise.all([
        applicationsApi.my(),
        credentialsApi.my(),
        notificationsApi.my(),
      ]);
      setApplications(appsRes.applications || []);
      setCredentials(credsRes.credentials || []);
      setNotifications(notifRes.notifications || []);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load portal data.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    loadData();
  }, [loadData]);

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

  const handleReplacementUpload = async (
    appId: string,
    docTypeKey: string,
    replacesDocId: string,
    file?: File
  ) => {
    if (!file) return;
    setError(null);
    try {
      await applicationsApi.uploadDocument(appId, docTypeKey, file, replacesDocId);
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Replacement upload failed.');
    }
  };

  const handleModalDocUpload = async (file?: File) => {
    if (!file || !respondingApp) return;
    setModalUploading(true);
    setError(null);
    try {
      await applicationsApi.uploadDocument(respondingApp.id, modalDocKey, file);
      const refreshed = await applicationsApi.my();
      const updatedList = refreshed.applications || [];
      setApplications(updatedList);
      const updatedApp = updatedList.find((a) => a.id === respondingApp.id) || null;
      setRespondingApp(updatedApp);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Document upload failed.');
    } finally {
      setModalUploading(false);
    }
  };

  const handleSubmitResponse = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!respondingApp) return;
    if (stripHtmlToText(responseText).length < 2) {
      setError('Please provide at least a brief clarification response.');
      return;
    }
    setRespondingBusy(true);
    setError(null);
    try {
      await applicationsApi.respond(respondingApp.id, {
        applicant_response: responseText.trim(),
      });
      setRespondingApp(null);
      setResponseText('');
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to submit response.');
    } finally {
      setRespondingBusy(false);
    }
  };

  const handleMarkNotificationRead = async (id: string) => {
    try {
      await notificationsApi.markRead(id);
      setNotifications((prev) => prev.map((n) => (n.id === id ? { ...n, is_read: true } : n)));
    } catch {
      // ignore
    }
  };

  const handleSaveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    setProfileMsg(null);
    setError(null);
    try {
      const updated = await authApi.updateProfile(profileForm);
      onUserUpdated(updated);
      setProfileMsg('Profile updated successfully.');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update profile.');
    }
  };

  const unreadCount = notifications.filter((n) => !n.is_read).length;

  const statusBadge = (status: string) => {
    const map: Record<string, string> = {
      DRAFT: 'bg-slate-100 text-slate-700 border-slate-200',
      SUBMITTED: 'bg-sky-50 text-sky-800 border-sky-200',
      UNDER_REVIEW: 'bg-indigo-50 text-indigo-800 border-indigo-200',
      NEEDS_INFORMATION: 'bg-amber-50 text-amber-800 border-amber-200',
      RESUBMITTED: 'bg-blue-50 text-blue-800 border-blue-200',
      APPROVED: 'bg-emerald-50 text-emerald-800 border-emerald-200',
      REJECTED: 'bg-rose-50 text-rose-800 border-rose-200',
    };
    return map[status] || 'bg-slate-100 text-slate-700 border-slate-200';
  };

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-[#0C1728]">Applicant Portal</h1>
          <p className="text-sm text-slate-600">
            Manage exemption applications, respond to reviewer requests, and access your digital
            credential wallet.
          </p>
        </div>
        {!showWizard && (
          <button
            type="button"
            onClick={() => setShowWizard(true)}
            className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl bg-[#0C1728] text-white text-sm font-semibold hover:bg-slate-800 transition-colors"
          >
            <Plus className="w-4 h-4" />
            New Application
          </button>
        )}
      </div>

      {error && (
        <div className="bg-rose-50 border border-rose-200 text-rose-800 rounded-xl px-4 py-3 text-xs flex items-start gap-2">
          <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
          <span>{error}</span>
        </div>
      )}

      {showWizard ? (
        <ExemptionApplicationWizard
          user={user}
          onComplete={() => {
            setShowWizard(false);
            loadData();
          }}
          onCancel={() => setShowWizard(false)}
        />
      ) : (
        <>
          {/* Tabs */}
          <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
            {[
              { id: 'applications', label: `Applications (${applications.length})`, icon: FileText },
              { id: 'wallet', label: `Credential Wallet (${credentials.length})`, icon: Wallet },
              {
                id: 'notifications',
                label: `Notifications${unreadCount > 0 ? ` (${unreadCount})` : ''}`,
                icon: Bell,
              },
              { id: 'profile', label: 'Profile', icon: User },
            ].map((item) => {
              const Icon = item.icon;
              const active = tab === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setTab(item.id as UserTab)}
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
              <Loader2 className="w-5 h-5 animate-spin" /> Loading your records...
            </div>
          ) : (
            <>
              {/* Applications Tab */}
              {tab === 'applications' && (
                <div className="space-y-4">
                  {applications.length === 0 ? (
                    <div className="bg-white rounded-xl border border-slate-200 p-8 text-center space-y-3">
                      <p className="text-sm text-slate-600">
                        You have not submitted any exemption applications yet.
                      </p>
                      <button
                        type="button"
                        onClick={() => setShowWizard(true)}
                        className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-[#0C1728] text-white text-xs font-semibold"
                      >
                        <Plus className="w-4 h-4" /> Start Your First Application
                      </button>
                    </div>
                  ) : (
                    applications.map((app) => (
                      <div
                        key={app.id}
                        className="bg-white rounded-xl border border-slate-200 shadow-xs p-5 space-y-4"
                      >
                        <div className="flex flex-wrap items-start justify-between gap-3">
                          <div>
                            <div className="flex items-center gap-2.5">
                              <span className="font-mono text-sm font-bold text-[#0C1728]">
                                {app.application_number}
                              </span>
                              <span
                                className={`px-2.5 py-0.5 rounded-full text-xs font-semibold border ${statusBadge(
                                  app.status
                                )}`}
                              >
                                {app.status}
                              </span>
                            </div>
                            <div className="text-sm font-medium text-slate-700 mt-1">
                              {app.category_name}
                            </div>
                          </div>
                          <div className="text-xs text-slate-500 font-mono">
                            Created {new Date(app.created_at).toLocaleDateString()}
                          </div>
                        </div>

                        {app.status === 'NEEDS_INFORMATION' && app.info_request_reason && (
                          <div className="bg-amber-50 border border-amber-200 rounded-xl p-4 space-y-2">
                            <div className="text-xs font-bold text-amber-900 uppercase">
                              Additional Information Requested
                            </div>
                            <p className="text-xs text-amber-900">{app.info_request_reason}</p>
                            <button
                              type="button"
                              onClick={() => {
                                setRespondingApp(app);
                                setResponseText('');
                              }}
                              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-900 text-white text-xs font-semibold hover:bg-amber-800"
                            >
                              <MessageSquareReply className="w-3.5 h-3.5" />
                              Respond &amp; Resubmit
                            </button>
                          </div>
                        )}

                        {app.status === 'REJECTED' && app.rejection_reason && (
                          <div className="bg-rose-50 border border-rose-200 rounded-xl p-3 text-xs text-rose-800">
                            <strong>Rejection Reason:</strong> {app.rejection_reason}
                          </div>
                        )}

                        {/* Documents */}
                        {app.documents.length > 0 && (
                          <div className="space-y-2">
                            <div className="text-xs font-semibold text-slate-600 uppercase">
                              Supporting Documents
                            </div>
                            <div className="flex flex-wrap gap-2">
                              {app.documents.map((doc) => (
                                <div
                                  key={doc.id}
                                  className="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg border border-slate-200 bg-slate-50 text-xs"
                                >
                                  <button
                                    type="button"
                                    onClick={() =>
                                      handleDownloadDoc(app.id, doc.id, doc.original_filename)
                                    }
                                    className="inline-flex items-center gap-1 font-medium text-[#0C1728] hover:underline"
                                  >
                                    <Download className="w-3.5 h-3.5" />
                                    {doc.original_filename}
                                  </button>
                                  {doc.is_current === false && (
                                    <span className="text-[10px] text-slate-400">(Replaced)</span>
                                  )}
                                  {app.status === 'NEEDS_INFORMATION' && doc.is_current !== false && (
                                    <label className="text-[11px] text-amber-800 font-semibold cursor-pointer hover:underline inline-flex items-center gap-1 ml-1">
                                      <FileUp className="w-3 h-3" /> Replace
                                      <input
                                        type="file"
                                        className="hidden"
                                        accept=".pdf,.png,.jpg,.jpeg"
                                        onChange={(e) =>
                                          handleReplacementUpload(
                                            app.id,
                                            doc.document_type_key,
                                            doc.id,
                                            e.target.files?.[0]
                                          )
                                        }
                                      />
                                    </label>
                                  )}
                                </div>
                              ))}
                            </div>
                          </div>
                        )}

                        {app.applicant_response && (
                          <div className="bg-sky-50/70 border border-sky-200 rounded-xl p-3 space-y-1">
                            <div className="text-[11px] font-semibold text-sky-900">
                              Your Submitted Clarification:
                            </div>
                            <SafeRichText content={app.applicant_response} />
                          </div>
                        )}

                        {/* Status History */}
                        {app.review_history.length > 0 && (
                          <div className="pt-3 border-t border-slate-100 space-y-1.5">
                            <div className="text-xs font-semibold text-slate-500 uppercase flex items-center gap-1">
                              <Clock className="w-3.5 h-3.5" /> Status History
                            </div>
                            <div className="space-y-1">
                              {app.review_history.map((h) => (
                                <div key={h.id} className="text-xs text-slate-600 flex flex-wrap gap-2">
                                  <span className="font-mono text-slate-400">
                                    {new Date(h.created_at).toLocaleString()}
                                  </span>
                                  <span className="font-semibold text-[#0C1728]">{h.to_status}</span>
                                  {h.comment && <span>— {h.comment}</span>}
                                </div>
                              ))}
                            </div>
                          </div>
                        )}

                        {app.applicant_response && (
                          <div className="bg-sky-50/70 border border-sky-200 rounded-xl p-3 space-y-1">
                            <div className="text-[11px] font-semibold text-sky-900">
                              Your Submitted Clarification:
                            </div>
                            <SafeRichText content={app.applicant_response} />
                          </div>
                        )}
                      </div>
                    ))
                  )}
                </div>
              )}

              {/* Wallet Tab */}
              {tab === 'wallet' && (
                <div className="space-y-4">
                  {credentials.length === 0 ? (
                    <div className="bg-white rounded-xl border border-slate-200 p-8 text-center text-sm text-slate-600">
                      No credentials issued yet. Approved applications appear here automatically.
                    </div>
                  ) : (
                    credentials.map((cred) => (
                      <LongTermCredentialCard key={cred.id} credential={cred} />
                    ))
                  )}
                </div>
              )}

              {/* Notifications Tab */}
              {tab === 'notifications' && (
                <div className="space-y-3">
                  {notifications.length === 0 ? (
                    <div className="bg-white rounded-xl border border-slate-200 p-8 text-center text-sm text-slate-600">
                      No notifications yet.
                    </div>
                  ) : (
                    notifications.map((n) => (
                      <div
                        key={n.id}
                        className={`p-4 rounded-xl border flex items-start justify-between gap-4 ${
                          n.is_read
                            ? 'bg-white border-slate-200'
                            : 'bg-sky-50/60 border-sky-200'
                        }`}
                      >
                        <div className="space-y-1">
                          <div className="text-sm font-semibold text-[#0C1728]">{n.title}</div>
                          <p className="text-xs text-slate-600">{n.message}</p>
                          <div className="text-[11px] font-mono text-slate-400">
                            {new Date(n.created_at).toLocaleString()}
                          </div>
                        </div>
                        {!n.is_read && (
                          <button
                            type="button"
                            onClick={() => handleMarkNotificationRead(n.id)}
                            className="text-xs font-semibold text-[#0C1728] hover:underline shrink-0"
                          >
                            Mark read
                          </button>
                        )}
                      </div>
                    ))
                  )}
                </div>
              )}

              {/* Profile Tab */}
              {tab === 'profile' && (
                <div className="max-w-lg bg-white rounded-xl border border-slate-200 p-6 space-y-4">
                  <h2 className="text-lg font-bold text-[#0C1728]">Profile Settings</h2>
                  {profileMsg && (
                    <div className="bg-emerald-50 border border-emerald-200 text-emerald-800 rounded-lg px-3 py-2 text-xs flex items-center gap-2">
                      <CheckCircle2 className="w-4 h-4" />
                      {profileMsg}
                    </div>
                  )}
                  <form onSubmit={handleSaveProfile} className="space-y-4">
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">
                        Username
                      </label>
                      <input
                        type="text"
                        disabled
                        value={user.username}
                        className="w-full px-3 py-2 rounded-lg border border-slate-200 bg-slate-50 text-sm font-mono text-slate-500"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">
                        Full Name
                      </label>
                      <input
                        type="text"
                        required
                        value={profileForm.full_name}
                        onChange={(e) =>
                          setProfileForm({ ...profileForm, full_name: e.target.value })
                        }
                        className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">
                        Email
                      </label>
                      <input
                        type="email"
                        required
                        value={profileForm.email}
                        onChange={(e) => setProfileForm({ ...profileForm, email: e.target.value })}
                        className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">
                        Phone
                      </label>
                      <input
                        type="tel"
                        required
                        value={profileForm.phone}
                        onChange={(e) => setProfileForm({ ...profileForm, phone: e.target.value })}
                        className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
                      />
                    </div>
                    <button
                      type="submit"
                      className="px-5 py-2.5 rounded-lg bg-[#0C1728] text-white text-sm font-semibold hover:bg-slate-800"
                    >
                      Save Profile
                    </button>
                  </form>
                </div>
              )}
            </>
          )}
        </>
      )}

      {/* Respond Modal */}
      {respondingApp && (
        <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-xl w-full p-6 space-y-4 shadow-xl max-h-[90vh] overflow-y-auto">
            <h3 className="text-lg font-bold text-[#0C1728]">
              Respond &amp; Resubmit ({respondingApp.application_number})
            </h3>
            <div className="bg-amber-50 border border-amber-200 rounded-lg p-3 text-xs text-amber-900">
              <strong>Admin Request:</strong> {respondingApp.info_request_reason}
            </div>

            <form onSubmit={handleSubmitResponse} className="space-y-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                  Clarification Response * (supports bold, italic, underline, lists &amp; links)
                </label>
                <RichTextEditor
                  value={responseText}
                  onChange={setResponseText}
                  placeholder="Provide the requested clarification or details..."
                />
              </div>

              <div className="p-3.5 rounded-xl border border-slate-200 bg-slate-50 space-y-3">
                <div className="text-xs font-semibold text-[#0C1728]">
                  Attach Additional or Replacement Supporting Documents (Optional)
                </div>
                <div className="flex flex-col sm:flex-row gap-2 items-stretch sm:items-center">
                  <select
                    value={modalDocKey}
                    onChange={(e) => setModalDocKey(e.target.value)}
                    className="flex-1 px-3 py-2 rounded-lg border border-slate-300 bg-white text-xs"
                  >
                    <option value="additional_clarification_doc">Additional Clarification Document</option>
                    {(respondingApp.required_documents || []).map((d) => (
                      <option key={d.key} value={d.key}>
                        {d.label}
                      </option>
                    ))}
                  </select>
                  <label className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 rounded-lg border border-slate-300 bg-white text-xs font-semibold text-[#0C1728] hover:bg-slate-100 cursor-pointer shrink-0">
                    {modalUploading ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <FileUp className="w-3.5 h-3.5" />
                    )}
                    {modalUploading ? 'Uploading...' : 'Upload PDF / Image'}
                    <input
                      type="file"
                      className="hidden"
                      accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg"
                      disabled={modalUploading}
                      onChange={(e) => handleModalDocUpload(e.target.files?.[0])}
                    />
                  </label>
                </div>

                {respondingApp.documents.length > 0 && (
                  <div className="space-y-1">
                    <div className="text-[11px] font-semibold text-slate-500 uppercase">
                      Attached Documents ({respondingApp.documents.length})
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {respondingApp.documents.map((doc) => (
                        <span
                          key={doc.id}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded bg-white border border-slate-200 text-[11px] text-slate-700"
                        >
                          <CheckCircle2 className="w-3 h-3 text-emerald-600" />
                          {doc.document_label}: {doc.original_filename}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </div>

              <div className="flex justify-end gap-2 pt-1">
                <button
                  type="button"
                  onClick={() => setRespondingApp(null)}
                  className="px-4 py-2 rounded-lg border border-slate-300 text-xs font-semibold text-slate-700"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={respondingBusy || modalUploading}
                  className="px-4 py-2 rounded-lg bg-[#0C1728] text-white text-xs font-semibold inline-flex items-center gap-1.5 disabled:opacity-60"
                >
                  {respondingBusy && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  Submit Clarification
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

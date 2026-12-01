import React, { useState, useEffect } from 'react';
import {
  ShieldCheck,
  FileText,
  Upload,
  CheckCircle2,
  AlertCircle,
  ArrowRight,
  ArrowLeft,
  BadgeCheck,
  User,
  Info,
  RefreshCw,
  FileCheck2
} from 'lucide-react';
import { ExemptionCategory, ExemptionApplicationDocument, UserProfile } from '../../types';
import { api } from '../../services/api';

interface ExemptionApplicationWizardProps {
  currentUser: UserProfile;
  onSuccess: (applicationNumber: string) => void;
  onCancel: () => void;
}

export const ExemptionApplicationWizard: React.FC<ExemptionApplicationWizardProps> = ({
  currentUser,
  onSuccess,
  onCancel
}) => {
  const [step, setStep] = useState<1 | 2 | 3 | 4>(1);
  const [categories, setCategories] = useState<ExemptionCategory[]>([]);
  const [isLoadingCats, setIsLoadingCats] = useState(true);
  const [selectedCategoryId, setSelectedCategoryId] = useState<string>('');

  const [fullName, setFullName] = useState(currentUser.full_name || '');
  const [phone, setPhone] = useState(currentUser.phone || '');
  const [email, setEmail] = useState(currentUser.email || '');
  const [address, setAddress] = useState('');
  const [identityRef, setIdentityRef] = useState(currentUser.service_number || '');
  const [eligibilityStatement, setEligibilityStatement] = useState('');

  const [draftAppId, setDraftAppId] = useState<string | null>(null);
  const [draftAppNumber, setDraftAppNumber] = useState<string | null>(null);
  const [uploadedDocs, setUploadedDocs] = useState<ExemptionApplicationDocument[]>([]);
  const [uploadingKey, setUploadingKey] = useState<string | null>(null);

  const [isSubmitting, setIsSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    const loadCategories = async () => {
      setIsLoadingCats(true);
      try {
        const res = await api.getActiveExemptionCategories();
        const cats = res.categories || [];
        setCategories(cats);
        if (cats.length > 0) {
          setSelectedCategoryId(cats[0].id);
        }
      } catch (err: any) {
        setErrorMsg(err.message || 'Failed to load exemption categories.');
      } finally {
        setIsLoadingCats(false);
      }
    };
    loadCategories();
  }, []);

  const selectedCategory = categories.find((c) => c.id === selectedCategoryId) || null;

  const handleNextFromStep1 = () => {
    setErrorMsg(null);
    if (!selectedCategory) {
      setErrorMsg('Please select an active, verified exemption category.');
      return;
    }
    setStep(2);
  };

  const handleNextFromStep2 = async () => {
    setErrorMsg(null);
    if (!fullName.trim() || !phone.trim() || !email.trim() || !identityRef.trim() || !eligibilityStatement.trim()) {
      setErrorMsg('Full name, contact phone, email, identity reference, and eligibility explanation are required.');
      return;
    }

    if (!draftAppId && selectedCategory) {
      setIsSubmitting(true);
      try {
        const res = await api.createExemptionApplication({
          category_id: selectedCategory.id,
          applicant_full_name: fullName.trim(),
          contact_phone: phone.trim(),
          contact_email: email.trim(),
          residential_address: address.trim(),
          identity_reference: identityRef.trim(),
          additional_details: {
            eligibility_statement: eligibilityStatement.trim()
          },
          submit_immediately: false
        });
        setDraftAppId(res.application_id);
        setDraftAppNumber(res.application_number);
        setStep(3);
      } catch (err: any) {
        setErrorMsg(err.message || 'Could not initialise draft application.');
      } finally {
        setIsSubmitting(false);
      }
    } else {
      setStep(3);
    }
  };

  const handleFileUpload = async (docKey: string, file: File | undefined) => {
    if (!file || !draftAppId) return;
    setErrorMsg(null);
    setUploadingKey(docKey);
    try {
      const res = await api.uploadExemptionDocument(draftAppId, docKey, file);
      setUploadedDocs((prev) => [
        ...prev.filter((d) => d.document_type_key !== docKey),
        res.document
      ]);
    } catch (err: any) {
      setErrorMsg(err.message || `Failed to upload ${file.name}.`);
    } finally {
      setUploadingKey(null);
    }
  };

  const handleNextFromStep3 = () => {
    setErrorMsg(null);
    if (!selectedCategory) return;
    const uploadedKeys = new Set(uploadedDocs.map((d) => d.document_type_key));
    const missing = (selectedCategory.required_documents || []).filter(
      (reqDoc) => reqDoc.required && !uploadedKeys.has(reqDoc.key)
    );
    if (missing.length > 0) {
      setErrorMsg(`Please upload required document(s): ${missing.map((m) => m.label).join(', ')}`);
      return;
    }
    setStep(4);
  };

  const handleFinalSubmit = async () => {
    if (!draftAppId || !draftAppNumber) return;
    setIsSubmitting(true);
    setErrorMsg(null);
    try {
      await api.submitExemptionApplication(draftAppId);
      onSuccess(draftAppNumber);
    } catch (err: any) {
      setErrorMsg(err.message || 'Failed to submit application.');
    } finally {
      setIsSubmitting(false);
    }
  };

  const wizardSteps = [
    { num: 1, label: 'Category', icon: ShieldCheck },
    { num: 2, label: 'Applicant Info', icon: User },
    { num: 3, label: 'Documents', icon: Upload },
    { num: 4, label: 'Review & Submit', icon: BadgeCheck }
  ];

  return (
    <div className="bg-white rounded-2xl border border-[#CBD5E1] shadow-card overflow-hidden">
      {/* Header */}
      <div className="bg-[#14243A] text-white px-6 py-5 flex items-center justify-between">
        <div>
          <span className="text-[10px] font-bold uppercase tracking-wider text-[#B99A62]">
            Application Type B • Reusable Digital Credential
          </span>
          <h2 className="text-lg font-bold mt-0.5">Long-Term Exemption Credential Application</h2>
        </div>
        <button
          type="button"
          onClick={onCancel}
          className="text-xs font-semibold text-slate-300 hover:text-white px-3 py-1.5 rounded-lg border border-white/15"
        >
          Cancel
        </button>
      </div>

      {/* Step Indicator */}
      <div className="px-6 py-4 bg-[#F7F7F3] border-b border-[#E2E8F0] grid grid-cols-4 gap-2">
        {wizardSteps.map((s) => {
          const Icon = s.icon;
          const active = step === s.num;
          const done = step > s.num;
          return (
            <div
              key={s.num}
              className={`flex items-center gap-2 px-3 py-2 rounded-xl text-xs font-semibold border ${
                active
                  ? 'bg-[#14243A] text-white border-[#14243A]'
                  : done
                  ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                  : 'bg-white text-[#64748B] border-[#E2E8F0]'
              }`}
            >
              <Icon className="w-3.5 h-3.5 shrink-0" />
              <span className="truncate">{s.label}</span>
            </div>
          );
        })}
      </div>

      <div className="p-6 space-y-6">
        {errorMsg && (
          <div className="p-3.5 rounded-xl bg-red-50 border border-red-200 flex items-start gap-2.5 text-xs text-[#C44747]">
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
            <span>{errorMsg}</span>
          </div>
        )}

        {/* STEP 1: CATEGORY SELECTION */}
        {step === 1 && (
          <div className="space-y-5">
            {isLoadingCats ? (
              <div className="p-10 text-center text-xs text-[#64748B] flex items-center justify-center gap-2">
                <RefreshCw className="w-4 h-4 animate-spin text-[#B99A62]" />
                <span>Loading verified exemption categories...</span>
              </div>
            ) : categories.length === 0 ? (
              <div className="p-8 rounded-2xl bg-amber-50 border border-amber-200 text-center space-y-2">
                <Info className="w-8 h-8 text-amber-600 mx-auto" />
                <h3 className="text-sm font-bold text-[#14243A]">
                  No Active Exemption Categories Configured
                </h3>
                <p className="text-xs text-[#64748B] max-w-md mx-auto">
                  Long-Term Exemption Categories must be configured, authority-verified, and activated by Central Administration before applications can be accepted.
                </p>
              </div>
            ) : (
              <>
                <div>
                  <label className="text-xs font-bold text-[#14243A] block mb-2">
                    Select Applicable Exemption Category *
                  </label>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    {categories.map((cat) => (
                      <button
                        key={cat.id}
                        type="button"
                        onClick={() => setSelectedCategoryId(cat.id)}
                        className={`text-left p-4 rounded-xl border transition-all ${
                          selectedCategoryId === cat.id
                            ? 'border-[#B99A62] bg-[#FAF8F4] ring-2 ring-[#B99A62]/30'
                            : 'border-[#CBD5E1] bg-white hover:border-[#14243A]/40'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2 mb-1">
                          <span className="font-bold text-sm text-[#14243A]">{cat.name}</span>
                          <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-[#14243A]/10 text-[#14243A]">
                            {cat.code}
                          </span>
                        </div>
                        <p className="text-xs text-[#64748B] line-clamp-2">{cat.description}</p>
                      </button>
                    ))}
                  </div>
                </div>

                {selectedCategory && (
                  <div className="p-4 rounded-2xl bg-[#F7F7F3] border border-[#E2E8F0] space-y-3 text-xs">
                    <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E2E8F0] pb-2">
                      <span className="font-bold text-[#14243A]">Category Rules & Requirements</span>
                      <span className="text-[11px] font-medium text-[#B99A62]">
                        Policy: {selectedCategory.validity_policy_type} ({selectedCategory.validity_days} days)
                      </span>
                    </div>
                    <div>
                      <span className="font-semibold text-[#14243A] block">Eligibility Requirements:</span>
                      <p className="text-[#475569] mt-0.5">{selectedCategory.eligibility_requirements}</p>
                    </div>
                    <div>
                      <span className="font-semibold text-[#14243A] block">Legal / Notification Reference:</span>
                      <p className="text-[#475569] mt-0.5 font-mono text-[11px]">{selectedCategory.rule_reference}</p>
                    </div>
                    {selectedCategory.authorized_department_name && (
                      <div>
                        <span className="font-semibold text-[#14243A] block">Competent Reviewing Authority:</span>
                        <p className="text-[#475569] mt-0.5">{selectedCategory.authorized_department_name}</p>
                      </div>
                    )}
                    <div>
                      <span className="font-semibold text-[#14243A] block mb-1">Required Supporting Documents:</span>
                      {selectedCategory.required_documents.length === 0 ? (
                        <p className="text-[#64748B]">No mandatory document uploads configured.</p>
                      ) : (
                        <ul className="space-y-1">
                          {selectedCategory.required_documents.map((doc) => (
                            <li key={doc.key} className="flex items-center gap-2 text-[#475569]">
                              <FileText className="w-3.5 h-3.5 text-[#B99A62]" />
                              <span className="font-medium text-[#14243A]">{doc.label}</span>
                              <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-200 text-slate-700">
                                {doc.required ? 'Required' : 'Optional'}
                              </span>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                    {selectedCategory.applicant_instructions && (
                      <div className="p-2.5 rounded-lg bg-blue-50 border border-blue-200 text-blue-900">
                        <span className="font-semibold">Instructions: </span>
                        {selectedCategory.applicant_instructions}
                      </div>
                    )}
                  </div>
                )}
              </>
            )}

            <div className="flex justify-end pt-2">
              <button
                type="button"
                disabled={!selectedCategory}
                onClick={handleNextFromStep1}
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-[#14243A] text-white text-xs font-semibold hover:bg-[#0C1728] disabled:opacity-50"
              >
                <span>Continue to Applicant Details</span>
                <ArrowRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        )}

        {/* STEP 2: APPLICANT INFO */}
        {step === 2 && (
          <div className="space-y-4">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="text-xs font-semibold text-[#14243A] block mb-1">Full Name *</label>
                <input
                  type="text"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  className="w-full px-3.5 py-2.5 rounded-xl border border-[#CBD5E1] text-xs bg-[#F7F7F3]"
                />
              </div>
              <div>
                <label className="text-xs font-semibold text-[#14243A] block mb-1">Category-Specific Identity Reference *</label>
                <input
                  type="text"
                  placeholder="Service ID / Award / Gazette Notification No."
                  value={identityRef}
                  onChange={(e) => setIdentityRef(e.target.value)}
                  className="w-full px-3.5 py-2.5 rounded-xl border border-[#CBD5E1] text-xs bg-[#F7F7F3]"
                />
              </div>
              <div>
                <label className="text-xs font-semibold text-[#14243A] block mb-1">Contact Phone *</label>
                <input
                  type="text"
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                  className="w-full px-3.5 py-2.5 rounded-xl border border-[#CBD5E1] text-xs bg-[#F7F7F3]"
                />
              </div>
              <div>
                <label className="text-xs font-semibold text-[#14243A] block mb-1">Contact Email *</label>
                <input
                  type="email"
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  className="w-full px-3.5 py-2.5 rounded-xl border border-[#CBD5E1] text-xs bg-[#F7F7F3]"
                />
              </div>
            </div>
            <div>
              <label className="text-xs font-semibold text-[#14243A] block mb-1">Residential / Station Address</label>
              <textarea
                rows={2}
                value={address}
                onChange={(e) => setAddress(e.target.value)}
                placeholder="Official or residential address where required by category rules"
                className="w-full px-3.5 py-2.5 rounded-xl border border-[#CBD5E1] text-xs bg-[#F7F7F3]"
              />
            </div>

            <div>
              <label className="text-xs font-semibold text-[#14243A] block mb-1">
                Why Are You Eligible for Toll Exemption? *
              </label>
              <textarea
                rows={3}
                required
                value={eligibilityStatement}
                onChange={(e) => setEligibilityStatement(e.target.value)}
                placeholder="Clearly explain why you qualify under this exemption category (e.g., official award, disability vehicle adaptation, emergency vehicle deployment, or statutory order). Central Admin will review this along with your documents."
                className="w-full px-3.5 py-2.5 rounded-xl border border-[#CBD5E1] text-xs bg-[#F7F7F3]"
              />
            </div>

            <div className="flex items-center justify-between pt-2">
              <button
                type="button"
                onClick={() => setStep(1)}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl border border-[#CBD5E1] text-xs font-semibold text-[#14243A]"
              >
                <ArrowLeft className="w-3.5 h-3.5" />
                <span>Back</span>
              </button>
              <button
                type="button"
                disabled={isSubmitting}
                onClick={handleNextFromStep2}
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-[#14243A] text-white text-xs font-semibold hover:bg-[#0C1728] disabled:opacity-50"
              >
                <span>{isSubmitting ? 'Saving Draft...' : 'Save Draft & Upload Documents'}</span>
                <ArrowRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        )}

        {/* STEP 3: DOCUMENT UPLOAD */}
        {step === 3 && selectedCategory && (
          <div className="space-y-4">
            <div className="p-3 rounded-xl bg-[#F7F7F3] border border-[#E2E8F0] text-xs flex items-center justify-between">
              <span>
                Draft Reference: <strong className="font-mono text-[#14243A]">{draftAppNumber}</strong>
              </span>
              <span className="text-[#64748B]">Allowed: PDF, JPEG, PNG, WEBP (Max 5 MB)</span>
            </div>

            {(selectedCategory.required_documents || []).length === 0 ? (
              <div className="p-4 rounded-xl border border-[#E2E8F0] text-xs text-[#64748B]">
                <label className="font-semibold text-[#14243A] block mb-2">
                  Optional Supporting Document
                </label>
                <input
                  type="file"
                  accept=".pdf,.jpg,.jpeg,.png,.webp"
                  onChange={(e) => handleFileUpload('supporting_document', e.target.files?.[0])}
                  className="text-xs"
                />
              </div>
            ) : (
              <div className="space-y-3">
                {selectedCategory.required_documents.map((doc) => {
                  const uploaded = uploadedDocs.find((u) => u.document_type_key === doc.key);
                  const isUp = uploadingKey === doc.key;
                  return (
                    <div
                      key={doc.key}
                      className="p-4 rounded-xl border border-[#CBD5E1] bg-white flex flex-col sm:flex-row sm:items-center justify-between gap-3"
                    >
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="font-bold text-xs text-[#14243A]">{doc.label}</span>
                          <span
                            className={`text-[10px] font-semibold px-2 py-0.5 rounded ${
                              doc.required ? 'bg-red-50 text-red-700' : 'bg-slate-100 text-slate-600'
                            }`}
                          >
                            {doc.required ? 'Required' : 'Optional'}
                          </span>
                        </div>
                        {doc.description && (
                          <p className="text-[11px] text-[#64748B] mt-0.5">{doc.description}</p>
                        )}
                        {uploaded && (
                          <div className="mt-1.5 inline-flex items-center gap-1.5 text-[11px] text-emerald-700 bg-emerald-50 px-2.5 py-1 rounded-lg">
                            <CheckCircle2 className="w-3.5 h-3.5" />
                            <span>
                              {uploaded.original_filename} ({Math.round(uploaded.file_size_bytes / 1024)} KB)
                            </span>
                          </div>
                        )}
                      </div>

                      <label className="inline-flex items-center gap-2 px-3.5 py-2 rounded-xl border border-[#CBD5E1] bg-[#F7F7F3] hover:bg-white text-xs font-semibold text-[#14243A] cursor-pointer shrink-0">
                        <Upload className="w-3.5 h-3.5 text-[#B99A62]" />
                        <span>{isUp ? 'Uploading...' : uploaded ? 'Replace File' : 'Select File'}</span>
                        <input
                          type="file"
                          accept=".pdf,.jpg,.jpeg,.png,.webp"
                          disabled={isUp}
                          onChange={(e) => handleFileUpload(doc.key, e.target.files?.[0])}
                          className="hidden"
                        />
                      </label>
                    </div>
                  );
                })}
              </div>
            )}

            <div className="flex items-center justify-between pt-2">
              <button
                type="button"
                onClick={() => setStep(2)}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl border border-[#CBD5E1] text-xs font-semibold text-[#14243A]"
              >
                <ArrowLeft className="w-3.5 h-3.5" />
                <span>Back</span>
              </button>
              <button
                type="button"
                onClick={handleNextFromStep3}
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-[#14243A] text-white text-xs font-semibold hover:bg-[#0C1728]"
              >
                <span>Review & Submit</span>
                <ArrowRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        )}

        {/* STEP 4: REVIEW & SUBMIT */}
        {step === 4 && selectedCategory && (
          <div className="space-y-4">
            <div className="p-4 rounded-2xl bg-[#F7F7F3] border border-[#E2E8F0] space-y-3 text-xs">
              <h3 className="font-bold text-sm text-[#14243A]">Confirm Application Summary</h3>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <span className="text-[#64748B] block">Application Reference</span>
                  <span className="font-mono font-bold text-[#14243A]">{draftAppNumber}</span>
                </div>
                <div>
                  <span className="text-[#64748B] block">Exemption Category</span>
                  <span className="font-semibold text-[#14243A]">{selectedCategory.name}</span>
                </div>
                <div>
                  <span className="text-[#64748B] block">Applicant Name</span>
                  <span className="font-semibold text-[#14243A]">{fullName}</span>
                </div>
                <div>
                  <span className="text-[#64748B] block">Identity Reference</span>
                  <span className="font-mono font-semibold text-[#14243A]">{identityRef}</span>
                </div>
                <div>
                  <span className="text-[#64748B] block">Contact</span>
                  <span className="text-[#14243A]">{phone} • {email}</span>
                </div>
                <div>
                  <span className="text-[#64748B] block">Uploaded Documents</span>
                  <span className="font-semibold text-emerald-700">{uploadedDocs.length} private file(s) attached</span>
                </div>
              </div>
            </div>

            <div className="flex items-center justify-between pt-2">
              <button
                type="button"
                onClick={() => setStep(3)}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl border border-[#CBD5E1] text-xs font-semibold text-[#14243A]"
              >
                <ArrowLeft className="w-3.5 h-3.5" />
                <span>Back</span>
              </button>
              <button
                type="button"
                disabled={isSubmitting}
                onClick={handleFinalSubmit}
                className="inline-flex items-center gap-2 px-6 py-2.5 rounded-xl bg-[#14243A] text-white text-xs font-semibold hover:bg-[#0C1728] disabled:opacity-50"
              >
                <FileCheck2 className="w-4 h-4 text-[#B99A62]" />
                <span>{isSubmitting ? 'Submitting...' : 'Submit for Competent Authority Review'}</span>
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};

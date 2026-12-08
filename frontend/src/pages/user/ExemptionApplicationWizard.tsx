import React, { useState, useEffect } from 'react';
import {
  CheckCircle2,
  FileUp,
  AlertCircle,
  Loader2,
  ArrowRight,
  ArrowLeft,
  Info,
  ShieldAlert,
} from 'lucide-react';
import { applicationsApi, categoriesApi } from '../../services/api';
import type { CategoryFormField, ExemptionCategory, UserProfile } from '../../types';

interface ExemptionApplicationWizardProps {
  user: UserProfile;
  onComplete: () => void;
  onCancel: () => void;
}

export const ExemptionApplicationWizard: React.FC<ExemptionApplicationWizardProps> = ({
  user,
  onComplete,
  onCancel,
}) => {
  const [step, setStep] = useState<1 | 2 | 3 | 4>(1);
  const [categories, setCategories] = useState<ExemptionCategory[]>([]);
  const [loadingCats, setLoadingCats] = useState(true);
  const [selectedCategory, setSelectedCategory] = useState<ExemptionCategory | null>(null);

  const [applicantInfo, setApplicantInfo] = useState({
    applicant_full_name: user.full_name || '',
    contact_phone: user.phone || '',
    contact_email: user.email || '',
    residential_address: '',
    identity_reference: '',
    vehicle_registration_number: '',
  });
  const [dynamicValues, setDynamicValues] = useState<Record<string, string>>({});

  const [draftAppId, setDraftAppId] = useState<string | null>(null);
  const [draftAppNumber, setDraftAppNumber] = useState<string | null>(null);
  const [uploadedDocs, setUploadedDocs] = useState<
    Record<string, { filename: string; sha256: string; duplicate: boolean }>
  >({});
  const [uploadingKey, setUploadingKey] = useState<string | null>(null);

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setLoadingCats(true);
    categoriesApi
      .listActive()
      .then((res) => setCategories(res.categories || []))
      .catch((err) => setError(err instanceof Error ? err.message : 'Failed to load categories.'))
      .finally(() => setLoadingCats(false));
  }, []);

  const renderDynamicField = (field: CategoryFormField) => {
    const val = dynamicValues[field.field_key] || '';
    const updateVal = (v: string) =>
      setDynamicValues((prev) => ({ ...prev, [field.field_key]: v }));

    const baseInput =
      'w-full px-3 py-2 rounded-lg border border-slate-300 text-sm focus:outline-none focus:ring-2 focus:ring-[#0C1728]';

    if (field.field_type === 'textarea') {
      return (
        <textarea
          rows={3}
          required={field.is_required}
          value={val}
          onChange={(e) => updateVal(e.target.value)}
          placeholder={field.placeholder || ''}
          className={baseInput}
        />
      );
    }

    if (field.field_type === 'dropdown') {
      return (
        <select
          required={field.is_required}
          value={val}
          onChange={(e) => updateVal(e.target.value)}
          className={baseInput}
        >
          <option value="">Select an option...</option>
          {(field.options || []).map((opt) => (
            <option key={opt} value={opt}>
              {opt}
            </option>
          ))}
        </select>
      );
    }

    if (field.field_type === 'radio') {
      return (
        <div className="flex flex-wrap gap-3 pt-1">
          {(field.options || []).map((opt) => (
            <label key={opt} className="inline-flex items-center gap-2 text-sm text-slate-700">
              <input
                type="radio"
                name={`dyn-${field.field_key}`}
                value={opt}
                checked={val === opt}
                onChange={() => updateVal(opt)}
              />
              {opt}
            </label>
          ))}
        </div>
      );
    }

    if (field.field_type === 'checkbox') {
      return (
        <label className="inline-flex items-center gap-2 text-sm text-slate-700 pt-1">
          <input
            type="checkbox"
            checked={val === 'true'}
            onChange={(e) => updateVal(e.target.checked ? 'true' : '')}
          />
          {field.placeholder || 'Confirmed'}
        </label>
      );
    }

    const inputType =
      field.field_type === 'date'
        ? 'date'
        : field.field_type === 'number'
        ? 'number'
        : field.field_type === 'email'
        ? 'email'
        : field.field_type === 'phone'
        ? 'tel'
        : 'text';

    return (
      <input
        type={inputType}
        required={field.is_required}
        value={val}
        onChange={(e) =>
          updateVal(
            field.field_type === 'vehicle_reg' ? e.target.value.toUpperCase() : e.target.value
          )
        }
        placeholder={field.placeholder || ''}
        className={`${baseInput} ${field.field_type === 'vehicle_reg' ? 'font-mono uppercase' : ''}`}
      />
    );
  };

  const handleCreateDraftAndProceed = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedCategory) return;
    setError(null);

    if (selectedCategory.requires_vehicle && !applicantInfo.vehicle_registration_number.trim()) {
      setError('Vehicle registration number is required for this category.');
      return;
    }

    const requiredFields = (selectedCategory.form_fields || []).filter(
      (f) => f.is_required && f.field_type !== 'file'
    );
    for (const f of requiredFields) {
      if (!(dynamicValues[f.field_key] || '').trim()) {
        setError(`Please complete required field: ${f.label}`);
        return;
      }
    }

    if (draftAppId) {
      setStep(3);
      return;
    }

    setSubmitting(true);
    try {
      const res = await applicationsApi.create({
        category_id: selectedCategory.id,
        applicant_full_name: applicantInfo.applicant_full_name.trim(),
        contact_phone: applicantInfo.contact_phone.trim(),
        contact_email: applicantInfo.contact_email.trim(),
        residential_address: applicantInfo.residential_address.trim(),
        identity_reference: applicantInfo.identity_reference.trim(),
        vehicle_registration_number: applicantInfo.vehicle_registration_number.trim() || undefined,
        dynamic_field_values: dynamicValues,
        submit_immediately: false,
      });
      setDraftAppId(res.application_id);
      setDraftAppNumber(res.application_number);
      setStep(3);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create application draft.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleFileUpload = async (docKey: string, file: File | undefined) => {
    if (!file || !draftAppId) return;
    setError(null);
    setUploadingKey(docKey);
    try {
      const res = await applicationsApi.uploadDocument(draftAppId, docKey, file);
      setUploadedDocs((prev) => ({
        ...prev,
        [docKey]: {
          filename: file.name,
          sha256: res.sha256_checksum,
          duplicate: res.duplicate_detected,
        },
      }));
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Document upload failed.');
    } finally {
      setUploadingKey(null);
    }
  };

  const handleFinalSubmit = async () => {
    if (!draftAppId) return;
    setError(null);
    setSubmitting(true);
    try {
      await applicationsApi.submit(draftAppId);
      onComplete();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Submission failed.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6 sm:p-8 space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 pb-4">
        <div>
          <h2 className="text-xl font-bold text-[#0C1728]">New Exemption Application</h2>
          <p className="text-xs text-slate-500">
            Step {step} of 4 —{' '}
            {step === 1
              ? 'Select Exemption Category'
              : step === 2
              ? 'Applicant & Category Details'
              : step === 3
              ? 'Upload Supporting Documents'
              : 'Preview & Submit'}
          </p>
        </div>
        <button
          type="button"
          onClick={onCancel}
          className="text-xs font-semibold text-slate-600 hover:text-slate-900 px-3 py-1.5 rounded-lg border border-slate-200"
        >
          Cancel
        </button>
      </div>

      {error && (
        <div className="bg-rose-50 border border-rose-200 text-rose-800 rounded-xl px-4 py-3 text-xs flex items-start gap-2">
          <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
          <span>{error}</span>
        </div>
      )}

      {/* Step 1: Category Selection */}
      {step === 1 && (
        <div className="space-y-4">
          {loadingCats ? (
            <div className="py-10 text-center text-sm text-slate-500 inline-flex items-center gap-2 justify-center w-full">
              <Loader2 className="w-4 h-4 animate-spin" /> Loading verified categories...
            </div>
          ) : categories.length === 0 ? (
            <div className="bg-amber-50 border border-amber-200 rounded-xl p-5 text-sm text-amber-900 space-y-1">
              <div className="font-semibold">No Verified Categories Active</div>
              <p className="text-xs">
                All exemption categories require Central Administrator verification of legal
                references and evidence requirements before applications can be accepted.
              </p>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {categories.map((cat) => {
                const selected = selectedCategory?.id === cat.id;
                return (
                  <button
                    key={cat.id}
                    type="button"
                    onClick={() => setSelectedCategory(cat)}
                    className={`text-left p-4 rounded-xl border transition-all space-y-2 ${
                      selected
                        ? 'border-[#0C1728] bg-slate-50 ring-2 ring-[#0C1728]/15'
                        : 'border-slate-200 hover:border-slate-300 bg-white'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="font-bold text-sm text-[#0C1728]">{cat.name}</div>
                      <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-slate-100 text-slate-700 shrink-0">
                        {cat.code}
                      </span>
                    </div>
                    <p className="text-xs text-slate-600 leading-relaxed">{cat.description}</p>
                    <div className="text-[11px] text-slate-500 pt-1">
                      <strong>Reference:</strong> {cat.legal_reference || cat.rule_reference}
                    </div>
                    {cat.is_other_category && (
                      <div className="inline-flex items-center gap-1 text-[11px] font-semibold text-amber-800 bg-amber-50 border border-amber-200 px-2 py-0.5 rounded">
                        <ShieldAlert className="w-3 h-3" /> Manual Assessment Required
                      </div>
                    )}
                  </button>
                );
              })}
            </div>
          )}

          <div className="flex justify-end pt-2">
            <button
              type="button"
              disabled={!selectedCategory}
              onClick={() => setStep(2)}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-[#0C1728] text-white text-sm font-semibold hover:bg-slate-800 disabled:opacity-50"
            >
              Continue
              <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      )}

      {/* Step 2: Applicant Info + Dynamic Form Fields */}
      {step === 2 && selectedCategory && (
        <form onSubmit={handleCreateDraftAndProceed} className="space-y-5">
          {selectedCategory.is_other_category && (
            <div className="bg-amber-50 border border-amber-200 rounded-xl p-3.5 text-xs text-amber-900 flex items-start gap-2">
              <Info className="w-4 h-4 shrink-0 mt-0.5" />
              <span>
                Applications under <strong>{selectedCategory.name}</strong> always require manual
                Central Administrator assessment and explicit decision notes before any credential can
                be issued.
              </span>
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Applicant Full Name *
              </label>
              <input
                type="text"
                required
                value={applicantInfo.applicant_full_name}
                onChange={(e) =>
                  setApplicantInfo({ ...applicantInfo, applicant_full_name: e.target.value })
                }
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Identity Reference (ID / Document No.) *
              </label>
              <input
                type="text"
                required
                value={applicantInfo.identity_reference}
                onChange={(e) =>
                  setApplicantInfo({ ...applicantInfo, identity_reference: e.target.value })
                }
                placeholder="e.g., Official ID Reference"
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Contact Email *
              </label>
              <input
                type="email"
                required
                value={applicantInfo.contact_email}
                onChange={(e) =>
                  setApplicantInfo({ ...applicantInfo, contact_email: e.target.value })
                }
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Contact Phone *
              </label>
              <input
                type="tel"
                required
                value={applicantInfo.contact_phone}
                onChange={(e) =>
                  setApplicantInfo({ ...applicantInfo, contact_phone: e.target.value })
                }
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
            </div>
            <div className={selectedCategory.requires_vehicle ? '' : 'sm:col-span-2'}>
              <label className="block text-xs font-semibold text-slate-700 mb-1">
                Residential Address
              </label>
              <input
                type="text"
                value={applicantInfo.residential_address}
                onChange={(e) =>
                  setApplicantInfo({ ...applicantInfo, residential_address: e.target.value })
                }
                className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm"
              />
            </div>
            {(selectedCategory.requires_vehicle || applicantInfo.vehicle_registration_number) && (
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">
                  Vehicle Registration Number {selectedCategory.requires_vehicle ? '*' : ''}
                </label>
                <input
                  type="text"
                  required={selectedCategory.requires_vehicle}
                  value={applicantInfo.vehicle_registration_number}
                  onChange={(e) =>
                    setApplicantInfo({
                      ...applicantInfo,
                      vehicle_registration_number: e.target.value.toUpperCase(),
                    })
                  }
                  placeholder="e.g., MH12AB1234"
                  className="w-full px-3 py-2 rounded-lg border border-slate-300 text-sm font-mono uppercase"
                />
              </div>
            )}
          </div>

          {(selectedCategory.form_fields || []).length > 0 && (
            <div className="pt-4 border-t border-slate-200 space-y-4">
              <div className="text-sm font-bold text-[#0C1728]">
                Category-Specific Information
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                {(selectedCategory.form_fields || [])
                  .filter((f) => f.field_type !== 'file')
                  .map((field) => (
                    <div
                      key={field.field_key}
                      className={field.field_type === 'textarea' ? 'sm:col-span-2' : ''}
                    >
                      <label className="block text-xs font-semibold text-slate-700 mb-1">
                        {field.label} {field.is_required ? '*' : ''}
                      </label>
                      {renderDynamicField(field)}
                      {field.help_text && (
                        <p className="text-[11px] text-slate-500 mt-1">{field.help_text}</p>
                      )}
                    </div>
                  ))}
              </div>
            </div>
          )}

          <div className="flex items-center justify-between pt-2">
            <button
              type="button"
              onClick={() => setStep(1)}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-slate-300 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              <ArrowLeft className="w-4 h-4" /> Back
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-[#0C1728] text-white text-sm font-semibold hover:bg-slate-800 disabled:opacity-60"
            >
              {submitting && <Loader2 className="w-4 h-4 animate-spin" />}
              Save Draft &amp; Continue
              <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </form>
      )}

      {/* Step 3: Supporting Documents */}
      {step === 3 && selectedCategory && (
        <div className="space-y-5">
          <div className="bg-slate-50 border border-slate-200 rounded-xl p-4 text-xs text-slate-700">
            Draft <strong>{draftAppNumber}</strong> saved. Upload PDF, JPEG, or PNG supporting
            documents (max 5 MB each). Files are stored privately and hashed with SHA-256.
          </div>

          <div className="space-y-3">
            {(selectedCategory.required_documents || []).map((doc) => {
              const uploaded = uploadedDocs[doc.key];
              const isBusy = uploadingKey === doc.key;
              return (
                <div
                  key={doc.key}
                  className="p-4 rounded-xl border border-slate-200 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
                >
                  <div className="space-y-1">
                    <div className="font-semibold text-sm text-[#0C1728]">
                      {doc.label}{' '}
                      {doc.required && <span className="text-rose-600 text-xs">(Required)</span>}
                    </div>
                    {doc.description && (
                      <p className="text-xs text-slate-500">{doc.description}</p>
                    )}
                    {uploaded && (
                      <div className="text-xs text-emerald-700 flex items-center gap-1.5 pt-1">
                        <CheckCircle2 className="w-4 h-4" />
                        <span>
                          Uploaded: <strong>{uploaded.filename}</strong>
                        </span>
                      </div>
                    )}
                  </div>

                  <label className="inline-flex items-center gap-2 px-4 py-2 rounded-lg border border-slate-300 text-xs font-semibold text-[#0C1728] hover:bg-slate-50 cursor-pointer shrink-0">
                    {isBusy ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : (
                      <FileUp className="w-4 h-4" />
                    )}
                    {uploaded ? 'Replace File' : 'Upload File'}
                    <input
                      type="file"
                      accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg"
                      className="hidden"
                      disabled={isBusy}
                      onChange={(e) => handleFileUpload(doc.key, e.target.files?.[0])}
                    />
                  </label>
                </div>
              );
            })}
          </div>

          <div className="flex items-center justify-between pt-2">
            <button
              type="button"
              onClick={() => setStep(2)}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-slate-300 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              <ArrowLeft className="w-4 h-4" /> Back
            </button>
            <button
              type="button"
              onClick={() => setStep(4)}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-[#0C1728] text-white text-sm font-semibold hover:bg-slate-800"
            >
              Review &amp; Submit
              <ArrowRight className="w-4 h-4" />
            </button>
          </div>
        </div>
      )}

      {/* Step 4: Preview & Submit */}
      {step === 4 && selectedCategory && (
        <div className="space-y-5">
          <div className="bg-slate-50 rounded-xl border border-slate-200 p-5 space-y-3 text-sm">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <div className="text-xs text-slate-500">Application Number</div>
                <div className="font-mono font-semibold text-[#0C1728]">{draftAppNumber}</div>
              </div>
              <div>
                <div className="text-xs text-slate-500">Category</div>
                <div className="font-semibold text-[#0C1728]">{selectedCategory.name}</div>
              </div>
              <div>
                <div className="text-xs text-slate-500">Applicant</div>
                <div>{applicantInfo.applicant_full_name}</div>
              </div>
              <div>
                <div className="text-xs text-slate-500">Identity Reference</div>
                <div className="font-mono">{applicantInfo.identity_reference}</div>
              </div>
            </div>

            {Object.keys(dynamicValues).length > 0 && (
              <div className="pt-3 border-t border-slate-200 space-y-1.5">
                <div className="text-xs font-semibold text-slate-600 uppercase">
                  Dynamic Form Responses
                </div>
                {Object.entries(dynamicValues).map(([k, v]) => (
                  <div key={k} className="text-xs text-slate-700">
                    <span className="font-mono text-slate-500">{k}:</span> {v}
                  </div>
                ))}
              </div>
            )}

            <div className="pt-3 border-t border-slate-200 space-y-1">
              <div className="text-xs font-semibold text-slate-600 uppercase">
                Uploaded Documents ({Object.keys(uploadedDocs).length})
              </div>
              {Object.entries(uploadedDocs).map(([k, info]) => (
                <div key={k} className="text-xs text-slate-700 flex items-center gap-2">
                  <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                  <span>
                    {k}: {info.filename}
                  </span>
                </div>
              ))}
            </div>
          </div>

          <div className="flex items-center justify-between pt-2">
            <button
              type="button"
              onClick={() => setStep(3)}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-slate-300 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              <ArrowLeft className="w-4 h-4" /> Back
            </button>
            <button
              type="button"
              disabled={submitting}
              onClick={handleFinalSubmit}
              className="inline-flex items-center gap-2 px-6 py-2.5 rounded-lg bg-[#0C1728] text-white text-sm font-semibold hover:bg-slate-800 disabled:opacity-60"
            >
              {submitting && <Loader2 className="w-4 h-4 animate-spin" />}
              Submit Application for Review
            </button>
          </div>
        </div>
      )}
    </div>
  );
};

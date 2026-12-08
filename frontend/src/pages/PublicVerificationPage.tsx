import React, { useState, useEffect } from 'react';
import {
  QrCode,
  Search,
  CheckCircle2,
  XCircle,
  AlertTriangle,
  Clock,
  Ban,
  ShieldCheck,
  Loader2,
  Key,
} from 'lucide-react';
import { verificationApi } from '../services/api';
import { QRScannerModal } from '../components/QRScannerModal';
import type { VerificationResponse } from '../types';

export const PublicVerificationPage: React.FC = () => {
  const [credentialInput, setCredentialInput] = useState('');
  const [scannerOpen, setScannerOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<VerificationResponse | null>(null);
  const [publicKeyInfo, setPublicKeyInfo] = useState<{
    key_id: string;
    algorithm: string;
    public_key_hex: string;
  } | null>(null);

  useEffect(() => {
    verificationApi
      .publicKey()
      .then((info) => setPublicKeyInfo(info))
      .catch(() => {});
  }, []);

  const runVerification = async (payload: { pass_code?: string; qr_payload?: string }) => {
    setError(null);
    setLoading(true);
    try {
      const res = await verificationApi.verifyPublic({
        ...payload,
        toll_plaza_name: 'Public Web Verification Portal',
      });
      setResult(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Verification request failed.');
    } finally {
      setLoading(false);
    }
  };

  const handleManualSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = credentialInput.trim();
    if (!trimmed) return;
    if (trimmed.startsWith('{')) {
      runVerification({ qr_payload: trimmed });
    } else {
      runVerification({ pass_code: trimmed });
    }
  };

  const outcomeStyle = (status: string) => {
    switch (status) {
      case 'VALID':
        return {
          bg: 'bg-emerald-50 border-emerald-200 text-emerald-900',
          icon: <CheckCircle2 className="w-7 h-7 text-emerald-600 shrink-0" />,
          label: 'VALID CREDENTIAL',
        };
      case 'REVOKED':
        return {
          bg: 'bg-rose-50 border-rose-200 text-rose-900',
          icon: <Ban className="w-7 h-7 text-rose-600 shrink-0" />,
          label: 'REVOKED',
        };
      case 'EXPIRED':
        return {
          bg: 'bg-amber-50 border-amber-200 text-amber-900',
          icon: <Clock className="w-7 h-7 text-amber-600 shrink-0" />,
          label: 'EXPIRED',
        };
      case 'NOT_YET_VALID':
        return {
          bg: 'bg-sky-50 border-sky-200 text-sky-900',
          icon: <Clock className="w-7 h-7 text-sky-600 shrink-0" />,
          label: 'NOT YET VALID',
        };
      case 'NOT_FOUND':
        return {
          bg: 'bg-slate-100 border-slate-300 text-slate-900',
          icon: <AlertTriangle className="w-7 h-7 text-slate-600 shrink-0" />,
          label: 'NOT FOUND',
        };
      default:
        return {
          bg: 'bg-rose-50 border-rose-200 text-rose-900',
          icon: <XCircle className="w-7 h-7 text-rose-600 shrink-0" />,
          label: status || 'INVALID',
        };
    }
  };

  return (
    <div className="max-w-4xl mx-auto px-4 sm:px-6 py-10 space-y-6">
      <div className="space-y-2">
        <div className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[#B99A62]">
          <ShieldCheck className="w-4 h-4" />
          Independent Public Verification
        </div>
        <h1 className="text-2xl sm:text-3xl font-bold text-[#0C1728]">
          Verify a SEVA PASS Credential
        </h1>
        <p className="text-sm text-slate-600">
          Scan a credential QR code or enter a credential code to verify its Ed25519 cryptographic
          signature, validity window, and revocation status. Private applicant documents and personal
          contact details are never disclosed publicly.
        </p>
      </div>

      {/* Input Card */}
      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6 space-y-4">
        <form onSubmit={handleManualSubmit} className="flex flex-col sm:flex-row gap-3">
          <div className="relative flex-1">
            <Search className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={credentialInput}
              onChange={(e) => setCredentialInput(e.target.value)}
              placeholder="Enter credential code (e.g., SEVA-CRED-2026-...) or paste QR JSON"
              className="w-full pl-10 pr-4 py-2.5 rounded-lg border border-slate-300 text-sm font-mono focus:outline-none focus:ring-2 focus:ring-[#0C1728]"
            />
          </div>
          <button
            type="submit"
            disabled={loading || !credentialInput.trim()}
            className="px-5 py-2.5 rounded-lg bg-[#0C1728] text-white text-sm font-semibold hover:bg-slate-800 disabled:opacity-60 inline-flex items-center justify-center gap-2 transition-colors"
          >
            {loading && <Loader2 className="w-4 h-4 animate-spin" />}
            Verify
          </button>
          <button
            type="button"
            onClick={() => setScannerOpen(true)}
            className="px-4 py-2.5 rounded-lg border border-slate-300 text-[#0C1728] text-sm font-semibold hover:bg-slate-50 inline-flex items-center justify-center gap-2 transition-colors"
          >
            <QrCode className="w-4 h-4" />
            Scan QR
          </button>
        </form>

        {error && (
          <div className="bg-rose-50 border border-rose-200 text-rose-800 rounded-xl px-4 py-3 text-xs">
            {error}
          </div>
        )}
      </div>

      {/* Result Card */}
      {result && (
        <div className="bg-white rounded-2xl border border-slate-200 shadow-sm overflow-hidden">
          {(() => {
            const style = outcomeStyle(result.result);
            return (
              <div className={`p-5 border-b flex items-start gap-3 ${style.bg}`}>
                {style.icon}
                <div className="space-y-1">
                  <div className="text-xs font-bold tracking-wider uppercase">{style.label}</div>
                  <p className="text-sm font-medium">{result.message}</p>
                </div>
              </div>
            );
          })()}

          <div className="p-6 space-y-5">
            {result.pass_data && (
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-sm">
                <div>
                  <div className="text-xs text-slate-500">Credential Code</div>
                  <div className="font-mono font-semibold text-[#0C1728]">
                    {result.pass_data.credential_code || result.pass_data.pass_code}
                  </div>
                </div>
                <div>
                  <div className="text-xs text-slate-500">Category</div>
                  <div className="font-semibold text-[#0C1728]">
                    {result.pass_data.category_name || result.pass_data.category_code}
                  </div>
                </div>
                {result.pass_data.valid_from && (
                  <div>
                    <div className="text-xs text-slate-500">Valid From</div>
                    <div className="font-mono text-xs text-slate-800">
                      {new Date(result.pass_data.valid_from).toLocaleString()}
                    </div>
                  </div>
                )}
                {result.pass_data.valid_until && (
                  <div>
                    <div className="text-xs text-slate-500">Valid Until</div>
                    <div className="font-mono text-xs text-slate-800">
                      {new Date(result.pass_data.valid_until).toLocaleString()}
                    </div>
                  </div>
                )}
                {result.pass_data.eligibility_basis && (
                  <div className="sm:col-span-2">
                    <div className="text-xs text-slate-500">Configured Rule Reference</div>
                    <div className="text-xs text-slate-700">{result.pass_data.eligibility_basis}</div>
                  </div>
                )}
              </div>
            )}

            <div>
              <div className="text-xs font-semibold text-slate-600 uppercase tracking-wider mb-2">
                Verification Checks
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 text-xs">
                {Object.entries(result.verification_checks || {}).map(([key, passed]) => (
                  <div
                    key={key}
                    className={`px-3 py-2 rounded-lg border flex items-center justify-between ${
                      passed
                        ? 'bg-emerald-50/70 border-emerald-200 text-emerald-800'
                        : 'bg-slate-50 border-slate-200 text-slate-600'
                    }`}
                  >
                    <span className="truncate">{key.replace(/_/g, ' ')}</span>
                    <span className="font-mono font-bold ml-2">{passed ? 'PASS' : 'FAIL'}</span>
                  </div>
                ))}
              </div>
            </div>

            <div className="text-[11px] font-mono text-slate-400 flex flex-wrap justify-between gap-2 pt-2 border-t border-slate-100">
              <span>Verification Log ID: {result.log_id}</span>
              <span>{new Date(result.timestamp).toLocaleString()}</span>
            </div>
          </div>
        </div>
      )}

      {/* Public Signing Key Metadata */}
      {publicKeyInfo && (
        <div className="bg-slate-50 rounded-xl border border-slate-200 p-4 text-xs text-slate-600 space-y-1.5">
          <div className="flex items-center gap-1.5 font-semibold text-[#0C1728]">
            <Key className="w-3.5 h-3.5 text-[#B99A62]" />
            Active Signing Public Key ({publicKeyInfo.algorithm} • {publicKeyInfo.key_id})
          </div>
          <div className="font-mono text-[11px] break-all text-slate-500">
            {publicKeyInfo.public_key_hex}
          </div>
        </div>
      )}

      <QRScannerModal
        isOpen={scannerOpen}
        onClose={() => setScannerOpen(false)}
        onScanResult={(scan) => {
          setScannerOpen(false);
          if (scan.qr_payload) {
            setCredentialInput(scan.qr_payload);
            runVerification({ qr_payload: scan.qr_payload });
          } else if (scan.pass_code) {
            setCredentialInput(scan.pass_code);
            runVerification({ pass_code: scan.pass_code });
          }
        }}
      />
    </div>
  );
};

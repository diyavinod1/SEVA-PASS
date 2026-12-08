import React from 'react';
import { ShieldCheck, Download, Ban, Clock, CheckCircle2, Car } from 'lucide-react';
import type { LongTermCredential } from '../types';

interface LongTermCredentialCardProps {
  credential: LongTermCredential;
}

export const LongTermCredentialCard: React.FC<LongTermCredentialCardProps> = ({ credential }) => {
  const isExpired =
    !credential.is_non_expiring && new Date(credential.valid_until).getTime() < Date.now();
  const isRevoked = credential.status === 'revoked';
  const effectiveStatus = isRevoked ? 'REVOKED' : isExpired ? 'EXPIRED' : 'ACTIVE';

  const statusBadge = {
    ACTIVE: 'bg-emerald-50 text-emerald-800 border-emerald-200',
    REVOKED: 'bg-rose-50 text-rose-800 border-rose-200',
    EXPIRED: 'bg-amber-50 text-amber-800 border-amber-200',
  }[effectiveStatus];

  const handleDownloadQr = () => {
    if (!credential.qr_data_url) return;
    const link = document.createElement('a');
    link.href = credential.qr_data_url;
    link.download = `${credential.credential_code}.png`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  return (
    <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
      <div className="bg-[#0C1728] text-white px-5 py-4 flex items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <ShieldCheck className="w-5 h-5 text-[#B99A62]" />
          <div>
            <div className="text-[11px] uppercase tracking-wider text-slate-300 font-medium">
              Digital Exemption Credential
            </div>
            <div className="font-mono text-sm font-semibold">{credential.credential_code}</div>
          </div>
        </div>
        <span className={`px-2.5 py-1 rounded-full text-xs font-semibold border ${statusBadge}`}>
          {effectiveStatus}
        </span>
      </div>

      <div className="p-5 grid grid-cols-1 md:grid-cols-[1fr_180px] gap-5 items-center">
        <div className="space-y-3 text-sm">
          <div>
            <div className="text-xs text-slate-500">Exemption Category</div>
            <div className="font-semibold text-[#0C1728]">
              {credential.category_name || credential.category_code}
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <div className="text-xs text-slate-500">Valid From</div>
              <div className="font-mono text-xs text-slate-800">
                {new Date(credential.valid_from).toLocaleString()}
              </div>
            </div>
            <div>
              <div className="text-xs text-slate-500">Valid Until</div>
              <div className="font-mono text-xs text-slate-800">
                {credential.is_non_expiring
                  ? 'Non-Expiring (Until Revoked)'
                  : new Date(credential.valid_until).toLocaleString()}
              </div>
            </div>
          </div>

          {credential.vehicle_registration_number && (
            <div className="flex items-center gap-2 text-xs text-slate-700 bg-slate-50 px-3 py-2 rounded-lg border border-slate-200">
              <Car className="w-4 h-4 text-slate-500" />
              <span>
                Bound Vehicle: <strong className="font-mono">{credential.vehicle_registration_number}</strong>
              </span>
            </div>
          )}

          {credential.rule_reference && (
            <div>
              <div className="text-xs text-slate-500">Rule / Legal Reference</div>
              <div className="text-xs text-slate-700">{credential.rule_reference}</div>
            </div>
          )}

          {credential.conditions && (
            <div className="text-xs text-slate-600 bg-slate-50 p-2.5 rounded-lg border border-slate-200">
              <strong>Conditions:</strong> {credential.conditions}
            </div>
          )}

          {isRevoked && credential.revocation_reason && (
            <div className="flex items-start gap-2 text-xs text-rose-800 bg-rose-50 p-3 rounded-lg border border-rose-200">
              <Ban className="w-4 h-4 shrink-0 mt-0.5" />
              <div>
                <strong>Revoked:</strong> {credential.revocation_reason}
              </div>
            </div>
          )}

          {!isRevoked && !isExpired && (
            <div className="flex items-center gap-1.5 text-xs text-emerald-700">
              <CheckCircle2 className="w-4 h-4" />
              <span>Signed with Ed25519 ({credential.key_id})</span>
            </div>
          )}
          {!isRevoked && isExpired && (
            <div className="flex items-center gap-1.5 text-xs text-amber-700">
              <Clock className="w-4 h-4" />
              <span>Validity period has ended.</span>
            </div>
          )}
        </div>

        <div className="flex flex-col items-center gap-2.5">
          {credential.qr_data_url ? (
            <div className="p-2.5 bg-white border border-slate-200 rounded-xl shadow-xs">
              <img
                src={credential.qr_data_url}
                alt={`QR code for ${credential.credential_code}`}
                className="w-36 h-36 object-contain"
              />
            </div>
          ) : (
            <div className="w-36 h-36 bg-slate-100 rounded-xl flex items-center justify-center text-xs text-slate-500">
              QR Unavailable
            </div>
          )}
          {credential.qr_data_url && (
            <button
              type="button"
              onClick={handleDownloadQr}
              className="w-full inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 text-xs font-semibold text-[#0C1728] hover:bg-slate-50 transition-colors"
            >
              <Download className="w-3.5 h-3.5" />
              Download QR
            </button>
          )}
        </div>
      </div>
    </div>
  );
};

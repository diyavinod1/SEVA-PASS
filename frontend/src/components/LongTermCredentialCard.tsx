import React from 'react';
import { ShieldCheck, Calendar, Lock, Printer, AlertCircle, CheckCircle2, Clock } from 'lucide-react';
import { LongTermCredential } from '../types';

interface LongTermCredentialCardProps {
  credential: LongTermCredential;
}

export const LongTermCredentialCard: React.FC<LongTermCredentialCardProps> = ({ credential }) => {
  const isRevoked = credential.status === 'revoked';
  const isExpired = credential.status === 'expired' || new Date(credential.valid_until) < new Date();
  const isActive = credential.status === 'active' && !isExpired;

  const formatDate = (iso: string) => {
    try {
      return new Date(iso).toLocaleDateString('en-GB', {
        day: '2-digit',
        month: 'short',
        year: 'numeric'
      });
    } catch {
      return iso;
    }
  };

  return (
    <div className="bg-white rounded-2xl border border-[#CBD5E1] shadow-card overflow-hidden pass-print-card">
      <div
        className={`px-5 py-3 flex items-center justify-between text-white ${
          isRevoked ? 'bg-[#C44747]' : isExpired ? 'bg-[#D97706]' : 'bg-[#14243A]'
        }`}
      >
        <div className="flex items-center gap-2">
          <ShieldCheck className="w-4 h-4 text-[#B99A62]" />
          <span className="text-xs font-bold tracking-wider uppercase">
            Long-Term Exemption Credential
          </span>
        </div>
        <span
          className={`inline-flex items-center gap-1 text-[10px] font-bold uppercase px-2.5 py-0.5 rounded-full ${
            isActive
              ? 'bg-emerald-500/20 text-emerald-200 border border-emerald-400/30'
              : 'bg-white/15 text-white'
          }`}
        >
          {isActive ? <CheckCircle2 className="w-3 h-3" /> : isRevoked ? <AlertCircle className="w-3 h-3" /> : <Clock className="w-3 h-3" />}
          <span>{isRevoked ? 'REVOKED' : isExpired ? 'EXPIRED' : 'ACTIVE'}</span>
        </span>
      </div>

      <div className="p-5 grid grid-cols-1 md:grid-cols-12 gap-5 items-center">
        <div className="md:col-span-8 space-y-3 text-xs">
          <div>
            <span className="text-[10px] uppercase font-semibold text-[#64748B] block">
              Credential ID
            </span>
            <span className="font-mono font-bold text-base text-[#14243A]">
              {credential.credential_code}
            </span>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <span className="text-[10px] uppercase font-semibold text-[#64748B] block">
                Approved Category
              </span>
              <span className="font-semibold text-[#14243A]">{credential.category_name}</span>
              <span className="text-[10px] font-mono text-[#64748B] block">{credential.category_code}</span>
            </div>
            <div>
              <span className="text-[10px] uppercase font-semibold text-[#64748B] block">
                Issuing Authority
              </span>
              <span className="font-semibold text-[#14243A]">{credential.issuing_authority_name}</span>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3 p-3 rounded-xl bg-[#F7F7F3] border border-[#E2E8F0]">
            <div>
              <span className="text-[10px] uppercase font-semibold text-[#64748B] flex items-center gap-1">
                <Calendar className="w-3 h-3 text-[#B99A62]" />
                Valid From
              </span>
              <span className="font-semibold text-[#14243A]">{formatDate(credential.valid_from)}</span>
            </div>
            <div>
              <span className="text-[10px] uppercase font-semibold text-[#64748B] flex items-center gap-1">
                <Calendar className="w-3 h-3 text-[#B99A62]" />
                Valid Until
              </span>
              <span className="font-semibold text-[#14243A]">{formatDate(credential.valid_until)}</span>
            </div>
          </div>

          <div className="text-[11px] text-[#64748B]">
            <span className="font-semibold text-[#14243A]">Rule Reference: </span>
            {credential.rule_reference}
          </div>

          {isRevoked && credential.revocation_reason && (
            <div className="p-2.5 rounded-lg bg-red-50 border border-red-200 text-red-800 text-[11px]">
              <strong>Revocation Reason:</strong> {credential.revocation_reason}
            </div>
          )}

          <div className="flex items-center justify-between pt-1 no-print">
            <span className="inline-flex items-center gap-1 text-[10px] text-[#64748B]">
              <Lock className="w-3 h-3 text-[#B99A62]" />
              <span>Signed: {credential.signature_algorithm} ({credential.key_id})</span>
            </span>
            <button
              type="button"
              onClick={() => window.print()}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-[#CBD5E1] text-xs font-semibold text-[#14243A] hover:bg-[#F7F7F3]"
            >
              <Printer className="w-3.5 h-3.5" />
              <span>Print Credential</span>
            </button>
          </div>
        </div>

        <div className="md:col-span-4 flex flex-col items-center justify-center p-3 rounded-xl bg-[#F7F7F3] border border-[#E2E8F0]">
          {credential.qr_data_url ? (
            <img
              src={credential.qr_data_url}
              alt={`QR for ${credential.credential_code}`}
              className="w-40 h-40 object-contain rounded-lg bg-white p-1 border border-[#E2E8F0]"
            />
          ) : (
            <div className="w-40 h-40 flex items-center justify-center text-xs text-[#64748B]">
              QR Unavailable
            </div>
          )}
          <span className="text-[10px] font-mono text-[#64748B] mt-2 text-center">
            Opaque Verification Token
          </span>
        </div>
      </div>
    </div>
  );
};

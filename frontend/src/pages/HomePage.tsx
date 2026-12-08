import React from 'react';
import { ShieldCheck, FileCheck2, QrCode, Lock, ArrowRight, CheckCircle2, Info } from 'lucide-react';
import type { RoutePath } from '../components/Navbar';
import type { UserProfile } from '../types';

interface HomePageProps {
  user: UserProfile | null;
  onNavigate: (route: RoutePath) => void;
}

export const HomePage: React.FC<HomePageProps> = ({ user, onNavigate }) => {
  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-10 space-y-12">
      {/* Prototype Governance Notice */}
      <div className="bg-amber-50 border border-amber-200 rounded-xl px-4 py-3 flex items-start gap-3 text-xs text-amber-900">
        <Info className="w-4 h-4 text-amber-700 shrink-0 mt-0.5" />
        <div>
          <strong>Independent Prototype:</strong> SEVA PASS explores digital exemption workflows,
          document verification, and Ed25519 credential signing. Eligibility is determined by
          applicable rules and competent authority review — the software itself does not grant legal
          exemption or claim official government/NHAI/FASTag integration.
        </div>
      </div>

      {/* Hero Section */}
      <section className="bg-[#0C1728] text-white rounded-2xl p-8 sm:p-12 shadow-sm border border-slate-800">
        <div className="max-w-3xl space-y-5">
          <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-white/10 text-[#B99A62] text-xs font-semibold tracking-wide uppercase">
            <ShieldCheck className="w-3.5 h-3.5" />
            Secure Electronic Verification &amp; Authorisation Platform
          </div>
          <h1 className="text-3xl sm:text-4xl font-bold tracking-tight leading-tight">
            Verifiable Digital Exemption Credentials with Auditable Administrative Review
          </h1>
          <p className="text-slate-300 text-base leading-relaxed">
            SEVA PASS enables eligible applicants to submit structured applications and supporting
            documents, undergo authority-verified administrative review, receive Ed25519-signed QR
            credentials, and allow independent public verification without exposing private records.
          </p>
          <div className="flex flex-wrap items-center gap-3 pt-2">
            {user ? (
              <button
                type="button"
                onClick={() => onNavigate(user.role === 'CENTRAL_ADMIN' ? 'admin-portal' : 'user-portal')}
                className="inline-flex items-center gap-2 px-5 py-3 rounded-xl bg-[#B99A62] text-[#0C1728] font-semibold text-sm hover:bg-[#a88952] transition-colors"
              >
                Open {user.role === 'CENTRAL_ADMIN' ? 'Central Admin Console' : 'Applicant Portal'}
                <ArrowRight className="w-4 h-4" />
              </button>
            ) : (
              <>
                <button
                  type="button"
                  onClick={() => onNavigate('register')}
                  className="inline-flex items-center gap-2 px-5 py-3 rounded-xl bg-[#B99A62] text-[#0C1728] font-semibold text-sm hover:bg-[#a88952] transition-colors"
                >
                  Apply for Exemption
                  <ArrowRight className="w-4 h-4" />
                </button>
                <button
                  type="button"
                  onClick={() => onNavigate('login')}
                  className="inline-flex items-center gap-2 px-5 py-3 rounded-xl bg-white/10 text-white font-semibold text-sm hover:bg-white/15 transition-colors"
                >
                  Sign In
                </button>
              </>
            )}
            <button
              type="button"
              onClick={() => onNavigate('verify')}
              className="inline-flex items-center gap-2 px-5 py-3 rounded-xl border border-slate-600 text-slate-100 font-semibold text-sm hover:bg-white/5 transition-colors"
            >
              <QrCode className="w-4 h-4" />
              Verify a Credential
            </button>
          </div>
        </div>
      </section>

      {/* Core Capabilities */}
      <section className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <div className="bg-white rounded-xl border border-slate-200 p-6 space-y-3">
          <div className="w-10 h-10 rounded-lg bg-slate-100 text-[#0C1728] flex items-center justify-center">
            <FileCheck2 className="w-5 h-5" />
          </div>
          <h2 className="text-lg font-bold text-[#0C1728]">Configurable Rule Categories</h2>
          <p className="text-sm text-slate-600 leading-relaxed">
            Central Administrators verify legal references and configure dynamic application fields and
            evidence requirements before any category is activated. Manual assessment is enforced for
            unlisted cases.
          </p>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-6 space-y-3">
          <div className="w-10 h-10 rounded-lg bg-slate-100 text-[#0C1728] flex items-center justify-center">
            <Lock className="w-5 h-5" />
          </div>
          <h2 className="text-lg font-bold text-[#0C1728]">Private Evidence &amp; Integrity</h2>
          <p className="text-sm text-slate-600 leading-relaxed">
            Supporting documents are stored privately with SHA-256 duplicate detection, replacement
            history, and authenticated streaming — never exposed in public verification responses.
          </p>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-6 space-y-3">
          <div className="w-10 h-10 rounded-lg bg-slate-100 text-[#0C1728] flex items-center justify-center">
            <QrCode className="w-5 h-5" />
          </div>
          <h2 className="text-lg font-bold text-[#0C1728]">Ed25519 Public Verification</h2>
          <p className="text-sm text-slate-600 leading-relaxed">
            Approved credentials carry an RFC 8032 Ed25519 signature and can be verified instantly via
            QR scan or credential code for validity window, revocation, and cryptographic integrity.
          </p>
        </div>
      </section>

      {/* Workflow Overview */}
      <section className="bg-white rounded-xl border border-slate-200 p-6 sm:p-8">
        <h2 className="text-lg font-bold text-[#0C1728] mb-5">End-to-End Platform Workflow</h2>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {[
            {
              step: '01',
              title: 'Register & Select Category',
              desc: 'Create an applicant account and choose an authority-verified category or manual assessment.',
            },
            {
              step: '02',
              title: 'Submit Evidence',
              desc: 'Complete category-specific dynamic fields and upload required supporting documents privately.',
            },
            {
              step: '03',
              title: 'Administrative Review',
              desc: 'Central Admin reviews documents, requests clarification if needed, and records an auditable decision.',
            },
            {
              step: '04',
              title: 'Digital Wallet & Verify',
              desc: 'Approved credentials appear in your wallet with downloadable QR codes for public verification.',
            },
          ].map((item) => (
            <div key={item.step} className="p-4 rounded-lg bg-slate-50 border border-slate-200 space-y-2">
              <div className="flex items-center justify-between">
                <span className="font-mono text-xs font-bold text-[#B99A62]">STEP {item.step}</span>
                <CheckCircle2 className="w-4 h-4 text-slate-400" />
              </div>
              <div className="font-semibold text-sm text-[#0C1728]">{item.title}</div>
              <p className="text-xs text-slate-600 leading-relaxed">{item.desc}</p>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
};

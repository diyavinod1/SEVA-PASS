import React, { useState } from 'react';
import { ShieldCheck, KeyRound, AlertCircle, Loader2, ArrowLeft } from 'lucide-react';
import { authApi, setAuthSession } from '../services/api';
import type { UserProfile } from '../types';
import type { RoutePath } from '../components/Navbar';

interface LoginPageProps {
  onLoginSuccess: (user: UserProfile) => void;
  onNavigate: (route: RoutePath) => void;
}

export const LoginPage: React.FC<LoginPageProps> = ({ onLoginSuccess, onNavigate }) => {
  const [usernameOrEmail, setUsernameOrEmail] = useState('');
  const [password, setPassword] = useState('');
  const [mfaChallengeToken, setMfaChallengeToken] = useState<string | null>(null);
  const [mfaCode, setMfaCode] = useState('');
  const [useRecoveryCode, setUseRecoveryCode] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handlePasswordSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res = await authApi.login(usernameOrEmail.trim(), password);
      if (res.mfa_required && res.mfa_challenge_token) {
        setMfaChallengeToken(res.mfa_challenge_token);
        setMfaCode('');
      } else if (res.access_token && res.user) {
        setAuthSession(res.access_token, res.user);
        onLoginSuccess(res.user);
      } else {
        setError('Unexpected authentication response.');
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Sign in failed.');
    } finally {
      setLoading(false);
    }
  };

  const handleMfaSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!mfaChallengeToken) return;
    setError(null);
    setLoading(true);
    try {
      const res = await authApi.verifyMfaLogin(mfaChallengeToken, mfaCode.trim(), useRecoveryCode);
      if (res.access_token && res.user) {
        setAuthSession(res.access_token, res.user);
        onLoginSuccess(res.user);
      } else {
        setError('MFA verification failed.');
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Invalid verification code.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="max-w-md mx-auto px-4 py-12">
      <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-7 space-y-6">
        <div className="space-y-2 text-center">
          <div className="w-12 h-12 rounded-xl bg-[#0C1728] text-[#B99A62] flex items-center justify-center mx-auto">
            {mfaChallengeToken ? <KeyRound className="w-6 h-6" /> : <ShieldCheck className="w-6 h-6" />}
          </div>
          <h1 className="text-xl font-bold text-[#0C1728]">
            {mfaChallengeToken ? 'Two-Factor Authentication' : 'Sign In to SEVA PASS'}
          </h1>
          <p className="text-xs text-slate-500">
            {mfaChallengeToken
              ? 'Enter your authenticator 6-digit code or a single-use recovery code.'
              : 'Access your Applicant Portal or Central Administration Console.'}
          </p>
        </div>

        {error && (
          <div className="bg-rose-50 border border-rose-200 text-rose-800 rounded-xl px-4 py-3 text-xs flex items-start gap-2">
            <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
            <span>{error}</span>
          </div>
        )}

        {!mfaChallengeToken ? (
          <form onSubmit={handlePasswordSubmit} className="space-y-4">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                Username or Email
              </label>
              <input
                type="text"
                required
                value={usernameOrEmail}
                onChange={(e) => setUsernameOrEmail(e.target.value)}
                placeholder="Enter username or email"
                className="w-full px-3.5 py-2.5 rounded-lg border border-slate-300 text-sm focus:outline-none focus:ring-2 focus:ring-[#0C1728]"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                Password
              </label>
              <input
                type="password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="Enter password"
                className="w-full px-3.5 py-2.5 rounded-lg border border-slate-300 text-sm focus:outline-none focus:ring-2 focus:ring-[#0C1728]"
              />
            </div>

            <button
              type="submit"
              disabled={loading}
              className="w-full py-2.5 rounded-lg bg-[#0C1728] text-white font-semibold text-sm hover:bg-slate-800 disabled:opacity-60 inline-flex items-center justify-center gap-2 transition-colors"
            >
              {loading && <Loader2 className="w-4 h-4 animate-spin" />}
              Sign In
            </button>
          </form>
        ) : (
          <form onSubmit={handleMfaSubmit} className="space-y-4">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1.5">
                {useRecoveryCode ? 'Single-Use Recovery Code' : '6-Digit Authenticator Code'}
              </label>
              <input
                type="text"
                required
                value={mfaCode}
                onChange={(e) => setMfaCode(e.target.value)}
                placeholder={useRecoveryCode ? 'XXXX-XXXX' : '000000'}
                className="w-full px-3.5 py-2.5 rounded-lg border border-slate-300 font-mono text-sm tracking-widest focus:outline-none focus:ring-2 focus:ring-[#0C1728]"
              />
            </div>

            <div className="flex items-center justify-between text-xs">
              <button
                type="button"
                onClick={() => {
                  setUseRecoveryCode(!useRecoveryCode);
                  setMfaCode('');
                  setError(null);
                }}
                className="text-[#0C1728] font-semibold hover:underline"
              >
                {useRecoveryCode ? 'Use authenticator code instead' : 'Use a recovery code'}
              </button>
              <button
                type="button"
                onClick={() => {
                  setMfaChallengeToken(null);
                  setMfaCode('');
                  setError(null);
                }}
                className="text-slate-500 hover:text-slate-800 inline-flex items-center gap-1"
              >
                <ArrowLeft className="w-3.5 h-3.5" />
                Back
              </button>
            </div>

            <button
              type="submit"
              disabled={loading}
              className="w-full py-2.5 rounded-lg bg-[#0C1728] text-white font-semibold text-sm hover:bg-slate-800 disabled:opacity-60 inline-flex items-center justify-center gap-2 transition-colors"
            >
              {loading && <Loader2 className="w-4 h-4 animate-spin" />}
              Verify &amp; Continue
            </button>
          </form>
        )}

        <div className="pt-3 border-t border-slate-100 text-center text-xs text-slate-600">
          Need an applicant account?{' '}
          <button
            type="button"
            onClick={() => onNavigate('register')}
            className="font-semibold text-[#0C1728] hover:underline"
          >
            Register here
          </button>
        </div>
      </div>
    </div>
  );
};

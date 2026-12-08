import React from 'react';
import { ShieldCheck, LogOut, UserCheck, LayoutDashboard, QrCode, LogIn, UserPlus } from 'lucide-react';
import type { UserProfile } from '../types';

export type RoutePath =
  | 'home'
  | 'login'
  | 'register'
  | 'verify'
  | 'user-portal'
  | 'admin-portal';

interface NavbarProps {
  currentRoute: RoutePath;
  onNavigate: (route: RoutePath) => void;
  user: UserProfile | null;
  onLogout: () => void;
}

export const Navbar: React.FC<NavbarProps> = ({
  currentRoute,
  onNavigate,
  user,
  onLogout,
}) => {
  const linkClass = (active: boolean) =>
    `inline-flex items-center gap-1.5 px-3 py-2 rounded-lg text-sm font-medium transition-colors ${
      active
        ? 'bg-[#0C1728] text-white'
        : 'text-slate-700 hover:bg-slate-100 hover:text-[#0C1728]'
    }`;

  return (
    <header className="sticky top-0 z-40 bg-white/95 backdrop-blur border-b border-slate-200">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="flex flex-wrap items-center justify-between gap-3 py-3">
          <button
            type="button"
            onClick={() => onNavigate('home')}
            className="flex items-center gap-3 text-left group"
          >
            <div className="w-10 h-10 rounded-xl bg-[#0C1728] text-[#B99A62] flex items-center justify-center shadow-sm">
              <ShieldCheck className="w-6 h-6" />
            </div>
            <div>
              <div className="text-base font-bold tracking-tight text-[#0C1728]">
                SEVA PASS
              </div>
              <div className="text-[11px] font-medium text-slate-500 tracking-wide uppercase">
                Verification &amp; Authorisation Platform
              </div>
            </div>
          </button>

          <nav className="flex flex-wrap items-center gap-2" aria-label="Main navigation">
            <button
              type="button"
              onClick={() => onNavigate('verify')}
              className={linkClass(currentRoute === 'verify')}
            >
              <QrCode className="w-4 h-4" />
              Verify Credential
            </button>

            {user?.role === 'USER' && (
              <button
                type="button"
                onClick={() => onNavigate('user-portal')}
                className={linkClass(currentRoute === 'user-portal')}
              >
                <UserCheck className="w-4 h-4" />
                Applicant Portal
              </button>
            )}

            {user?.role === 'CENTRAL_ADMIN' && (
              <button
                type="button"
                onClick={() => onNavigate('admin-portal')}
                className={linkClass(currentRoute === 'admin-portal')}
              >
                <LayoutDashboard className="w-4 h-4" />
                Central Admin
              </button>
            )}

            {!user ? (
              <>
                <button
                  type="button"
                  onClick={() => onNavigate('login')}
                  className={linkClass(currentRoute === 'login')}
                >
                  <LogIn className="w-4 h-4" />
                  Sign In
                </button>
                <button
                  type="button"
                  onClick={() => onNavigate('register')}
                  className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-sm font-semibold bg-[#B99A62] text-[#0C1728] hover:bg-[#a88952] transition-colors"
                >
                  <UserPlus className="w-4 h-4" />
                  Register
                </button>
              </>
            ) : (
              <div className="flex items-center gap-2 pl-2 border-l border-slate-200">
                <div className="hidden sm:block text-right">
                  <div className="text-xs font-semibold text-[#0C1728]">{user.full_name}</div>
                  <div className="text-[11px] font-mono text-slate-500">
                    {user.role === 'CENTRAL_ADMIN' ? 'CENTRAL ADMIN' : 'APPLICANT'}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={onLogout}
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg text-sm font-medium text-rose-700 hover:bg-rose-50 transition-colors"
                >
                  <LogOut className="w-4 h-4" />
                  Sign Out
                </button>
              </div>
            )}
          </nav>
        </div>
      </div>
    </header>
  );
};

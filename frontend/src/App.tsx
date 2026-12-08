import { Suspense, lazy, useState, useEffect } from 'react';
import { Loader2 } from 'lucide-react';
import { Navbar, RoutePath } from './components/Navbar';
import { Footer } from './components/Footer';
import { ErrorBoundary } from './components/ErrorBoundary';
import { HomePage } from './pages/HomePage';
import { LoginPage } from './pages/LoginPage';
import { RegisterPage } from './pages/RegisterPage';
import {
  authApi,
  clearAuthSession,
  getStoredToken,
  getStoredUser,
  setAuthSession,
} from './services/api';
import type { UserProfile } from './types';

const PublicVerificationPage = lazy(() =>
  import('./pages/PublicVerificationPage').then((m) => ({ default: m.PublicVerificationPage }))
);
const UserPortal = lazy(() =>
  import('./pages/user/UserPortal').then((m) => ({ default: m.UserPortal }))
);
const CentralAdminPortal = lazy(() =>
  import('./pages/admin/CentralAdminPortal').then((m) => ({ default: m.CentralAdminPortal }))
);

function PageLoader() {
  return (
    <div className="py-16 flex items-center justify-center gap-2 text-sm text-slate-500">
      <Loader2 className="w-5 h-5 animate-spin" />
      <span>Loading module...</span>
    </div>
  );
}

function AppContent() {
  const [route, setRoute] = useState<RoutePath>('home');
  const [user, setUser] = useState<UserProfile | null>(() => getStoredUser());

  useEffect(() => {
    const token = getStoredToken();
    if (!token) return;
    authApi
      .me()
      .then((profile) => {
        setUser(profile);
        setAuthSession(token, profile);
      })
      .catch(() => {
        clearAuthSession();
        setUser(null);
      });
  }, []);

  const handleAuthSuccess = (loggedUser: UserProfile) => {
    setUser(loggedUser);
    if (loggedUser.role === 'CENTRAL_ADMIN') {
      setRoute('admin-portal');
    } else {
      setRoute('user-portal');
    }
  };

  const handleLogout = () => {
    clearAuthSession();
    setUser(null);
    setRoute('home');
  };

  const renderPage = () => {
    switch (route) {
      case 'home':
        return <HomePage user={user} onNavigate={setRoute} />;
      case 'login':
        return <LoginPage onLoginSuccess={handleAuthSuccess} onNavigate={setRoute} />;
      case 'register':
        return <RegisterPage onRegisterSuccess={handleAuthSuccess} onNavigate={setRoute} />;
      case 'verify':
        return <PublicVerificationPage />;
      case 'user-portal':
        return user?.role === 'USER' ? (
          <UserPortal
            user={user}
            onUserUpdated={(updated) => {
              const token = getStoredToken();
              if (token) setAuthSession(token, updated);
              setUser(updated);
            }}
          />
        ) : (
          <LoginPage onLoginSuccess={handleAuthSuccess} onNavigate={setRoute} />
        );
      case 'admin-portal':
        return user?.role === 'CENTRAL_ADMIN' ? (
          <CentralAdminPortal />
        ) : (
          <LoginPage onLoginSuccess={handleAuthSuccess} onNavigate={setRoute} />
        );
      default:
        return <HomePage user={user} onNavigate={setRoute} />;
    }
  };

  return (
    <div className="min-h-screen flex flex-col bg-[#F7F7F3] text-[#14243A]">
      <Navbar currentRoute={route} onNavigate={setRoute} user={user} onLogout={handleLogout} />
      <main className="flex-1">
        <Suspense fallback={<PageLoader />}>{renderPage()}</Suspense>
      </main>
      <Footer />
    </div>
  );
}

export function App() {
  return (
    <ErrorBoundary>
      <AppContent />
    </ErrorBoundary>
  );
}

export default App;

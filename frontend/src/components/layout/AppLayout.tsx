import { useState } from 'react';
import { Outlet } from 'react-router-dom';
import { AuthModal } from '../auth/AuthModal';
import { Toast } from '../common/Toast';
import { Header } from './Header';
import { MobileNav } from './MobileNav';
import { Sidebar } from './Sidebar';

export function AppLayout() {
  const [tabletMenuOpen, setTabletMenuOpen] = useState(false);

  return (
    <div className="min-h-screen bg-cream text-charcoal">
      {/* Desktop fixed left forest-green sidebar */}
      <div className="fixed inset-y-0 left-0 z-40 hidden lg:block">
        <Sidebar />
      </div>

      {/* Tablet collapsible sidebar drawer */}
      {tabletMenuOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden">
          <button
            type="button"
            aria-label="Close navigation overlay"
            className="fixed inset-0 bg-charcoal/40 backdrop-blur-[2px]"
            onClick={() => setTabletMenuOpen(false)}
          />
          <div className="relative z-10 h-full shadow-2xl">
            <Sidebar showClose onNavigate={() => setTabletMenuOpen(false)} />
          </div>
        </div>
      )}

      {/* Main area */}
      <div className="flex min-h-screen flex-col lg:pl-[265px]">
        <Header onOpenMenu={() => setTabletMenuOpen(true)} />
        <main className="mx-auto w-full max-w-[1320px] flex-1 px-4 pb-24 pt-6 sm:px-6 md:pb-12 lg:px-10 lg:pt-8">
          <Outlet />
        </main>
      </div>

      <MobileNav />
      <AuthModal />
      <Toast />
    </div>
  );
}

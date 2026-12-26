import {
  ClipboardList,
  Compass,
  Home,
  ShoppingBag,
  Sparkles,
  User,
  UtensilsCrossed,
  X,
} from 'lucide-react';
import { NavLink, useNavigate } from 'react-router-dom';
import { useAppState } from '../../context/AppContext';
import { BrandLogo } from '../common/BrandLogo';

interface SidebarProps {
  onNavigate?: () => void;
  showClose?: boolean;
}

const NAV_ITEMS = [
  { label: 'Home', to: '/', icon: Home, end: true },
  { label: 'Explore', to: '/explore', icon: Compass },
  { label: 'Restaurants', to: '/restaurants', icon: UtensilsCrossed },
  { label: 'Genie AI', to: '/genie', icon: Sparkles },
  { label: 'My Orders', to: '/orders', icon: ClipboardList },
  { label: 'Cart', to: '/cart', icon: ShoppingBag, showBadge: true },
  { label: 'Profile', to: '/profile', icon: User },
];

export function Sidebar({ onNavigate, showClose = false }: SidebarProps) {
  const { cartCount } = useAppState();
  const navigate = useNavigate();

  return (
    <aside className="flex h-full w-[265px] flex-col bg-forest px-4 pb-5 pt-6 text-cream">
      <div className="flex items-start justify-between px-2">
        <BrandLogo onClick={onNavigate} />
        {showClose && (
          <button
            type="button"
            onClick={onNavigate}
            className="rounded-lg p-1.5 text-white/70 transition hover:bg-white/10 hover:text-white"
            aria-label="Close navigation"
          >
            <X className="h-5 w-5" />
          </button>
        )}
      </div>

      <div className="mt-9 flex-1 overflow-y-auto no-scrollbar">
        <p className="mb-3 px-3 text-[11px] font-semibold uppercase tracking-[0.14em] text-white/45">
          Discover
        </p>
        <nav className="space-y-1" aria-label="Primary navigation">
          {NAV_ITEMS.map(({ label, to, icon: Icon, end, showBadge }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              onClick={onNavigate}
              className={({ isActive }) =>
                `group relative flex items-center justify-between rounded-2xl px-3.5 py-2.5 text-[14px] font-medium transition-all duration-150 ${
                  isActive
                    ? 'bg-forest-light text-white shadow-sm'
                    : 'text-white/75 hover:bg-white/[0.06] hover:text-white'
                }`
              }
            >
              {({ isActive }) => (
                <>
                  {isActive && (
                    <span
                      aria-hidden="true"
                      className="absolute left-0 top-1/2 h-6 w-1 -translate-y-1/2 rounded-r-full bg-orange-brand"
                    />
                  )}
                  <span className="flex items-center gap-3">
                    <Icon
                      className={`h-[18px] w-[18px] transition ${
                        isActive ? 'text-orange-brand' : 'text-white/65 group-hover:text-white'
                      }`}
                    />
                    <span className={isActive ? 'font-semibold' : ''}>{label}</span>
                  </span>
                  {showBadge && cartCount > 0 && (
                    <span className="inline-flex h-5 min-w-[20px] items-center justify-center rounded-full bg-orange-brand px-1.5 text-[11px] font-bold text-white">
                      {cartCount}
                    </span>
                  )}
                </>
              )}
            </NavLink>
          ))}
        </nav>
      </div>

      <button
        type="button"
        onClick={() => {
          navigate('/genie');
          onNavigate?.();
        }}
        className="mt-5 w-full rounded-2xl border border-white/10 bg-forest-deep/80 p-4 text-left transition hover:border-gold/40 hover:bg-forest-light/70"
      >
        <div className="mb-3 inline-flex h-9 w-9 items-center justify-center rounded-xl bg-orange-brand/20 text-orange-brand">
          <Sparkles className="h-[18px] w-[18px]" />
        </div>
        <p className="font-serif text-[16px] font-semibold text-cream">A little hungry?</p>
        <p className="mt-0.5 text-[12px] leading-snug text-white/60">
          Let Genie find your next favourite.
        </p>
      </button>
    </aside>
  );
}

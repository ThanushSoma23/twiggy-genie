import { ClipboardList, Compass, Home, Sparkles, User } from 'lucide-react';
import { NavLink } from 'react-router-dom';

const MOBILE_ITEMS = [
  { label: 'Home', to: '/', icon: Home, end: true },
  { label: 'Explore', to: '/explore', icon: Compass },
  { label: 'Genie', to: '/genie', icon: Sparkles },
  { label: 'Orders', to: '/orders', icon: ClipboardList },
  { label: 'Profile', to: '/profile', icon: User },
];

export function MobileNav() {
  return (
    <nav
      aria-label="Mobile navigation"
      className="safe-area-bottom fixed inset-x-0 bottom-0 z-40 border-t border-cream-border bg-[#FFFBF5]/95 backdrop-blur-md md:hidden"
    >
      <div className="mx-auto grid max-w-md grid-cols-5 px-2 pt-1.5">
        {MOBILE_ITEMS.map(({ label, to, icon: Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            className={({ isActive }) =>
              `flex flex-col items-center gap-0.5 rounded-xl py-1.5 text-[10px] font-semibold transition ${
                isActive ? 'text-orange-brand' : 'text-charcoal-muted hover:text-charcoal'
              }`
            }
          >
            {({ isActive }) => (
              <>
                <span
                  className={`flex h-7 w-7 items-center justify-center rounded-full transition ${
                    isActive ? 'bg-orange-soft text-orange-brand' : ''
                  }`}
                >
                  <Icon className="h-[18px] w-[18px]" />
                </span>
                <span>{label}</span>
              </>
            )}
          </NavLink>
        ))}
      </div>
    </nav>
  );
}

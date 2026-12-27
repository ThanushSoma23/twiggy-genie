import { ChevronDown, MapPin, Menu, Plus, Search, ShoppingBag } from 'lucide-react';
import { FormEvent, useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAppState } from '../../context/AppContext';
import { BrandLogo } from '../common/BrandLogo';

interface HeaderProps {
  onOpenMenu: () => void;
}

export function Header({ onOpenMenu }: HeaderProps) {
  const {
    isAuthConfigured,
    isAuthenticated,
    isAnonymous,
    openAuthModal,
    location,
    availableLocations,
    setLocation,
    deliveryDestinations,
    activeDestinationId,
    setActiveDestination,
    addDeliveryDestination,
    gpsStatus,
    requestGpsLocation,
    globalSearch,
    setGlobalSearch,
    cartCount,
    profile,
  } = useAppState();
  const [locOpen, setLocOpen] = useState(false);
  const [addingDest, setAddingDest] = useState(false);
  const [newDestLabel, setNewDestLabel] = useState('');
  const [newDestCity, setNewDestCity] = useState('Hyderabad');
  const [newDestAddr, setNewDestAddr] = useState('');
  const inputRef = useRef<HTMLInputElement>(null);
  const locRef = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        inputRef.current?.focus();
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  useEffect(() => {
    const onClickOutside = (e: MouseEvent) => {
      if (locRef.current && !locRef.current.contains(e.target as Node)) {
        setLocOpen(false);
      }
    };
    document.addEventListener('mousedown', onClickOutside);
    return () => document.removeEventListener('mousedown', onClickOutside);
  }, []);

  const handleSearch = (e: FormEvent) => {
    e.preventDefault();
    const q = globalSearch.trim();
    navigate(q ? `/explore?q=${encodeURIComponent(q)}` : '/explore');
  };

  return (
    <header className="sticky top-0 z-30 border-b border-cream-border bg-[#FFFBF5]/95 backdrop-blur-md">
      <div className="mx-auto flex h-[68px] max-w-[1320px] items-center justify-between gap-2 px-3 sm:h-[72px] sm:gap-3 sm:px-6 lg:px-10">
        {/* Left: tablet/mobile menu + logo OR location selector */}
        <div className="flex min-w-0 items-center gap-2 sm:gap-3">
          <button
            type="button"
            onClick={onOpenMenu}
            className="hidden rounded-xl border border-cream-border bg-white p-2 text-charcoal transition hover:bg-cream-deep md:inline-flex lg:hidden"
            aria-label="Open menu"
          >
            <Menu className="h-5 w-5" />
          </button>

          <div className="shrink-0 md:hidden">
            <BrandLogo compact darkText />
          </div>

          <div className="relative min-w-0" ref={locRef}>
            <button
              type="button"
              onClick={() => setLocOpen((o) => !o)}
              className="flex min-w-0 items-center gap-1.5 rounded-2xl px-1 py-1 text-left transition hover:bg-cream-deep/70 sm:gap-2.5 sm:px-1.5"
            >
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-[#F5E6D3] text-orange-brand sm:h-9 sm:w-9">
                <MapPin className="h-3.5 w-3.5 sm:h-4 sm:w-4" />
              </span>
              <span className="min-w-0 leading-tight">
                <span className="hidden text-[10px] font-semibold uppercase tracking-[0.12em] text-charcoal-muted sm:block">
                  Delivering to
                </span>
                <span className="flex items-center gap-0.5 text-[12px] font-semibold text-charcoal sm:gap-1 sm:text-[14px]">
                  <span className="max-w-[96px] truncate sm:max-w-[200px]">{location}</span>
                  <ChevronDown
                    className={`h-3.5 w-3.5 shrink-0 text-orange-brand transition-transform ${
                      locOpen ? 'rotate-180' : ''
                    }`}
                  />
                </span>
              </span>
            </button>

            {locOpen && (
              <div className="absolute left-0 top-full z-40 mt-2 w-72 overflow-hidden rounded-2xl border border-cream-border bg-white py-2 shadow-card-hover">
                <p className="px-4 py-1.5 text-[10px] font-semibold uppercase tracking-[0.12em] text-charcoal-muted">
                  Choose delivery area (10 km)
                </p>
                <button
                  type="button"
                  onClick={() => {
                    requestGpsLocation();
                    setLocOpen(false);
                  }}
                  disabled={gpsStatus === 'denied' || gpsStatus === 'unavailable'}
                  className="flex w-full items-center gap-2.5 border-b border-cream-border/60 px-4 py-2 text-left text-xs font-semibold text-forest transition hover:bg-cream disabled:opacity-50"
                >
                  <MapPin className="h-3.5 w-3.5 shrink-0 text-orange-brand" />
                  {gpsStatus === 'granted'
                    ? 'GPS location active'
                    : gpsStatus === 'denied'
                      ? 'GPS blocked — choose city below'
                      : 'Use my current GPS location'}
                </button>
                {availableLocations.map((loc) => (
                  <button
                    key={loc}
                    type="button"
                    onClick={() => {
                      setLocation(loc);
                      setLocOpen(false);
                    }}
                    className={`flex w-full items-center gap-2.5 px-4 py-2 text-left text-sm transition hover:bg-cream ${
                      loc === location
                        ? 'font-semibold text-orange-brand'
                        : 'text-charcoal-soft'
                    }`}
                  >
                    <MapPin className="h-3.5 w-3.5 shrink-0" />
                    {loc}
                  </button>
                ))}
                {deliveryDestinations.length > 1 && (
                  <div className="mt-1 border-t border-cream-border/70 pt-1">
                    <p className="px-4 py-1 text-[10px] font-semibold uppercase tracking-[0.12em] text-charcoal-muted">
                      Saved destinations
                    </p>
                    {deliveryDestinations.map((dest) => (
                      <button
                        key={dest.id}
                        type="button"
                        onClick={() => {
                          setActiveDestination(dest.id);
                          setLocOpen(false);
                        }}
                        className={`flex w-full items-center justify-between gap-2 px-4 py-1.5 text-left text-xs transition hover:bg-cream ${
                          dest.id === activeDestinationId
                            ? 'font-semibold text-orange-brand'
                            : 'text-charcoal-soft'
                        }`}
                      >
                        <span className="truncate">{dest.label}</span>
                        <span className="shrink-0 text-[11px] text-charcoal-muted">
                          {dest.city}
                        </span>
                      </button>
                    ))}
                  </div>
                )}
                <div className="mt-1 border-t border-cream-border/70 px-3 pt-2 pb-1">
                  {!addingDest ? (
                    <button
                      type="button"
                      onClick={() => setAddingDest(true)}
                      className="flex w-full items-center justify-center gap-1.5 rounded-xl bg-cream px-3 py-1.5 text-xs font-semibold text-charcoal-soft transition hover:bg-cream-deep"
                    >
                      <Plus className="h-3.5 w-3.5" />
                      Add another destination
                    </button>
                  ) : (
                    <div className="space-y-1.5">
                      <input
                        type="text"
                        value={newDestLabel}
                        onChange={(e) => setNewDestLabel(e.target.value)}
                        placeholder="Label (e.g. Friend, Parents)"
                        className="w-full rounded-lg border border-cream-border px-2.5 py-1 text-xs focus:outline-none"
                      />
                      <select
                        aria-label="Destination city"
                        value={newDestCity}
                        onChange={(e) => setNewDestCity(e.target.value)}
                        className="w-full rounded-lg border border-cream-border bg-white px-2.5 py-1 text-xs focus:outline-none"
                      >
                        {availableLocations.map((c) => (
                          <option key={c} value={c}>
                            {c}
                          </option>
                        ))}
                      </select>
                      <input
                        type="text"
                        value={newDestAddr}
                        onChange={(e) => setNewDestAddr(e.target.value)}
                        placeholder="Full delivery address"
                        className="w-full rounded-lg border border-cream-border px-2.5 py-1 text-xs focus:outline-none"
                      />
                      <div className="flex gap-1.5">
                        <button
                          type="button"
                          onClick={() => {
                            addDeliveryDestination({
                              label: newDestLabel || `Friend (${newDestCity})`,
                              city: newDestCity,
                              address: newDestAddr,
                            });
                            setNewDestLabel('');
                            setNewDestAddr('');
                            setAddingDest(false);
                            setLocOpen(false);
                          }}
                          className="flex-1 rounded-lg bg-orange-brand px-2.5 py-1 text-xs font-semibold text-white"
                        >
                          Save
                        </button>
                        <button
                          type="button"
                          onClick={() => setAddingDest(false)}
                          className="rounded-lg border border-cream-border px-2.5 py-1 text-xs text-charcoal-soft"
                        >
                          Cancel
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>

        {/* Middle: Search bar */}
        <form
          onSubmit={handleSearch}
          className="hidden max-w-[460px] flex-1 md:block"
          role="search"
        >
          <div className="relative flex items-center">
            <Search className="pointer-events-none absolute left-4 h-4 w-4 text-charcoal-muted" />
            <input
              ref={inputRef}
              type="search"
              value={globalSearch}
              onChange={(e) => setGlobalSearch(e.target.value)}
              placeholder="Craving something delicious?"
              className="w-full rounded-full border border-cream-border bg-white py-2.5 pl-11 pr-14 text-sm text-charcoal placeholder:text-charcoal-muted shadow-[0_1px_4px_rgba(39,35,31,0.03)] transition focus:border-orange-brand/50 focus:outline-none focus:ring-2 focus:ring-orange-brand/15"
            />
            <span className="pointer-events-none absolute right-3 rounded-lg border border-cream-border bg-cream px-2 py-0.5 text-[10px] font-semibold text-charcoal-muted">
              ⌘K
            </span>
          </div>
        </form>

        {/* Right: Auth pill, Avatar & Cart */}
        <div className="flex shrink-0 items-center gap-1.5 sm:gap-3">
          {isAuthConfigured && (!isAuthenticated || isAnonymous) && (
            <button
              type="button"
              onClick={() => openAuthModal('signin')}
              className="hidden rounded-full border border-cream-border bg-white px-3.5 py-2 text-xs font-semibold text-charcoal-soft shadow-sm transition hover:border-orange-brand/40 hover:text-orange-brand sm:inline-flex"
            >
              Sign in
            </button>
          )}
          <Link
            to="/profile"
            title={profile.fullName}
            className="flex h-9 w-9 items-center justify-center rounded-full bg-gold font-serif text-sm font-bold text-white shadow-sm transition hover:brightness-95 sm:h-10 sm:w-10 sm:text-base"
          >
            {profile.initials}
          </Link>

          <Link
            to="/cart"
            className="inline-flex items-center gap-1.5 rounded-full border border-cream-border bg-white px-2.5 py-2 text-sm font-semibold text-charcoal shadow-sm transition hover:border-orange-brand/40 hover:bg-cream sm:gap-2 sm:px-3.5"
            aria-label="Open cart"
          >
            <ShoppingBag className="h-4 w-4 text-charcoal" />
            <span className="hidden sm:inline">Cart</span>
            {cartCount > 0 && (
              <span className="inline-flex h-5 min-w-[20px] items-center justify-center rounded-full bg-orange-brand px-1.5 text-[11px] font-bold text-white">
                {cartCount}
              </span>
            )}
          </Link>
        </div>
      </div>
    </header>
  );
}

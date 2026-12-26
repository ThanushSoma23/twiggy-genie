import { Check, LogOut, Pencil, ShieldAlert, UserPlus, X } from 'lucide-react';
import { FormEvent, useEffect, useState } from 'react';
import { useAppState } from '../context/AppContext';
import { ALLERGEN_OPTIONS, formatINR } from '../data/mockData';
import { AllergenSeverity, DietType, UserProfile } from '../types';

export function ProfilePage() {
  const {
    isBackendConnected,
    isAuthConfigured,
    isAuthenticated,
    isAnonymous,
    authUser,
    openAuthModal,
    signOut,
    profile,
    isLoadingProfile,
    isSavingProfile,
    safetyDisclaimer,
    updateProfile,
  } = useAppState();
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<UserProfile>(profile);

  useEffect(() => {
    if (!editing) {
      setDraft(profile);
    }
  }, [editing, profile]);

  const startEdit = () => {
    setDraft(profile);
    setEditing(true);
  };

  const toggleAllergen = (allergen: string) => {
    setDraft((prev) => {
      const exists = prev.allergens.find((a) => a.allergen === allergen);
      if (exists) {
        return { ...prev, allergens: prev.allergens.filter((a) => a.allergen !== allergen) };
      }
      return {
        ...prev,
        allergens: [...prev.allergens, { allergen, severity: 'strict' }],
      };
    });
  };

  const setSeverity = (allergen: string, severity: AllergenSeverity) => {
    setDraft((prev) => ({
      ...prev,
      allergens: prev.allergens.map((a) => (a.allergen === allergen ? { ...a, severity } : a)),
    }));
  };

  const handleSave = async (e: FormEvent) => {
    e.preventDefault();
    const ok = await updateProfile(draft);
    if (ok) setEditing(false);
  };

  return (
    <div className="mx-auto max-w-4xl space-y-7 pb-8">
      <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
        <div>
          <p className="mb-1 text-[11px] font-semibold uppercase tracking-[0.14em] text-orange-brand">
            {isAuthConfigured
              ? isAnonymous
                ? 'Guest session'
                : isAuthenticated
                  ? 'Verified account'
                  : 'Sign in required'
              : isBackendConnected
                ? 'Connected account'
                : 'Demo account'}
          </p>
          <h1 className="font-serif text-[34px] font-bold tracking-[-0.02em] text-charcoal sm:text-[42px]">
            Your <span className="italic text-forest">profile</span>
          </h1>
        </div>
        <div className="flex flex-wrap items-center gap-2 self-start sm:self-auto">
          {isAuthConfigured && (!isAuthenticated || isAnonymous) && (
            <button
              type="button"
              onClick={() => openAuthModal(isAnonymous ? 'signup' : 'signin')}
              className="inline-flex items-center gap-2 rounded-full bg-orange-brand px-5 py-2.5 text-sm font-semibold text-white shadow-pill transition hover:bg-orange-hover"
            >
              <UserPlus className="h-4 w-4" />
              {isAnonymous ? 'Save account' : 'Sign in'}
            </button>
          )}
          {isAuthConfigured && isAuthenticated && !isAnonymous && (
            <button
              type="button"
              onClick={() => void signOut()}
              className="inline-flex items-center gap-2 rounded-full border border-cream-border bg-white px-4 py-2.5 text-sm font-semibold text-charcoal-soft transition hover:border-red-200 hover:text-red-600"
            >
              <LogOut className="h-4 w-4" />
              Sign out
            </button>
          )}
          {!editing && (!isAuthConfigured || isAuthenticated) && (
            <button
              type="button"
              onClick={startEdit}
              className="inline-flex items-center gap-2 rounded-full bg-forest px-5 py-2.5 text-sm font-semibold text-cream transition hover:bg-forest-light"
            >
              <Pencil className="h-4 w-4" />
              Edit profile
            </button>
          )}
        </div>
      </div>

      {/* Hero summary card */}
      <section className="flex flex-col items-start gap-5 rounded-[28px] bg-forest p-7 text-cream shadow-hero sm:flex-row sm:items-center">
        <div className="flex h-20 w-20 shrink-0 items-center justify-center rounded-full bg-gold font-serif text-3xl font-bold text-white shadow-md">
          {profile.initials}
        </div>
        <div className="min-w-0 flex-1">
          <h2 className="font-serif text-2xl font-semibold text-white">{profile.fullName}</h2>
          <p className="mt-0.5 text-sm text-white/75">
            {isAuthConfigured && isAnonymous
              ? 'Anonymous guest session — upgrade to keep your data across devices'
              : authUser?.email || profile.email || 'No email set'}
          </p>
          <p className="mt-1 text-xs text-gold-soft">{profile.defaultAddress}</p>
        </div>
      </section>

      {editing ? (
        <form
          onSubmit={handleSave}
          className="space-y-6 rounded-3xl border border-cream-border bg-cream-card p-6 shadow-card sm:p-8"
        >
          <div className="grid gap-5 sm:grid-cols-2">
            <label className="block text-sm">
              <span className="mb-1.5 block font-semibold text-charcoal">Full name</span>
              <input
                type="text"
                required
                value={draft.fullName}
                onChange={(e) => setDraft({ ...draft, fullName: e.target.value })}
                className="w-full rounded-xl border border-cream-border bg-white px-4 py-2.5 text-sm focus:border-orange-brand/50 focus:outline-none"
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1.5 block font-semibold text-charcoal">Email (demo)</span>
              <input
                type="email"
                value={draft.email}
                onChange={(e) => setDraft({ ...draft, email: e.target.value })}
                className="w-full rounded-xl border border-cream-border bg-white px-4 py-2.5 text-sm focus:border-orange-brand/50 focus:outline-none"
              />
            </label>
            <label className="block text-sm sm:col-span-2">
              <span className="mb-1.5 block font-semibold text-charcoal">Delivery address</span>
              <textarea
                rows={2}
                value={draft.defaultAddress}
                onChange={(e) => setDraft({ ...draft, defaultAddress: e.target.value })}
                className="w-full rounded-xl border border-cream-border bg-white px-4 py-2.5 text-sm focus:border-orange-brand/50 focus:outline-none"
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1.5 block font-semibold text-charcoal">Dietary preference</span>
              <select
                value={draft.dietType}
                onChange={(e) => setDraft({ ...draft, dietType: e.target.value as DietType })}
                className="w-full rounded-xl border border-cream-border bg-white px-4 py-2.5 text-sm focus:border-orange-brand/50 focus:outline-none"
              >
                <option value="veg">Vegetarian</option>
                <option value="jain">Jain-friendly</option>
                <option value="egg">Eggetarian</option>
                <option value="nonveg">Non-vegetarian</option>
              </select>
            </label>
            <label className="block text-sm">
              <span className="mb-1.5 block font-semibold text-charcoal">
                Max spice preference ({draft.maxSpiceLevel}/5)
              </span>
              <input
                type="range"
                min={0}
                max={5}
                value={draft.maxSpiceLevel}
                onChange={(e) => setDraft({ ...draft, maxSpiceLevel: Number(e.target.value) })}
                className="mt-2 w-full accent-orange-brand"
              />
            </label>
            <label className="block text-sm">
              <span className="mb-1.5 block font-semibold text-charcoal">
                Default meal budget (INR)
              </span>
              <input
                type="number"
                min={50}
                step={25}
                value={draft.defaultBudget}
                onChange={(e) => setDraft({ ...draft, defaultBudget: Number(e.target.value) })}
                className="w-full rounded-xl border border-cream-border bg-white px-4 py-2.5 text-sm focus:border-orange-brand/50 focus:outline-none"
              />
            </label>
          </div>

          <div>
            <p className="mb-2.5 text-sm font-semibold text-charcoal">
              Allergies &amp; food restrictions
            </p>
            <div className="flex flex-wrap gap-2">
              {ALLERGEN_OPTIONS.map((allergen) => {
                const entry = draft.allergens.find((a) => a.allergen === allergen);
                return (
                  <div
                    key={allergen}
                    className={`inline-flex items-center gap-2 rounded-full border px-3.5 py-1.5 text-xs font-semibold transition ${
                      entry
                        ? 'border-orange-brand bg-orange-soft text-orange-brand'
                        : 'border-cream-border bg-white text-charcoal-soft'
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => toggleAllergen(allergen)}
                      className="capitalize"
                    >
                      {allergen.replace('_', ' ')}
                    </button>
                    {entry && (
                      <select
                        aria-label={`Severity for ${allergen}`}
                        value={entry.severity}
                        onChange={(e) =>
                          setSeverity(allergen, e.target.value as AllergenSeverity)
                        }
                        className="rounded bg-white/80 px-1 py-0.5 text-[10px] font-bold text-charcoal focus:outline-none"
                      >
                        <option value="strict">Strict</option>
                        <option value="avoid">Avoid</option>
                      </select>
                    )}
                  </div>
                );
              })}
            </div>
          </div>

          <div className="flex flex-wrap justify-end gap-3 pt-2">
            <button
              type="button"
              onClick={() => setEditing(false)}
              className="inline-flex items-center gap-1.5 rounded-full border border-cream-border bg-white px-5 py-2.5 text-sm font-semibold text-charcoal-soft hover:bg-cream"
            >
              <X className="h-4 w-4" />
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSavingProfile}
              className="inline-flex items-center gap-1.5 rounded-full bg-orange-brand px-6 py-2.5 text-sm font-semibold text-white shadow-pill hover:bg-orange-hover disabled:opacity-50"
            >
              <Check className="h-4 w-4" />
              {isSavingProfile ? 'Saving...' : 'Save changes'}
            </button>
          </div>
        </form>
      ) : (
        <div className="grid gap-5 md:grid-cols-2">
          <section className="rounded-3xl border border-cream-border bg-cream-card p-6 shadow-card">
            <h3 className="font-serif text-xl font-semibold text-charcoal">Taste preferences</h3>
            <dl className="mt-4 space-y-3 text-sm">
              <div className="flex justify-between">
                <dt className="text-charcoal-muted">Dietary preference</dt>
                <dd className="font-semibold capitalize text-charcoal">{profile.dietType}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-charcoal-muted">Spice comfort</dt>
                <dd className="font-semibold text-charcoal">{profile.maxSpiceLevel} / 5</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-charcoal-muted">Typical meal budget</dt>
                <dd className="font-semibold text-charcoal">{formatINR(profile.defaultBudget)}</dd>
              </div>
              <div className="flex justify-between gap-4">
                <dt className="text-charcoal-muted">Phone (demo)</dt>
                <dd className="font-medium text-charcoal">{profile.phone}</dd>
              </div>
            </dl>
          </section>

          <section className="rounded-3xl border border-cream-border bg-cream-card p-6 shadow-card">
            <h3 className="flex items-center gap-2 font-serif text-xl font-semibold text-charcoal">
              <ShieldAlert className="h-5 w-5 text-orange-brand" />
              Allergies &amp; restrictions
            </h3>
            {profile.allergens.length > 0 ? (
              <div className="mt-4 flex flex-wrap gap-2">
                {profile.allergens.map((item) => (
                  <span
                    key={item.allergen}
                    className="inline-flex items-center gap-1.5 rounded-full border border-orange-brand/30 bg-orange-soft px-3.5 py-1.5 text-xs font-semibold text-orange-brand"
                  >
                    <span className="capitalize">{item.allergen.replace('_', ' ')}</span>
                    <span className="rounded-full bg-white px-2 py-0.5 text-[10px] uppercase text-charcoal-soft">
                      {item.severity}
                    </span>
                  </span>
                ))}
              </div>
            ) : (
              <p className="mt-4 text-sm text-charcoal-muted">No allergies saved.</p>
            )}
            <p className="mt-5 text-[11px] leading-relaxed text-charcoal-muted">
              {isBackendConnected
                ? safetyDisclaimer ||
                  'Preferences are saved to your Twiggy Genie backend profile. Allergen checks are based solely on declared menu metadata and cannot guarantee absence of cross-contamination.'
                : 'Saved preferences persist locally in your browser. Allergen checks are based solely on declared menu metadata and cannot guarantee absence of cross-contamination.'}
            </p>
            {isLoadingProfile && (
              <p className="mt-2 text-[11px] text-charcoal-muted">Syncing profile...</p>
            )}
          </section>
        </div>
      )}
    </div>
  );
}

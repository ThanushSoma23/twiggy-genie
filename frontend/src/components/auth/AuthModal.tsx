import { CheckCircle2, Lock, Mail, User, X } from 'lucide-react';
import { FormEvent, useEffect, useState } from 'react';
import { useAppState } from '../../context/AppContext';

export function AuthModal() {
  const {
    authModalOpen,
    authModalMode,
    openAuthModal,
    closeAuthModal,
    isAnonymous,
    anonymousAuthDisabled,
    signIn,
    signUp,
  } = useAppState();

  const [fullName, setFullName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [confirmMessage, setConfirmMessage] = useState<string | null>(null);

  useEffect(() => {
    if (authModalOpen) {
      setErrorMsg(null);
      setConfirmMessage(null);
    }
  }, [authModalOpen, authModalMode]);

  if (!authModalOpen) return null;

  const isSignUp = authModalMode === 'signup';

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setConfirmMessage(null);
    setSubmitting(true);
    try {
      if (isSignUp) {
        const res = await signUp(email, password, fullName);
        if (res.error) {
          setErrorMsg(res.error);
        } else if (res.needsEmailConfirmation) {
          setConfirmMessage(
            res.upgradedFromGuest
              ? 'Check your email to confirm your address. Your guest cart and preferences remain linked to this session.'
              : 'Account created! Please check your email to confirm your address before signing in.',
          );
        } else {
          setFullName('');
          setEmail('');
          setPassword('');
        }
      } else {
        const res = await signIn(email, password);
        if (res.error) {
          setErrorMsg(res.error);
        } else {
          setFullName('');
          setEmail('');
          setPassword('');
        }
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-charcoal/45 p-4 backdrop-blur-[2px]"
      role="dialog"
      aria-modal="true"
      aria-labelledby="auth-modal-title"
    >
      <div className="relative w-full max-w-md overflow-hidden rounded-[28px] border border-cream-border bg-cream-card shadow-hero">
        <button
          type="button"
          onClick={closeAuthModal}
          aria-label="Close authentication modal"
          className="absolute right-4 top-4 rounded-full p-2 text-charcoal-muted transition hover:bg-cream-deep hover:text-charcoal"
        >
          <X className="h-4 w-4" />
        </button>

        <div className="bg-forest px-7 py-6 text-cream">
          <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-gold">
            {isSignUp && isAnonymous ? 'Save your guest cart' : 'Twiggy Genie Account'}
          </p>
          <h2 id="auth-modal-title" className="mt-1 font-serif text-2xl font-bold text-white">
            {isSignUp ? 'Create your account' : 'Welcome back'}
          </h2>
          <p className="mt-1 text-xs leading-relaxed text-white/75">
            {isSignUp && isAnonymous
              ? 'Upgrade your guest session to keep your cart, dietary preferences, and orders across devices.'
              : 'Sign in with your email and password to sync your cart, dietary rules, and orders securely.'}
          </p>
        </div>

        <form onSubmit={(e) => void handleSubmit(e)} className="space-y-4 p-7">
          {anonymousAuthDisabled && !isSignUp && (
            <p className="rounded-xl border border-gold/40 bg-gold-soft/45 px-3.5 py-2.5 text-xs text-charcoal-soft">
              Guest checkout is currently unavailable because Anonymous Sign-Ins are disabled in
              Supabase Auth. Please sign in or create an account.
            </p>
          )}

          {errorMsg && (
            <div className="rounded-xl border border-red-200 bg-red-50 px-3.5 py-2.5 text-xs text-red-700">
              {errorMsg}
            </div>
          )}

          {confirmMessage && (
            <div className="flex items-start gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-3 text-xs text-emerald-900">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" />
              <span>{confirmMessage}</span>
            </div>
          )}

          {isSignUp && (
            <label className="block text-xs">
              <span className="mb-1.5 block font-semibold text-charcoal">Full name</span>
              <div className="relative">
                <User className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-charcoal-muted" />
                <input
                  type="text"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  placeholder="Your name"
                  className="w-full rounded-xl border border-cream-border bg-white py-2.5 pl-10 pr-4 text-sm text-charcoal placeholder:text-charcoal-muted focus:border-orange-brand/50 focus:outline-none"
                />
              </div>
            </label>
          )}

          <label className="block text-xs">
            <span className="mb-1.5 block font-semibold text-charcoal">Email</span>
            <div className="relative">
              <Mail className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-charcoal-muted" />
              <input
                type="email"
                required
                autoComplete="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@example.com"
                className="w-full rounded-xl border border-cream-border bg-white py-2.5 pl-10 pr-4 text-sm text-charcoal placeholder:text-charcoal-muted focus:border-orange-brand/50 focus:outline-none"
              />
            </div>
          </label>

          <label className="block text-xs">
            <span className="mb-1.5 block font-semibold text-charcoal">Password</span>
            <div className="relative">
              <Lock className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-charcoal-muted" />
              <input
                type="password"
                required
                minLength={6}
                autoComplete={isSignUp ? 'new-password' : 'current-password'}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder={isSignUp ? 'At least 6 characters' : 'Your password'}
                className="w-full rounded-xl border border-cream-border bg-white py-2.5 pl-10 pr-4 text-sm text-charcoal placeholder:text-charcoal-muted focus:border-orange-brand/50 focus:outline-none"
              />
            </div>
          </label>

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-full bg-orange-brand px-6 py-3 text-sm font-semibold text-white shadow-pill transition hover:bg-orange-hover disabled:opacity-50"
          >
            {submitting
              ? isSignUp
                ? 'Creating account...'
                : 'Signing in...'
              : isSignUp
                ? isAnonymous
                  ? 'Save account & keep cart'
                  : 'Create account'
                : 'Sign in'}
          </button>

          <p className="pt-1 text-center text-xs text-charcoal-soft">
            {isSignUp ? 'Already have an account?' : 'New to Twiggy Genie?'}{' '}
            <button
              type="button"
              onClick={() => openAuthModal(isSignUp ? 'signin' : 'signup')}
              className="font-semibold text-orange-brand hover:underline"
            >
              {isSignUp ? 'Sign in' : 'Create account'}
            </button>
          </p>
        </form>
      </div>
    </div>
  );
}

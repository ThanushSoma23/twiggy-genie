import { CheckCircle2, Info, AlertTriangle, X } from 'lucide-react';
import { useAppState } from '../../context/AppContext';

export function Toast() {
  const { toast, dismissToast } = useAppState();
  if (!toast) return null;

  const icon =
    toast.tone === 'warning' ? (
      <AlertTriangle className="h-4 w-4 text-gold" />
    ) : toast.tone === 'info' ? (
      <Info className="h-4 w-4 text-gold" />
    ) : (
      <CheckCircle2 className="h-4 w-4 text-emerald-300" />
    );

  return (
    <div
      role="status"
      aria-live="polite"
      className="fixed bottom-20 left-1/2 z-50 flex -translate-x-1/2 items-center gap-3 rounded-2xl bg-forest px-4 py-3 text-sm font-medium text-cream shadow-hero md:bottom-6 md:left-auto md:right-6 md:translate-x-0"
    >
      {icon}
      <span>{toast.message}</span>
      <button
        type="button"
        onClick={dismissToast}
        className="ml-1 rounded-lg p-0.5 text-white/60 transition hover:bg-white/10 hover:text-white"
        aria-label="Dismiss notification"
      >
        <X className="h-3.5 w-3.5" />
      </button>
    </div>
  );
}

import { VegType } from '../../types';

interface DietBadgeProps {
  vegType: VegType;
  jainFriendly?: boolean;
  compact?: boolean;
}

export function DietBadge({ vegType, jainFriendly = false, compact = false }: DietBadgeProps) {
  const colorMap: Record<VegType, { border: string; dot: string; label: string }> = {
    veg: { border: 'border-emerald-700', dot: 'bg-emerald-700', label: 'Veg' },
    egg: { border: 'border-amber-600', dot: 'bg-amber-600', label: 'Egg' },
    nonveg: { border: 'border-red-700', dot: 'bg-red-700', label: 'Non-Veg' },
  };
  const style = colorMap[vegType];

  return (
    <div className="inline-flex items-center gap-1.5">
      <span
        className={`inline-flex h-4 w-4 items-center justify-center rounded-[4px] border-[1.5px] bg-white ${style.border}`}
        title={style.label}
        aria-label={style.label}
      >
        <span className={`h-2 w-2 rounded-full ${style.dot}`} />
      </span>
      {!compact && <span className="text-[11px] font-medium text-charcoal-soft">{style.label}</span>}
      {jainFriendly && (
        <span className="rounded-full bg-gold-soft px-2 py-0.5 text-[10px] font-semibold uppercase tracking-[0.04em] text-gold-text">
          Jain
        </span>
      )}
    </div>
  );
}

import { Flame } from 'lucide-react';

interface SpiceMeterProps {
  level: number;
  showLabel?: boolean;
}

const LABELS = ['No spice', 'Mild', 'Gentle', 'Medium', 'Spicy', 'Fiery'];

export function SpiceMeter({ level, showLabel = false }: SpiceMeterProps) {
  const clamped = Math.max(0, Math.min(5, Math.round(level)));
  const count = Math.min(3, Math.ceil(clamped / 2) || (clamped > 0 ? 1 : 0));

  return (
    <span
      className="inline-flex items-center gap-0.5 text-[11px] text-charcoal-muted"
      title={`Spice level: ${clamped}/5 (${LABELS[clamped]})`}
    >
      {[1, 2, 3].map((idx) => (
        <Flame
          key={idx}
          className={`h-3 w-3 ${
            idx <= count ? 'fill-orange-brand text-orange-brand' : 'text-cream-border'
          }`}
        />
      ))}
      {showLabel && <span className="ml-1 font-medium">{LABELS[clamped]}</span>}
    </span>
  );
}

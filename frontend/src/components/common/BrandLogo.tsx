import { Link } from 'react-router-dom';

interface BrandLogoProps {
  compact?: boolean;
  darkText?: boolean;
  onClick?: () => void;
}

export function BrandLogo({ compact = false, darkText = false, onClick }: BrandLogoProps) {
  return (
    <Link to="/" onClick={onClick} className="inline-flex items-center gap-3 group focus:outline-none">
      <div className="relative flex h-11 w-11 shrink-0 -rotate-6 items-center justify-center rounded-2xl bg-orange-brand shadow-pill transition-transform duration-200 group-hover:rotate-0">
        <span className="font-serif text-2xl font-bold leading-none text-white select-none">t</span>
        <span
          aria-hidden="true"
          className="absolute right-1.5 top-1.5 text-[10px] leading-none text-white/95"
        >
          ✦
        </span>
      </div>
      {!compact && (
        <div className="leading-tight">
          <div
            className={`font-serif text-[21px] font-bold tracking-[-0.02em] leading-[1.02] ${
              darkText ? 'text-charcoal' : 'text-cream'
            }`}
          >
            Twiggy
            <br />
            Genie
          </div>
          <p
            className={`mt-1 text-[11px] font-medium tracking-[0.01em] ${
              darkText ? 'text-charcoal-muted' : 'text-white/65'
            }`}
          >
            Your cravings, our magic.
          </p>
        </div>
      )}
    </Link>
  );
}

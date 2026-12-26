import { ArrowRight, Heart } from 'lucide-react';
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { HERO_SLIDES } from '../../data/mockData';

export function HeroCarousel() {
  const [active, setActive] = useState(0);
  const slide = HERO_SLIDES[active];

  useEffect(() => {
    const id = window.setInterval(() => {
      setActive((prev) => (prev + 1) % HERO_SLIDES.length);
    }, 6500);
    return () => window.clearInterval(id);
  }, []);

  return (
    <section
      aria-label="Featured culinary editions"
      className="relative overflow-hidden rounded-[28px] bg-forest shadow-hero"
    >
      {/* Right-half editorial photography with smooth forest-green fade */}
      <div className="pointer-events-none absolute inset-y-0 right-0 w-full sm:w-[68%] lg:w-[58%]">
        <img
          key={slide.id}
          src={slide.image}
          alt={`${slide.titleLine1} ${slide.titleHighlight}`}
          className="h-full w-full object-cover object-center transition-opacity duration-500"
        />
        <div className="absolute inset-0 bg-gradient-to-r from-forest via-forest/80 to-forest/15 sm:via-forest/55 sm:to-transparent" />
        <div className="absolute inset-0 bg-gradient-to-t from-forest/70 via-transparent to-transparent sm:hidden" />
      </div>

      {/* Left content column */}
      <div className="relative z-10 flex min-h-[340px] max-w-[540px] flex-col justify-between p-7 sm:min-h-[380px] sm:p-10 lg:p-12">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-[0.16em] text-gold">
            {slide.eyebrow}
          </p>
          <h2 className="mt-4 font-serif text-[36px] font-semibold leading-[1.06] tracking-[-0.02em] text-white sm:text-[46px] lg:text-[52px]">
            {slide.titleLine1}
            <br />
            <span className="italic text-gold">{slide.titleHighlight}</span>
          </h2>
          <p className="mt-4 max-w-[390px] text-[14px] leading-relaxed text-white/80 sm:text-[15px]">
            {slide.description}
          </p>

          <Link
            to={slide.ctaTo}
            className="mt-7 inline-flex items-center gap-2.5 rounded-xl bg-orange-brand px-6 py-3 text-sm font-semibold text-white shadow-pill transition hover:bg-orange-hover active:scale-[0.98]"
          >
            {slide.ctaLabel}
            <ArrowRight className="h-4 w-4" />
          </Link>
        </div>

        {/* Carousel indicators */}
        <div className="mt-8 flex items-center gap-2" role="tablist" aria-label="Hero slides">
          {HERO_SLIDES.map((item, idx) => (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={idx === active}
              aria-label={`Slide ${idx + 1}: ${item.eyebrow}`}
              onClick={() => setActive(idx)}
              className={`h-1.5 rounded-full transition-all duration-300 ${
                idx === active ? 'w-7 bg-orange-brand' : 'w-1.5 bg-white/40 hover:bg-white/70'
              }`}
            />
          ))}
        </div>
      </div>

      {/* Circular decorative badge ("MADE WITH ♥ LOVE") */}
      <div
        aria-hidden="true"
        className="absolute bottom-5 right-5 z-10 hidden h-[86px] w-[86px] flex-col items-center justify-center rounded-full border border-cream-border bg-[#FFF9F0]/95 text-center shadow-lg sm:flex"
      >
        <span className="text-[9px] font-bold uppercase tracking-[0.14em] text-charcoal-soft">
          {slide.badgeTop}
        </span>
        <Heart className="my-1 h-4 w-4 text-orange-brand" />
        <span className="text-[9px] font-bold uppercase tracking-[0.14em] text-charcoal-soft">
          {slide.badgeBottom}
        </span>
      </div>
    </section>
  );
}

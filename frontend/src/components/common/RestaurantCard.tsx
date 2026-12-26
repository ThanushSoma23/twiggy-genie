import { Clock, MapPin, Star } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Restaurant } from '../../types';

interface RestaurantCardProps {
  restaurant: Restaurant;
}

export function RestaurantCard({ restaurant }: RestaurantCardProps) {
  const priceLabel = '₹'.repeat(restaurant.priceBand);
  const mutedPrice = '₹'.repeat(4 - restaurant.priceBand);

  return (
    <Link
      to={`/restaurants/${restaurant.id}`}
      className="group flex flex-col overflow-hidden rounded-2xl border border-cream-border bg-cream-card shadow-card transition-all duration-300 hover:-translate-y-0.5 hover:shadow-card-hover"
    >
      <div className="relative aspect-[16/10] overflow-hidden bg-cream-deep">
        <img
          src={restaurant.image}
          alt={restaurant.name}
          loading="lazy"
          className={`h-full w-full object-cover transition-transform duration-500 group-hover:scale-105 ${
            !restaurant.isOpen ? 'grayscale-[45%] opacity-85' : ''
          }`}
        />
        <div className="absolute left-3 top-3 flex items-center gap-1 rounded-full bg-white/95 px-2.5 py-1 text-xs font-semibold text-charcoal shadow-sm backdrop-blur-sm">
          <Star className="h-3 w-3 fill-gold text-gold" />
          {restaurant.rating.toFixed(1)}
          <span className="font-normal text-charcoal-muted">({restaurant.reviewCount})</span>
        </div>
        <div
          className={`absolute right-3 top-3 rounded-full px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.06em] ${
            restaurant.isOpen
              ? 'bg-forest/90 text-emerald-100'
              : 'bg-charcoal/85 text-cream-deep'
          }`}
        >
          {restaurant.isOpen ? 'Open now' : 'Closed'}
        </div>
      </div>

      <div className="flex flex-1 flex-col p-4">
        <div className="flex items-start justify-between gap-2">
          <h3 className="font-serif text-[19px] font-semibold leading-snug text-charcoal transition group-hover:text-orange-brand">
            {restaurant.name}
          </h3>
          <span className="shrink-0 text-xs font-semibold tracking-wider text-charcoal">
            {priceLabel}
            <span className="text-cream-border">{mutedPrice}</span>
          </span>
        </div>

        <p className="mt-1 text-xs font-medium text-orange-brand">{restaurant.cuisines.join(' · ')}</p>
        <p className="mt-2 line-clamp-2 text-[13px] leading-relaxed text-charcoal-soft">
          {restaurant.description}
        </p>

        <div className="mt-auto flex items-center justify-between border-t border-cream-border/80 pt-3.5 text-xs text-charcoal-muted mt-4">
          <span className="inline-flex items-center gap-1 truncate">
            <MapPin className="h-3.5 w-3.5 shrink-0 text-gold" />
            {restaurant.area} · {restaurant.distanceKm} km
          </span>
          <span className="inline-flex shrink-0 items-center gap-1 font-medium text-charcoal-soft">
            <Clock className="h-3.5 w-3.5 text-charcoal-muted" />
            {restaurant.deliveryMinutes}
          </span>
        </div>
      </div>
    </Link>
  );
}

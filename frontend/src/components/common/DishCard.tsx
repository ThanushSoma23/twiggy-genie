import { Clock, Minus, Plus, Star } from 'lucide-react';
import { Link } from 'react-router-dom';
import { useAppState } from '../../context/AppContext';
import { formatINR } from '../../data/mockData';
import { Dish } from '../../types';
import { DietBadge } from './DietBadge';
import { SpiceMeter } from './SpiceMeter';

interface DishCardProps {
  dish: Dish;
  showRestaurant?: boolean;
  compact?: boolean;
}

export function DishCard({ dish, showRestaurant = true, compact = false }: DishCardProps) {
  const { cart, addToCart, updateQuantity } = useAppState();
  const inCart = cart.find((item) => item.dish.id === dish.id);

  return (
    <article className="group flex flex-col overflow-hidden rounded-2xl border border-cream-border bg-cream-card shadow-card transition-all duration-300 hover:-translate-y-0.5 hover:shadow-card-hover">
      <div className={`relative overflow-hidden bg-cream-deep ${compact ? 'aspect-[16/10]' : 'aspect-[4/3]'}`}>
        <img
          src={dish.image}
          alt={dish.name}
          loading="lazy"
          className="h-full w-full object-cover transition-transform duration-500 group-hover:scale-105"
        />
        <div className="absolute left-3 top-3 flex items-center gap-1.5 rounded-full bg-white/95 px-2.5 py-1 text-xs font-semibold text-charcoal shadow-sm backdrop-blur-sm">
          <Star className="h-3 w-3 fill-gold text-gold" />
          {dish.rating.toFixed(1)}
        </div>
        {dish.jainFriendly && (
          <div className="absolute right-3 top-3 rounded-full bg-forest/90 px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.06em] text-gold-soft">
            Jain Friendly
          </div>
        )}
      </div>

      <div className="flex flex-1 flex-col p-4">
        <div className="mb-2 flex items-center justify-between gap-2">
          <DietBadge vegType={dish.vegType} compact />
          <div className="flex items-center gap-2.5">
            <SpiceMeter level={dish.spiceLevel} />
            <span className="inline-flex items-center gap-1 text-[11px] font-medium text-charcoal-muted">
              <Clock className="h-3 w-3" />
              {dish.prepMinutes}m
            </span>
          </div>
        </div>

        <h3 className="font-serif text-[17px] font-semibold leading-snug text-charcoal line-clamp-1">
          {dish.name}
        </h3>
        {showRestaurant && (
          <Link
            to={`/restaurants/${dish.restaurantId}`}
            className="mt-0.5 text-xs font-medium text-charcoal-muted transition hover:text-orange-brand"
          >
            {dish.restaurantName}
          </Link>
        )}
        {!compact && (
          <p className="mt-2 line-clamp-2 text-[13px] leading-relaxed text-charcoal-soft">
            {dish.description}
          </p>
        )}

        <div className="mt-auto flex items-center justify-between pt-4">
          <span className="font-serif text-lg font-bold text-charcoal">
            {formatINR(dish.price)}
          </span>

          {inCart ? (
            <div className="inline-flex items-center gap-1 rounded-full bg-forest px-1.5 py-1 text-white shadow-sm">
              <button
                type="button"
                onClick={() => updateQuantity(dish.id, inCart.quantity - 1)}
                className="flex h-6 w-6 items-center justify-center rounded-full transition hover:bg-white/15"
                aria-label={`Decrease quantity of ${dish.name}`}
              >
                <Minus className="h-3.5 w-3.5" />
              </button>
              <span className="min-w-[1.25rem] text-center text-xs font-bold">
                {inCart.quantity}
              </span>
              <button
                type="button"
                onClick={() => updateQuantity(dish.id, inCart.quantity + 1)}
                className="flex h-6 w-6 items-center justify-center rounded-full transition hover:bg-white/15"
                aria-label={`Increase quantity of ${dish.name}`}
              >
                <Plus className="h-3.5 w-3.5" />
              </button>
            </div>
          ) : (
            <button
              type="button"
              onClick={() => addToCart(dish)}
              className="inline-flex items-center gap-1 rounded-full bg-orange-brand px-4 py-1.5 text-xs font-semibold text-white shadow-sm transition hover:bg-orange-hover active:scale-95"
            >
              <Plus className="h-3.5 w-3.5" />
              Add
            </button>
          )}
        </div>
      </div>
    </article>
  );
}

import { ArrowLeft, Clock, MapPin, Minus, Plus, Star } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { DietBadge } from '../components/common/DietBadge';
import { SpiceMeter } from '../components/common/SpiceMeter';
import { useAppState } from '../context/AppContext';
import { CURATED_DISH_IDS, getCuratedDishImageByName } from '../data/curatedDishes';
import { formatINR } from '../data/mockData';
import {
  APIRequestError,
  mapBackendDish,
  mapBackendRestaurant,
  twiggyApi,
} from '../services/apiClient';
import { Dish, Restaurant } from '../types';

const MENU_DISPLAY_LIMIT = 20;

function stableSeedHash(input: string): number {
  let hash = 0;
  for (let i = 0; i < input.length; i += 1) {
    hash = (hash * 31 + input.charCodeAt(i)) >>> 0;
  }
  return hash;
}

function selectRestaurantMenu(items: Dish[], restaurantId: string): Dish[] {
  const withCuratedImages = items.map((dish) => {
    if (CURATED_DISH_IDS.has(dish.id)) return dish;
    const matched = getCuratedDishImageByName(dish.name);
    return matched ? { ...dish, image: matched } : dish;
  });

  const directCurated = withCuratedImages.filter((d) => CURATED_DISH_IDS.has(d.id));
  const rest = withCuratedImages
    .filter((d) => !CURATED_DISH_IDS.has(d.id))
    .sort((a, b) => {
      const aMatched = getCuratedDishImageByName(a.name) ? 0 : 1;
      const bMatched = getCuratedDishImageByName(b.name) ? 0 : 1;
      if (aMatched !== bMatched) return aMatched - bMatched;
      return (
        stableSeedHash(`${restaurantId}:${a.id}`) -
        stableSeedHash(`${restaurantId}:${b.id}`)
      );
    });

  return [...directCurated, ...rest].slice(0, MENU_DISPLAY_LIMIT);
}

export function RestaurantDetailPage() {
  const { restaurantId } = useParams<{ restaurantId: string }>();
  const {
    isBackendConnected,
    restaurants,
    dishes,
    cart,
    addToCart,
    updateQuantity,
    registerDishes,
  } = useAppState();
  const [selectedCategory, setSelectedCategory] = useState('All');

  const [fetchedRestaurant, setFetchedRestaurant] = useState<Restaurant | null>(null);
  const [fetchedMenu, setFetchedMenu] = useState<Dish[] | null>(null);
  const [menuDisclaimer, setMenuDisclaimer] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(isBackendConnected);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!isBackendConnected || !restaurantId) return;
    let cancelled = false;
    async function load() {
      setIsLoading(true);
      setErrorMsg(null);
      try {
        const [rawRest, rawMenu] = await Promise.all([
          twiggyApi.getRestaurant(restaurantId!),
          twiggyApi.getRestaurantMenu(restaurantId!, new URLSearchParams({ only_available: 'false' })),
        ]);
        if (cancelled) return;
        const mappedRest = mapBackendRestaurant(rawRest);
        const mappedMenu = rawMenu.items.map((d) => mapBackendDish(d, mappedRest));
        registerDishes(mappedMenu);
        setFetchedRestaurant(mappedRest);
        setFetchedMenu(mappedMenu);
        setMenuDisclaimer(rawMenu.safety_disclaimer || null);
      } catch (err) {
        if (!cancelled) {
          setErrorMsg(
            err instanceof APIRequestError
              ? err.message
              : 'Could not load restaurant menu.',
          );
          setFetchedRestaurant(null);
          setFetchedMenu([]);
        }
      } finally {
        if (!cancelled) setIsLoading(false);
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [isBackendConnected, registerDishes, restaurantId]);

  const restaurant = isBackendConnected
    ? (fetchedRestaurant ?? restaurants.find((r) => r.id === restaurantId) ?? null)
    : (restaurants.find((r) => r.id === restaurantId) ?? null);
  const menuDishes = useMemo(() => {
    const raw = isBackendConnected
      ? (fetchedMenu ?? [])
      : dishes.filter((d) => d.restaurantId === restaurantId);
    return selectRestaurantMenu(raw, restaurantId ?? '');
  }, [dishes, fetchedMenu, isBackendConnected, restaurantId]);

  const categories = useMemo(
    () => ['All', ...Array.from(new Set(menuDishes.map((d) => d.category)))],
    [menuDishes],
  );

  const visibleDishes =
    selectedCategory === 'All'
      ? menuDishes
      : menuDishes.filter((d) => d.category === selectedCategory);

  if (isBackendConnected && isLoading && !restaurant) {
    return (
      <div className="rounded-3xl border border-cream-border bg-cream-card p-12 text-center text-sm text-charcoal-soft shadow-card">
        Loading restaurant menu...
      </div>
    );
  }

  if (!restaurant) {
    return (
      <div className="rounded-3xl border border-cream-border bg-cream-card p-12 text-center shadow-card">
        <h1 className="font-serif text-2xl font-bold text-charcoal">Restaurant not found</h1>
        <p className="mt-2 text-sm text-charcoal-soft">
          {errorMsg || 'This kitchen may have moved or is not part of the catalog.'}
        </p>
        <Link
          to="/restaurants"
          className="mt-5 inline-flex items-center gap-2 rounded-full bg-orange-brand px-5 py-2.5 text-sm font-semibold text-white"
        >
          <ArrowLeft className="h-4 w-4" />
          Back to restaurants
        </Link>
      </div>
    );
  }

  return (
    <div className="space-y-8 pb-8">
      <Link
        to="/restaurants"
        className="inline-flex items-center gap-2 text-sm font-semibold text-charcoal-soft transition hover:text-orange-brand"
      >
        <ArrowLeft className="h-4 w-4" />
        All restaurants
      </Link>

      {/* Cover Hero */}
      <section className="overflow-hidden rounded-[28px] border border-cream-border bg-forest text-cream shadow-hero">
        <div className="relative h-64 sm:h-80">
          <img
            src={restaurant.coverImage}
            alt={restaurant.name}
            className="h-full w-full object-cover"
          />
          <div className="absolute inset-0 bg-gradient-to-t from-forest via-forest/45 to-transparent" />
          <div className="absolute bottom-6 left-6 right-6 flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
            <div>
              <div className="mb-2 flex flex-wrap items-center gap-2">
                <span
                  className={`rounded-full px-3 py-1 text-[10px] font-semibold uppercase tracking-[0.08em] ${
                    restaurant.isOpen
                      ? 'bg-emerald-500/20 text-emerald-200 ring-1 ring-emerald-300/30'
                      : 'bg-red-500/20 text-red-100 ring-1 ring-red-300/30'
                  }`}
                >
                  {restaurant.isOpen ? 'Open now' : 'Currently closed'}
                </span>
                <span className="rounded-full bg-white/15 px-3 py-1 text-[11px] font-medium text-gold-soft backdrop-blur-sm">
                  {restaurant.cuisines.join(' · ')}
                </span>
              </div>
              <h1 className="font-serif text-[32px] font-bold leading-tight text-white sm:text-[42px]">
                {restaurant.name}
              </h1>
            </div>

            <div className="inline-flex items-center gap-2 self-start rounded-2xl bg-white/95 px-4 py-2.5 text-charcoal shadow-sm sm:self-auto">
              <Star className="h-4 w-4 fill-gold text-gold" />
              <span className="font-serif text-lg font-bold">{restaurant.rating.toFixed(1)}</span>
              <span className="text-xs text-charcoal-muted">({restaurant.reviewCount} reviews)</span>
            </div>
          </div>
        </div>

        <div className="flex flex-col justify-between gap-4 px-6 py-5 sm:flex-row sm:items-center">
          <div className="max-w-2xl space-y-1">
            <p className="text-sm leading-relaxed text-white/80">
              {restaurant.description}
            </p>
            {restaurant.untrustedDataNotice && (
              <p className="text-[11px] text-white/55">
                {restaurant.untrustedDataNotice}
              </p>
            )}
          </div>
          <div className="flex shrink-0 flex-wrap items-center gap-4 text-xs text-white/75">
            <span className="inline-flex items-center gap-1.5">
              <MapPin className="h-3.5 w-3.5 text-gold" />
              {restaurant.area}, {restaurant.city}
            </span>
            <span className="inline-flex items-center gap-1.5">
              <Clock className="h-3.5 w-3.5 text-gold" />
              {restaurant.openHours} · {restaurant.deliveryMinutes}
            </span>
          </div>
        </div>
      </section>

      {/* Menu categories */}
      <div className="flex items-center justify-between gap-4">
        <div className="flex gap-2 overflow-x-auto pb-1 no-scrollbar">
          {categories.map((cat) => (
            <button
              key={cat}
              type="button"
              onClick={() => setSelectedCategory(cat)}
              className={`shrink-0 rounded-full border px-4 py-2 text-xs font-semibold transition ${
                selectedCategory === cat
                  ? 'border-forest bg-forest text-cream'
                  : 'border-cream-border bg-white text-charcoal-soft hover:bg-cream-deep'
              }`}
            >
              {cat}
            </button>
          ))}
        </div>
        <span className="hidden text-xs font-medium text-charcoal-muted sm:inline">
          {visibleDishes.length} dish{visibleDishes.length === 1 ? '' : 'es'}
        </span>
      </div>

      {/* Menu cards */}
      <div className="grid gap-5 md:grid-cols-2">
        {visibleDishes.map((dish) => {
          const inCart = cart.find((c) => c.dish.id === dish.id);
          return (
            <article
              key={dish.id}
              className="flex flex-col gap-4 overflow-hidden rounded-2xl border border-cream-border bg-cream-card p-4 shadow-card transition hover:shadow-card-hover sm:flex-row"
            >
              <div className="h-40 w-full shrink-0 overflow-hidden rounded-xl bg-cream-deep sm:h-36 sm:w-36">
                <img
                  src={dish.image}
                  alt={dish.name}
                  className="h-full w-full object-cover transition-transform duration-500 hover:scale-105"
                />
              </div>

              <div className="flex flex-1 flex-col">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <DietBadge vegType={dish.vegType} jainFriendly={dish.jainFriendly} />
                  <div className="flex items-center gap-2.5">
                    <SpiceMeter level={dish.spiceLevel} />
                    <span className="inline-flex items-center gap-1 text-[11px] font-medium text-charcoal-muted">
                      <Clock className="h-3 w-3" />
                      {dish.prepMinutes}m
                    </span>
                  </div>
                </div>

                <h3 className="mt-2 font-serif text-[18px] font-semibold text-charcoal">
                  {dish.name}
                </h3>
                <p className="mt-1 line-clamp-2 text-[13px] leading-relaxed text-charcoal-soft">
                  {dish.description}
                </p>

                {dish.allergens.length > 0 && (
                  <p className="mt-1.5 text-[11px] text-charcoal-muted">
                    Contains: <span className="capitalize">{dish.allergens.join(', ')}</span>
                  </p>
                )}

                <div className="mt-auto flex items-center justify-between pt-3">
                  <span className="font-serif text-lg font-bold text-charcoal">
                    {formatINR(dish.price)}
                  </span>

                  {!restaurant.isOpen ? (
                    <span className="rounded-full bg-cream-deep px-3.5 py-1.5 text-xs font-semibold text-charcoal-muted">
                      Closed
                    </span>
                  ) : !dish.isAvailable ? (
                    <span className="rounded-full bg-cream-deep px-3.5 py-1.5 text-xs font-semibold text-charcoal-muted">
                      Unavailable
                    </span>
                  ) : inCart ? (
                    <div className="inline-flex items-center gap-1 rounded-full bg-forest px-1.5 py-1 text-white">
                      <button
                        type="button"
                        onClick={() => updateQuantity(dish.id, inCart.quantity - 1)}
                        className="flex h-6 w-6 items-center justify-center rounded-full hover:bg-white/15"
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
                        className="flex h-6 w-6 items-center justify-center rounded-full hover:bg-white/15"
                        aria-label={`Increase quantity of ${dish.name}`}
                      >
                        <Plus className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      onClick={() => addToCart(dish)}
                      className="inline-flex items-center gap-1 rounded-full bg-orange-brand px-4 py-1.5 text-xs font-semibold text-white transition hover:bg-orange-hover"
                    >
                      <Plus className="h-3.5 w-3.5" />
                      Add
                    </button>
                  )}
                </div>
              </div>
            </article>
          );
        })}
      </div>

      {isBackendConnected && menuDisclaimer && (
        <p className="text-[11px] text-charcoal-muted">{menuDisclaimer}</p>
      )}
    </div>
  );
}

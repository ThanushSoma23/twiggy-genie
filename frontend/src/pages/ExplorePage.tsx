import { Flame, RotateCcw, Search } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { DishCard } from '../components/common/DishCard';
import { RestaurantCard } from '../components/common/RestaurantCard';
import { useAppState } from '../context/AppContext';
import {
  CURATED_DISH_ENTRIES,
  CURATED_DISH_IDS,
  getCuratedDishImage,
  getCuratedDishImageByName,
  normalizeCuratedDishName,
} from '../data/curatedDishes';
import { CUISINES } from '../data/mockData';
import {
  APIRequestError,
  mapBackendDish,
  mapBackendRestaurant,
  normalizeCityForBackend,
  twiggyApi,
} from '../services/apiClient';
import { Dish, Restaurant, VegType } from '../types';

type TabMode = 'dishes' | 'restaurants';
type PriceFilter = 'all' | 'under200' | '200to350' | 'above350';
type SpiceFilter = 'all' | 'mild' | 'medium' | 'spicy';

const NEARBY_RADIUS_KM = 10;
const NEARBY_MAX_RESULTS = 25;
const MENU_BATCH_SIZE = 5;
const DISH_PAGE_LIMIT = 200;
const MAX_DISH_PAGES = 5;
const CURATED_FALLBACK_DISHES: Dish[] = CURATED_DISH_ENTRIES.map((entry) => entry.fallbackDish);
const _VARIANT_NAME_RE = /\s+\((?:regular|large|combo|special)\)$/i;

interface CachedLocationData {
  restaurants: Restaurant[];
  dishes: Dish[];
}

const locationCache = new Map<string, CachedLocationData>();

function resolveCuratedImage(dish: Dish): string | undefined {
  return getCuratedDishImage(dish.id) ?? getCuratedDishImageByName(dish.name);
}

function compareDishPriority(a: Dish, b: Dish): number {
  const aCurated = CURATED_DISH_IDS.has(a.id) ? 0 : 1;
  const bCurated = CURATED_DISH_IDS.has(b.id) ? 0 : 1;
  if (aCurated !== bCurated) return aCurated - bCurated;

  const aVariant = _VARIANT_NAME_RE.test(a.name.trim()) ? 1 : 0;
  const bVariant = _VARIANT_NAME_RE.test(b.name.trim()) ? 1 : 0;
  if (aVariant !== bVariant) return aVariant - bVariant;

  if (b.rating !== a.rating) return b.rating - a.rating;
  return a.id.localeCompare(b.id);
}

function deduplicateByBaseDish(items: Dish[]): Dish[] {
  const bestByBase = new Map<string, Dish>();
  for (const dish of items) {
    const baseKey = normalizeCuratedDishName(dish.name);
    const existing = bestByBase.get(baseKey);
    if (!existing || compareDishPriority(dish, existing) < 0) {
      bestByBase.set(baseKey, dish);
    }
  }
  return Array.from(bestByBase.values()).sort((a, b) => {
    const c = a.cuisine.localeCompare(b.cuisine);
    if (c !== 0) return c;
    return compareDishPriority(a, b);
  });
}

export function ExplorePage() {
  const {
    isBackendConnected,
    location,
    activeDestination,
    userGpsCoords,
    gpsStatus,
    restaurants,
    availableCuisines,
    getRestaurantById,
    registerDishes,
    safetyDisclaimer,
  } = useAppState();
  const [searchParams] = useSearchParams();
  const [tab, setTab] = useState<TabMode>('dishes');
  const [query, setQuery] = useState(searchParams.get('q') ?? '');
  const [cuisine, setCuisine] = useState(searchParams.get('cuisine') ?? 'All');
  const [vegFilter, setVegFilter] = useState<'all' | VegType>('all');
  const [jainOnly, setJainOnly] = useState(false);
  const [priceFilter, setPriceFilter] = useState<PriceFilter>('all');
  const [spiceFilter, setSpiceFilter] = useState<SpiceFilter>('all');

  const selectedCity = normalizeCityForBackend(activeDestination?.city || location);
  const hasDestCoords = activeDestination?.lat != null && activeDestination?.lng != null;
  const useGpsCoords =
    !hasDestCoords &&
    userGpsCoords != null &&
    gpsStatus === 'granted' &&
    Boolean(activeDestination?.isPrimary);
  const activeLat = hasDestCoords
    ? activeDestination!.lat!
    : useGpsCoords
      ? userGpsCoords!.lat
      : null;
  const activeLng = hasDestCoords
    ? activeDestination!.lng!
    : useGpsCoords
      ? userGpsCoords!.lng
      : null;
  const locationCacheKey =
    activeLat != null && activeLng != null
      ? `geo:${activeLat.toFixed(4)},${activeLng.toFixed(4)}`
      : `city:${selectedCity.toLowerCase()}`;

  const [apiDishes, setApiDishes] = useState<Dish[] | null>(
    () => locationCache.get(locationCacheKey)?.dishes ?? null,
  );
  const [apiRestaurants, setApiRestaurants] = useState<Restaurant[] | null>(
    () => locationCache.get(locationCacheKey)?.restaurants ?? null,
  );
  const [isLoading, setIsLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    const paramQ = searchParams.get('q');
    const paramCuisine = searchParams.get('cuisine');
    if (paramQ !== null) setQuery(paramQ);
    if (paramCuisine !== null) setCuisine(paramCuisine);
  }, [searchParams]);

  const cuisineChips = useMemo(
    () => [
      'All',
      ...(isBackendConnected && availableCuisines.length > 0
        ? availableCuisines
        : CUISINES.map((c) => c.name)),
    ],
    [availableCuisines, isBackendConnected],
  );

  // Load nearby restaurants (10 km radius) and their dishes strictly for the active
  // delivery location so unrelated cities never appear in Explore.
  useEffect(() => {
    if (!isBackendConnected) return;
    const cached = locationCache.get(locationCacheKey);
    if (cached) {
      setApiRestaurants(cached.restaurants);
      setApiDishes(cached.dishes);
      registerDishes(cached.dishes);
      setErrorMsg(null);
      return;
    }

    let cancelled = false;
    async function loadNearbyCatalog() {
      setIsLoading(true);
      setErrorMsg(null);
      setApiRestaurants([]);
      setApiDishes([]);
      try {
        const restParams = new URLSearchParams({
          radius_km: String(NEARBY_RADIUS_KM),
          limit: String(NEARBY_MAX_RESULTS),
        });
        if (activeLat != null && activeLng != null) {
          restParams.set('lat', String(activeLat));
          restParams.set('lng', String(activeLng));
        } else if (selectedCity) {
          restParams.set('city', selectedCity);
        }

        const restRes = await twiggyApi.listRestaurants(restParams);
        if (cancelled) return;
        const nearbyRestaurants = restRes.items.map(mapBackendRestaurant);
        const nearbyRestById = new Map(nearbyRestaurants.map((r) => [r.id, r]));

        if (nearbyRestaurants.length === 0) {
          const empty: CachedLocationData = { restaurants: [], dishes: [] };
          locationCache.set(locationCacheKey, empty);
          setApiRestaurants([]);
          setApiDishes([]);
          return;
        }

        const seenDishIds = new Set<string>();
        const mappedDishes: Dish[] = [];

        if (activeLat == null || activeLng == null) {
          // City-based 10 km discovery: fetch paginated city dishes in at most a few calls
          // and restrict strictly to restaurants inside the 10 km radius.
          for (let page = 0; page < MAX_DISH_PAGES; page += 1) {
            const offset = page * DISH_PAGE_LIMIT;
            const dishParams = new URLSearchParams({
              limit: String(DISH_PAGE_LIMIT),
              offset: String(offset),
              sort_by: 'rating',
            });
            if (selectedCity) dishParams.set('city', selectedCity);
            const dishRes = await twiggyApi.searchDishes(dishParams);
            if (cancelled) return;
            for (const raw of dishRes.items) {
              const rest = nearbyRestById.get(raw.restaurant_id);
              if (!rest || seenDishIds.has(raw.id)) continue;
              seenDishIds.add(raw.id);
              mappedDishes.push(mapBackendDish(raw, rest));
            }
            if (dishRes.items.length < DISH_PAGE_LIMIT || offset + dishRes.items.length >= dishRes.total) {
              break;
            }
          }
        } else {
          // GPS coordinate discovery: load menus strictly for the nearby 10 km restaurants
          // in bounded batches to respect database pool limits.
          for (let i = 0; i < nearbyRestaurants.length; i += MENU_BATCH_SIZE) {
            const batch = nearbyRestaurants.slice(i, i + MENU_BATCH_SIZE);
            const results = await Promise.allSettled(
              batch.map((rest) => twiggyApi.getRestaurantMenu(rest.id)),
            );
            if (cancelled) return;
            for (const res of results) {
              if (res.status !== 'fulfilled') continue;
              for (const raw of res.value.items) {
                const rest = nearbyRestById.get(raw.restaurant_id);
                if (!rest || seenDishIds.has(raw.id)) continue;
                seenDishIds.add(raw.id);
                mappedDishes.push(mapBackendDish(raw, rest));
              }
            }
          }
        }

        if (cancelled) return;
        const payload: CachedLocationData = {
          restaurants: nearbyRestaurants,
          dishes: mappedDishes,
        };
        locationCache.set(locationCacheKey, payload);
        registerDishes(mappedDishes);
        setApiRestaurants(nearbyRestaurants);
        setApiDishes(mappedDishes);
      } catch (err) {
        if (!cancelled) {
          setErrorMsg(
            err instanceof APIRequestError
              ? err.message
              : 'Could not load nearby results from backend.',
          );
          setApiRestaurants([]);
          setApiDishes([]);
        }
      } finally {
        if (!cancelled) setIsLoading(false);
      }
    }

    void loadNearbyCatalog();
    return () => {
      cancelled = true;
    };
  }, [activeLat, activeLng, isBackendConnected, locationCacheKey, registerDishes, selectedCity]);

  const filteredDishes = useMemo(() => {
    const source = isBackendConnected ? (apiDishes ?? []) : CURATED_FALLBACK_DISHES;
    const q = query.trim().toLowerCase();
    const matched = source
      .map((d) => {
        const curatedImage = resolveCuratedImage(d);
        if (!curatedImage) return null;
        const rest = isBackendConnected ? undefined : getRestaurantById(d.restaurantId);
        return {
          ...d,
          image: curatedImage,
          ...(rest
            ? {
                restaurantName: rest.name,
                cuisine: rest.cuisine,
                category: rest.cuisine,
                description: `Prepared fresh by ${rest.name} in ${rest.city}.`,
              }
            : {}),
        };
      })
      .filter((d): d is Dish => {
        if (!d) return false;
        if (q) {
          const hay = `${d.name} ${d.description} ${d.restaurantName} ${d.cuisine}`.toLowerCase();
          if (!hay.includes(q)) return false;
        }
        if (cuisine !== 'All' && d.cuisine.toLowerCase() !== cuisine.toLowerCase()) return false;
        if (vegFilter !== 'all' && d.vegType !== vegFilter) return false;
        if (jainOnly && !d.jainFriendly) return false;
        if (priceFilter === 'under200' && d.price > 200) return false;
        if (priceFilter === '200to350' && (d.price < 200 || d.price > 350)) return false;
        if (priceFilter === 'above350' && d.price <= 350) return false;
        if (spiceFilter === 'mild' && d.spiceLevel > 1) return false;
        if (spiceFilter === 'medium' && (d.spiceLevel < 2 || d.spiceLevel > 3)) return false;
        if (spiceFilter === 'spicy' && d.spiceLevel < 4) return false;
        return true;
      });
    return deduplicateByBaseDish(matched);
  }, [apiDishes, cuisine, getRestaurantById, isBackendConnected, jainOnly, priceFilter, query, spiceFilter, vegFilter]);

  const filteredRestaurants = useMemo(() => {
    const source = isBackendConnected ? (apiRestaurants ?? []) : restaurants;
    const q = query.trim().toLowerCase();
    return source.filter((r) => {
      if (q) {
        const hay = `${r.name} ${r.description} ${r.cuisines.join(' ')} ${r.area}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      if (cuisine !== 'All' && !r.cuisines.some((c) => c.toLowerCase() === cuisine.toLowerCase())) {
        return false;
      }
      return true;
    });
  }, [apiRestaurants, cuisine, isBackendConnected, query, restaurants]);

  const activeLabel = activeDestination?.city || location;

  const resetFilters = () => {
    setQuery('');
    setCuisine('All');
    setVegFilter('all');
    setJainOnly(false);
    setPriceFilter('all');
    setSpiceFilter('all');
  };

  const hasActiveFilters =
    query.trim() !== '' ||
    cuisine !== 'All' ||
    vegFilter !== 'all' ||
    jainOnly ||
    priceFilter !== 'all' ||
    spiceFilter !== 'all';

  return (
    <div className="space-y-7 pb-6">
      <div>
        <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-orange-brand">
          {isBackendConnected
            ? `Curated discovery · Within ${NEARBY_RADIUS_KM} km of ${activeLabel}`
            : 'Curated discovery'}
        </p>
        <h1 className="font-serif text-[34px] font-bold tracking-[-0.02em] text-charcoal sm:text-[42px]">
          Explore <span className="italic text-forest">flavours</span>
        </h1>
        <p className="mt-1.5 text-[15px] text-charcoal-soft">
          Filter across regional classics, dietary preferences, spice warmth, and budgets.
        </p>
      </div>

      {/* Search + Tabs */}
      <div className="flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
        <div className="relative flex-1 max-w-lg">
          <Search className="pointer-events-none absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-charcoal-muted" />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search dishes, cuisines, or kitchens..."
            className="w-full rounded-full border border-cream-border bg-white py-3 pl-11 pr-4 text-sm text-charcoal placeholder:text-charcoal-muted shadow-sm focus:border-orange-brand/50 focus:outline-none focus:ring-2 focus:ring-orange-brand/15"
          />
        </div>

        <div className="inline-flex rounded-full border border-cream-border bg-white p-1 shadow-sm">
          <button
            type="button"
            onClick={() => setTab('dishes')}
            className={`rounded-full px-5 py-2 text-sm font-semibold transition ${
              tab === 'dishes'
                ? 'bg-forest text-cream shadow-sm'
                : 'text-charcoal-soft hover:text-charcoal'
            }`}
          >
            Dishes ({filteredDishes.length})
          </button>
          <button
            type="button"
            onClick={() => setTab('restaurants')}
            className={`rounded-full px-5 py-2 text-sm font-semibold transition ${
              tab === 'restaurants'
                ? 'bg-forest text-cream shadow-sm'
                : 'text-charcoal-soft hover:text-charcoal'
            }`}
          >
            Restaurants ({filteredRestaurants.length})
          </button>
        </div>
      </div>

      {/* Cuisine chips */}
      <div className="flex gap-2 overflow-x-auto pb-1 no-scrollbar">
        {cuisineChips.map((name) => (
          <button
            key={name}
            type="button"
            onClick={() => setCuisine(name)}
            className={`shrink-0 rounded-full border px-4 py-2 text-xs font-semibold transition ${
              cuisine === name
                ? 'border-orange-brand bg-orange-brand text-white shadow-sm'
                : 'border-cream-border bg-white text-charcoal-soft hover:border-orange-brand/40 hover:text-charcoal'
            }`}
          >
            {name}
          </button>
        ))}
      </div>

      {/* Secondary filter toolbar */}
      {tab === 'dishes' && (
        <div className="flex flex-wrap items-center gap-2.5 rounded-2xl border border-cream-border bg-cream-card p-3.5 shadow-card">
          <div className="flex flex-wrap items-center gap-1.5">
            {(['all', 'veg', 'nonveg', 'egg'] as const).map((v) => (
              <button
                key={v}
                type="button"
                onClick={() => setVegFilter(v)}
                className={`rounded-full px-3 py-1.5 text-xs font-semibold transition ${
                  vegFilter === v
                    ? 'bg-forest text-cream'
                    : 'bg-cream text-charcoal-soft hover:bg-cream-deep'
                }`}
              >
                {v === 'all' ? 'All diets' : v === 'nonveg' ? 'Non-Veg' : v === 'veg' ? 'Veg' : 'Egg'}
              </button>
            ))}
          </div>

          <span className="hidden h-5 w-px bg-cream-border sm:inline-block" />

          <button
            type="button"
            onClick={() => setJainOnly((j) => !j)}
            className={`rounded-full border px-3 py-1.5 text-xs font-semibold transition ${
              jainOnly
                ? 'border-gold bg-gold-soft text-gold-text'
                : 'border-cream-border bg-white text-charcoal-soft hover:bg-cream'
            }`}
          >
            Jain-friendly
          </button>

          <select
            aria-label="Filter by price"
            value={priceFilter}
            onChange={(e) => setPriceFilter(e.target.value as PriceFilter)}
            className="rounded-full border border-cream-border bg-white px-3.5 py-1.5 text-xs font-semibold text-charcoal-soft focus:border-orange-brand/50 focus:outline-none"
          >
            <option value="all">Any price</option>
            <option value="under200">Under ₹200</option>
            <option value="200to350">₹200 – ₹350</option>
            <option value="above350">Above ₹350</option>
          </select>

          <div className="inline-flex items-center gap-1 rounded-full border border-cream-border bg-white px-2.5 py-1">
            <Flame className="h-3.5 w-3.5 text-orange-brand" />
            <select
              aria-label="Filter by spice level"
              value={spiceFilter}
              onChange={(e) => setSpiceFilter(e.target.value as SpiceFilter)}
              className="bg-transparent text-xs font-semibold text-charcoal-soft focus:outline-none"
            >
              <option value="all">Any spice</option>
              <option value="mild">Mild (0–1)</option>
              <option value="medium">Medium (2–3)</option>
              <option value="spicy">Spicy (4–5)</option>
            </select>
          </div>

          {hasActiveFilters && (
            <button
              type="button"
              onClick={resetFilters}
              className="ml-auto inline-flex items-center gap-1.5 text-xs font-semibold text-orange-brand hover:underline"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Reset
            </button>
          )}
        </div>
      )}

      {errorMsg && (
        <div className="rounded-2xl border border-red-200 bg-red-50 px-5 py-3 text-sm text-red-700">
          {errorMsg}
        </div>
      )}

      {isLoading && (
        <p className="text-xs font-medium text-charcoal-muted">Searching live menu...</p>
      )}

      {/* Results */}
      {tab === 'dishes' ? (
        filteredDishes.length > 0 ? (
          <div className="space-y-4">
            <div className="grid gap-5 sm:grid-cols-2 xl:grid-cols-4">
              {filteredDishes.map((dish) => (
                <DishCard key={dish.id} dish={dish} />
              ))}
            </div>
            {isBackendConnected && safetyDisclaimer && (
              <p className="text-[11px] text-charcoal-muted">{safetyDisclaimer}</p>
            )}
          </div>
        ) : (
          <div className="rounded-3xl border border-dashed border-cream-border bg-cream-card p-12 text-center">
            <p className="font-serif text-xl font-semibold text-charcoal">No matching dishes</p>
            <p className="mt-1.5 text-sm text-charcoal-soft">
              Try loosening your spice, price, or dietary filters.
            </p>
            <button
              type="button"
              onClick={resetFilters}
              className="mt-5 rounded-full bg-orange-brand px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-orange-hover"
            >
              Clear all filters
            </button>
          </div>
        )
      ) : filteredRestaurants.length > 0 ? (
        <div className="grid gap-6 md:grid-cols-2 xl:grid-cols-3">
          {filteredRestaurants.map((restaurant) => (
            <RestaurantCard key={restaurant.id} restaurant={restaurant} />
          ))}
        </div>
      ) : (
        <div className="rounded-3xl border border-dashed border-cream-border bg-cream-card p-12 text-center">
          <p className="font-serif text-xl font-semibold text-charcoal">No restaurants found</p>
          <p className="mt-1.5 text-sm text-charcoal-soft">Try clearing your search query.</p>
        </div>
      )}
    </div>
  );
}

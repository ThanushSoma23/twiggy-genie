import { RotateCcw, Search, Star } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { RestaurantCard } from '../components/common/RestaurantCard';
import { useAppState } from '../context/AppContext';
import { CUISINES } from '../data/mockData';
import {
  APIRequestError,
  mapBackendRestaurant,
  twiggyApi,
} from '../services/apiClient';
import { Restaurant } from '../types';

export function RestaurantsPage() {
  const { isBackendConnected, restaurants, availableCuisines } = useAppState();
  const [query, setQuery] = useState('');
  const [cuisine, setCuisine] = useState('All');
  const [minRating, setMinRating] = useState(0);
  const [priceBand, setPriceBand] = useState<number>(0);
  const [openNow, setOpenNow] = useState(false);

  const [apiResults, setApiResults] = useState<Restaurant[] | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const cuisineOptions = useMemo(
    () => [
      'All',
      ...(isBackendConnected && availableCuisines.length > 0
        ? availableCuisines
        : CUISINES.slice(0, 5).map((c) => c.name)),
    ],
    [availableCuisines, isBackendConnected],
  );

  useEffect(() => {
    if (!isBackendConnected) return;
    let cancelled = false;
    const timer = window.setTimeout(async () => {
      setIsLoading(true);
      setErrorMsg(null);
      try {
        const params = new URLSearchParams({ limit: '120' });
        if (query.trim()) params.set('query', query.trim());
        if (cuisine !== 'All') params.set('cuisine', cuisine);
        if (minRating > 0) params.set('min_rating', String(minRating));
        if (priceBand > 0) params.set('price_band', String(priceBand));
        if (openNow) params.set('is_open', 'true');
        const res = await twiggyApi.listRestaurants(params);
        if (!cancelled) setApiResults(res.items.map(mapBackendRestaurant));
      } catch (err) {
        if (!cancelled) {
          setErrorMsg(
            err instanceof APIRequestError
              ? err.message
              : 'Could not load restaurants from backend.',
          );
        }
      } finally {
        if (!cancelled) setIsLoading(false);
      }
    }, 180);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [cuisine, isBackendConnected, minRating, openNow, priceBand, query]);

  const results = useMemo(() => {
    if (isBackendConnected) return apiResults ?? restaurants;
    const q = query.trim().toLowerCase();
    return restaurants.filter((r) => {
      if (q) {
        const hay = `${r.name} ${r.area} ${r.city} ${r.cuisines.join(' ')}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      if (cuisine !== 'All' && !r.cuisines.includes(cuisine)) return false;
      if (minRating > 0 && r.rating < minRating) return false;
      if (priceBand > 0 && r.priceBand !== priceBand) return false;
      if (openNow && !r.isOpen) return false;
      return true;
    });
  }, [apiResults, cuisine, isBackendConnected, minRating, openNow, priceBand, query, restaurants]);

  const reset = () => {
    setQuery('');
    setCuisine('All');
    setMinRating(0);
    setPriceBand(0);
    setOpenNow(false);
  };

  return (
    <div className="space-y-7 pb-6">
      <div>
        <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-orange-brand">
          Hand-picked kitchens
        </p>
        <h1 className="font-serif text-[34px] font-bold tracking-[-0.02em] text-charcoal sm:text-[42px]">
          Restaurants <span className="italic text-forest">near you</span>
        </h1>
        <p className="mt-1.5 text-[15px] text-charcoal-soft">
          {isBackendConnected
            ? 'Browse curated kitchens across all live Twiggy Genie cities.'
            : 'Thoughtfully curated dining destinations around Erattupetta and Kottayam.'}
        </p>
      </div>

      {/* Filters */}
      <div className="space-y-4 rounded-2xl border border-cream-border bg-cream-card p-4 shadow-card sm:p-5">
        <div className="flex flex-col gap-3 md:flex-row md:items-center">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-charcoal-muted" />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search restaurant name or locality..."
              className="w-full rounded-full border border-cream-border bg-white py-2.5 pl-11 pr-4 text-sm text-charcoal placeholder:text-charcoal-muted focus:border-orange-brand/50 focus:outline-none focus:ring-2 focus:ring-orange-brand/15"
            />
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="inline-flex items-center gap-1 rounded-full border border-cream-border bg-white px-3 py-2 text-xs font-semibold text-charcoal-soft">
              <Star className="h-3.5 w-3.5 fill-gold text-gold" />
              <select
                aria-label="Minimum rating"
                value={minRating}
                onChange={(e) => setMinRating(Number(e.target.value))}
                className="bg-transparent focus:outline-none"
              >
                <option value={0}>Any rating</option>
                <option value={4.5}>4.5+ stars</option>
                <option value={4.7}>4.7+ stars</option>
                <option value={4.8}>4.8+ stars</option>
              </select>
            </div>

            <select
              aria-label="Price range"
              value={priceBand}
              onChange={(e) => setPriceBand(Number(e.target.value))}
              className="rounded-full border border-cream-border bg-white px-3.5 py-2 text-xs font-semibold text-charcoal-soft focus:outline-none"
            >
              <option value={0}>All budgets</option>
              <option value={1}>₹ Budget</option>
              <option value={2}>₹₹ Casual</option>
              <option value={3}>₹₹₹ Signature</option>
            </select>

            <button
              type="button"
              onClick={() => setOpenNow((v) => !v)}
              className={`rounded-full border px-3.5 py-2 text-xs font-semibold transition ${
                openNow
                  ? 'border-forest bg-forest text-cream'
                  : 'border-cream-border bg-white text-charcoal-soft hover:bg-cream'
              }`}
            >
              Open now
            </button>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {cuisineOptions.map((item) => (
            <button
              key={item}
              type="button"
              onClick={() => setCuisine(item)}
              className={`rounded-full px-3.5 py-1.5 text-xs font-semibold transition ${
                cuisine === item
                  ? 'bg-orange-brand text-white'
                  : 'bg-cream text-charcoal-soft hover:bg-cream-deep'
              }`}
            >
              {item}
            </button>
          ))}
          {(query || cuisine !== 'All' || minRating > 0 || priceBand > 0 || openNow) && (
            <button
              type="button"
              onClick={reset}
              className="ml-auto inline-flex items-center gap-1 text-xs font-semibold text-orange-brand hover:underline"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Reset
            </button>
          )}
        </div>
      </div>

      {errorMsg && (
        <div className="rounded-2xl border border-red-200 bg-red-50 px-5 py-3 text-sm text-red-700">
          {errorMsg}
        </div>
      )}

      {isLoading && (
        <p className="text-xs font-medium text-charcoal-muted">Loading restaurants...</p>
      )}

      {/* Grid */}
      {results.length > 0 ? (
        <div className="grid gap-6 md:grid-cols-2 xl:grid-cols-3">
          {results.map((r) => (
            <RestaurantCard key={r.id} restaurant={r} />
          ))}
        </div>
      ) : (
        <div className="rounded-3xl border border-dashed border-cream-border bg-cream-card p-12 text-center">
          <p className="font-serif text-xl font-semibold text-charcoal">No matching restaurants</p>
          <p className="mt-1.5 text-sm text-charcoal-soft">
            Adjust your filters to explore all kitchens nearby.
          </p>
        </div>
      )}
    </div>
  );
}

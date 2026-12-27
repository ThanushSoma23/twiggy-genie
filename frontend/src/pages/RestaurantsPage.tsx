import { MapPin, RotateCcw, Search, Star } from 'lucide-react';
import { useEffect, useMemo, useState } from 'react';
import { RestaurantCard } from '../components/common/RestaurantCard';
import { useAppState } from '../context/AppContext';
import { CUISINES } from '../data/mockData';
import {
  APIRequestError,
  mapBackendRestaurant,
  normalizeCityForBackend,
  twiggyApi,
} from '../services/apiClient';
import { Restaurant } from '../types';

const NEARBY_RADIUS_KM = 10;
const NEARBY_MAX_RESULTS = 25;

export function RestaurantsPage() {
  const {
    isBackendConnected,
    location,
    activeDestination,
    userGpsCoords,
    gpsStatus,
    requestGpsLocation,
    availableCuisines,
    restaurants,
  } = useAppState();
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
        const selectedCity = normalizeCityForBackend(activeDestination?.city || location);
        const params = new URLSearchParams({
          radius_km: String(NEARBY_RADIUS_KM),
          limit: String(NEARBY_MAX_RESULTS),
        });
        if (activeDestination?.lat != null && activeDestination?.lng != null) {
          params.set('lat', String(activeDestination.lat));
          params.set('lng', String(activeDestination.lng));
        } else if (userGpsCoords && gpsStatus === 'granted' && activeDestination?.isPrimary) {
          params.set('lat', String(userGpsCoords.lat));
          params.set('lng', String(userGpsCoords.lng));
        } else if (selectedCity) {
          params.set('city', selectedCity);
        }
        if (query.trim()) params.set('query', query.trim());
        if (cuisine !== 'All') params.set('cuisine', cuisine);
        if (minRating > 0) params.set('min_rating', String(minRating));
        if (priceBand > 0) params.set('price_band', String(priceBand));
        if (openNow) params.set('is_open', 'true');
        const res = await twiggyApi.listRestaurants(params);
        if (!cancelled) {
          setApiResults(res.items.map(mapBackendRestaurant));
        }
      } catch (err) {
        if (!cancelled) {
          setErrorMsg(
            err instanceof APIRequestError
              ? err.message
              : 'Could not load nearby restaurants from backend.',
          );
          setApiResults([]);
        }
      } finally {
        if (!cancelled) setIsLoading(false);
      }
    }, 150);
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [
    activeDestination,
    cuisine,
    gpsStatus,
    isBackendConnected,
    location,
    minRating,
    openNow,
    priceBand,
    query,
    userGpsCoords,
  ]);

  const results = useMemo(() => {
    if (isBackendConnected) {
      return apiResults ?? [];
    }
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

  const activeLabel = activeDestination?.city || location;

  return (
    <div className="space-y-7 pb-6">
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-end">
        <div>
          <p className="mb-1.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-orange-brand">
            Within {NEARBY_RADIUS_KM} km of {activeLabel}
          </p>
          <h1 className="font-serif text-[34px] font-bold tracking-[-0.02em] text-charcoal sm:text-[42px]">
            Restaurants <span className="italic text-forest">near you</span>
          </h1>
          <p className="mt-1.5 text-[15px] text-charcoal-soft">
            {isBackendConnected
              ? `Showing up to ${NEARBY_MAX_RESULTS} nearby kitchens within ${NEARBY_RADIUS_KM} km of ${activeLabel}, sorted closest first.`
              : 'Thoughtfully curated dining destinations around Erattupetta and Kottayam.'}
          </p>
        </div>

        {isBackendConnected && (
          <button
            type="button"
            onClick={requestGpsLocation}
            disabled={gpsStatus === 'denied' || gpsStatus === 'unavailable'}
            className="inline-flex shrink-0 items-center gap-1.5 self-start rounded-full border border-cream-border bg-white px-4 py-2 text-xs font-semibold text-charcoal-soft shadow-sm transition hover:border-orange-brand/40 hover:text-orange-brand disabled:opacity-50 sm:self-auto"
          >
            <MapPin className="h-3.5 w-3.5 text-orange-brand" />
            {gpsStatus === 'granted'
              ? 'GPS active'
              : gpsStatus === 'denied'
                ? 'GPS blocked · using selected city'
                : 'Use GPS location'}
          </button>
        )}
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

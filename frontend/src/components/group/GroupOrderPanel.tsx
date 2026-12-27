import {
  ArrowRight,
  CheckCircle2,
  MapPin,
  Pencil,
  Plus,
  Search,
  Trash2,
  UserPlus,
  Users,
  X,
} from 'lucide-react';
import { FormEvent, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAppState } from '../../context/AppContext';
import { formatINR } from '../../data/mockData';
import { mapBackendDish, mapBackendRestaurant, twiggyApi } from '../../services/apiClient';
import { DietType, Dish, GroupRecipient, Restaurant } from '../../types';
import { DietBadge } from '../common/DietBadge';

const OCCASIONS = ['Birthday', 'Celebration', 'Family Dinner', 'Office Party', 'Festival', 'Other'];
const FALLBACK_CITIES = ['Bengaluru', 'Hyderabad', 'Mumbai', 'Delhi', 'Chennai', 'Pune'];

export function GroupOrderPanel({ onClose }: { onClose: () => void }) {
  const {
    isBackendConnected,
    availableLocations,
    groupOrder,
    startGroupOrder,
    updateGroupMeta,
    addGroupRecipient,
    updateGroupRecipient,
    removeGroupRecipient,
    selectGroupRecipient,
    clearGroupOrder,
    cart,
    addDishForRecipient,
    dishes: catalogDishes,
    restaurants: catalogRestaurants,
    profile,
  } = useAppState();

  const cities = availableLocations.length > 0 ? availableLocations : FALLBACK_CITIES;

  // Group setup form state
  const [groupName, setGroupName] = useState(groupOrder?.name ?? '');
  const [occasion, setOccasion] = useState(groupOrder?.occasion ?? 'Birthday');

  // Recipient form state
  const [showRecipientForm, setShowRecipientForm] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [rcpName, setRcpName] = useState('');
  const [rcpPhone, setRcpPhone] = useState('');
  const [rcpCity, setRcpCity] = useState(cities[0] ?? 'Hyderabad');
  const [rcpAddress, setRcpAddress] = useState('');
  const [rcpInstructions, setRcpInstructions] = useState('');
  const [rcpDiet, setRcpDiet] = useState<string>('');

  // Per-recipient 10 km discovery state
  const [dishQuery, setDishQuery] = useState('');
  const [nearbyRestaurants, setNearbyRestaurants] = useState<Restaurant[]>([]);
  const [nearbyDishes, setNearbyDishes] = useState<Dish[]>([]);
  const [isSearching, setIsSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);

  const activeRecipient: GroupRecipient | null =
    groupOrder?.recipients.find((r) => r.id === groupOrder.activeRecipientId) ??
    groupOrder?.recipients[0] ??
    null;

  useEffect(() => {
    if (!activeRecipient) {
      setNearbyRestaurants([]);
      setNearbyDishes([]);
      return;
    }

    if (!isBackendConnected) {
      const cityLower = activeRecipient.city.toLowerCase();
      const filteredRests = catalogRestaurants.filter((r) =>
        r.city.toLowerCase().includes(cityLower) || r.area.toLowerCase().includes(cityLower),
      );
      const rests = filteredRests.length > 0 ? filteredRests : catalogRestaurants;
      const restIds = new Set(rests.map((r) => r.id));
      const q = dishQuery.trim().toLowerCase();
      const matched = catalogDishes.filter((d) => {
        if (!restIds.has(d.restaurantId)) return false;
        if (q && !`${d.name} ${d.restaurantName} ${d.cuisine}`.toLowerCase().includes(q)) return false;
        if (activeRecipient.dietType === 'veg' && d.vegType !== 'veg') return false;
        if (activeRecipient.dietType === 'jain' && (!d.jainFriendly || d.vegType !== 'veg')) return false;
        return true;
      });
      setNearbyRestaurants(rests);
      setNearbyDishes(matched.slice(0, 8));
      return;
    }

    let cancelled = false;
    const timer = window.setTimeout(async () => {
      setIsSearching(true);
      setSearchError(null);
      try {
        const restParams = new URLSearchParams({
          city: activeRecipient.city,
          radius_km: '10',
          limit: '25',
        });
        const restRes = await twiggyApi.listRestaurants(restParams);
        if (cancelled) return;
        const mappedRests = restRes.items.map(mapBackendRestaurant);
        const restById = new Map(mappedRests.map((r) => [r.id, r]));
        setNearbyRestaurants(mappedRests);

        const dishParams = new URLSearchParams({
          city: activeRecipient.city,
          only_open_restaurants: 'true',
          limit: '100',
          sort_by: 'rating',
        });
        if (dishQuery.trim()) dishParams.set('query', dishQuery.trim());
        const effectiveDiet = activeRecipient.dietType || (profile.dietType === 'veg' || profile.dietType === 'jain' ? profile.dietType : null);
        if (effectiveDiet) dishParams.set('diet_type', effectiveDiet);
        if (profile.allergens.length > 0) {
          dishParams.set(
            'allergens',
            profile.allergens.map((a) => a.allergen).join(','),
          );
        }

        const dishRes = await twiggyApi.searchDishes(dishParams);
        if (cancelled) return;
        const seenNames = new Set<string>();
        const filtered: Dish[] = [];
        for (const raw of dishRes.items) {
          const rest = restById.get(raw.restaurant_id);
          if (!rest) continue;
          const mapped = mapBackendDish(raw, rest);
          const base = mapped.name.toLowerCase().replace(/\s+\((?:regular|large|combo|special)\)$/i, '').trim();
          if (!dishQuery.trim() && seenNames.has(base)) continue;
          seenNames.add(base);
          filtered.push(mapped);
          if (filtered.length >= 8) break;
        }
        setNearbyDishes(filtered);
      } catch (err) {
        if (!cancelled) {
          setSearchError(err instanceof Error ? err.message : 'Could not load nearby dishes.');
          setNearbyDishes([]);
        }
      } finally {
        if (!cancelled) setIsSearching(false);
      }
    }, 200);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [activeRecipient, catalogDishes, catalogRestaurants, dishQuery, isBackendConnected, profile.allergens, profile.dietType]);

  const handleCreateGroup = (e: FormEvent) => {
    e.preventDefault();
    const cleaned = groupName.trim();
    if (!cleaned) return;
    if (groupOrder) {
      updateGroupMeta(cleaned, occasion);
    } else {
      startGroupOrder(cleaned, occasion);
      setShowRecipientForm(true);
    }
  };

  const resetRecipientForm = () => {
    setEditingId(null);
    setRcpName('');
    setRcpPhone('');
    setRcpCity(cities[0] ?? 'Hyderabad');
    setRcpAddress('');
    setRcpInstructions('');
    setRcpDiet('');
    setShowRecipientForm(false);
  };

  const startEditRecipient = (rcp: GroupRecipient) => {
    setEditingId(rcp.id);
    setRcpName(rcp.name);
    setRcpPhone(rcp.phone);
    setRcpCity(rcp.city);
    setRcpAddress(rcp.address);
    setRcpInstructions(rcp.instructions);
    setRcpDiet(rcp.dietType ?? '');
    setShowRecipientForm(true);
  };

  const handleSaveRecipient = (e: FormEvent) => {
    e.preventDefault();
    if (!rcpName.trim() || !rcpCity.trim() || rcpAddress.trim().length < 3) return;
    const dietVal = (rcpDiet || null) as DietType | null;
    if (editingId) {
      updateGroupRecipient(editingId, {
        name: rcpName.trim(),
        phone: rcpPhone.trim(),
        city: rcpCity.trim(),
        address: rcpAddress.trim(),
        instructions: rcpInstructions.trim(),
        dietType: dietVal,
      });
    } else {
      addGroupRecipient({
        name: rcpName.trim(),
        phone: rcpPhone.trim(),
        city: rcpCity.trim(),
        address: rcpAddress.trim(),
        instructions: rcpInstructions.trim(),
        dietType: dietVal,
      });
    }
    resetRecipientForm();
  };

  const countForRecipient = (id: string) =>
    cart.filter((i) => i.destinationId === id).reduce((sum, i) => sum + i.quantity, 0);

  const subtotalForRecipient = (id: string) =>
    cart
      .filter((i) => i.destinationId === id)
      .reduce((sum, i) => sum + i.dish.price * i.quantity, 0);

  return (
    <section
      aria-label="Group Celebration Order Planner"
      className="space-y-5 rounded-[28px] border border-forest/20 bg-cream-card p-5 shadow-card sm:p-6"
    >
      {/* Panel Header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-[0.14em] text-orange-brand">
            <Users className="h-3.5 w-3.5" />
            Group celebration order
          </p>
          <h2 className="mt-1 font-serif text-2xl font-bold text-charcoal">
            {groupOrder ? groupOrder.name : 'Order for friends in multiple cities'}
          </h2>
          <p className="mt-0.5 text-xs text-charcoal-soft">
            {groupOrder
              ? `${groupOrder.occasion} · ${groupOrder.recipients.length} recipient(s) · One combined checkout.`
              : 'Add recipients with separate addresses and pick local dishes within 10 km for each person.'}
          </p>
        </div>

        <div className="flex items-center gap-2">
          {groupOrder && (
            <button
              type="button"
              onClick={() => {
                clearGroupOrder();
                setGroupName('');
                setOccasion('Birthday');
              }}
              className="rounded-full border border-cream-border bg-white px-3 py-1.5 text-[11px] font-semibold text-charcoal-muted transition hover:text-red-600"
            >
              End group
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            aria-label="Close group order panel"
            className="flex h-8 w-8 items-center justify-center rounded-full border border-cream-border bg-white text-charcoal-soft hover:text-charcoal"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
      </div>

      {/* Step 1: Create Group Order */}
      {!groupOrder && (
        <form onSubmit={handleCreateGroup} className="space-y-4 rounded-2xl border border-cream-border bg-white p-4">
          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-[11px] font-semibold uppercase tracking-[0.08em] text-charcoal-muted">
                Group order name
              </label>
              <input
                type="text"
                required
                value={groupName}
                onChange={(e) => setGroupName(e.target.value)}
                placeholder="e.g., Arjun's Birthday Feast"
                className="w-full rounded-xl border border-cream-border bg-cream/60 px-3.5 py-2.5 text-sm text-charcoal focus:border-orange-brand/50 focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] font-semibold uppercase tracking-[0.08em] text-charcoal-muted">
                Occasion
              </label>
              <div className="flex flex-wrap gap-1.5">
                {OCCASIONS.map((item) => (
                  <button
                    key={item}
                    type="button"
                    onClick={() => setOccasion(item)}
                    className={`rounded-full px-3 py-1 text-xs font-semibold transition ${
                      occasion === item
                        ? 'bg-forest text-cream'
                        : 'bg-cream text-charcoal-soft hover:bg-cream-deep'
                    }`}
                  >
                    {item}
                  </button>
                ))}
              </div>
            </div>
          </div>
          <button
            type="submit"
            className="inline-flex items-center gap-2 rounded-full bg-orange-brand px-5 py-2.5 text-xs font-semibold text-white shadow-pill transition hover:bg-orange-hover"
          >
            <Users className="h-3.5 w-3.5" />
            Create group order
          </button>
        </form>
      )}

      {/* Step 2: Recipients */}
      {groupOrder && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-serif text-lg font-semibold text-charcoal">
              Recipients ({groupOrder.recipients.length})
            </h3>
            <button
              type="button"
              onClick={() => {
                if (showRecipientForm && !editingId) {
                  setShowRecipientForm(false);
                } else {
                  setEditingId(null);
                  setRcpName('');
                  setRcpPhone('');
                  setRcpCity(cities[0] ?? 'Hyderabad');
                  setRcpAddress('');
                  setRcpInstructions('');
                  setRcpDiet('');
                  setShowRecipientForm(true);
                }
              }}
              className="inline-flex items-center gap-1.5 rounded-full bg-forest px-4 py-1.5 text-xs font-semibold text-cream transition hover:bg-forest-light"
            >
              <UserPlus className="h-3.5 w-3.5" />
              Add recipient
            </button>
          </div>

          {showRecipientForm && (
            <form
              onSubmit={handleSaveRecipient}
              className="space-y-3 rounded-2xl border border-forest/20 bg-white p-4"
            >
              <p className="text-xs font-semibold text-forest">
                {editingId ? 'Edit recipient details' : 'New recipient'}
              </p>
              <div className="grid gap-3 sm:grid-cols-2">
                <input
                  type="text"
                  required
                  value={rcpName}
                  onChange={(e) => setRcpName(e.target.value)}
                  placeholder="Recipient name (e.g., Rahul)"
                  className="rounded-xl border border-cream-border bg-cream/40 px-3 py-2 text-xs text-charcoal focus:border-orange-brand/50 focus:outline-none"
                />
                <input
                  type="tel"
                  value={rcpPhone}
                  onChange={(e) => setRcpPhone(e.target.value)}
                  placeholder="Phone number (optional)"
                  className="rounded-xl border border-cream-border bg-cream/40 px-3 py-2 text-xs text-charcoal focus:border-orange-brand/50 focus:outline-none"
                />
                <select
                  aria-label="Recipient city"
                  value={rcpCity}
                  onChange={(e) => setRcpCity(e.target.value)}
                  className="rounded-xl border border-cream-border bg-cream/40 px-3 py-2 text-xs text-charcoal focus:border-orange-brand/50 focus:outline-none"
                >
                  {cities.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="Recipient dietary preference"
                  value={rcpDiet}
                  onChange={(e) => setRcpDiet(e.target.value)}
                  className="rounded-xl border border-cream-border bg-cream/40 px-3 py-2 text-xs text-charcoal focus:border-orange-brand/50 focus:outline-none"
                >
                  <option value="">Diet: Any (keep my global allergies)</option>
                  <option value="veg">Vegetarian</option>
                  <option value="jain">Jain-friendly</option>
                  <option value="egg">Egg / Veg</option>
                  <option value="nonveg">Non-Veg allowed</option>
                </select>
              </div>
              <input
                type="text"
                required
                minLength={3}
                value={rcpAddress}
                onChange={(e) => setRcpAddress(e.target.value)}
                placeholder="Complete delivery address (street, landmark, pincode)..."
                className="w-full rounded-xl border border-cream-border bg-cream/40 px-3 py-2 text-xs text-charcoal focus:border-orange-brand/50 focus:outline-none"
              />
              <input
                type="text"
                value={rcpInstructions}
                onChange={(e) => setRcpInstructions(e.target.value)}
                placeholder="Optional delivery instructions (e.g., Leave at reception)"
                className="w-full rounded-xl border border-cream-border bg-cream/40 px-3 py-2 text-xs text-charcoal focus:border-orange-brand/50 focus:outline-none"
              />
              <div className="flex flex-wrap gap-2">
                <button
                  type="submit"
                  className="rounded-full bg-orange-brand px-4 py-1.5 text-xs font-semibold text-white hover:bg-orange-hover"
                >
                  {editingId ? 'Save changes' : 'Save recipient'}
                </button>
                <button
                  type="button"
                  onClick={resetRecipientForm}
                  className="rounded-full border border-cream-border bg-white px-4 py-1.5 text-xs font-semibold text-charcoal-soft"
                >
                  Cancel
                </button>
              </div>
            </form>
          )}

          {groupOrder.recipients.length > 0 ? (
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {groupOrder.recipients.map((rcp) => {
                const isSelected = activeRecipient?.id === rcp.id;
                const itemCount = countForRecipient(rcp.id);
                const rcpSubtotal = subtotalForRecipient(rcp.id);
                return (
                  <div
                    key={rcp.id}
                    className={`flex flex-col rounded-2xl border p-3.5 transition ${
                      isSelected
                        ? 'border-orange-brand bg-white ring-1 ring-orange-brand/25 shadow-sm'
                        : 'border-cream-border bg-white/80 hover:border-forest/30'
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() => selectGroupRecipient(rcp.id)}
                      className="flex-1 text-left"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <p className="font-serif text-base font-semibold text-charcoal">
                          {rcp.name}
                        </p>
                        {itemCount > 0 ? (
                          <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-800">
                            <CheckCircle2 className="h-3 w-3" />
                            {itemCount} · {formatINR(rcpSubtotal)}
                          </span>
                        ) : (
                          <span className="rounded-full bg-gold-soft px-2 py-0.5 text-[10px] font-semibold text-gold-text">
                            Needs food
                          </span>
                        )}
                      </div>
                      <p className="mt-0.5 inline-flex items-center gap-1 text-[11px] font-medium text-orange-brand">
                        <MapPin className="h-3 w-3" />
                        {rcp.city}
                        {rcp.dietType ? ` · ${rcp.dietType}` : ''}
                      </p>
                      <p className="mt-1 line-clamp-1 text-[11px] text-charcoal-muted">
                        {rcp.address}
                      </p>
                    </button>
                    <div className="mt-2.5 flex items-center justify-between border-t border-cream-border/70 pt-2">
                      <span className="text-[10px] font-semibold uppercase tracking-[0.06em] text-charcoal-muted">
                        {isSelected ? 'Ordering for now' : 'Tap to order'}
                      </span>
                      <div className="flex items-center gap-1">
                        <button
                          type="button"
                          onClick={() => startEditRecipient(rcp)}
                          aria-label={`Edit ${rcp.name}`}
                          className="rounded-lg p-1 text-charcoal-muted hover:bg-cream hover:text-charcoal"
                        >
                          <Pencil className="h-3.5 w-3.5" />
                        </button>
                        <button
                          type="button"
                          onClick={() => removeGroupRecipient(rcp.id)}
                          aria-label={`Remove ${rcp.name}`}
                          className="rounded-lg p-1 text-charcoal-muted hover:bg-red-50 hover:text-red-600"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          ) : (
            <p className="rounded-2xl border border-dashed border-cream-border bg-white/70 p-4 text-center text-xs text-charcoal-muted">
              Add your first friend or family member to start picking local dishes near them.
            </p>
          )}

          {/* Step 3: Per-Recipient 10 km Food Discovery */}
          {activeRecipient && (
            <div className="space-y-3 rounded-2xl border border-cream-border bg-white p-4">
              <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-center">
                <div>
                  <p className="text-[10px] font-semibold uppercase tracking-[0.12em] text-forest">
                    10 km menu · {activeRecipient.city}
                  </p>
                  <h4 className="font-serif text-base font-semibold text-charcoal">
                    Pick food for {activeRecipient.name}
                    {activeRecipient.dietType ? ` (${activeRecipient.dietType})` : ''}
                  </h4>
                  <p className="text-[11px] text-charcoal-muted">
                    {nearbyRestaurants.length} open kitchen(s) within 10 km of {activeRecipient.city}
                    {profile.allergens.length > 0
                      ? ` · excluding ${profile.allergens.map((a) => a.allergen).join(', ')}`
                      : ''}
                  </p>
                </div>
                <div className="relative w-full sm:w-56">
                  <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-charcoal-muted" />
                  <input
                    type="search"
                    value={dishQuery}
                    onChange={(e) => setDishQuery(e.target.value)}
                    placeholder={`Search in ${activeRecipient.city}...`}
                    className="w-full rounded-full border border-cream-border bg-cream/50 py-1.5 pl-8 pr-3 text-xs text-charcoal focus:border-orange-brand/50 focus:outline-none"
                  />
                </div>
              </div>

              {searchError && (
                <p className="rounded-xl bg-red-50 px-3 py-2 text-xs text-red-700">{searchError}</p>
              )}

              {isSearching ? (
                <p className="text-xs text-charcoal-muted">
                  Searching open kitchens near {activeRecipient.city}...
                </p>
              ) : nearbyDishes.length > 0 ? (
                <div className="grid gap-2.5 sm:grid-cols-2">
                  {nearbyDishes.map((dish) => (
                    <div
                      key={dish.id}
                      className="flex items-center gap-3 rounded-xl border border-cream-border bg-cream/35 p-2.5"
                    >
                      <img
                        src={dish.image}
                        alt={dish.name}
                        className="h-12 w-12 shrink-0 rounded-lg object-cover"
                      />
                      <div className="min-w-0 flex-1">
                        <div className="flex items-center gap-1.5">
                          <DietBadge vegType={dish.vegType} compact />
                          <span className="truncate font-serif text-sm font-semibold text-charcoal">
                            {dish.name}
                          </span>
                        </div>
                        <p className="truncate text-[11px] text-charcoal-muted">
                          {dish.restaurantName} · {formatINR(dish.price)}
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={() => void addDishForRecipient(dish, activeRecipient.id)}
                        className="inline-flex shrink-0 items-center gap-1 rounded-full bg-orange-brand px-3 py-1.5 text-[11px] font-semibold text-white transition hover:bg-orange-hover"
                      >
                        <Plus className="h-3 w-3" />
                        Add
                      </button>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-xs text-charcoal-muted">
                  No matching dishes found within 10 km of {activeRecipient.city}. Try a broader
                  search.
                </p>
              )}
            </div>
          )}

          {/* Step 4: Proceed to Combined Cart / Checkout */}
          {cart.length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-forest px-5 py-3.5 text-cream">
              <div>
                <p className="text-[10px] font-semibold uppercase tracking-[0.14em] text-gold">
                  Combined group cart
                </p>
                <p className="text-sm font-semibold text-white">
                  {cart.reduce((sum, i) => sum + i.quantity, 0)} item(s) across{' '}
                  {new Set(cart.map((i) => i.destinationId)).size} destination(s)
                </p>
              </div>
              <div className="flex flex-wrap gap-2">
                <Link
                  to="/cart"
                  className="rounded-full border border-white/25 px-4 py-2 text-xs font-semibold text-cream transition hover:bg-white/10"
                >
                  Review cart
                </Link>
                <Link
                  to="/checkout"
                  className="inline-flex items-center gap-1.5 rounded-full bg-orange-brand px-4 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-orange-hover"
                >
                  Combined checkout
                  <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

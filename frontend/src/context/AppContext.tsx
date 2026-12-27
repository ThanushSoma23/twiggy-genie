import { User as SupabaseUser } from '@supabase/supabase-js';
import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import {
  DISHES,
  INITIAL_ORDERS,
  INITIAL_PROFILE,
  LOCATIONS,
  RESTAURANTS,
  formatINR,
} from '../data/mockData';
import {
  APIRequestError,
  BackendCartSummary,
  BackendOrderPreviewResponse,
  IS_BACKEND_CONFIGURED,
  mapBackendCartItems,
  mapBackendDish,
  mapBackendOrder,
  mapBackendProfile,
  mapBackendRestaurant,
  mapProfileToUpdatePayload,
  normalizeCityForBackend,
  twiggyApi,
} from '../services/apiClient';
import { IS_SUPABASE_AUTH_CONFIGURED, supabase } from '../services/supabaseClient';
import {
  CartItem,
  ChatMessage,
  DeliveryDestination,
  DemoOrder,
  DietType,
  Dish,
  GroupOrderDraft,
  GroupRecipient,
  Restaurant,
  UserProfile,
} from '../types';

export interface AuthUserSummary {
  id: string;
  email: string | null;
  isAnonymous: boolean;
  fullName: string | null;
}

function toAuthUserSummary(user: SupabaseUser | null): AuthUserSummary | null {
  if (!user) return null;
  const metaName =
    typeof user.user_metadata?.full_name === 'string' && user.user_metadata.full_name.trim()
      ? user.user_metadata.full_name.trim()
      : null;
  return {
    id: user.id,
    email: user.email ?? null,
    isAnonymous: Boolean(user.is_anonymous),
    fullName: metaName,
  };
}

const STORAGE_KEYS = {
  cart: 'twiggy_genie_demo_cart_v1',
  profile: 'twiggy_genie_demo_profile_v1',
  orders: 'twiggy_genie_demo_orders_v1',
  location: 'twiggy_genie_demo_location_v1',
  destinations: 'twiggy_genie_destinations_v1',
  cartDestinations: 'twiggy_genie_cart_destinations_v1',
  groupOrder: 'twiggy_genie_group_order_v1',
  chat: 'twiggy_genie_demo_chat_v1',
  chatConversationId: 'twiggy_genie_chat_conversation_id_v1',
};

const DELIVERY_FEE = 40;
const TAX_RATE = 0.05;

const BACKEND_PROFILE_DEFAULTS: UserProfile = {
  fullName: 'Guest',
  initials: 'G',
  email: '',
  phone: '',
  defaultCity: 'Bengaluru',
  defaultAddress: '',
  dietType: 'nonveg',
  maxSpiceLevel: 3,
  defaultBudget: 500,
  allergens: [],
  notes: '',
};

function loadFromStorage<T>(key: string, fallback: T): T {
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return fallback;
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

function saveToStorage<T>(key: string, value: T): void {
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // Ignore storage quota errors in restricted contexts.
  }
}

const DEMO_INITIAL_CHAT: ChatMessage[] = [
  {
    id: 'msg-welcome',
    role: 'assistant',
    content:
      "Namaste! I'm Genie — your personal food companion. Tell me your mood, budget, spice level, or dietary preferences and I'll magically curate something delicious for you.",
    timestamp: new Date().toISOString(),
    disclaimer:
      'Frontend demonstration only — responses are generated locally using demo menu data.',
  },
];

const BACKEND_INITIAL_CHAT: ChatMessage[] = [
  {
    id: 'msg-welcome-live',
    role: 'assistant',
    content:
      "Namaste! I'm Genie — connected to the live Twiggy Genie backend. Tell me your craving, city, spice preference, diet, or budget and I'll search safe options from the live menu.",
    timestamp: new Date().toISOString(),
    disclaimer:
      'Dietary and allergen checks rely solely on declared dataset metadata. They cannot guarantee medical safety or absence of undeclared kitchen cross-contamination.',
  },
];

function buildDemoGenieReply(input: string, profile: UserProfile): ChatMessage {
  const lower = input.toLowerCase();
  const excluded = new Set(profile.allergens.map((a) => a.allergen.toLowerCase()));

  let pool = DISHES.filter((d) => {
    if (d.allergens.some((a) => excluded.has(a.toLowerCase()))) return false;
    if (profile.dietType === 'jain' && (!d.jainFriendly || d.vegType !== 'veg')) return false;
    if (profile.dietType === 'veg' && d.vegType !== 'veg') return false;
    if (profile.dietType === 'egg' && d.vegType === 'nonveg') return false;
    return true;
  });

  let intro = "Here are a few hand-picked favourites I think you'll love right now:";

  if (lower.includes('spicy') || lower.includes('fiery') || lower.includes('hot')) {
    pool = pool.filter((d) => d.spiceLevel >= 3).sort((a, b) => b.spiceLevel - a.spiceLevel);
    intro = 'Turning up the warmth! These boldly spiced dishes pack plenty of flavour:';
  } else if (lower.includes('kerala') && (lower.includes('veg') || lower.includes('vegetarian'))) {
    pool = pool.filter((d) => d.cuisine === 'Kerala' && d.vegType === 'veg');
    intro = 'Fresh off the banana leaf — here are the finest Kerala vegetarian meals for you:';
  } else if (lower.includes('kerala') || lower.includes('sadya')) {
    pool = pool.filter((d) => d.cuisine === 'Kerala' || d.cuisine === 'South Indian');
    intro = 'Bringing a taste of Kerala right to your table:';
  } else if (lower.includes('jain')) {
    pool = pool.filter((d) => d.jainFriendly);
    intro = 'These dishes are prepared strictly without onion or garlic (Jain-friendly):';
  } else if (lower.includes('under') || lower.includes('200') || lower.includes('budget')) {
    const match = lower.match(/\d{2,4}/);
    const maxPrice = match ? Number(match[0]) : 200;
    pool = pool.filter((d) => d.price <= maxPrice).sort((a, b) => a.price - b.price);
    intro = `Smart and delicious picks under ${formatINR(maxPrice)}:`;
  } else if (lower.includes('chaat') || lower.includes('snack') || lower.includes('street')) {
    pool = pool.filter((d) => d.cuisine === 'Street Food');
    intro = 'Crisp, tangy, and irresistibly good — our evening street-food favourites:';
  } else if (lower.includes('biryani') || lower.includes('north')) {
    pool = pool.filter((d) => d.cuisine === 'Biryani' || d.cuisine === 'North Indian');
    intro = 'Slow-simmered comfort straight from the copper handi:';
  } else {
    if (profile.dietType === 'veg') pool = pool.filter((d) => d.vegType === 'veg');
    if (profile.dietType === 'jain') pool = pool.filter((d) => d.jainFriendly);
    pool = pool.filter((d) => d.isPopular || d.isRecommended || d.isTodayCraving);
  }

  const picks = pool.slice(0, 3);
  if (picks.length === 0) {
    return {
      id: `msg-${Date.now()}-a`,
      role: 'assistant',
      content:
        'I could not find an exact demo match with your current allergy filters, so try exploring a slightly wider budget or cuisine!',
      timestamp: new Date().toISOString(),
      disclaimer:
        'Local frontend demo mode. Saved allergies are checked against demo metadata only.',
    };
  }

  const allergyNote =
    profile.allergens.length > 0
      ? ` (respecting your saved exclusion: ${profile.allergens.map((a) => a.allergen).join(', ')})`
      : '';

  return {
    id: `msg-${Date.now()}-a`,
    role: 'assistant',
    content: `${intro}${allergyNote}`,
    timestamp: new Date().toISOString(),
    suggestedDishIds: picks.map((d) => d.id),
    disclaimer:
      'Local frontend demo response — connect VITE_API_BASE_URL to enable live FastAPI Genie AI.',
  };
}

function getErrorMessage(err: unknown, fallback: string): string {
  if (err instanceof APIRequestError) return err.message;
  if (err instanceof Error && err.message) return err.message;
  return fallback;
}

interface ToastState {
  message: string;
  tone: 'success' | 'info' | 'warning';
}

interface ConfirmOrderParams {
  orderId: string;
  confirmationToken: string;
  idempotencyKey: string;
  highValueConfirmed: boolean;
  deliveryAddress?: string;
}

interface AppContextValue {
  isBackendConnected: boolean;
  isAuthConfigured: boolean;
  isAuthReady: boolean;
  authUser: AuthUserSummary | null;
  isAuthenticated: boolean;
  isAnonymous: boolean;
  anonymousAuthDisabled: boolean;
  authModalOpen: boolean;
  authModalMode: 'signin' | 'signup';
  openAuthModal: (mode?: 'signin' | 'signup') => void;
  closeAuthModal: () => void;
  signIn: (email: string, password: string) => Promise<{ error: string | null }>;
  signUp: (
    email: string,
    password: string,
    fullName?: string,
  ) => Promise<{
    error: string | null;
    needsEmailConfirmation: boolean;
    upgradedFromGuest: boolean;
  }>;
  signOut: () => Promise<void>;
  location: string;
  availableLocations: string[];
  availableCuisines: string[];
  setLocation: (loc: string) => void;
  deliveryDestinations: DeliveryDestination[];
  activeDestinationId: string;
  activeDestination: DeliveryDestination | null;
  setActiveDestination: (id: string) => void;
  addDeliveryDestination: (input: {
    label: string;
    city: string;
    address?: string;
    lat?: number | null;
    lng?: number | null;
  }) => DeliveryDestination;
  updateDeliveryDestinationAddress: (id: string, address: string) => void;
  assignCartItemDestination: (dishId: string, destinationId: string) => void;
  groupOrder: GroupOrderDraft | null;
  startGroupOrder: (name: string, occasion: string) => GroupOrderDraft;
  updateGroupMeta: (name: string, occasion: string) => void;
  addGroupRecipient: (input: {
    name: string;
    phone?: string;
    city: string;
    address: string;
    instructions?: string;
    lat?: number | null;
    lng?: number | null;
    dietType?: DietType | null;
  }) => GroupRecipient;
  updateGroupRecipient: (id: string, updates: Partial<Omit<GroupRecipient, 'id'>>) => void;
  removeGroupRecipient: (id: string) => void;
  selectGroupRecipient: (id: string) => void;
  clearGroupOrder: () => void;
  addDishForRecipient: (dish: Dish, recipientId: string, quantity?: number) => Promise<void>;
  userGpsCoords: { lat: number; lng: number } | null;
  gpsStatus: 'idle' | 'granted' | 'denied' | 'unavailable';
  requestGpsLocation: () => void;
  globalSearch: string;
  setGlobalSearch: (q: string) => void;
  restaurants: Restaurant[];
  dishes: Dish[];
  getRestaurantById: (id: string) => Restaurant | undefined;
  registerDishes: (items: Dish[]) => void;
  isLoadingCatalog: boolean;
  catalogError: string | null;
  safetyDisclaimer: string | null;
  cart: CartItem[];
  cartCount: number;
  cartRestaurantId: string | null;
  cartRestaurantName: string | null;
  cartValidationErrors: string[];
  isCartBusy: boolean;
  subtotal: number;
  deliveryFee: number;
  tax: number;
  totalAmount: number;
  addToCart: (dish: Dish, quantity?: number) => Promise<void>;
  updateQuantity: (dishId: string, quantity: number) => Promise<void>;
  removeFromCart: (dishId: string) => Promise<void>;
  clearCart: () => Promise<void>;
  refreshCart: () => Promise<void>;
  profile: UserProfile;
  isLoadingProfile: boolean;
  isSavingProfile: boolean;
  updateProfile: (next: UserProfile) => Promise<boolean>;
  orders: DemoOrder[];
  isLoadingOrders: boolean;
  ordersError: string | null;
  refreshOrders: () => Promise<void>;
  placeDemoOrder: (deliveryAddress: string, paymentMethod: string) => DemoOrder | null;
  previewOrder: (deliveryAddress: string) => Promise<BackendOrderPreviewResponse>;
  confirmOrder: (params: ConfirmOrderParams) => Promise<DemoOrder>;
  confirmOrderAll: (params: ConfirmOrderParams) => Promise<DemoOrder[]>;
  reorder: (order: DemoOrder) => Promise<boolean>;
  chatMessages: ChatMessage[];
  chatExploreMode: 'veg' | 'nonveg';
  setChatExploreMode: (mode: 'veg' | 'nonveg') => void;
  isSendingChat: boolean;
  sendChatMessage: (text: string) => Promise<void>;
  resetChat: () => void;
  toast: ToastState | null;
  showToast: (message: string, tone?: ToastState['tone']) => void;
  dismissToast: () => void;
}

const AppContext = createContext<AppContextValue | undefined>(undefined);

export function AppStateProvider({ children }: { children: React.ReactNode }) {
  const [location, setLocationState] = useState<string>(() =>
    loadFromStorage(
      STORAGE_KEYS.location,
      IS_BACKEND_CONFIGURED ? 'Bengaluru' : LOCATIONS[0],
    ),
  );
  const [deliveryDestinations, setDeliveryDestinations] = useState<DeliveryDestination[]>(() => {
    const saved = loadFromStorage<DeliveryDestination[]>(STORAGE_KEYS.destinations, []);
    if (saved.length > 0) return saved;
    const initCity = loadFromStorage(
      STORAGE_KEYS.location,
      IS_BACKEND_CONFIGURED ? 'Bengaluru' : LOCATIONS[0],
    );
    return [{ id: 'dest-primary', label: 'My location', city: initCity, address: '', isPrimary: true }];
  });
  const [activeDestinationId, setActiveDestinationId] = useState<string>('dest-primary');
  const [cartItemDestinations, setCartItemDestinations] = useState<Record<string, string>>(() =>
    loadFromStorage<Record<string, string>>(STORAGE_KEYS.cartDestinations, {}),
  );
  const cartItemDestinationsRef = useRef<Record<string, string>>(cartItemDestinations);
  const activeDestinationIdRef = useRef<string>(activeDestinationId);
  useEffect(() => {
    cartItemDestinationsRef.current = cartItemDestinations;
  }, [cartItemDestinations]);
  useEffect(() => {
    activeDestinationIdRef.current = activeDestinationId;
  }, [activeDestinationId]);
  const [groupOrder, setGroupOrder] = useState<GroupOrderDraft | null>(() =>
    loadFromStorage<GroupOrderDraft | null>(STORAGE_KEYS.groupOrder, null),
  );
  const [userGpsCoords, setUserGpsCoords] = useState<{ lat: number; lng: number } | null>(null);
  const [gpsStatus, setGpsStatus] = useState<'idle' | 'granted' | 'denied' | 'unavailable'>('idle');
  const [globalSearch, setGlobalSearch] = useState('');

  const [restaurants, setRestaurants] = useState<Restaurant[]>(
    IS_BACKEND_CONFIGURED ? [] : RESTAURANTS,
  );
  const [dishes, setDishes] = useState<Dish[]>(IS_BACKEND_CONFIGURED ? [] : DISHES);
  const [isLoadingCatalog, setIsLoadingCatalog] = useState<boolean>(IS_BACKEND_CONFIGURED);
  const [catalogError, setCatalogError] = useState<string | null>(null);
  const [safetyDisclaimer, setSafetyDisclaimer] = useState<string | null>(null);

  const [cart, setCart] = useState<CartItem[]>(() =>
    IS_BACKEND_CONFIGURED ? [] : loadFromStorage(STORAGE_KEYS.cart, []),
  );
  const [backendSubtotal, setBackendSubtotal] = useState<number | null>(null);
  const [backendCartRestaurantId, setBackendCartRestaurantId] = useState<string | null>(null);
  const [cartValidationErrors, setCartValidationErrors] = useState<string[]>([]);
  const [isCartBusy, setIsCartBusy] = useState<boolean>(false);

  const [profile, setProfile] = useState<UserProfile>(() =>
    IS_BACKEND_CONFIGURED
      ? BACKEND_PROFILE_DEFAULTS
      : loadFromStorage(STORAGE_KEYS.profile, INITIAL_PROFILE),
  );
  const [isLoadingProfile, setIsLoadingProfile] = useState<boolean>(IS_BACKEND_CONFIGURED);
  const [isSavingProfile, setIsSavingProfile] = useState<boolean>(false);

  const [orders, setOrders] = useState<DemoOrder[]>(() =>
    IS_BACKEND_CONFIGURED ? [] : loadFromStorage(STORAGE_KEYS.orders, INITIAL_ORDERS),
  );
  const [isLoadingOrders, setIsLoadingOrders] = useState<boolean>(IS_BACKEND_CONFIGURED);
  const [ordersError, setOrdersError] = useState<string | null>(null);

  const [chatMessages, setChatMessages] = useState<ChatMessage[]>(() =>
    IS_BACKEND_CONFIGURED
      ? BACKEND_INITIAL_CHAT
      : loadFromStorage(STORAGE_KEYS.chat, DEMO_INITIAL_CHAT),
  );
  const [chatExploreMode, setChatExploreModeState] = useState<'veg' | 'nonveg'>(() => {
    const initialProfile = IS_BACKEND_CONFIGURED
      ? BACKEND_PROFILE_DEFAULTS
      : loadFromStorage(STORAGE_KEYS.profile, INITIAL_PROFILE);
    return initialProfile.dietType === 'veg' || initialProfile.dietType === 'jain'
      ? 'veg'
      : 'nonveg';
  });
  const hasUserToggledExploreModeRef = useRef<boolean>(false);
  const [conversationId, setConversationId] = useState<string | null>(() =>
    IS_BACKEND_CONFIGURED
      ? loadFromStorage<string | null>(STORAGE_KEYS.chatConversationId, null)
      : null,
  );
  const [isSendingChat, setIsSendingChat] = useState<boolean>(false);
  const [toast, setToast] = useState<ToastState | null>(null);

  const isAuthConfigured = IS_BACKEND_CONFIGURED && IS_SUPABASE_AUTH_CONFIGURED;
  const [isAuthReady, setIsAuthReady] = useState<boolean>(!isAuthConfigured);
  const [authUser, setAuthUser] = useState<AuthUserSummary | null>(null);
  const [anonymousAuthDisabled, setAnonymousAuthDisabled] = useState<boolean>(false);
  const [authModalOpen, setAuthModalOpen] = useState<boolean>(false);
  const [authModalMode, setAuthModalMode] = useState<'signin' | 'signup'>('signin');
  const activeAuthUserIdRef = useRef<string | null>(null);

  const restaurantsByIdRef = useRef<Map<string, Restaurant>>(
    new Map((IS_BACKEND_CONFIGURED ? [] : RESTAURANTS).map((r) => [r.id, r])),
  );
  const dishesByIdRef = useRef<Map<string, Dish>>(
    new Map((IS_BACKEND_CONFIGURED ? [] : DISHES).map((d) => [d.id, d])),
  );

  const registerDishes = useCallback((items: Dish[]) => {
    for (const item of items) {
      dishesByIdRef.current.set(item.id, item);
    }
  }, []);

  const getRestaurantById = useCallback(
    (id: string) => restaurantsByIdRef.current.get(id),
    [],
  );

  // Persist demo state only when running in local demo mode.
  useEffect(() => saveToStorage(STORAGE_KEYS.location, location), [location]);
  useEffect(
    () => saveToStorage(STORAGE_KEYS.destinations, deliveryDestinations),
    [deliveryDestinations],
  );
  useEffect(
    () => saveToStorage(STORAGE_KEYS.cartDestinations, cartItemDestinations),
    [cartItemDestinations],
  );
  useEffect(() => saveToStorage(STORAGE_KEYS.groupOrder, groupOrder), [groupOrder]);
  useEffect(() => {
    if (!IS_BACKEND_CONFIGURED) saveToStorage(STORAGE_KEYS.cart, cart);
  }, [cart]);
  useEffect(() => {
    if (!IS_BACKEND_CONFIGURED) saveToStorage(STORAGE_KEYS.profile, profile);
  }, [profile]);
  useEffect(() => {
    if (!IS_BACKEND_CONFIGURED) saveToStorage(STORAGE_KEYS.orders, orders);
  }, [orders]);
  useEffect(() => {
    if (!IS_BACKEND_CONFIGURED) saveToStorage(STORAGE_KEYS.chat, chatMessages);
  }, [chatMessages]);
  useEffect(() => {
    if (IS_BACKEND_CONFIGURED) saveToStorage(STORAGE_KEYS.chatConversationId, conversationId);
  }, [conversationId]);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 3600);
    return () => window.clearTimeout(timer);
  }, [toast]);

  const showToast = useCallback((message: string, tone: ToastState['tone'] = 'success') => {
    setToast({ message, tone });
  }, []);

  const dismissToast = useCallback(() => setToast(null), []);

  const openAuthModal = useCallback((mode: 'signin' | 'signup' = 'signin') => {
    setAuthModalMode(mode);
    setAuthModalOpen(true);
  }, []);

  const closeAuthModal = useCallback(() => setAuthModalOpen(false), []);

  const setChatExploreMode = useCallback((mode: 'veg' | 'nonveg') => {
    hasUserToggledExploreModeRef.current = true;
    setChatExploreModeState(mode);
  }, []);

  const resetUserScopedState = useCallback(() => {
    setProfile(BACKEND_PROFILE_DEFAULTS);
    setCart([]);
    setBackendSubtotal(null);
    setBackendCartRestaurantId(null);
    setCartValidationErrors([]);
    setOrders([]);
    setOrdersError(null);
    setChatMessages(BACKEND_INITIAL_CHAT);
    setConversationId(null);
    hasUserToggledExploreModeRef.current = false;
    setChatExploreModeState('nonveg');
  }, []);

  const applyCartSummary = useCallback(
    async (summary: BackendCartSummary) => {
      const missingIds = summary.cart.items
        .map((i) => i.dish_id)
        .filter((id) => !dishesByIdRef.current.has(id));

      const restaurantIdsToHydrate = Array.from(
        new Set(
          [
            ...(summary.restaurant_ids ?? []),
            ...(summary.cart.restaurant_id ? [summary.cart.restaurant_id] : []),
          ].filter(Boolean),
        ),
      );
      if (missingIds.length > 0 && restaurantIdsToHydrate.length > 0) {
        await Promise.allSettled(
          restaurantIdsToHydrate.map(async (rid) => {
            try {
              let rest = restaurantsByIdRef.current.get(rid);
              if (!rest) {
                try {
                  const detail = await twiggyApi.getRestaurant(rid);
                  rest = mapBackendRestaurant(detail);
                  restaurantsByIdRef.current.set(rid, rest);
                  setRestaurants((prev) =>
                    prev.some((r) => r.id === rest!.id) ? prev : [...prev, rest!],
                  );
                } catch {
                  // Catalog hydration will resolve restaurant metadata once loaded.
                }
              }
              const menu = await twiggyApi.getRestaurantMenu(
                rid,
                new URLSearchParams({ only_available: 'false' }),
              );
              for (const rawDish of menu.items) {
                dishesByIdRef.current.set(rawDish.id, mapBackendDish(rawDish, rest));
              }
            } catch {
              // Keep safe fallback mapping if menu hydration fails.
            }
          }),
        );
      }

      setCart(
        mapBackendCartItems(summary, dishesByIdRef.current, restaurantsByIdRef.current).map(
          (item) => ({
            ...item,
            destinationId:
              cartItemDestinationsRef.current[item.dish.id] ||
              activeDestinationIdRef.current ||
              'dest-primary',
          }),
        ),
      );
      setBackendSubtotal(Number(summary.subtotal));
      setBackendCartRestaurantId(summary.cart.restaurant_id);
      setCartValidationErrors(summary.validation_errors ?? []);
      if (summary.safety_disclaimer) setSafetyDisclaimer(summary.safety_disclaimer);
    },
    [],
  );

  const loadUserScopedData = useCallback(async () => {
    if (!IS_BACKEND_CONFIGURED) return;
    setIsLoadingProfile(true);
    setIsLoadingOrders(true);
    setOrdersError(null);

    const [profileRes, cartRes, ordersRes] = await Promise.allSettled([
      twiggyApi.getProfile(),
      twiggyApi.getCart(),
      twiggyApi.listOrders(50, 0),
    ]);

    if (profileRes.status === 'fulfilled') {
      const mappedProfile = mapBackendProfile(profileRes.value, BACKEND_PROFILE_DEFAULTS);
      setProfile(mappedProfile);
      if (!hasUserToggledExploreModeRef.current) {
        setChatExploreModeState(
          mappedProfile.dietType === 'veg' || mappedProfile.dietType === 'jain'
            ? 'veg'
            : 'nonveg',
        );
      }
    } else if (profileRes.reason instanceof APIRequestError && profileRes.reason.status !== 401) {
      showToast(profileRes.reason.message, 'warning');
    }
    setIsLoadingProfile(false);

    if (cartRes.status === 'fulfilled') {
      await applyCartSummary(cartRes.value);
    }

    if (ordersRes.status === 'fulfilled') {
      setOrders(
        ordersRes.value.items.map((o) => mapBackendOrder(o, restaurantsByIdRef.current)),
      );
    } else if (ordersRes.reason instanceof APIRequestError && ordersRes.reason.status !== 401) {
      setOrdersError(getErrorMessage(ordersRes.reason, 'Failed to load order history.'));
    }
    setIsLoadingOrders(false);
  }, [applyCartSummary, showToast]);

  // Bootstrap public catalog immediately when backend is configured.
  useEffect(() => {
    if (!IS_BACKEND_CONFIGURED) return;
    let cancelled = false;

    async function bootstrapCatalog() {
      setIsLoadingCatalog(true);
      setCatalogError(null);

      const restParams = new URLSearchParams({ limit: '200' });
      const dishParams = new URLSearchParams({ limit: '200', sort_by: 'rating' });

      const [restRes, dishRes] = await Promise.allSettled([
        twiggyApi.listRestaurants(restParams),
        twiggyApi.searchDishes(dishParams),
      ]);

      if (cancelled) return;

      if (restRes.status === 'fulfilled') {
        const mappedRestaurants = restRes.value.items.map(mapBackendRestaurant);
        const restMap = new Map(mappedRestaurants.map((r) => [r.id, r]));
        restaurantsByIdRef.current = restMap;
        setRestaurants(mappedRestaurants);

        // Backfill real restaurant names onto any cart items, cached dishes, or orders
        // that arrived before the restaurant catalog finished hydrating.
        for (const [dishId, cachedDish] of dishesByIdRef.current.entries()) {
          const rest = restMap.get(cachedDish.restaurantId);
          if (rest && cachedDish.restaurantName !== rest.name) {
            dishesByIdRef.current.set(dishId, {
              ...cachedDish,
              restaurantName: rest.name,
              cuisine: rest.cuisine,
              category: rest.cuisine,
            });
          }
        }
        setCart((prev) =>
          prev.map((item) => {
            const rest = restMap.get(item.dish.restaurantId);
            if (!rest || item.dish.restaurantName === rest.name) return item;
            return {
              ...item,
              dish: { ...item.dish, restaurantName: rest.name },
            };
          }),
        );
        setOrders((prev) =>
          prev.map((ord) => {
            const rest = restMap.get(ord.restaurantId);
            if (!rest || ord.restaurantName === rest.name) return ord;
            return { ...ord, restaurantName: rest.name, restaurantImage: rest.image };
          }),
        );

        const backendCities = Array.from(new Set(mappedRestaurants.map((r) => r.city))).sort();
        if (backendCities.length > 0) {
          setLocationState((prev) => {
            const normalized = normalizeCityForBackend(prev);
            return backendCities.includes(normalized) ? normalized : backendCities[0];
          });
        }
      } else {
        setCatalogError(getErrorMessage(restRes.reason, 'Failed to load restaurants.'));
      }

      if (dishRes.status === 'fulfilled') {
        const mappedDishes = dishRes.value.items.map((d) =>
          mapBackendDish(d, restaurantsByIdRef.current.get(d.restaurant_id)),
        );
        for (const d of mappedDishes) {
          dishesByIdRef.current.set(d.id, d);
        }
        setDishes(mappedDishes);
        if (dishRes.value.safety_disclaimer) {
          setSafetyDisclaimer(dishRes.value.safety_disclaimer);
        }
      } else {
        setCatalogError((prev) => prev || getErrorMessage(dishRes.reason, 'Failed to load dishes.'));
      }

      setIsLoadingCatalog(false);
    }

    void bootstrapCatalog();
    return () => {
      cancelled = true;
    };
  }, []);

  // Bootstrap Supabase Auth session (restoring persisted session or starting guest auth).
  useEffect(() => {
    if (!isAuthConfigured || !supabase) {
      setIsAuthReady(true);
      setIsLoadingProfile(false);
      setIsLoadingOrders(false);
      return;
    }

    const client = supabase;
    let cancelled = false;

    async function initAuth() {
      try {
        const { data } = await client.auth.getSession();
        let currentSession = data.session;

        if (!currentSession) {
          const anon = await client.auth.signInAnonymously();
          if (anon.error) {
            const msg = anon.error.message.toLowerCase();
            if (msg.includes('anonymous') && (msg.includes('disabled') || msg.includes('provider'))) {
              if (!cancelled) setAnonymousAuthDisabled(true);
            }
          } else {
            currentSession = anon.data.session;
          }
        }

        if (cancelled) return;
        const summary = toAuthUserSummary(currentSession?.user ?? null);
        activeAuthUserIdRef.current = summary?.id ?? null;
        setAuthUser(summary);

        if (summary) {
          await loadUserScopedData();
        } else {
          setIsLoadingProfile(false);
          setIsLoadingOrders(false);
        }
      } catch {
        if (!cancelled) {
          setIsLoadingProfile(false);
          setIsLoadingOrders(false);
        }
      } finally {
        if (!cancelled) setIsAuthReady(true);
      }
    }

    void initAuth();

    const { data: subscription } = client.auth.onAuthStateChange((event, session) => {
      if (cancelled) return;
      const summary = toAuthUserSummary(session?.user ?? null);
      const prevId = activeAuthUserIdRef.current;
      activeAuthUserIdRef.current = summary?.id ?? null;
      setAuthUser(summary);

      if (event === 'SIGNED_OUT' || !summary) {
        resetUserScopedState();
        return;
      }

      if (event === 'SIGNED_IN' || event === 'USER_UPDATED' || prevId !== summary.id) {
        void loadUserScopedData();
      }
    });

    return () => {
      cancelled = true;
      subscription.subscription.unsubscribe();
    };
  }, [isAuthConfigured, loadUserScopedData, resetUserScopedState]);

  const requireAuthForAction = useCallback((): boolean => {
    if (!isAuthConfigured) return true;
    if (authUser) return true;
    showToast('Please sign in or create an account to continue.', 'info');
    openAuthModal('signin');
    return false;
  }, [authUser, isAuthConfigured, openAuthModal, showToast]);

  const signIn = useCallback(
    async (email: string, password: string): Promise<{ error: string | null }> => {
      if (!supabase) return { error: 'Supabase Auth is not configured.' };
      const { error } = await supabase.auth.signInWithPassword({
        email: email.trim(),
        password,
      });
      if (error) return { error: error.message };
      setAuthModalOpen(false);
      showToast('Welcome back! Signed in successfully.');
      return { error: null };
    },
    [showToast],
  );

  const signUp = useCallback(
    async (
      email: string,
      password: string,
      fullName?: string,
    ): Promise<{
      error: string | null;
      needsEmailConfirmation: boolean;
      upgradedFromGuest: boolean;
    }> => {
      if (!supabase) {
        return {
          error: 'Supabase Auth is not configured.',
          needsEmailConfirmation: false,
          upgradedFromGuest: false,
        };
      }
      const cleanedEmail = email.trim();
      const cleanedName = fullName?.trim() || undefined;
      const metadata = cleanedName ? { full_name: cleanedName } : undefined;

      // Seamless guest -> registered account conversion preserves the exact same user.id,
      // keeping the active guest cart, dietary profile, allergens, and order history intact.
      if (authUser?.isAnonymous) {
        const { data, error } = await supabase.auth.updateUser({
          email: cleanedEmail,
          password,
          data: metadata,
        });
        if (error) {
          return { error: error.message, needsEmailConfirmation: false, upgradedFromGuest: false };
        }
        const stillNeedsConfirm = !data.user?.email_confirmed_at;
        if (cleanedName) {
          try {
            const saved = await twiggyApi.updateProfile(
              mapProfileToUpdatePayload({ ...profile, fullName: cleanedName }),
            );
            setProfile(mapBackendProfile(saved, { ...profile, fullName: cleanedName }));
          } catch {
            // Non-fatal: profile name can still be edited later.
          }
        }
        if (!stillNeedsConfirm) {
          setAuthModalOpen(false);
          showToast('Account upgraded! Your cart and preferences are preserved.');
        }
        return {
          error: null,
          needsEmailConfirmation: stillNeedsConfirm,
          upgradedFromGuest: true,
        };
      }

      const { data, error } = await supabase.auth.signUp({
        email: cleanedEmail,
        password,
        options: metadata ? { data: metadata } : undefined,
      });
      if (error) {
        return { error: error.message, needsEmailConfirmation: false, upgradedFromGuest: false };
      }

      const needsConfirm = !data.session;
      if (!needsConfirm) {
        setAuthModalOpen(false);
        showToast('Account created! Welcome to Twiggy Genie.');
      }
      return {
        error: null,
        needsEmailConfirmation: needsConfirm,
        upgradedFromGuest: false,
      };
    },
    [authUser, profile, showToast],
  );

  const signOut = useCallback(async () => {
    if (!supabase) return;
    await supabase.auth.signOut();
    activeAuthUserIdRef.current = null;
    setAuthUser(null);
    resetUserScopedState();
    showToast('Signed out.', 'info');

    // Attempt to start a fresh isolated anonymous guest session so browsing stays seamless.
    if (!anonymousAuthDisabled) {
      const anon = await supabase.auth.signInAnonymously();
      if (!anon.error && anon.data.session?.user) {
        const summary = toAuthUserSummary(anon.data.session.user);
        activeAuthUserIdRef.current = summary?.id ?? null;
        setAuthUser(summary);
      }
    }
  }, [anonymousAuthDisabled, resetUserScopedState, showToast]);

  const availableLocations = useMemo(() => {
    if (!IS_BACKEND_CONFIGURED) return LOCATIONS;
    const cities = Array.from(new Set(restaurants.map((r) => r.city))).sort();
    return cities.length > 0 ? cities : ['Bengaluru', 'Chennai', 'Delhi', 'Hyderabad', 'Mumbai', 'Pune'];
  }, [restaurants]);

  const availableCuisines = useMemo(() => {
    if (!IS_BACKEND_CONFIGURED) return [];
    return Array.from(new Set(restaurants.map((r) => r.cuisine))).sort();
  }, [restaurants]);

  const activeDestination = useMemo(
    () =>
      deliveryDestinations.find((d) => d.id === activeDestinationId) ??
      deliveryDestinations[0] ??
      null,
    [activeDestinationId, deliveryDestinations],
  );

  const setActiveDestination = useCallback(
    (id: string) => {
      const target = deliveryDestinations.find((d) => d.id === id);
      if (!target) return;
      setActiveDestinationId(id);
      setLocationState(target.city);
      showToast(`Browsing near ${target.label} (${target.city}). Cart items kept.`, 'info');
    },
    [deliveryDestinations, showToast],
  );

  const addDeliveryDestination = useCallback(
    (input: {
      label: string;
      city: string;
      address?: string;
      lat?: number | null;
      lng?: number | null;
    }): DeliveryDestination => {
      const cleanedCity = normalizeCityForBackend(input.city) || input.city.trim();
      const next: DeliveryDestination = {
        id: `dest-${Date.now().toString(36)}`,
        label: input.label.trim() || `Destination (${cleanedCity})`,
        city: cleanedCity,
        address: (input.address ?? '').trim(),
        lat: input.lat ?? null,
        lng: input.lng ?? null,
        isPrimary: false,
      };
      setDeliveryDestinations((prev) => [...prev, next]);
      setActiveDestinationId(next.id);
      setLocationState(cleanedCity);
      showToast(`Added destination: ${next.label} (${next.city}).`, 'info');
      return next;
    },
    [showToast],
  );

  const updateDeliveryDestinationAddress = useCallback((id: string, address: string) => {
    setDeliveryDestinations((prev) =>
      prev.map((d) => (d.id === id ? { ...d, address } : d)),
    );
  }, []);

  const assignCartItemDestination = useCallback((dishId: string, destinationId: string) => {
    setCartItemDestinations((prev) => ({ ...prev, [dishId]: destinationId }));
    setCart((prev) =>
      prev.map((item) =>
        item.dish.id === dishId ? { ...item, destinationId } : item,
      ),
    );
  }, []);

  const startGroupOrder = useCallback(
    (name: string, occasion: string): GroupOrderDraft => {
      const draft: GroupOrderDraft = {
        id: `grp-${Date.now().toString(36)}`,
        name: name.trim(),
        occasion: occasion.trim() || 'Celebration',
        activeRecipientId: null,
        recipients: [],
        status: 'draft',
      };
      setGroupOrder(draft);
      showToast(`Created group order: ${draft.name}.`);
      return draft;
    },
    [showToast],
  );

  const updateGroupMeta = useCallback((name: string, occasion: string) => {
    setGroupOrder((prev) =>
      prev ? { ...prev, name: name.trim() || prev.name, occasion: occasion.trim() || prev.occasion } : prev,
    );
  }, []);

  const addGroupRecipient = useCallback(
    (input: {
      name: string;
      phone?: string;
      city: string;
      address: string;
      instructions?: string;
      lat?: number | null;
      lng?: number | null;
      dietType?: DietType | null;
    }): GroupRecipient => {
      const cleanedCity = normalizeCityForBackend(input.city) || input.city.trim();
      const recipient: GroupRecipient = {
        id: `rcp-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`,
        name: input.name.trim(),
        phone: (input.phone ?? '').trim(),
        city: cleanedCity,
        address: input.address.trim(),
        instructions: (input.instructions ?? '').trim(),
        lat: input.lat ?? null,
        lng: input.lng ?? null,
        dietType: input.dietType ?? null,
      };
      const dest: DeliveryDestination = {
        id: recipient.id,
        label: `${recipient.name}`,
        city: cleanedCity,
        address: recipient.address,
        lat: recipient.lat,
        lng: recipient.lng,
        isPrimary: false,
        recipientName: recipient.name,
        recipientPhone: recipient.phone,
        deliveryInstructions: recipient.instructions,
      };
      setDeliveryDestinations((prev) => [...prev, dest]);
      setActiveDestinationId(dest.id);
      setLocationState(cleanedCity);
      setGroupOrder((prev) =>
        prev
          ? {
              ...prev,
              activeRecipientId: recipient.id,
              recipients: [...prev.recipients, recipient],
            }
          : prev,
      );
      showToast(`Added ${recipient.name} (${cleanedCity}).`, 'info');
      return recipient;
    },
    [showToast],
  );

  const updateGroupRecipient = useCallback(
    (id: string, updates: Partial<Omit<GroupRecipient, 'id'>>) => {
      const cleanedCity = updates.city
        ? normalizeCityForBackend(updates.city) || updates.city.trim()
        : undefined;
      setGroupOrder((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          recipients: prev.recipients.map((r) =>
            r.id === id
              ? {
                  ...r,
                  ...updates,
                  ...(cleanedCity ? { city: cleanedCity } : {}),
                }
              : r,
          ),
        };
      });
      setDeliveryDestinations((prev) =>
        prev.map((d) =>
          d.id === id
            ? {
                ...d,
                ...(updates.name ? { label: updates.name, recipientName: updates.name } : {}),
                ...(updates.phone !== undefined ? { recipientPhone: updates.phone } : {}),
                ...(cleanedCity ? { city: cleanedCity } : {}),
                ...(updates.address !== undefined ? { address: updates.address } : {}),
                ...(updates.instructions !== undefined
                  ? { deliveryInstructions: updates.instructions }
                  : {}),
              }
            : d,
        ),
      );
      showToast('Recipient details updated.', 'info');
    },
    [showToast],
  );

  const removeGroupRecipient = useCallback(
    (id: string) => {
      setGroupOrder((prev) => {
        if (!prev) return prev;
        const remaining = prev.recipients.filter((r) => r.id !== id);
        return {
          ...prev,
          recipients: remaining,
          activeRecipientId:
            prev.activeRecipientId === id ? (remaining[0]?.id ?? null) : prev.activeRecipientId,
        };
      });
      setDeliveryDestinations((prev) => prev.filter((d) => d.id !== id));
      setCartItemDestinations((prev) => {
        const next = { ...prev };
        for (const [did, rid] of Object.entries(next)) {
          if (rid === id) delete next[did];
        }
        return next;
      });
      showToast('Recipient removed.', 'info');
    },
    [showToast],
  );

  const selectGroupRecipient = useCallback(
    (id: string) => {
      const target = groupOrder?.recipients.find((r) => r.id === id);
      if (!target) return;
      setGroupOrder((prev) => (prev ? { ...prev, activeRecipientId: target.id } : prev));
      setActiveDestinationId(target.id);
      activeDestinationIdRef.current = target.id;
      setLocationState(target.city);
      showToast(`Now ordering for ${target.name} (${target.city}).`, 'info');
    },
    [groupOrder, showToast],
  );

  const clearGroupOrder = useCallback(() => {
    setGroupOrder(null);
    showToast('Group order closed. Individual cart items remain intact.', 'info');
  }, [showToast]);

  const requestGpsLocation = useCallback(() => {
    if (typeof navigator === 'undefined' || !navigator.geolocation) {
      setGpsStatus('unavailable');
      showToast('GPS is unavailable in this browser. Using selected city.', 'info');
      return;
    }
    if (gpsStatus === 'denied') return;
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const coords = { lat: pos.coords.latitude, lng: pos.coords.longitude };
        setUserGpsCoords(coords);
        setGpsStatus('granted');
        setDeliveryDestinations((prev) =>
          prev.map((d) => (d.isPrimary ? { ...d, lat: coords.lat, lng: coords.lng } : d)),
        );
        showToast('Using your current GPS location for nearby kitchens.');
      },
      () => {
        setGpsStatus('denied');
        showToast('Location access denied. Using your manually selected city.', 'info');
      },
      { timeout: 8000, maximumAge: 300000 },
    );
  }, [gpsStatus, showToast]);

  const setLocation = useCallback(
    (loc: string) => {
      const cleaned = normalizeCityForBackend(loc) || loc;
      setLocationState(cleaned);
      setDeliveryDestinations((prev) =>
        prev.map((d) => (d.isPrimary ? { ...d, city: cleaned, lat: null, lng: null } : d)),
      );
      setActiveDestinationId('dest-primary');
      showToast(`Delivering to ${cleaned}. Existing cart items kept.`, 'info');
    },
    [showToast],
  );

  const refreshCart = useCallback(async () => {
    if (!IS_BACKEND_CONFIGURED || (isAuthConfigured && !authUser)) return;
    try {
      const summary = await twiggyApi.getCart();
      await applyCartSummary(summary);
    } catch (err) {
      showToast(getErrorMessage(err, 'Could not refresh cart.'), 'warning');
    }
  }, [applyCartSummary, authUser, isAuthConfigured, showToast]);

  const refreshOrders = useCallback(async () => {
    if (!IS_BACKEND_CONFIGURED || (isAuthConfigured && !authUser)) return;
    setIsLoadingOrders(true);
    setOrdersError(null);
    try {
      const res = await twiggyApi.listOrders(50, 0);
      setOrders(res.items.map((o) => mapBackendOrder(o, restaurantsByIdRef.current)));
    } catch (err) {
      setOrdersError(getErrorMessage(err, 'Could not load order history.'));
    } finally {
      setIsLoadingOrders(false);
    }
  }, [authUser, isAuthConfigured]);

  const addToCart = useCallback(
    async (dish: Dish, quantity = 1) => {
      if (!IS_BACKEND_CONFIGURED) {
        const restaurant = RESTAURANTS.find((r) => r.id === dish.restaurantId);
        if (restaurant && !restaurant.isOpen) {
          showToast(`${restaurant.name} is currently closed.`, 'warning');
          return;
        }
        const targetDestId = activeDestinationId || 'dest-primary';
        setCartItemDestinations((prev) =>
          prev[dish.id] ? prev : { ...prev, [dish.id]: targetDestId },
        );
        setCart((prev) => {
          const existing = prev.find((item) => item.dish.id === dish.id);
          if (existing) {
            showToast(`Updated ${dish.name} quantity in cart.`);
            return prev.map((item) =>
              item.dish.id === dish.id
                ? { ...item, quantity: Math.min(50, item.quantity + quantity) }
                : item,
            );
          }
          showToast(`Added ${dish.name} to cart.`);
          return [...prev, { dish, quantity, destinationId: targetDestId }];
        });
        return;
      }

      if (!requireAuthForAction()) return;
      const targetDestId = activeDestinationId || 'dest-primary';
      setCartItemDestinations((prev) =>
        prev[dish.id] ? prev : { ...prev, [dish.id]: targetDestId },
      );
      dishesByIdRef.current.set(dish.id, dish);
      setIsCartBusy(true);
      try {
        const summary = await twiggyApi.addCartItem({
          dish_id: dish.id,
          quantity,
        });
        await applyCartSummary(summary);
        showToast(`Added ${dish.name} to cart.`);
      } catch (err) {
        showToast(getErrorMessage(err, `Could not add ${dish.name} to cart.`), 'warning');
      } finally {
        setIsCartBusy(false);
      }
    },
    [applyCartSummary, requireAuthForAction, showToast],
  );

  const addDishForRecipient = useCallback(
    async (dish: Dish, recipientId: string, quantity = 1) => {
      cartItemDestinationsRef.current = {
        ...cartItemDestinationsRef.current,
        [dish.id]: recipientId,
      };
      activeDestinationIdRef.current = recipientId;
      setCartItemDestinations((prev) => ({ ...prev, [dish.id]: recipientId }));
      setActiveDestinationId(recipientId);
      if (!IS_BACKEND_CONFIGURED) {
        setCart((prev) => {
          const existing = prev.find((item) => item.dish.id === dish.id);
          if (existing) {
            return prev.map((item) =>
              item.dish.id === dish.id
                ? { ...item, quantity: Math.min(50, item.quantity + quantity), destinationId: recipientId }
                : item,
            );
          }
          return [...prev, { dish, quantity, destinationId: recipientId }];
        });
        showToast(`Added ${dish.name} for recipient.`);
        return;
      }
      if (!requireAuthForAction()) return;
      dishesByIdRef.current.set(dish.id, dish);
      setIsCartBusy(true);
      try {
        const summary = await twiggyApi.addCartItem({ dish_id: dish.id, quantity });
        await applyCartSummary(summary);
        assignCartItemDestination(dish.id, recipientId);
        const rcp = groupOrder?.recipients.find((r) => r.id === recipientId);
        showToast(`Added ${dish.name}${rcp ? ` for ${rcp.name}` : ''}.`);
      } catch (err) {
        showToast(getErrorMessage(err, `Could not add ${dish.name}.`), 'warning');
      } finally {
        setIsCartBusy(false);
      }
    },
    [applyCartSummary, assignCartItemDestination, groupOrder, requireAuthForAction, showToast],
  );

  const removeFromCart = useCallback(
    async (dishId: string) => {
      if (!IS_BACKEND_CONFIGURED) {
        setCart((prev) => prev.filter((item) => item.dish.id !== dishId));
        showToast('Removed item from cart.', 'info');
        return;
      }

      setIsCartBusy(true);
      try {
        const summary = await twiggyApi.removeCartItem(dishId);
        await applyCartSummary(summary);
        showToast('Removed item from cart.', 'info');
      } catch (err) {
        showToast(getErrorMessage(err, 'Could not remove item from cart.'), 'warning');
      } finally {
        setIsCartBusy(false);
      }
    },
    [applyCartSummary, requireAuthForAction, showToast],
  );

  const updateQuantity = useCallback(
    async (dishId: string, quantity: number) => {
      if (!IS_BACKEND_CONFIGURED) {
        setCart((prev) => {
          if (quantity <= 0) {
            return prev.filter((item) => item.dish.id !== dishId);
          }
          return prev.map((item) =>
            item.dish.id === dishId ? { ...item, quantity: Math.min(50, quantity) } : item,
          );
        });
        return;
      }

      if (quantity <= 0) {
        await removeFromCart(dishId);
        return;
      }

      setIsCartBusy(true);
      try {
        const summary = await twiggyApi.updateCartItem(dishId, {
          quantity: Math.min(50, quantity),
        });
        await applyCartSummary(summary);
      } catch (err) {
        showToast(getErrorMessage(err, 'Could not update item quantity.'), 'warning');
      } finally {
        setIsCartBusy(false);
      }
    },
    [applyCartSummary, removeFromCart, showToast],
  );

  const clearCart = useCallback(async () => {
    if (!IS_BACKEND_CONFIGURED) {
      setCart([]);
      return;
    }
    if (cart.length === 0) return;
    setIsCartBusy(true);
    try {
      let latestSummary: BackendCartSummary | null = null;
      for (const item of cart) {
        latestSummary = await twiggyApi.removeCartItem(item.itemId ?? item.dish.id);
      }
      if (latestSummary) {
        await applyCartSummary(latestSummary);
      } else {
        await refreshCart();
      }
      showToast('Cart cleared.', 'info');
    } catch (err) {
      showToast(getErrorMessage(err, 'Could not clear cart completely.'), 'warning');
      await refreshCart();
    } finally {
      setIsCartBusy(false);
    }
  }, [applyCartSummary, cart, refreshCart, showToast]);

  const cartCount = useMemo(() => cart.reduce((acc, item) => acc + item.quantity, 0), [cart]);
  const subtotal = useMemo(() => {
    if (IS_BACKEND_CONFIGURED && backendSubtotal !== null) return backendSubtotal;
    return cart.reduce((acc, item) => acc + item.dish.price * item.quantity, 0);
  }, [backendSubtotal, cart]);
  const cartRestaurantCount = useMemo(
    () => new Set(cart.map((item) => item.dish.restaurantId)).size,
    [cart],
  );
  const deliveryFee = cart.length > 0 ? DELIVERY_FEE * Math.max(1, cartRestaurantCount) : 0;
  const tax = cart.length > 0 ? Math.round(subtotal * TAX_RATE * 100) / 100 : 0;
  const totalAmount = subtotal + deliveryFee + tax;
  const cartRestaurantId =
    (IS_BACKEND_CONFIGURED ? backendCartRestaurantId : null) ??
    (cartRestaurantCount === 1 ? cart[0].dish.restaurantId : null);
  const cartRestaurantName = useMemo(() => {
    if (cartRestaurantCount > 1) {
      return `${cartRestaurantCount} restaurants`;
    }
    if (cartRestaurantId) {
      const rest = restaurantsByIdRef.current.get(cartRestaurantId);
      if (rest?.name) return rest.name;
    }
    const fallbackName = cart.length > 0 ? cart[0].dish.restaurantName : '';
    if (fallbackName && !/^R\d{3,}$/i.test(fallbackName)) {
      return fallbackName;
    }
    if (cart.length === 0) return null;
    return isLoadingCatalog ? 'Loading restaurant…' : 'Restaurant';
  }, [cart, cartRestaurantCount, cartRestaurantId, isLoadingCatalog, restaurants]);

  const updateProfile = useCallback(
    async (next: UserProfile): Promise<boolean> => {
      if (!IS_BACKEND_CONFIGURED) {
        const trimmedName = next.fullName.trim() || 'Guest';
        const initials = trimmedName
          .split(/\s+/)
          .map((p) => p[0])
          .join('')
          .slice(0, 1)
          .toUpperCase();
        setProfile({ ...next, fullName: trimmedName, initials });
        showToast('Profile preferences saved locally.');
        return true;
      }

      if (!requireAuthForAction()) return false;
      setIsSavingProfile(true);
      try {
        const saved = await twiggyApi.updateProfile(mapProfileToUpdatePayload(next));
        setProfile(mapBackendProfile(saved, { ...next }));
        showToast('Profile preferences saved to backend.');
        return true;
      } catch (err) {
        showToast(getErrorMessage(err, 'Failed to save profile preferences.'), 'warning');
        return false;
      } finally {
        setIsSavingProfile(false);
      }
    },
    [requireAuthForAction, showToast],
  );

  const placeDemoOrder = useCallback(
    (deliveryAddress: string, paymentMethod: string): DemoOrder | null => {
      if (cart.length === 0) return null;
      const restaurant = RESTAURANTS.find((r) => r.id === cart[0].dish.restaurantId);
      const newOrder: DemoOrder = {
        id: `ord-${Date.now()}`,
        orderNumber: `TG-2026-${Math.floor(1000 + Math.random() * 9000)}`,
        restaurantId: cart[0].dish.restaurantId,
        restaurantName: cart[0].dish.restaurantName,
        restaurantImage: restaurant?.image ?? cart[0].dish.image,
        status: 'confirmed',
        items: cart.map((item) => ({
          dishId: item.dish.id,
          name: item.dish.name,
          image: item.dish.image,
          quantity: item.quantity,
          unitPrice: item.dish.price,
          vegType: item.dish.vegType,
        })),
        subtotal,
        deliveryFee,
        tax,
        totalAmount,
        deliveryAddress,
        paymentMethod,
        etaMinutes: 28,
        createdAt: new Date().toISOString(),
      };
      setOrders((prev) => [newOrder, ...prev]);
      setCart([]);
      showToast(`Demo order ${newOrder.orderNumber} placed!`);
      return newOrder;
    },
    [cart, deliveryFee, showToast, subtotal, tax, totalAmount],
  );

  const previewOrder = useCallback(
    async (deliveryAddress: string) => {
      const destIds = new Set(
        cart.map((item) => item.destinationId || cartItemDestinations[item.dish.id] || 'dest-primary'),
      );
      const isGroupOrMultiDest = destIds.size > 1 || Boolean(groupOrder && groupOrder.recipients.length > 0);
      const destPayload = isGroupOrMultiDest
        ? Array.from(destIds).map((did) => {
            const rcp = groupOrder?.recipients.find((r) => r.id === did);
            const dest = deliveryDestinations.find((d) => d.id === did);
            const items = cart.filter(
              (item) =>
                (item.destinationId || cartItemDestinations[item.dish.id] || 'dest-primary') === did,
            );
            const resolvedAddr =
              rcp?.address?.trim() ||
              dest?.address?.trim() ||
              (dest?.isPrimary ? deliveryAddress : '') ||
              `${rcp?.city || dest?.city || location} delivery address`;
            return {
              destination_id: did,
              label: rcp ? `${rcp.name} (${rcp.city})` : dest?.label || dest?.city || 'Destination',
              recipient_name: rcp?.name ?? dest?.recipientName ?? null,
              recipient_phone: rcp?.phone ?? dest?.recipientPhone ?? null,
              city: rcp?.city ?? dest?.city ?? null,
              delivery_instructions: rcp?.instructions ?? dest?.deliveryInstructions ?? null,
              delivery_address: resolvedAddr,
              delivery_lat: rcp?.lat ?? dest?.lat ?? null,
              delivery_lng: rcp?.lng ?? dest?.lng ?? null,
              dish_ids: items.map((i) => i.dish.id),
            };
          })
        : undefined;
      const preview = await twiggyApi.previewOrder({
        delivery_address: deliveryAddress,
        group_order_id: groupOrder?.id ?? null,
        group_order_name: groupOrder?.name ?? null,
        group_occasion: groupOrder?.occasion ?? null,
        destinations: destPayload,
      });
      if (preview.safety_disclaimer) setSafetyDisclaimer(preview.safety_disclaimer);
      return preview;
    },
    [cart, cartItemDestinations, deliveryDestinations, groupOrder, location],
  );

  const confirmOrderAll = useCallback(
    async (params: ConfirmOrderParams): Promise<DemoOrder[]> => {
      const response = await twiggyApi.confirmOrder(
        {
          order_id: params.orderId,
          confirmation_token: params.confirmationToken,
          user_confirmed: true,
          high_value_confirmed: params.highValueConfirmed,
          delivery_address: params.deliveryAddress ?? null,
        },
        params.idempotencyKey,
      );
      const allOrders = (response.orders && response.orders.length > 0
        ? response.orders
        : [response.order]
      ).map((o) => mapBackendOrder(o, restaurantsByIdRef.current));
      const allIds = new Set(allOrders.map((o) => o.id));
      setOrders((prev) => [...allOrders, ...prev.filter((o) => !allIds.has(o.id))]);
      if (groupOrder) {
        setGroupOrder(null);
      }
      await refreshCart();
      const label =
        allOrders.length > 1
          ? `${allOrders.length} destination orders confirmed!`
          : response.replayed
            ? `Order ${allOrders[0].orderNumber} already confirmed.`
            : `Order ${allOrders[0].orderNumber} confirmed!`;
      showToast(label);
      return allOrders;
    },
    [groupOrder, refreshCart, showToast],
  );

  const confirmOrder = useCallback(
    async (params: ConfirmOrderParams): Promise<DemoOrder> => {
      const response = await twiggyApi.confirmOrder(
        {
          order_id: params.orderId,
          confirmation_token: params.confirmationToken,
          user_confirmed: true,
          high_value_confirmed: params.highValueConfirmed,
          delivery_address: params.deliveryAddress ?? null,
        },
        params.idempotencyKey,
      );
      const allOrders = (response.orders && response.orders.length > 0
        ? response.orders
        : [response.order]
      ).map((o) => mapBackendOrder(o, restaurantsByIdRef.current));
      const mapped = allOrders[0];
      const allIds = new Set(allOrders.map((o) => o.id));
      setOrders((prev) => [...allOrders, ...prev.filter((o) => !allIds.has(o.id))]);
      await refreshCart();
      const label =
        allOrders.length > 1
          ? `${allOrders.length} orders confirmed!`
          : response.replayed
            ? `Order ${mapped.orderNumber} already confirmed.`
            : `Order ${mapped.orderNumber} confirmed!`;
      showToast(label);
      return mapped;
    },
    [refreshCart, showToast],
  );

  const reorder = useCallback(
    async (order: DemoOrder): Promise<boolean> => {
      if (!IS_BACKEND_CONFIGURED) {
        const rebuilt: CartItem[] = [];
        for (const item of order.items) {
          const dish = DISHES.find((d) => d.id === item.dishId);
          if (dish) rebuilt.push({ dish, quantity: item.quantity });
        }
        if (rebuilt.length === 0) {
          showToast('Items from this order are no longer available.', 'warning');
          return false;
        }
        setCart(rebuilt);
        showToast(`Loaded ${order.restaurantName} items into your cart!`);
        return true;
      }

      setIsCartBusy(true);
      try {
        let latestSummary: BackendCartSummary | null = null;
        for (const item of order.items) {
          latestSummary = await twiggyApi.addCartItem({
            dish_id: item.dishId,
            quantity: item.quantity,
          });
        }
        if (latestSummary) {
          await applyCartSummary(latestSummary);
        } else {
          await refreshCart();
        }
        showToast(`Loaded ${order.restaurantName} items into your cart!`);
        return true;
      } catch (err) {
        showToast(getErrorMessage(err, 'Could not reorder items from this order.'), 'warning');
        await refreshCart();
        return false;
      } finally {
        setIsCartBusy(false);
      }
    },
    [applyCartSummary, refreshCart, showToast],
  );

  const sendChatMessage = useCallback(
    async (text: string) => {
      const cleaned = text.trim();
      if (!cleaned) return;
      const userMsg: ChatMessage = {
        id: `msg-${Date.now()}-u`,
        role: 'user',
        content: cleaned,
        timestamp: new Date().toISOString(),
      };

      if (!IS_BACKEND_CONFIGURED) {
        const effectiveProfile: UserProfile =
          chatExploreMode === 'veg' && profile.dietType !== 'jain'
            ? { ...profile, dietType: 'veg' }
            : chatExploreMode === 'nonveg' && profile.dietType === 'veg'
              ? { ...profile, dietType: 'nonveg' }
              : profile;
        const assistantMsg = buildDemoGenieReply(cleaned, effectiveProfile);
        setChatMessages((prev) => [...prev, userMsg, assistantMsg]);
        return;
      }

      if (!requireAuthForAction()) return;
      setChatMessages((prev) => [...prev, userMsg]);
      setIsSendingChat(true);
      try {
        const selectedCity = normalizeCityForBackend(activeDestination?.city || location) || null;
        const hasDestCoords = activeDestination?.lat != null && activeDestination?.lng != null;
        const useGps = !hasDestCoords && userGpsCoords != null && gpsStatus === 'granted' && Boolean(activeDestination?.isPrimary);
        const deliveryLat = hasDestCoords
          ? activeDestination!.lat!
          : useGps
            ? userGpsCoords!.lat
            : null;
        const deliveryLng = hasDestCoords
          ? activeDestination!.lng!
          : useGps
            ? userGpsCoords!.lng
            : null;
        const activeRcp = groupOrder?.recipients.find(
          (r) => r.id === groupOrder.activeRecipientId,
        );
        const response = await twiggyApi.chat({
          message: cleaned,
          conversation_id: conversationId,
          city: activeRcp?.city || selectedCity,
          delivery_address:
            activeRcp?.address?.trim() ||
            activeDestination?.address?.trim() ||
            profile.defaultAddress.trim() ||
            null,
          delivery_lat: deliveryLat,
          delivery_lng: deliveryLng,
          explore_mode: chatExploreMode,
          group_order_id: groupOrder?.id ?? null,
          group_order_name: groupOrder?.name ?? null,
          group_occasion: groupOrder?.occasion ?? null,
          active_recipient_id: activeRcp?.id ?? null,
          active_recipient_name: activeRcp?.name ?? null,
          active_recipient_city: activeRcp?.city ?? null,
        });
        setConversationId(response.conversation_id);
        if (response.explore_mode === 'veg' || response.explore_mode === 'nonveg') {
          hasUserToggledExploreModeRef.current = true;
          setChatExploreModeState(response.explore_mode);
        }
        const mappedRecs = (response.recommendations ?? []).map((raw) => {
          const dish = mapBackendDish(raw, restaurantsByIdRef.current.get(raw.restaurant_id));
          dishesByIdRef.current.set(dish.id, dish);
          return dish;
        });
        if (response.cart) {
          await applyCartSummary(response.cart);
        }
        const assistantMsg: ChatMessage = {
          id: `msg-${Date.now()}-a`,
          role: 'assistant',
          content: response.assistant_message,
          timestamp: new Date().toISOString(),
          suggestedDishes: mappedRecs,
          suggestedDishIds: mappedRecs.map((d) => d.id),
          safetyNotes: response.safety_notes ?? [],
          clarifyingQuestions: response.clarifying_questions ?? [],
          mode: response.mode,
          agentReady: response.agent_ready,
          exploreMode: response.explore_mode ?? null,
          pendingModeSwitch: response.pending_mode_switch ?? null,
          disclaimer: response.safety_disclaimer,
        };
        setChatMessages((prev) => [...prev, assistantMsg]);
      } catch (err) {
        const message = getErrorMessage(err, 'Could not reach Genie right now. Please try again.');
        showToast(message, 'warning');
        setChatMessages((prev) => [
          ...prev,
          {
            id: `msg-${Date.now()}-err`,
            role: 'assistant',
            content: message,
            timestamp: new Date().toISOString(),
          },
        ]);
      } finally {
        setIsSendingChat(false);
      }
    },
    [
      activeDestination,
      applyCartSummary,
      chatExploreMode,
      conversationId,
      gpsStatus,
      groupOrder,
      location,
      profile,
      requireAuthForAction,
      showToast,
      userGpsCoords,
    ],
  );

  const resetChat = useCallback(() => {
    setChatMessages(IS_BACKEND_CONFIGURED ? BACKEND_INITIAL_CHAT : DEMO_INITIAL_CHAT);
    setConversationId(null);
    hasUserToggledExploreModeRef.current = false;
    setChatExploreModeState(
      profile.dietType === 'veg' || profile.dietType === 'jain' ? 'veg' : 'nonveg',
    );
    showToast('Started a fresh conversation with Genie.', 'info');
  }, [profile.dietType, showToast]);

  const value = useMemo<AppContextValue>(
    () => ({
      isBackendConnected: IS_BACKEND_CONFIGURED,
      isAuthConfigured,
      isAuthReady,
      authUser,
      isAuthenticated: Boolean(authUser),
      isAnonymous: Boolean(authUser?.isAnonymous),
      anonymousAuthDisabled,
      authModalOpen,
      authModalMode,
      openAuthModal,
      closeAuthModal,
      signIn,
      signUp,
      signOut,
      location,
      availableLocations,
      availableCuisines,
      setLocation,
      deliveryDestinations,
      activeDestinationId,
      activeDestination,
      setActiveDestination,
      addDeliveryDestination,
      updateDeliveryDestinationAddress,
      assignCartItemDestination,
      groupOrder,
      startGroupOrder,
      updateGroupMeta,
      addGroupRecipient,
      updateGroupRecipient,
      removeGroupRecipient,
      selectGroupRecipient,
      clearGroupOrder,
      addDishForRecipient,
      userGpsCoords,
      gpsStatus,
      requestGpsLocation,
      globalSearch,
      setGlobalSearch,
      restaurants,
      dishes,
      getRestaurantById,
      registerDishes,
      isLoadingCatalog,
      catalogError,
      safetyDisclaimer,
      cart,
      cartCount,
      cartRestaurantId,
      cartRestaurantName,
      cartValidationErrors,
      isCartBusy,
      subtotal,
      deliveryFee,
      tax,
      totalAmount,
      addToCart,
      updateQuantity,
      removeFromCart,
      clearCart,
      refreshCart,
      profile,
      isLoadingProfile,
      isSavingProfile,
      updateProfile,
      orders,
      isLoadingOrders,
      ordersError,
      refreshOrders,
      placeDemoOrder,
      previewOrder,
      confirmOrder,
      confirmOrderAll,
      reorder,
      chatMessages,
      chatExploreMode,
      setChatExploreMode,
      isSendingChat,
      sendChatMessage,
      resetChat,
      toast,
      showToast,
      dismissToast,
    }),
    [
      activeDestination,
      activeDestinationId,
      addDeliveryDestination,
      addToCart,
      addDishForRecipient,
      addGroupRecipient,
      anonymousAuthDisabled,
      assignCartItemDestination,
      clearGroupOrder,
      confirmOrderAll,
      groupOrder,
      removeGroupRecipient,
      selectGroupRecipient,
      startGroupOrder,
      updateGroupMeta,
      updateGroupRecipient,
      authModalMode,
      authModalOpen,
      authUser,
      availableCuisines,
      availableLocations,
      cart,
      cartCount,
      cartRestaurantId,
      cartRestaurantName,
      cartValidationErrors,
      catalogError,
      chatExploreMode,
      chatMessages,
      clearCart,
      closeAuthModal,
      confirmOrder,
      deliveryDestinations,
      deliveryFee,
      dishes,
      dismissToast,
      getRestaurantById,
      globalSearch,
      gpsStatus,
      isAuthConfigured,
      isAuthReady,
      isCartBusy,
      isLoadingCatalog,
      isLoadingOrders,
      isLoadingProfile,
      isSavingProfile,
      isSendingChat,
      location,
      openAuthModal,
      orders,
      ordersError,
      placeDemoOrder,
      previewOrder,
      profile,
      refreshCart,
      refreshOrders,
      registerDishes,
      removeFromCart,
      reorder,
      requestGpsLocation,
      resetChat,
      restaurants,
      safetyDisclaimer,
      sendChatMessage,
      setActiveDestination,
      setChatExploreMode,
      setLocation,
      showToast,
      signIn,
      signOut,
      signUp,
      subtotal,
      tax,
      toast,
      totalAmount,
      updateDeliveryDestinationAddress,
      updateProfile,
      updateQuantity,
    ],
  );

  return <AppContext.Provider value={value}>{children}</AppContext.Provider>;
}

export function useAppState(): AppContextValue {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error('useAppState must be used within AppStateProvider');
  return ctx;
}

import {
  getCuratedDishImage,
  getCuratedDishImageByName,
  getCuratedRestaurantImage,
} from '../data/curatedDishes';
import { IS_SUPABASE_AUTH_CONFIGURED, supabase } from './supabaseClient';
import {
  AllergenSeverity,
  CartItem,
  DemoOrder,
  DietType,
  Dish,
  OrderStatus,
  Restaurant,
  UserProfile,
  VegType,
} from '../types';

/**
 * Centralized API service prepared for integration with the Twiggy Genie
 * Python FastAPI backend (see `openapi.json` and `docs/FLOOT_INTEGRATION.md`).
 *
 * Authentication:
 * Protected endpoints attach a verified Supabase Auth Bearer access token
 * (`Authorization: Bearer <jwt>`). Raw `X-User-Id` and `X-Session-Id` headers
 * are NOT used for identity. On HTTP 401, the client attempts one token refresh
 * before surfacing an authentication error.
 *
 * Local Demo Mode:
 * When `VITE_API_BASE_URL` is unset or empty, the frontend runs entirely against
 * local mock data and browser `localStorage` without contacting any server.
 *
 * Never place database URLs, SECRET_KEY, service_role keys, or OpenAI API keys
 * in frontend code.
 */

const RAW_BASE_URL = (import.meta.env.VITE_API_BASE_URL as string | undefined) ?? '';
export const API_BASE_URL = RAW_BASE_URL.trim().replace(/\/+$/, '');
export const IS_BACKEND_CONFIGURED = API_BASE_URL.length > 0;

async function getAccessToken(): Promise<string | null> {
  if (!IS_SUPABASE_AUTH_CONFIGURED || !supabase) return null;
  const { data } = await supabase.auth.getSession();
  return data.session?.access_token ?? null;
}

async function refreshAccessToken(): Promise<string | null> {
  if (!IS_SUPABASE_AUTH_CONFIGURED || !supabase) return null;
  const { data, error } = await supabase.auth.refreshSession();
  if (error || !data.session) return null;
  return data.session.access_token;
}

export interface APIErrorPayload {
  error: string;
  code: string;
  details?: Record<string, unknown>;
}

export class APIRequestError extends Error {
  public readonly status: number;
  public readonly code: string;
  public readonly details: Record<string, unknown>;

  constructor(status: number, payload: APIErrorPayload) {
    super(payload.error || `Request failed with HTTP ${status}`);
    this.name = 'APIRequestError';
    this.status = status;
    this.code = payload.code || `http_${status}`;
    this.details = payload.details || {};
  }
}

// --- Backend DTO Types (aligned with FastAPI openapi.json) ---

export interface BackendRestaurant {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  description: string;
  lat: number;
  lng: number;
  rating: number;
  open_hours: string;
  is_open: boolean;
  price_band: number;
  distance_km?: number | null;
  wrapped_description?: string;
  untrusted_data_notice?: string;
}

export interface BackendRestaurantListResponse {
  items: BackendRestaurant[];
  total: number;
  limit: number;
  offset: number;
  radius_km?: number | null;
  reference_lat?: number | null;
  reference_lng?: number | null;
}

export interface BackendDish {
  id: string;
  restaurant_id: string;
  name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  price: number;
  prep_minutes: number;
  rating: number;
  is_available: boolean;
  distance_km?: number | null;
}

export interface BackendDishListResponse {
  items: BackendDish[];
  total: number;
  rejected_count: number;
  limit: number;
  offset: number;
  safety_disclaimer: string;
}

export interface BackendDishMenuResponse {
  restaurant_id: string;
  items: BackendDish[];
  total: number;
  rejected_count: number;
  safety_disclaimer: string;
}

export interface BackendUserProfile {
  id: string;
  email: string | null;
  full_name: string | null;
  default_city: string | null;
  default_lat: number | null;
  default_lng: number | null;
  default_address: string | null;
  is_active: boolean;
  dietary_profile: {
    id: string;
    user_id: string;
    diet_type: DietType;
    max_spice_level: number | null;
    default_budget: string | number | null;
    notes: string | null;
  } | null;
  allergen_preferences: Array<{
    id: string;
    allergen: string;
    severity: AllergenSeverity;
  }>;
}

export interface BackendUserProfileUpdate {
  diet_type: DietType;
  max_spice_level: number | null;
  default_budget: number | null;
  notes: string | null;
  full_name: string | null;
  default_city: string | null;
  default_address: string | null;
  allergens: Array<{ allergen: string; severity: AllergenSeverity }>;
}

export interface BackendCartItem {
  id: string;
  cart_id: string;
  dish_id: string;
  quantity: number;
  unit_price_snapshot: string | number;
}

export interface BackendCartSummary {
  cart: {
    id: string;
    user_id: string | null;
    session_key: string;
    restaurant_id: string | null;
    budget_limit: string | number | null;
    currency: string;
    status: string;
    items: BackendCartItem[];
  };
  item_count: number;
  subtotal: string | number;
  valid: boolean;
  validation_errors: string[];
  restaurant_ids?: string[];
  safety_disclaimer: string;
}

export interface BackendETAEstimate {
  prep_minutes: number;
  travel_minutes: number;
  total_eta_minutes: number;
  distance_km: number;
  is_provisional: boolean;
  provider_name: string;
  estimate_label: string;
  disclaimer: string;
}

export interface BackendOrderItem {
  id: string;
  order_id: string;
  dish_id: string;
  dish_name_snapshot: string;
  quantity: number;
  unit_price: string | number;
  line_total: string | number;
  dietary_snapshot: {
    veg_type?: VegType;
    jain_friendly?: boolean;
    allergens?: string[];
  };
}

export interface BackendOrder {
  id: string;
  order_number: string;
  user_id: string | null;
  restaurant_id: string;
  cart_id: string | null;
  idempotency_key: string;
  status: OrderStatus;
  currency: string;
  subtotal: string | number;
  delivery_fee: string | number;
  tax: string | number;
  total_amount: string | number;
  delivery_address: string;
  eta_minutes: number | null;
  eta_is_provisional: boolean;
  high_value_confirmed: boolean;
  safety_summary: Record<string, unknown>;
  confirmed_at: string | null;
  items: BackendOrderItem[];
  created_at: string | null;
}

export interface BackendOrderPreviewGroup {
  order: BackendOrder;
  confirmation_token: string;
  eta: BackendETAEstimate;
  requires_high_value_confirmation: boolean;
}

export interface BackendOrderPreviewResponse {
  order: BackendOrder;
  confirmation_token: string;
  eta: BackendETAEstimate;
  requires_high_value_confirmation: boolean;
  high_value_threshold: string | number;
  safety_disclaimer: string;
  orders?: BackendOrderPreviewGroup[];
  combined_subtotal?: string | number | null;
  combined_delivery_fee?: string | number | null;
  combined_tax?: string | number | null;
  combined_total_amount?: string | number | null;
  is_multi_restaurant?: boolean;
}

export interface BackendOrderConfirmResponse {
  order: BackendOrder;
  replayed: boolean;
  orders?: BackendOrder[];
}

export interface BackendOrderListResponse {
  items: BackendOrder[];
  total: number;
  limit: number;
  offset: number;
}

export interface BackendChatResponse {
  conversation_id: string;
  session_id: string;
  mode: string;
  agent_ready: boolean;
  assistant_message: string;
  recommendations: BackendDish[];
  clarifying_questions: string[];
  safety_notes: string[];
  cart: BackendCartSummary | null;
  order_preview: BackendOrderPreviewResponse | null;
  requires_confirmation: boolean;
  explore_mode?: 'veg' | 'nonveg' | null;
  pending_mode_switch?: {
    target_mode: 'veg' | 'nonveg';
    original_query: string | null;
    reason: string;
    requires_profile_confirm: boolean;
  } | null;
  tool_trace: string[];
  active_constraints: Record<string, unknown>;
  safety_disclaimer: string;
}

// --- Contract Mapping Helpers (preserving existing local imagery & UI DTOs) ---

const CUISINE_IMAGE_MAP: Record<string, string[]> = {
  biryani: ['/images/dishes/hyderabadi-dum-biryani.jpg', '/images/north-indian-feast.jpg'],
  chinese: ['/images/dishes/momos.jpg', '/images/dishes/thukpa.jpg'],
  desserts: [
    '/images/dishes/mysore-pak.jpg',
    '/images/dishes/rasgulla.jpg',
    '/images/dishes/bebinca.jpg',
    '/images/dishes/chak-hao-kheer.jpg',
  ],
  healthy: [
    '/images/dishes/bajra-khichdi.jpg',
    '/images/dishes/pesarattu.jpg',
    '/images/dishes/undhiyu.jpg',
  ],
  'north indian': [
    '/images/dishes/butter-chicken-handi.jpg',
    '/images/dishes/dal-tadka-garlic-naan.jpg',
    '/images/dishes/jain-paneer-makhani.jpg',
    '/images/dishes/festive-north-thali.jpg',
  ],
  seafood: [
    '/images/dishes/machher-jhol.jpg',
    '/images/dishes/chettinad-chicken.jpg',
    '/images/dishes/coconut-avial-red-rice.jpg',
  ],
  'south indian': [
    '/images/dishes/idli-sambar.jpg',
    '/images/dishes/malabar-sambar-rice.jpg',
    '/images/dishes/bisi-bele-bath.jpg',
    '/images/dishes/tomato-rasam-bowl.jpg',
  ],
  'street food': [
    '/images/dishes/royal-dahi-puri.jpg',
    '/images/dishes/old-delhi-samosa.jpg',
    '/images/dishes/papdi-chaat-tray.jpg',
    '/images/dishes/evening-chaat-box.jpg',
  ],
};

function stableHash(input: string): number {
  let hash = 0;
  for (let i = 0; i < input.length; i += 1) {
    hash = (hash * 31 + input.charCodeAt(i)) >>> 0;
  }
  return hash;
}

export function pickCuisineImage(cuisine: string, seedId: string): string {
  const pool = CUISINE_IMAGE_MAP[cuisine.trim().toLowerCase()];
  if (pool && pool.length > 0) {
    return pool[stableHash(seedId) % pool.length];
  }
  return '/images/sadya-feast.jpg';
}

export function pickDishImage(name: string, cuisine: string, id: string): string {
  const n = name.toLowerCase();
  if (n.includes('biryani') || n.includes('pulao')) return '/images/dishes/hyderabadi-dum-biryani.jpg';
  if (n.includes('dosa') || n.includes('idli') || n.includes('sambar') || n.includes('uttapam') || n.includes('vada')) {
    return '/images/dishes/idli-sambar.jpg';
  }
  if (n.includes('paneer')) return '/images/dishes/jain-paneer-makhani.jpg';
  if (n.includes('butter chicken') || n.includes('tikka') || n.includes('makhani')) {
    return '/images/dishes/butter-chicken-handi.jpg';
  }
  if (n.includes('dal') || n.includes('naan') || n.includes('roti')) {
    return '/images/dishes/dal-tadka-garlic-naan.jpg';
  }
  if (n.includes('chole') || n.includes('bhature')) return '/images/dishes/chole-bhature.jpg';
  if (n.includes('samosa') || n.includes('kachori')) return '/images/dishes/old-delhi-samosa.jpg';
  if (n.includes('pani puri') || n.includes('dahi puri') || n.includes('sev puri')) {
    return '/images/dishes/royal-dahi-puri.jpg';
  }
  if (n.includes('chaat') || n.includes('bhel') || n.includes('papdi')) {
    return '/images/dishes/papdi-chaat-tray.jpg';
  }
  if (n.includes('momo') || n.includes('dumpling') || n.includes('manchurian')) {
    return '/images/dishes/momos.jpg';
  }
  if (n.includes('noodle') || n.includes('soup') || n.includes('thukpa') || n.includes('fried rice')) {
    return '/images/dishes/thukpa.jpg';
  }
  if (n.includes('fish') || n.includes('prawn') || n.includes('crab') || n.includes('seafood')) {
    return '/images/dishes/machher-jhol.jpg';
  }
  if (n.includes('gulab') || n.includes('rasgulla') || n.includes('rasmalai') || n.includes('sweet') || n.includes('ladoo')) {
    return '/images/dishes/rasgulla.jpg';
  }
  if (n.includes('kheer') || n.includes('payasam') || n.includes('halwa')) {
    return '/images/dishes/chak-hao-kheer.jpg';
  }
  if (n.includes('cake') || n.includes('brownie') || n.includes('pudding') || n.includes('mousse') || n.includes('ice cream')) {
    return '/images/dishes/bebinca.jpg';
  }
  if (n.includes('salad') || n.includes('khichdi') || n.includes('quinoa') || n.includes('bowl') || n.includes('millet')) {
    return '/images/dishes/bajra-khichdi.jpg';
  }
  if (n.includes('egg')) return '/images/dishes/pepper-egg-roast-puff.jpg';
  if (n.includes('chicken') || n.includes('mutton') || n.includes('lamb')) {
    return '/images/dishes/angara-chicken-curry.jpg';
  }
  if (n.includes('thali') || n.includes('meal')) return '/images/dishes/festive-north-thali.jpg';
  if (n.includes('poha') || n.includes('upma')) return '/images/dishes/poha-jalebi.jpg';
  if (n.includes('dhokla')) return '/images/dishes/dhokla.jpg';
  if (n.includes('rasam')) return '/images/dishes/tomato-rasam-bowl.jpg';
  return pickCuisineImage(cuisine, id);
}

export function normalizeCityForBackend(rawCity: string): string {
  const parts = rawCity.split(',');
  return parts[parts.length - 1].trim();
}

export function mapBackendRestaurant(raw: BackendRestaurant): Restaurant {
  const image =
    getCuratedRestaurantImage(raw.id, raw.cuisine) ?? pickCuisineImage(raw.cuisine, raw.id);
  const priceBand = Math.min(4, Math.max(1, Number(raw.price_band) || 2)) as 1 | 2 | 3 | 4;
  return {
    id: raw.id,
    name: raw.name,
    city: raw.city,
    area: raw.city,
    cuisine: raw.cuisine,
    cuisines: [raw.cuisine],
    description: raw.description || `${raw.cuisine} kitchen in ${raw.city}.`,
    image,
    coverImage: image,
    rating: Number(raw.rating),
    reviewCount: 80 + (stableHash(raw.id) % 420),
    openHours: raw.open_hours,
    isOpen: Boolean(raw.is_open),
    priceBand,
    deliveryMinutes:
      raw.distance_km != null
        ? `${Math.max(15, Math.round(12 + Number(raw.distance_km) * 3))}–${Math.max(25, Math.round(22 + Number(raw.distance_km) * 3.5))} min`
        : `${20 + (stableHash(raw.id) % 20)}–${35 + (stableHash(raw.id) % 20)} min`,
    distanceKm:
      raw.distance_km != null
        ? Number(Number(raw.distance_km).toFixed(1))
        : Number((1.2 + ((stableHash(raw.id) % 45) / 10)).toFixed(1)),
    tags: [raw.cuisine, raw.city],
    wrappedDescription: raw.wrapped_description,
    untrustedDataNotice: raw.untrusted_data_notice,
  };
}

export function mapBackendDish(raw: BackendDish, restaurant?: Restaurant): Dish {
  const cuisine = restaurant?.cuisine ?? 'South Indian';
  const spice = Math.min(5, Math.max(0, Number(raw.spice_level) || 0)) as 0 | 1 | 2 | 3 | 4 | 5;
  return {
    id: raw.id,
    restaurantId: raw.restaurant_id,
    restaurantName: restaurant?.name ?? '',
    name: raw.name,
    category: cuisine,
    description: restaurant
      ? `Prepared fresh by ${restaurant.name} in ${restaurant.city}.`
      : `Freshly prepared dish (${raw.id}).`,
    image:
      getCuratedDishImage(raw.id) ??
      getCuratedDishImageByName(raw.name) ??
      pickDishImage(raw.name, cuisine, raw.id),
    cuisine,
    vegType: raw.veg_type,
    jainFriendly: Boolean(raw.jain_friendly),
    spiceLevel: spice,
    allergens: Array.isArray(raw.allergens) ? raw.allergens : [],
    price: Number(raw.price),
    prepMinutes: Number(raw.prep_minutes),
    rating: Number(raw.rating),
    isAvailable: Boolean(raw.is_available),
  };
}

export function mapBackendProfile(raw: BackendUserProfile, fallback: UserProfile): UserProfile {
  const fullName = raw.full_name?.trim() || fallback.fullName || 'Guest';
  const initials = fullName
    .split(/\s+/)
    .map((p) => p[0])
    .join('')
    .slice(0, 1)
    .toUpperCase();
  return {
    fullName,
    initials: initials || 'G',
    email: raw.email || fallback.email,
    phone: fallback.phone,
    defaultCity: raw.default_city || fallback.defaultCity,
    defaultAddress: raw.default_address || fallback.defaultAddress,
    dietType: raw.dietary_profile?.diet_type ?? 'nonveg',
    maxSpiceLevel:
      raw.dietary_profile?.max_spice_level !== null &&
      raw.dietary_profile?.max_spice_level !== undefined
        ? Number(raw.dietary_profile.max_spice_level)
        : fallback.maxSpiceLevel,
    defaultBudget:
      raw.dietary_profile?.default_budget !== null &&
      raw.dietary_profile?.default_budget !== undefined
        ? Number(raw.dietary_profile.default_budget)
        : fallback.defaultBudget,
    allergens: (raw.allergen_preferences ?? []).map((item) => ({
      allergen: item.allergen,
      severity: item.severity,
    })),
    notes: raw.dietary_profile?.notes ?? '',
  };
}

export function mapProfileToUpdatePayload(profile: UserProfile): BackendUserProfileUpdate {
  return {
    diet_type: profile.dietType,
    max_spice_level: Math.min(5, Math.max(0, Math.round(profile.maxSpiceLevel))),
    default_budget: profile.defaultBudget > 0 ? Math.round(profile.defaultBudget) : null,
    notes: profile.notes || null,
    full_name: profile.fullName.trim() || null,
    default_city: normalizeCityForBackend(profile.defaultCity) || null,
    default_address: profile.defaultAddress.trim() || null,
    allergens: profile.allergens.map((item) => ({
      allergen: item.allergen.trim().toLowerCase(),
      severity: item.severity,
    })),
  };
}

export function mapBackendOrder(
  raw: BackendOrder,
  restaurantsById: Map<string, Restaurant>,
): DemoOrder {
  const restaurant = restaurantsById.get(raw.restaurant_id);
  const restaurantCuisine = restaurant?.cuisine ?? 'South Indian';
  const summary = (raw.safety_summary ?? {}) as Record<string, unknown>;
  const asOptStr = (val: unknown): string | null =>
    typeof val === 'string' && val.trim() ? val.trim() : null;
  return {
    id: raw.id,
    orderNumber: raw.order_number,
    restaurantId: raw.restaurant_id,
    restaurantName: restaurant?.name ?? 'Restaurant',
    restaurantImage: restaurant?.image ?? pickCuisineImage(restaurantCuisine, raw.restaurant_id),
    status: raw.status,
    items: (raw.items ?? []).map((item) => ({
      dishId: item.dish_id,
      name: item.dish_name_snapshot,
      image: pickDishImage(item.dish_name_snapshot, restaurantCuisine, item.dish_id),
      quantity: item.quantity,
      unitPrice: Number(item.unit_price),
      vegType: item.dietary_snapshot?.veg_type ?? 'veg',
    })),
    subtotal: Number(raw.subtotal),
    deliveryFee: Number(raw.delivery_fee),
    tax: Number(raw.tax),
    totalAmount: Number(raw.total_amount),
    deliveryAddress: raw.delivery_address,
    paymentMethod: raw.high_value_confirmed ? 'Confirmed (High-value)' : 'Server-confirmed order',
    etaMinutes: raw.eta_minutes ?? 30,
    etaIsProvisional: Boolean(raw.eta_is_provisional),
    createdAt: raw.confirmed_at || raw.created_at || new Date().toISOString(),
    checkoutGroupId: asOptStr(summary.checkout_group_id),
    groupOrderId: asOptStr(summary.group_order_id),
    groupOrderName: asOptStr(summary.group_order_name),
    groupOccasion: asOptStr(summary.group_occasion),
    recipientId: asOptStr(summary.recipient_id) ?? asOptStr(summary.destination_id),
    recipientName: asOptStr(summary.recipient_name),
    recipientPhone: asOptStr(summary.recipient_phone),
    recipientCity: asOptStr(summary.recipient_city),
    deliveryInstructions: asOptStr(summary.delivery_instructions),
  };
}

export function mapBackendCartItems(
  summary: BackendCartSummary,
  dishesById: Map<string, Dish>,
  restaurantsById: Map<string, Restaurant>,
): CartItem[] {
  const restaurant = summary.cart.restaurant_id
    ? restaurantsById.get(summary.cart.restaurant_id)
    : undefined;

  return (summary.cart.items ?? []).map((item) => {
    const existing = dishesById.get(item.dish_id);
    if (existing) {
      const resolvedRest = restaurantsById.get(existing.restaurantId);
      const safeRestName =
        resolvedRest?.name ||
        (existing.restaurantName && !/^R\d{3,}$/i.test(existing.restaurantName)
          ? existing.restaurantName
          : '');
      return {
        itemId: item.id,
        dish: {
          ...existing,
          restaurantName: safeRestName,
          price: Number(item.unit_price_snapshot) || existing.price,
        },
        quantity: item.quantity,
      };
    }
    const fallbackDish: Dish = {
      id: item.dish_id,
      restaurantId: summary.cart.restaurant_id ?? '',
      restaurantName: restaurant?.name ?? '',
      name: item.dish_id,
      category: restaurant?.cuisine ?? 'Menu',
      description: '',
      image: restaurant?.image ?? '/images/sadya-feast.jpg',
      cuisine: restaurant?.cuisine ?? 'South Indian',
      vegType: 'veg',
      jainFriendly: false,
      spiceLevel: 0,
      allergens: [],
      price: Number(item.unit_price_snapshot),
      prepMinutes: 20,
      rating: 4.0,
      isAvailable: true,
    };
    return { itemId: item.id, dish: fallbackDish, quantity: item.quantity };
  });
}

// --- Request Wrapper ---

interface RequestOptions extends RequestInit {
  idempotencyKey?: string;
  requiresAuth?: boolean;
  timeoutMs?: number;
}

const DEFAULT_TIMEOUT_MS = 65000;
const MAX_SAFE_RETRIES = 1;
const SAFE_RETRY_DELAY_MS = 2000;
const SAFE_RETRY_METHODS = new Set(['GET', 'HEAD']);
const RETRYABLE_WAKEUP_STATUSES = new Set([502, 503, 504]);

function delay(ms: number): Promise<void> {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

async function request<T>(
  path: string,
  options: RequestOptions = {},
  _authRetried = false,
  _safeRetryCount = 0,
): Promise<T> {
  if (!IS_BACKEND_CONFIGURED) {
    throw new APIRequestError(0, {
      error: 'Backend API base URL (VITE_API_BASE_URL) is not configured. Running in local demo mode.',
      code: 'backend_unconfigured',
    });
  }

  const method = (options.method ?? 'GET').toUpperCase();
  const canRetrySafe = SAFE_RETRY_METHODS.has(method) && _safeRetryCount < MAX_SAFE_RETRIES;

  const controller = new AbortController();
  const timeout = window.setTimeout(
    () => controller.abort(),
    options.timeoutMs ?? DEFAULT_TIMEOUT_MS,
  );

  const headers = new Headers(options.headers);
  if (!headers.has('Content-Type') && options.body) {
    headers.set('Content-Type', 'application/json');
  }
  if (options.idempotencyKey) {
    headers.set('Idempotency-Key', options.idempotencyKey);
  }

  if (options.requiresAuth) {
    const token = await getAccessToken();
    if (!token) {
      window.clearTimeout(timeout);
      throw new APIRequestError(401, {
        error: 'Please sign in to access this feature.',
        code: 'authentication_required',
      });
    }
    headers.set('Authorization', `Bearer ${token}`);
  }

  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      ...options,
      headers,
      signal: controller.signal,
    });
    if (response.status === 401 && options.requiresAuth && !_authRetried) {
      const refreshed = await refreshAccessToken();
      if (refreshed) {
        return request<T>(path, options, true, _safeRetryCount);
      }
    }
    if (RETRYABLE_WAKEUP_STATUSES.has(response.status) && canRetrySafe) {
      window.clearTimeout(timeout);
      await delay(SAFE_RETRY_DELAY_MS);
      return request<T>(path, options, _authRetried, _safeRetryCount + 1);
    }
    if (!response.ok) {
      let errPayload: APIErrorPayload = {
        error: `Request failed with status ${response.status}`,
        code: `http_${response.status}`,
      };
      try {
        errPayload = (await response.json()) as APIErrorPayload;
      } catch {
        // Keep safe default error envelope.
      }
      throw new APIRequestError(response.status, errPayload);
    }
    return (await response.json()) as T;
  } catch (err) {
    if (err instanceof APIRequestError) throw err;
    if (err instanceof DOMException && err.name === 'AbortError') {
      throw new APIRequestError(408, {
        error: 'The request timed out while waiting for the server. Please try again.',
        code: 'request_timeout',
      });
    }
    if (canRetrySafe) {
      window.clearTimeout(timeout);
      await delay(SAFE_RETRY_DELAY_MS);
      return request<T>(path, options, _authRetried, _safeRetryCount + 1);
    }
    throw new APIRequestError(0, {
      error: 'Unable to reach the Twiggy Genie backend server. Check that FastAPI is running.',
      code: 'network_error',
    });
  } finally {
    window.clearTimeout(timeout);
  }
}

/**
 * Contract-aligned FastAPI endpoints active when `VITE_API_BASE_URL` is set.
 * Request/response DTOs mirror `openapi.json` verbatim.
 */
export const twiggyApi = {
  isConfigured: IS_BACKEND_CONFIGURED,
  baseUrl: API_BASE_URL,

  health: () => request<Record<string, unknown>>('/health'),

  listRestaurants: (params?: URLSearchParams) =>
    request<BackendRestaurantListResponse>(
      `/api/restaurants${params && params.toString() ? `?${params.toString()}` : ''}`,
    ),

  getRestaurant: (restaurantId: string) =>
    request<BackendRestaurant>(`/api/restaurants/${encodeURIComponent(restaurantId)}`),

  getRestaurantMenu: (restaurantId: string, params?: URLSearchParams) =>
    request<BackendDishMenuResponse>(
      `/api/restaurants/${encodeURIComponent(restaurantId)}/menu${
        params && params.toString() ? `?${params.toString()}` : ''
      }`,
    ),

  searchDishes: (params?: URLSearchParams) =>
    request<BackendDishListResponse>(
      `/api/dishes${params && params.toString() ? `?${params.toString()}` : ''}`,
    ),

  getProfile: () =>
    request<BackendUserProfile>('/api/users/me/profile', { requiresAuth: true }),

  updateProfile: (payload: BackendUserProfileUpdate) =>
    request<BackendUserProfile>('/api/users/me/profile', {
      method: 'PUT',
      body: JSON.stringify(payload),
      requiresAuth: true,
    }),

  getCart: () => request<BackendCartSummary>('/api/cart', { requiresAuth: true }),

  addCartItem: (payload: {
    dish_id: string;
    quantity?: number;
    budget_limit?: number | null;
    diet_type?: DietType | null;
    excluded_allergens?: string[];
  }) =>
    request<BackendCartSummary>('/api/cart/items', {
      method: 'POST',
      body: JSON.stringify(payload),
      requiresAuth: true,
    }),

  updateCartItem: (
    itemId: string,
    payload: {
      quantity: number;
      budget_limit?: number | null;
      diet_type?: DietType | null;
      excluded_allergens?: string[];
    },
  ) =>
    request<BackendCartSummary>(`/api/cart/items/${encodeURIComponent(itemId)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
      requiresAuth: true,
    }),

  removeCartItem: (itemId: string) =>
    request<BackendCartSummary>(`/api/cart/items/${encodeURIComponent(itemId)}`, {
      method: 'DELETE',
      requiresAuth: true,
    }),

  previewOrder: (payload: {
    delivery_address: string;
    delivery_lat?: number | null;
    delivery_lng?: number | null;
    diet_type?: DietType | null;
    excluded_allergens?: string[];
    budget_limit?: number | null;
    group_order_id?: string | null;
    group_order_name?: string | null;
    group_occasion?: string | null;
    destinations?: Array<{
      destination_id?: string | null;
      label?: string | null;
      recipient_name?: string | null;
      recipient_phone?: string | null;
      city?: string | null;
      delivery_instructions?: string | null;
      delivery_address: string;
      delivery_lat?: number | null;
      delivery_lng?: number | null;
      dish_ids: string[];
    }>;
  }) =>
    request<BackendOrderPreviewResponse>('/api/orders/preview', {
      method: 'POST',
      body: JSON.stringify(payload),
      requiresAuth: true,
    }),

  confirmOrder: (
    payload: {
      order_id: string;
      confirmation_token: string;
      user_confirmed: boolean;
      high_value_confirmed: boolean;
      delivery_address?: string | null;
      diet_type?: DietType | null;
      excluded_allergens?: string[];
      budget_limit?: number | null;
    },
    idempotencyKey: string,
  ) =>
    request<BackendOrderConfirmResponse>('/api/orders/confirm', {
      method: 'POST',
      body: JSON.stringify(payload),
      idempotencyKey,
      requiresAuth: true,
    }),

  listOrders: (limit = 20, offset = 0) =>
    request<BackendOrderListResponse>(`/api/orders?limit=${limit}&offset=${offset}`, {
      requiresAuth: true,
    }),

  getOrder: (orderId: string) =>
    request<BackendOrder>(`/api/orders/${encodeURIComponent(orderId)}`, {
      requiresAuth: true,
    }),

  chat: (payload: {
    message: string;
    conversation_id?: string | null;
    city?: string | null;
    delivery_address?: string | null;
    delivery_lat?: number | null;
    delivery_lng?: number | null;
    diet_type?: DietType | null;
    explore_mode?: 'veg' | 'nonveg' | null;
    excluded_allergens?: string[];
    max_price?: number | null;
    group_order_id?: string | null;
    group_order_name?: string | null;
    group_occasion?: string | null;
    active_recipient_id?: string | null;
    active_recipient_name?: string | null;
    active_recipient_city?: string | null;
  }) =>
    request<BackendChatResponse>('/api/chat', {
      method: 'POST',
      body: JSON.stringify(payload),
      requiresAuth: true,
    }),

  createGroupOrder: (payload: {
    name: string;
    occasion: string;
    recipients?: Array<{
      name: string;
      phone?: string;
      city: string;
      address: string;
      instructions?: string;
      diet_type?: DietType | null;
    }>;
  }) =>
    request<Record<string, unknown>>('/api/group-orders', {
      method: 'POST',
      body: JSON.stringify(payload),
      requiresAuth: true,
    }),

  listGroupOrders: () =>
    request<{ drafts: Array<Record<string, unknown>>; confirmed_groups: Array<Record<string, unknown>> }>(
      '/api/group-orders',
      { requiresAuth: true },
    ),
};

export type VegType = 'veg' | 'egg' | 'nonveg';
export type DietType = 'veg' | 'jain' | 'egg' | 'nonveg';
export type AllergenSeverity = 'avoid' | 'strict';

export type OrderStatus =
  | 'pending_confirmation'
  | 'confirmed'
  | 'preparing'
  | 'out_for_delivery'
  | 'delivered'
  | 'cancelled';

export interface Restaurant {
  id: string;
  name: string;
  city: string;
  area: string;
  cuisine: string;
  cuisines: string[];
  description: string;
  image: string;
  coverImage: string;
  rating: number;
  reviewCount: number;
  openHours: string;
  isOpen: boolean;
  priceBand: 1 | 2 | 3 | 4;
  deliveryMinutes: string;
  distanceKm: number;
  featured?: boolean;
  tags: string[];
  wrappedDescription?: string;
  untrustedDataNotice?: string;
}

export interface Dish {
  id: string;
  restaurantId: string;
  restaurantName: string;
  name: string;
  category: string;
  description: string;
  image: string;
  cuisine: string;
  vegType: VegType;
  jainFriendly: boolean;
  spiceLevel: 0 | 1 | 2 | 3 | 4 | 5;
  allergens: string[];
  price: number;
  prepMinutes: number;
  rating: number;
  isAvailable: boolean;
  isPopular?: boolean;
  isRecommended?: boolean;
  isTodayCraving?: boolean;
  isRecentlyAdded?: boolean;
}

export interface DeliveryDestination {
  id: string;
  label: string;
  city: string;
  address: string;
  lat?: number | null;
  lng?: number | null;
  isPrimary?: boolean;
  recipientName?: string;
  recipientPhone?: string;
  deliveryInstructions?: string;
}

export interface GroupRecipient {
  id: string;
  name: string;
  phone: string;
  city: string;
  address: string;
  instructions: string;
  lat?: number | null;
  lng?: number | null;
  dietType?: DietType | null;
}

export interface GroupOrderDraft {
  id: string;
  name: string;
  occasion: string;
  activeRecipientId: string | null;
  recipients: GroupRecipient[];
  status: 'draft' | 'confirmed';
  checkoutGroupId?: string | null;
}

export interface CartItem {
  itemId?: string;
  dish: Dish;
  quantity: number;
  destinationId?: string;
}

export interface AllergenPreference {
  allergen: string;
  severity: AllergenSeverity;
}

export interface UserProfile {
  fullName: string;
  initials: string;
  email: string;
  phone: string;
  defaultCity: string;
  defaultAddress: string;
  dietType: DietType;
  maxSpiceLevel: number;
  defaultBudget: number;
  allergens: AllergenPreference[];
  notes: string;
}

export interface DemoOrderItem {
  dishId: string;
  name: string;
  image: string;
  quantity: number;
  unitPrice: number;
  vegType: VegType;
}

export interface DemoOrder {
  id: string;
  orderNumber: string;
  restaurantId: string;
  restaurantName: string;
  restaurantImage: string;
  status: OrderStatus;
  items: DemoOrderItem[];
  subtotal: number;
  deliveryFee: number;
  tax: number;
  totalAmount: number;
  deliveryAddress: string;
  paymentMethod: string;
  etaMinutes: number;
  etaIsProvisional?: boolean;
  createdAt: string;
  checkoutGroupId?: string | null;
  groupOrderId?: string | null;
  groupOrderName?: string | null;
  groupOccasion?: string | null;
  recipientId?: string | null;
  recipientName?: string | null;
  recipientPhone?: string | null;
  recipientCity?: string | null;
  deliveryInstructions?: string | null;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  timestamp: string;
  suggestedDishIds?: string[];
  suggestedDishes?: Dish[];
  safetyNotes?: string[];
  clarifyingQuestions?: string[];
  mode?: string;
  agentReady?: boolean;
  exploreMode?: 'veg' | 'nonveg' | null;
  pendingModeSwitch?: {
    target_mode: 'veg' | 'nonveg';
    original_query: string | null;
    reason: string;
    requires_profile_confirm: boolean;
  } | null;
  disclaimer?: string;
}

export interface HeroSlide {
  id: string;
  eyebrow: string;
  titleLine1: string;
  titleHighlight: string;
  description: string;
  ctaLabel: string;
  ctaTo: string;
  image: string;
  badgeTop: string;
  badgeBottom: string;
}

export interface CuisineCategory {
  id: string;
  name: string;
  subtitle: string;
  image: string;
  dishCount: number;
}

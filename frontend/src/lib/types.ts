export type DietType = "veg" | "jain" | "eggetarian" | "nonveg";
export type VegType = "veg" | "egg" | "nonveg";
export type OrderStatus =
  | "placed"
  | "accepted"
  | "preparing"
  | "out_for_delivery"
  | "delivered"
  | "cancelled";

export const SUPPORTED_CITIES = [
  "Bengaluru",
  "Mumbai",
  "Delhi",
  "Hyderabad",
  "Pune",
  "Chennai",
] as const;

export const COMMON_ALLERGENS = [
  "peanut",
  "dairy",
  "gluten",
  "soy",
  "egg",
  "shellfish",
  "fish",
  "tree_nut",
  "sesame",
] as const;

export interface UserProfile {
  user_id: string;
  email: string;
  full_name: string;
  diet: DietType;
  allergens: string[];
  city: string;
  budget_inr: number | null;
  budget_paise: number | null;
  timezone?: string;
  personalization_enabled?: boolean;
  is_eval_user: boolean;
  updated_at: string;
}

export interface UserAddress {
  id: string;
  label: string;
  address_line: string;
  city: string;
  lat: number;
  lng: number;
  is_default: boolean;
  created_at: string;
}

export interface UntrustedDescription {
  text: string;
  trust_level: "UNTRUSTED_VENDOR_TEXT";
  notice: string;
}

export interface DishSummary {
  id: string;
  name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  spice_level: number;
  price_paise: number;
  price_inr: number;
  prep_minutes: number;
  rating: number;
}

export interface RestaurantSearchItem {
  id: string;
  name: string;
  city: string;
  cuisine: string;
  description_data: UntrustedDescription;
  rating: number;
  price_band: number;
  open_hours: string;
  is_open: boolean;
  distance_km: number;
  eta_min_minutes: number;
  eta_max_minutes: number;
  matching_dish_count: number;
  min_matching_price_paise: number;
  min_matching_price_inr: number;
  top_matching_dishes: DishSummary[];
}

export interface SafeAlternativeItem {
  restaurant_id: string;
  restaurant_name: string;
  cuisine: string;
  dish_id: string;
  dish_name: string;
  price_paise: number;
  price_inr: number;
  spice_level: number;
  veg_type: VegType;
  jain_friendly: boolean;
  rating: number;
}

export interface SearchRestaurantsResponse {
  city: string;
  applied_diet: DietType;
  applied_allergens: string[];
  applied_max_price_paise: number | null;
  total_matches: number;
  limit: number;
  offset: number;
  results_empty_reason: string | null;
  restaurants: RestaurantSearchItem[];
  available_cuisines_in_city?: string[];
  suggested_safe_alternatives?: SafeAlternativeItem[];
}

export interface MenuDishItem {
  id: string;
  restaurant_id: string;
  name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  spice_level: number;
  allergens: string[];
  enforced_allergens: string[];
  price_paise: number;
  price_inr: number;
  prep_minutes: number;
  rating: number;
  diet_compatible: boolean;
  allergen_conflicts: string[];
  orderable: boolean;
  advisory_notes: string[];
}

export interface GetMenuResponse {
  restaurant: {
    id: string;
    name: string;
    city: string;
    cuisine: string;
    is_open: boolean;
    open_hours: string;
    rating: number;
    price_band: number;
    distance_km: number;
    description_data: UntrustedDescription;
  };
  applied_diet: DietType;
  applied_allergens: string[];
  dishes: MenuDishItem[];
  excluded_unsafe_count: number;
}

export interface CartItemView {
  dish_id: string;
  name: string;
  veg_type: VegType;
  jain_friendly: boolean;
  allergens: string[];
  enforced_allergens: string[];
  quantity: number;
  unit_price_paise: number;
  unit_price_inr: number;
  line_total_paise: number;
  line_total_inr: number;
  prep_minutes: number;
  advisory_notes: string[];
}

export interface CartRestaurantView {
  id: string;
  name: string;
  is_open: boolean;
  open_hours: string;
  city: string;
}

export interface CartViewResponse {
  cart_id: string;
  cart_version: number;
  restaurant: CartRestaurantView | null;
  items: CartItemView[];
  item_count: number;
  subtotal_paise: number;
  total_paise: number;
  total_inr: number;
  eta_minutes: number | null;
  budget_paise: number | null;
  budget_remaining_paise: number | null;
  exceeds_budget: boolean;
  requires_big_order_ack: boolean;
  big_order_threshold_paise: number;
  invalidated_confirmations: number;
  active_confirmation_valid: boolean;
}

/** Secret-free preview returned from Next.js BFF (confirmation_id stays in HttpOnly cookie). */
export interface PublicPreviewOrder {
  expires_at: string;
  ttl_seconds: number;
  cart_version: number;
  restaurant: CartRestaurantView;
  delivery_address: {
    id: string;
    label: string;
    address_line: string;
    city: string;
    lat: number;
    lng: number;
  };
  items: CartItemView[];
  subtotal_paise: number;
  total_paise: number;
  total_inr: number;
  eta_minutes: number;
  effective_budget_paise: number | null;
  requires_budget_override: boolean;
  budget_override_authorized: boolean;
  requires_big_order_ack: boolean;
  big_order_acked: boolean;
  big_order_threshold_paise: number;
  policy_checks: {
    restaurant_open: boolean;
    diet_ok: boolean;
    allergen_ok: boolean;
    budget_ok: boolean;
  };
  additional_requirements: string[];
  simulated_pricing_note: string;
  has_confirmation_cookie?: boolean;
}

export interface OrderItemView {
  dish_id: string;
  name: string;
  quantity: number;
  unit_price_paise: number;
  unit_price_inr: number;
  line_total_paise: number;
  line_total_inr: number;
}

export interface OrderEventView {
  id: number;
  status: OrderStatus;
  message: string;
  actor: string;
  created_at: string;
}

export interface OrderResponse {
  order_id: string;
  order_number: string;
  status: OrderStatus;
  restaurant_id: string;
  restaurant_name: string;
  subtotal_paise: number;
  total_paise: number;
  total_inr: number;
  eta_minutes: number;
  big_order_ack: boolean;
  budget_override_used: boolean;
  delivery_address: {
    label?: string;
    address_line?: string;
    city?: string;
  };
  items: OrderItemView[];
  cancellable: boolean;
  cancel_reason: string | null;
  placed_at: string;
  accepted_at: string | null;
  preparing_at: string | null;
  out_for_delivery_at: string | null;
  delivered_at: string | null;
  cancelled_at: string | null;
  tracking_sse_url: string;
  tracking_simulated: boolean;
  events: OrderEventView[];
}

export interface ConversationSummary {
  id: string;
  title: string;
  state: string;
  version: number;
  total_prompt_tokens: number;
  total_completion_tokens: number;
  total_estimated_cost_usd: number;
  updated_at: string;
}

export interface ToolTraceView {
  id: string | number;
  tool_name: string;
  arguments?: Record<string, unknown>;
  result_summary?: Record<string, unknown>;
  policy_decision?: string;
  error_code?: string | null;
  is_error: boolean;
  duration_ms: number;
  created_at?: string;
}

export interface ChatMessageView {
  id: string;
  role: "user" | "assistant";
  content: string;
  language_hint?: string;
  created_at: string;
  traces?: ToolTraceView[];
  safetyNotes?: Array<{ tool: string; decision: string; reason: string }>;
}

export interface ConversationDetail {
  id: string;
  title: string;
  state: string;
  version: number;
  constraints: Record<string, unknown>;
  pending_approval: Record<string, unknown> | null;
  last_order_id: string | null;
  usage: {
    prompt_tokens: number;
    completion_tokens: number;
    estimated_cost_usd: number;
  };
  messages: Array<{
    id: string;
    role: "user" | "assistant";
    content: string;
    language_hint?: string;
    created_at: string;
  }>;
  tool_traces: ToolTraceView[];
}

export interface DerivedPreferences {
  personalization_enabled?: boolean;
  order_count: number;
  top_dishes: Array<{ dish_id: string; name: string; count: number }>;
  top_restaurants: Array<{ restaurant_id: string; name: string; count: number; cuisine?: string | null }>;
  preferred_cuisines?: Array<{ cuisine: string; order_count: number }>;
  avg_order_paise: number | null;
  min_order_paise?: number | null;
  max_order_paise?: number | null;
  preferred_spice_level?: number | null;
  recent_orders?: Array<{
    order_id: string;
    order_number: string;
    restaurant_name: string;
    total_paise: number;
    status: string;
    placed_at: string;
  }>;
}

export interface WeatherContext {
  available: boolean;
  city: string;
  provider: string;
  temperature_c?: number | null;
  weather_code?: number | null;
  condition?: string;
  category?: string;
  observed_at?: string;
  mood?: string;
  recommendation_reason?: string;
  note?: string;
  reason?: string;
  cached?: boolean;
}

export interface MealContext {
  slot: "breakfast" | "lunch" | "evening_snack" | "dinner" | "late_night";
  label: string;
  suggestion_hint: string;
  cuisine_hint?: string | null;
}

export interface ContextualRecommendationItem {
  restaurant_id: string;
  restaurant_name: string;
  cuisine: string;
  rating: number;
  eta_min_minutes: number;
  eta_max_minutes: number;
  open_hours: string;
  dish_id: string;
  dish_name: string;
  price_paise: number;
  price_inr: number;
  spice_level: number;
  veg_type: VegType;
  jain_friendly: boolean;
}

export interface ContextualRecommendationsResponse {
  city: string;
  timezone: string;
  local_time: string;
  meal_context: MealContext;
  weather: WeatherContext;
  recommendations: ContextualRecommendationItem[];
}

export interface GroupParticipantView {
  id: string;
  display_name: string;
  role: "host" | "participant";
  diet: DietType;
  allergens: string[];
  is_me: boolean;
  contribution_paise: number;
}

export interface GroupItemView {
  id: string;
  participant_id: string;
  participant_name: string;
  is_mine: boolean;
  dish_id: string;
  dish_name: string;
  quantity: number;
  unit_price_paise: number;
  line_total_paise: number;
  veg_type: VegType;
  jain_friendly: boolean;
}

export interface GroupSessionView {
  id: string;
  title: string;
  city: string;
  status: "open" | "locked" | "checked_out" | "closed";
  version: number;
  viewer_role: "host" | "participant" | null;
  restaurant: {
    id: string;
    name: string;
    city: string;
    cuisine: string;
    is_open: boolean;
  } | null;
  budget_paise: number | null;
  total_paise: number;
  exceeds_budget: boolean;
  invite_active: boolean;
  invite_expires_at: string | null;
  invite_token?: string;
  has_active_preview: boolean;
  last_order_id: string | null;
  participants: GroupParticipantView[];
  items: GroupItemView[];
  updated_at: string;
}

export interface ApiErrorPayload {
  code?: string;
  message: string;
  status: number;
  policy_rule?: string | null;
  suggested_action?: string | null;
}

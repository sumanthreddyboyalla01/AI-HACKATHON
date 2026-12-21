"""Typed Pydantic v2 schemas for all Phase 2 commerce operations & Phase 3 MCP parity."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.policies import DietType, VegType, normalize_allergens, normalize_city
from app.models.entities import OrderStatus


class StrictCommerceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class UntrustedDescription(BaseModel):
    text: str
    trust_level: Literal["UNTRUSTED_VENDOR_TEXT"] = "UNTRUSTED_VENDOR_TEXT"
    notice: str


class StructuredErrorBody(BaseModel):
    code: str
    message: str
    policy_rule: str | None = None
    details: dict = Field(default_factory=dict)
    retryable: bool = False
    suggested_action: str | None = None


class StructuredErrorResponse(BaseModel):
    is_error: bool = True
    error: StructuredErrorBody


# ---------------------------------------------------------------------------
# 1. Search Restaurants
# ---------------------------------------------------------------------------
class SearchRestaurantsRequest(StrictCommerceModel):
    query: str | None = Field(default=None, max_length=100)
    city: str | None = Field(default=None, max_length=64)
    cuisine: str | None = Field(default=None, max_length=64)
    diet: DietType | None = None
    exclude_allergens: list[str] = Field(default_factory=list, max_length=20)
    min_price_inr: int | None = Field(default=None, ge=0, le=100_000)
    max_price_inr: int | None = Field(default=None, gt=0, le=100_000)
    min_rating: float | None = Field(default=None, ge=0.0, le=5.0)
    max_eta_minutes: int | None = Field(default=None, ge=1, le=300)
    min_spice_level: int | None = Field(default=None, ge=0, le=5)
    max_spice_level: int | None = Field(default=None, ge=0, le=5)
    price_band: int | None = Field(default=None, ge=1, le=4)
    open_only: bool = False
    address_id: UUID | None = None
    sort_by: Literal["rating", "eta", "price", "distance"] = "rating"
    limit: int = Field(default=10, ge=1, le=50)
    offset: int = Field(default=0, ge=0, le=1000)

    @field_validator("city")
    @classmethod
    def check_city(cls, v: str | None) -> str | None:
        return normalize_city(v) if v is not None else None

    @field_validator("exclude_allergens")
    @classmethod
    def check_allergens(cls, v: list[str]) -> list[str]:
        return normalize_allergens(v)


class DishSummary(BaseModel):
    id: str
    name: str
    veg_type: VegType
    jain_friendly: bool
    spice_level: int
    price_paise: int
    price_inr: float
    prep_minutes: int
    rating: float


class RestaurantSearchItem(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    description_data: UntrustedDescription
    rating: float
    price_band: int
    open_hours: str
    is_open: bool
    distance_km: float
    eta_min_minutes: int
    eta_max_minutes: int
    matching_dish_count: int
    min_matching_price_paise: int
    min_matching_price_inr: float
    top_matching_dishes: list[DishSummary]


class SafeAlternativeItem(BaseModel):
    restaurant_id: str
    restaurant_name: str
    cuisine: str
    dish_id: str
    dish_name: str
    price_paise: int
    price_inr: float
    spice_level: int
    veg_type: VegType
    jain_friendly: bool
    rating: float


class SearchRestaurantsResponse(BaseModel):
    city: str
    applied_diet: DietType
    applied_allergens: list[str]
    applied_max_price_paise: int | None
    total_matches: int
    limit: int
    offset: int
    results_empty_reason: str | None = None
    restaurants: list[RestaurantSearchItem]
    available_cuisines_in_city: list[str] = Field(default_factory=list)
    suggested_safe_alternatives: list[SafeAlternativeItem] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 2. Menu Retrieval
# ---------------------------------------------------------------------------
class MenuRestaurantHeader(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    is_open: bool
    open_hours: str
    rating: float
    price_band: int
    distance_km: float
    description_data: UntrustedDescription


class MenuDishItem(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: VegType
    jain_friendly: bool
    spice_level: int
    allergens: list[str]  # Raw dataset allergens (unmodified)
    enforced_allergens: list[str]  # Raw + supplementary safety metadata
    price_paise: int
    price_inr: float
    prep_minutes: int
    rating: float
    diet_compatible: bool
    allergen_conflicts: list[str]
    orderable: bool
    advisory_notes: list[str]


class GetMenuResponse(BaseModel):
    restaurant: MenuRestaurantHeader
    applied_diet: DietType
    applied_allergens: list[str]
    dishes: list[MenuDishItem]
    excluded_unsafe_count: int


# ---------------------------------------------------------------------------
# 3. Cart Management
# ---------------------------------------------------------------------------
class AddToCartRequest(StrictCommerceModel):
    dish_id: str = Field(..., pattern=r"^D\d{4}$")
    quantity: int = Field(default=1, ge=1, le=50)
    replace_cart: bool = False


class UpdateCartItemRequest(StrictCommerceModel):
    quantity: int = Field(..., ge=1, le=50)


class SubstituteCartRequest(StrictCommerceModel):
    old_dish_id: str = Field(..., pattern=r"^D\d{4}$")
    new_dish_id: str = Field(..., pattern=r"^D\d{4}$")
    quantity: int | None = Field(default=None, ge=1, le=50)


class CartItemView(BaseModel):
    dish_id: str
    name: str
    veg_type: VegType
    jain_friendly: bool
    allergens: list[str]
    enforced_allergens: list[str]
    quantity: int
    unit_price_paise: int
    unit_price_inr: float
    line_total_paise: int
    line_total_inr: float
    prep_minutes: int
    advisory_notes: list[str]


class CartRestaurantView(BaseModel):
    id: str
    name: str
    is_open: bool
    open_hours: str
    city: str


class CartViewResponse(BaseModel):
    cart_id: UUID
    cart_version: int
    restaurant: CartRestaurantView | None
    items: list[CartItemView]
    item_count: int
    subtotal_paise: int
    total_paise: int
    total_inr: float
    eta_minutes: int | None
    budget_paise: int | None
    budget_remaining_paise: int | None
    exceeds_budget: bool
    requires_big_order_ack: bool
    big_order_threshold_paise: int
    invalidated_confirmations: int = 0
    active_confirmation_valid: bool = False


# ---------------------------------------------------------------------------
# 4. Preview, Authorizations & Atomic Place Order
# ---------------------------------------------------------------------------
class PreviewOrderRequest(StrictCommerceModel):
    address_id: UUID | None = None
    per_order_budget_inr: int | None = Field(default=None, gt=0, le=100_000)


class PreviewAddressView(BaseModel):
    id: UUID
    label: str
    address_line: str
    city: str
    lat: float
    lng: float


class PreviewPolicyChecks(BaseModel):
    restaurant_open: bool
    diet_ok: bool
    allergen_ok: bool
    budget_ok: bool


class PreviewOrderResponse(BaseModel):
    confirmation_id: str
    expires_at: datetime
    ttl_seconds: int
    cart_version: int
    cart_hash: str
    policy_hash: str
    restaurant: CartRestaurantView
    delivery_address: PreviewAddressView
    items: list[CartItemView]
    subtotal_paise: int
    total_paise: int
    total_inr: float
    eta_minutes: int
    effective_budget_paise: int | None
    requires_budget_override: bool
    budget_override_authorized: bool
    requires_big_order_ack: bool
    big_order_acked: bool
    big_order_threshold_paise: int
    policy_checks: PreviewPolicyChecks
    additional_requirements: list[str]
    simulated_pricing_note: str = "Final total equals exact sum of authoritative dish prices."


class AuthorizeBudgetOverrideRequest(StrictCommerceModel):
    confirmation_id: str = Field(..., min_length=16, max_length=96)
    max_authorized_paise: int = Field(..., gt=0, le=100_000_000)
    explicit_acknowledgement: Literal[True]


class AuthorizeBudgetOverrideResponse(BaseModel):
    confirmation_id: str
    budget_override_authorized_at: datetime
    authorized_amount_paise: int
    saved_profile_budget_unchanged: bool = True


class AcknowledgeHighValueRequest(StrictCommerceModel):
    confirmation_id: str = Field(..., min_length=16, max_length=96)
    explicit_acknowledgement: Literal[True]


class AcknowledgeHighValueResponse(BaseModel):
    confirmation_id: str
    big_order_acked_at: datetime
    big_order_ack_token: str
    total_paise: int


class PlaceOrderRequest(StrictCommerceModel):
    confirmation_id: str = Field(..., min_length=16, max_length=96)
    big_order_ack_token: str | None = Field(default=None, min_length=16, max_length=128)


# ---------------------------------------------------------------------------
# 5. Orders, Lifecycle & Cancellation
# ---------------------------------------------------------------------------
class OrderItemView(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price_paise: int
    unit_price_inr: float
    line_total_paise: int
    line_total_inr: float


class OrderEventView(BaseModel):
    id: int
    status: OrderStatus
    message: str
    actor: str
    created_at: datetime


class OrderResponse(BaseModel):
    order_id: UUID
    order_number: str
    status: OrderStatus
    restaurant_id: str
    restaurant_name: str
    subtotal_paise: int
    total_paise: int
    total_inr: float
    eta_minutes: int
    big_order_ack: bool
    budget_override_used: bool
    delivery_address: dict
    items: list[OrderItemView]
    cancellable: bool
    cancel_reason: str | None
    placed_at: datetime
    accepted_at: datetime | None
    preparing_at: datetime | None
    out_for_delivery_at: datetime | None
    delivered_at: datetime | None
    cancelled_at: datetime | None
    tracking_sse_url: str
    tracking_simulated: bool = True
    events: list[OrderEventView] = Field(default_factory=list)


class CancelOrderRequest(StrictCommerceModel):
    reason: str | None = Field(default=None, max_length=200)

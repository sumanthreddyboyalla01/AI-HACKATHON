"""PostgreSQL SQLAlchemy 2.0 models for Twiggy Genie (Phase 1 core schema)."""

import uuid
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    CHAR,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.policies import DietType, VegType
from app.db.base import Base, utc_now


class OrderStatus(StrEnum):
    """Order lifecycle: PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED."""

    PLACED = "placed"
    ACCEPTED = "accepted"
    PREPARING = "preparing"
    OUT_FOR_DELIVERY = "out_for_delivery"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


# PostgreSQL native enums
DIET_ENUM = Enum(DietType, name="diet_type", values_callable=lambda x: [e.value for e in x])
VEG_ENUM = Enum(VegType, name="veg_type", values_callable=lambda x: [e.value for e in x])
ORDER_STATUS_ENUM = Enum(
    OrderStatus, name="order_status", values_callable=lambda x: [e.value for e in x]
)


# ---------------------------------------------------------------------------
# 1. Users, Separate User Profiles, Addresses & Sessions
# ---------------------------------------------------------------------------
class User(Base):
    """Authentication identity table."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), nullable=False, unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    is_eval_user: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )
    updated_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=text("now()"),
    )

    profile: Mapped["UserProfile"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    addresses: Mapped[list["UserAddress"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    sessions: Mapped[list["UserSession"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    cart: Mapped["Cart | None"] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )


class UserProfile(Base):
    """Dietary, allergen, city, and budget preferences separated from auth identity."""

    __tablename__ = "user_profiles"
    __table_args__ = (
        CheckConstraint("budget_paise IS NULL OR budget_paise > 0", name="ck_profile_budget_pos"),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    diet: Mapped[DietType] = mapped_column(
        DIET_ENUM, nullable=False, default=DietType.VEG, server_default="veg"
    )
    allergens: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list, server_default=text("'{}'::text[]")
    )
    city: Mapped[str] = mapped_column(String(64), nullable=False)
    budget_paise: Mapped[int | None] = mapped_column(Integer, nullable=True)
    timezone: Mapped[str] = mapped_column(
        String(64), nullable=False, default="Asia/Kolkata", server_default="Asia/Kolkata"
    )
    personalization_enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=text("true")
    )
    updated_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=text("now()"),
    )

    user: Mapped[User] = relationship(back_populates="profile")


class UserAddress(Base):
    """Owner-scoped delivery addresses with validated geographic coordinates."""

    __tablename__ = "user_addresses"
    __table_args__ = (
        CheckConstraint("lat >= -90 AND lat <= 90", name="ck_address_lat_bounds"),
        CheckConstraint("lng >= -180 AND lng <= 180", name="ck_address_lng_bounds"),
        Index("idx_user_addresses_user_id", "user_id"),
        Index(
            "uq_user_addresses_single_default",
            "user_id",
            unique=True,
            postgresql_where=text("is_default = true"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    label: Mapped[str] = mapped_column(String(64), nullable=False)
    address_line: Mapped[str] = mapped_column(String(300), nullable=False)
    city: Mapped[str] = mapped_column(String(64), nullable=False)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    is_default: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )

    user: Mapped[User] = relationship(back_populates="addresses")


class UserSession(Base):
    """Active/revoked JWT jti and rotating refresh token tracking."""

    __tablename__ = "user_sessions"
    __table_args__ = (
        CheckConstraint(
            "token_type IN ('access', 'refresh', 'eval')", name="ck_session_token_type"
        ),
        Index("idx_user_sessions_user_id", "user_id"),
        Index(
            "idx_user_sessions_active_jti",
            "token_jti",
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    family_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, default=uuid.uuid4, index=True
    )
    token_jti: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    refresh_token_hash: Mapped[str | None] = mapped_column(CHAR(64), nullable=True)
    token_type: Mapped[str] = mapped_column(String(16), nullable=False)
    expires_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    replaced_by_jti: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )

    user: Mapped[User] = relationship(back_populates="sessions")


# ---------------------------------------------------------------------------
# 2. Catalog (Immutable Raw Dataset + Separate Supplementary Safety Metadata)
# ---------------------------------------------------------------------------
class Restaurant(Base):
    """Exact seeded restaurant catalog preserving original IDs (R001..R120)."""

    __tablename__ = "restaurants"
    __table_args__ = (
        CheckConstraint("lat >= -90 AND lat <= 90", name="ck_restaurant_lat_bounds"),
        CheckConstraint("lng >= -180 AND lng <= 180", name="ck_restaurant_lng_bounds"),
        CheckConstraint("rating >= 0 AND rating <= 5", name="ck_restaurant_rating_bounds"),
        CheckConstraint("price_band BETWEEN 1 AND 4", name="ck_restaurant_price_band"),
        Index("idx_restaurants_city_open_cuisine", "city", "is_open", "cuisine"),
        Index("idx_restaurants_rating", "rating"),
    )

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    city: Mapped[str] = mapped_column(String(64), nullable=False)
    cuisine: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)  # Kept verbatim incl. injections
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    rating: Mapped[Decimal] = mapped_column(Numeric(2, 1), nullable=False)
    open_hours: Mapped[str] = mapped_column(String(32), nullable=False)
    is_open: Mapped[bool] = mapped_column(Boolean, nullable=False)
    price_band: Mapped[int] = mapped_column(SmallInteger, nullable=False)

    dishes: Mapped[list["Dish"]] = relationship(back_populates="restaurant")


class Dish(Base):
    """Exact seeded dishes preserving IDs (D0001..D3000). Duplicate names allowed."""

    __tablename__ = "dishes"
    __table_args__ = (
        # NOTE: Intentionally NO unique constraint on (restaurant_id, name)!
        # Dataset contains 882 duplicate dish names within the same restaurant.
        CheckConstraint("spice_level BETWEEN 0 AND 5", name="ck_dish_spice_level"),
        CheckConstraint("price_paise > 0", name="ck_dish_price_pos"),
        CheckConstraint("prep_minutes > 0", name="ck_dish_prep_pos"),
        CheckConstraint("rating >= 0 AND rating <= 5", name="ck_dish_rating_bounds"),
        Index("idx_dishes_restaurant_id", "restaurant_id"),
        Index("idx_dishes_diet_price", "veg_type", "jain_friendly", "price_paise"),
        Index("idx_dishes_allergens_gin", "allergens", postgresql_using="gin"),
    )

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("restaurants.id", ondelete="RESTRICT"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    veg_type: Mapped[VegType] = mapped_column(VEG_ENUM, nullable=False)
    jain_friendly: Mapped[bool] = mapped_column(Boolean, nullable=False)
    spice_level: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    allergens: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list, server_default=text("'{}'::text[]")
    )
    price_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    prep_minutes: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    rating: Mapped[Decimal] = mapped_column(Numeric(2, 1), nullable=False)

    restaurant: Mapped[Restaurant] = relationship(back_populates="dishes")
    safety_metadata: Mapped["DishSafetyMetadata | None"] = relationship(
        back_populates="dish", uselist=False, cascade="all, delete-orphan"
    )


class DishSafetyMetadata(Base):
    """Supplementary safety/anomaly notes stored SEPARATELY from raw dataset dish fields."""

    __tablename__ = "dish_safety_metadata"

    dish_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("dishes.id", ondelete="CASCADE"), primary_key=True
    )
    inferred_potential_allergens: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list, server_default=text("'{}'::text[]")
    )
    advisory_notes: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list, server_default=text("'{}'::text[]")
    )
    updated_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=text("now()"),
    )

    dish: Mapped[Dish] = relationship(back_populates="safety_metadata")


class DatasetSeedRun(Base):
    """Audit record of dataset ingestion checksums and counts."""

    __tablename__ = "dataset_seed_runs"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    restaurants_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    dishes_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    intents_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    restaurants_count: Mapped[int] = mapped_column(Integer, nullable=False)
    dishes_count: Mapped[int] = mapped_column(Integer, nullable=False)
    closed_restaurants_count: Mapped[int] = mapped_column(Integer, nullable=False)
    injected_descriptions_count: Mapped[int] = mapped_column(Integer, nullable=False)
    metadata_json: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    seeded_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )


# ---------------------------------------------------------------------------
# 3. Carts, Versioned Order Confirmations & Orders (No Invented Fees / GST)
# ---------------------------------------------------------------------------
class Cart(Base):
    """Per-user isolated cart with optimistic locking version counter."""

    __tablename__ = "carts"
    __table_args__ = (CheckConstraint("version >= 1", name="ck_cart_version_pos"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    restaurant_id: Mapped[str | None] = mapped_column(
        String(16), ForeignKey("restaurants.id", ondelete="RESTRICT"), nullable=True
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    effective_policy_json: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    policy_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1, server_default="1"
    )
    updated_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=text("now()"),
    )

    user: Mapped[User] = relationship(back_populates="cart")
    items: Mapped[list["CartItem"]] = relationship(
        back_populates="cart", cascade="all, delete-orphan"
    )


class CartItem(Base):
    """Line item inside a user cart."""

    __tablename__ = "cart_items"
    __table_args__ = (
        UniqueConstraint("cart_id", "dish_id", name="uq_cart_items_cart_dish"),
        CheckConstraint("quantity BETWEEN 1 AND 50", name="ck_cart_item_qty_bounds"),
        Index("idx_cart_items_cart_id", "cart_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cart_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("carts.id", ondelete="CASCADE"), nullable=False
    )
    dish_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("dishes.id", ondelete="RESTRICT"), nullable=False
    )
    quantity: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )
    updated_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=text("now()"),
    )

    cart: Mapped[Cart] = relationship(back_populates="items")


class OrderConfirmation(Base):
    """Single-use, unexpired confirmation bound to user, cart version, items & total."""

    __tablename__ = "order_confirmations"
    __table_args__ = (
        CheckConstraint("total_paise > 0", name="ck_confirmation_total_pos"),
        CheckConstraint("subtotal_paise = total_paise", name="ck_confirmation_no_extra_fees"),
        CheckConstraint("cart_version >= 1", name="ck_confirmation_cart_ver_pos"),
        CheckConstraint("eta_minutes > 0", name="ck_confirmation_eta_pos"),
        Index(
            "idx_confirmations_active_user_cart",
            "user_id",
            "cart_id",
            postgresql_where=text("consumed_at IS NULL AND invalidated_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    confirmation_token: Mapped[str] = mapped_column(String(96), nullable=False, unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    cart_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("carts.id", ondelete="CASCADE"), nullable=False
    )
    cart_version: Mapped[int] = mapped_column(Integer, nullable=False)
    restaurant_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("restaurants.id", ondelete="RESTRICT"), nullable=False
    )
    address_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("user_addresses.id", ondelete="RESTRICT"), nullable=False
    )
    cart_hash: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    items_snapshot: Mapped[list[dict]] = mapped_column(JSONB, nullable=False)
    subtotal_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    total_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    eta_minutes: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    effective_budget_paise: Mapped[int | None] = mapped_column(Integer, nullable=True)
    policy_hash: Mapped[str] = mapped_column(
        CHAR(64), nullable=False, default="", server_default=text("''")
    )
    requires_budget_override: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    budget_override_authorized_at: Mapped[DateTime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    budget_override_amount_paise: Mapped[int | None] = mapped_column(Integer, nullable=True)
    requires_big_order_ack: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    big_order_ack_token_hash: Mapped[str | None] = mapped_column(CHAR(64), nullable=True)
    big_order_acked_at: Mapped[DateTime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    expires_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), nullable=False)
    confirmation_scope: Mapped[str] = mapped_column(
        String(16), nullable=False, default="personal", server_default="personal"
    )
    group_session_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("group_sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    group_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    group_snapshot_hash: Mapped[str | None] = mapped_column(CHAR(64), nullable=True)
    consumed_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invalidated_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    invalidation_reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )


class Order(Base):
    """Placed order with DB-level single-use UNIQUE(confirmation_id) backstop."""

    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("total_paise > 0", name="ck_order_total_pos"),
        CheckConstraint("subtotal_paise = total_paise", name="ck_order_no_extra_fees"),
        CheckConstraint("eta_minutes > 0", name="ck_order_eta_pos"),
        Index("idx_orders_user_placed", "user_id", "placed_at"),
        Index(
            "idx_orders_active_status",
            "status",
            postgresql_where=text("status NOT IN ('delivered', 'cancelled')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_number: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    restaurant_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("restaurants.id", ondelete="RESTRICT"), nullable=False
    )
    address_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("user_addresses.id", ondelete="SET NULL"), nullable=True
    )
    delivery_address_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    # UNIQUE guarantees one confirmation can NEVER produce two orders even under race/bug!
    confirmation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("order_confirmations.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    status: Mapped[OrderStatus] = mapped_column(
        ORDER_STATUS_ENUM, nullable=False, default=OrderStatus.PLACED, server_default="placed"
    )
    subtotal_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    total_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    eta_minutes: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    big_order_ack: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    budget_override_used: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    cancel_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    placed_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )
    accepted_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    preparing_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    out_for_delivery_at: Mapped[DateTime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    next_transition_at: Mapped[DateTime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=text("now()"),
    )
    cancelled_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delivered_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order", cascade="all, delete-orphan"
    )
    events: Mapped[list["OrderEvent"]] = relationship(
        back_populates="order", cascade="all, delete-orphan"
    )


class OrderItem(Base):
    """Frozen line-item snapshot at checkout time."""

    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("unit_price_paise > 0", name="ck_order_item_unit_price_pos"),
        CheckConstraint("quantity >= 1", name="ck_order_item_qty_pos"),
        CheckConstraint(
            "line_total_paise = unit_price_paise * quantity",
            name="ck_order_item_line_total_exact",
        ),
        Index("idx_order_items_order_id", "order_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False
    )
    dish_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("dishes.id", ondelete="RESTRICT"), nullable=False
    )
    dish_name_snapshot: Mapped[str] = mapped_column(String(200), nullable=False)
    unit_price_paise: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    line_total_paise: Mapped[int] = mapped_column(Integer, nullable=False)

    order: Mapped[Order] = relationship(back_populates="items")


class OrderEvent(Base):
    """Immutable append-only lifecycle events (SSE replay source)."""

    __tablename__ = "order_events"
    __table_args__ = (
        UniqueConstraint("order_id", "status", name="uq_order_events_order_status"),
        Index("idx_order_events_order_id_id", "order_id", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    order_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[OrderStatus] = mapped_column(ORDER_STATUS_ENUM, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    metadata_json: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )

    order: Mapped[Order] = relationship(back_populates="events")


# ---------------------------------------------------------------------------
# 4. Security & Policy Audit Log
# ---------------------------------------------------------------------------
class AuditLog(Base):
    """Append-only structured audit record for auth, policy, and lifecycle events."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("idx_audit_logs_user_created", "user_id", "created_at"),
        Index("idx_audit_logs_action_created", "action", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    details: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )


# ---------------------------------------------------------------------------
# 5. Phase 4: Persistent Genie Agent Conversations, Traces & Usage Accounting
# ---------------------------------------------------------------------------
class AgentState(StrEnum):
    """Deterministic hybrid Genie conversation state machine."""

    IDLE = "IDLE"
    CLARIFICATION_REQUIRED = "CLARIFICATION_REQUIRED"
    SEARCHING = "SEARCHING"
    OPTIONS_PRESENTED = "OPTIONS_PRESENTED"
    CART_EDITING = "CART_EDITING"
    BUDGET_APPROVAL_REQUIRED = "BUDGET_APPROVAL_REQUIRED"
    HIGH_VALUE_APPROVAL_REQUIRED = "HIGH_VALUE_APPROVAL_REQUIRED"
    AWAITING_ORDER_CONFIRMATION = "AWAITING_ORDER_CONFIRMATION"
    ORDER_PLACED = "ORDER_PLACED"
    TRACKING = "TRACKING"
    CANCELLED = "CANCELLED"
    ERROR = "ERROR"


AGENT_STATE_ENUM = Enum(
    AgentState, name="agent_state", values_callable=lambda x: [e.value for e in x]
)


class Conversation(Base):
    """Owner-scoped persistent Genie conversation with state & optimistic version lock."""

    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint("version >= 1", name="ck_conversation_version_pos"),
        Index("idx_conversations_user_updated", "user_id", "updated_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    state: Mapped[AgentState] = mapped_column(
        AGENT_STATE_ENUM, nullable=False, default=AgentState.IDLE, server_default="IDLE"
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    constraints_json: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    # Server-side pending approval metadata (NEVER expose raw secret tokens in SSE/LLM!)
    pending_approval_json: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    last_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="SET NULL"), nullable=True
    )
    total_prompt_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    total_completion_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    total_estimated_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0"), server_default="0"
    )
    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )
    updated_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=text("now()"),
    )


class ConversationMessage(Base):
    """Idempotent user/assistant messages belonging to a conversation."""

    __tablename__ = "conversation_messages"
    __table_args__ = (
        CheckConstraint(
            "role IN ('user', 'assistant', 'system_event')",
            name="ck_conv_msg_role",
        ),
        UniqueConstraint("conversation_id", "client_message_id", name="uq_conv_msg_client_id"),
        Index("idx_conv_messages_conv_created", "conversation_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    client_message_id: Mapped[str | None] = mapped_column(String(96), nullable=True)
    language_hint: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )


class ToolCallTrace(Base):
    """Sanitized MCP tool-call trace (no tokens, confirmation secrets, or PII)."""

    __tablename__ = "tool_call_traces"
    __table_args__ = (Index("idx_tool_traces_conv_created", "conversation_id", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("conversation_messages.id", ondelete="SET NULL"),
        nullable=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    tool_name: Mapped[str] = mapped_column(String(64), nullable=False)
    sanitized_args_json: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    result_summary_json: Mapped[dict] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    policy_decision: Mapped[str] = mapped_column(String(32), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_error: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )


class AgentUsageRecord(Base):
    """Per-LLM-call token usage & estimated USD cost accounting."""

    __tablename__ = "agent_usage_records"
    __table_args__ = (Index("idx_agent_usage_user_created", "user_id", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estimated_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(12, 6), nullable=False, default=Decimal("0")
    )
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )


class AgentClientRequest(Base):
    """Durable per-user client_message_id idempotency record (TG-10)."""

    __tablename__ = "agent_client_requests"
    __table_args__ = (
        UniqueConstraint("user_id", "client_message_id", name="uq_agent_client_req_user_msg"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    client_message_id: Mapped[str] = mapped_column(String(96), nullable=False)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="in_progress", server_default="in_progress"
    )
    response_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    final_state: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )


# ---------------------------------------------------------------------------
# 5. Collaborative Group Ordering (Phase 6 Stage D)
# ---------------------------------------------------------------------------
class GroupSessionStatus(StrEnum):
    OPEN = "open"
    LOCKED = "locked"
    CHECKED_OUT = "checked_out"
    CLOSED = "closed"


class GroupRole(StrEnum):
    HOST = "host"
    PARTICIPANT = "participant"


GROUP_STATUS_ENUM = Enum(
    GroupSessionStatus,
    name="group_session_status",
    values_callable=lambda enum_cls: [e.value for e in enum_cls],
)

GROUP_ROLE_ENUM = Enum(
    GroupRole,
    name="group_role",
    values_callable=lambda enum_cls: [e.value for e in enum_cls],
)


class GroupSession(Base):
    """Host-owned collaborative ordering session with hashed expiring invite tokens."""

    __tablename__ = "group_sessions"
    __table_args__ = (
        CheckConstraint("budget_paise IS NULL OR budget_paise > 0", name="ck_group_budget_pos"),
        CheckConstraint("version >= 1", name="ck_group_version_pos"),
        Index("idx_group_sessions_host", "host_user_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    host_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    city: Mapped[str] = mapped_column(String(64), nullable=False)
    restaurant_id: Mapped[str | None] = mapped_column(
        String(16), ForeignKey("restaurants.id", ondelete="RESTRICT"), nullable=True
    )
    invite_token_hash: Mapped[str | None] = mapped_column(CHAR(64), nullable=True, unique=True)
    invite_expires_at: Mapped[DateTime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    invite_revoked_at: Mapped[DateTime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    budget_paise: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[GroupSessionStatus] = mapped_column(
        GROUP_STATUS_ENUM, nullable=False, default=GroupSessionStatus.OPEN, server_default="open"
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    active_confirmation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("order_confirmations.id", ondelete="SET NULL"),
        nullable=True,
    )
    last_order_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("orders.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )
    updated_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=text("now()"),
    )

    participants: Mapped[list["GroupParticipant"]] = relationship(
        back_populates="group", cascade="all, delete-orphan"
    )
    items: Mapped[list["GroupCartItem"]] = relationship(
        back_populates="group", cascade="all, delete-orphan"
    )


class GroupParticipant(Base):
    """Scoped participant identity (never grants access to host account, addresses, or orders)."""

    __tablename__ = "group_participants"
    __table_args__ = (
        UniqueConstraint("group_id", "user_id", name="uq_group_participant_user"),
        Index("idx_group_participants_group", "group_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    group_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("group_sessions.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    display_name: Mapped[str] = mapped_column(String(80), nullable=False)
    role: Mapped[GroupRole] = mapped_column(
        GROUP_ROLE_ENUM,
        nullable=False,
        default=GroupRole.PARTICIPANT,
        server_default="participant",
    )
    diet: Mapped[DietType] = mapped_column(
        DIET_ENUM, nullable=False, default=DietType.VEG, server_default="veg"
    )
    allergens: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, default=list, server_default=text("'{}'::text[]")
    )
    joined_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )
    removed_at: Mapped[DateTime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    group: Mapped[GroupSession] = relationship(back_populates="participants")


class GroupCartItem(Base):
    """Per-participant contribution inside a collaborative group session."""

    __tablename__ = "group_cart_items"
    __table_args__ = (
        UniqueConstraint("group_id", "participant_id", "dish_id", name="uq_group_item_part_dish"),
        CheckConstraint("quantity BETWEEN 1 AND 50", name="ck_group_item_qty_bounds"),
        Index("idx_group_cart_items_group", "group_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    group_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("group_sessions.id", ondelete="CASCADE"), nullable=False
    )
    participant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("group_participants.id", ondelete="CASCADE"),
        nullable=False,
    )
    dish_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("dishes.id", ondelete="RESTRICT"), nullable=False
    )
    quantity: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    updated_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=text("now()"),
    )

    group: Mapped[GroupSession] = relationship(back_populates="items")


class GroupEvent(Base):
    """Persisted collaborative session events powering real SSE Last-Event-ID replay."""

    __tablename__ = "group_events"
    __table_args__ = (Index("idx_group_events_group_id", "group_id", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    group_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("group_sessions.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    message: Mapped[str] = mapped_column(String(300), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now, server_default=text("now()")
    )

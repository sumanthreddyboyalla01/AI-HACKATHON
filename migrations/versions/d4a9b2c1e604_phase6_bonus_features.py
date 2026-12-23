"""Phase 6 bonus features: timezone/personalization + collaborative group ordering tables.

Revision ID: d4a9b2c1e604
Revises: c3f8a1e2b403
Create Date: 2026-12-21 19:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "d4a9b2c1e604"
down_revision: str | None = "c3f8a1e2b403"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "user_profiles",
        sa.Column(
            "timezone",
            sa.String(length=64),
            nullable=False,
            server_default="Asia/Kolkata",
        ),
    )
    op.add_column(
        "user_profiles",
        sa.Column(
            "personalization_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )

    group_status = postgresql.ENUM(
        "open",
        "locked",
        "checked_out",
        "closed",
        name="group_session_status",
        create_type=False,
    )
    group_status.create(op.get_bind(), checkfirst=True)

    group_role = postgresql.ENUM(
        "host", "participant", name="group_role", create_type=False
    )
    group_role.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "group_sessions",
        sa.Column(
            "id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False
        ),
        sa.Column(
            "host_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("city", sa.String(length=64), nullable=False),
        sa.Column(
            "restaurant_id",
            sa.String(length=16),
            sa.ForeignKey("restaurants.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("invite_token_hash", sa.CHAR(length=64), nullable=True, unique=True),
        sa.Column("invite_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("invite_revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("budget_paise", sa.Integer(), nullable=True),
        sa.Column("status", group_status, nullable=False, server_default="open"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "active_confirmation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("order_confirmations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "last_order_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("orders.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "budget_paise IS NULL OR budget_paise > 0", name="ck_group_budget_pos"
        ),
        sa.CheckConstraint("version >= 1", name="ck_group_version_pos"),
    )
    op.create_index(
        "idx_group_sessions_host", "group_sessions", ["host_user_id", "created_at"]
    )

    diet_enum = postgresql.ENUM(
        "veg", "jain", "eggetarian", "nonveg", name="diet_type", create_type=False
    )
    op.create_table(
        "group_participants",
        sa.Column(
            "id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False
        ),
        sa.Column(
            "group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("group_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("display_name", sa.String(length=80), nullable=False),
        sa.Column("role", group_role, nullable=False, server_default="participant"),
        sa.Column("diet", diet_enum, nullable=False, server_default="veg"),
        sa.Column(
            "allergens",
            postgresql.ARRAY(sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::text[]"),
        ),
        sa.Column(
            "joined_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("group_id", "user_id", name="uq_group_participant_user"),
    )
    op.create_index("idx_group_participants_group", "group_participants", ["group_id"])

    op.create_table(
        "group_cart_items",
        sa.Column(
            "id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False
        ),
        sa.Column(
            "group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("group_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "participant_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("group_participants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "dish_id",
            sa.String(length=16),
            sa.ForeignKey("dishes.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("quantity", sa.SmallInteger(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "group_id", "participant_id", "dish_id", name="uq_group_item_part_dish"
        ),
        sa.CheckConstraint(
            "quantity BETWEEN 1 AND 50", name="ck_group_item_qty_bounds"
        ),
    )
    op.create_index("idx_group_cart_items_group", "group_cart_items", ["group_id"])

    op.create_table(
        "group_events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("group_sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("event_type", sa.String(length=48), nullable=False),
        sa.Column("message", sa.String(length=300), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index("idx_group_events_group_id", "group_events", ["group_id", "id"])


def downgrade() -> None:
    op.drop_index("idx_group_events_group_id", table_name="group_events")
    op.drop_table("group_events")
    op.drop_index("idx_group_cart_items_group", table_name="group_cart_items")
    op.drop_table("group_cart_items")
    op.drop_index("idx_group_participants_group", table_name="group_participants")
    op.drop_table("group_participants")
    op.drop_index("idx_group_sessions_host", table_name="group_sessions")
    op.drop_table("group_sessions")
    op.execute("DROP TYPE IF EXISTS group_role")
    op.execute("DROP TYPE IF EXISTS group_session_status")
    op.drop_column("user_profiles", "personalization_enabled")
    op.drop_column("user_profiles", "timezone")

"""Phase 2 commerce enhancements: ACCEPTED enum, server-bound authz cols, simulator schedule.

Revision ID: b2e4c7f19a02
Revises: ab3b99190f9d
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b2e4c7f19a02"
down_revision: str | None = "ab3b99190f9d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Rename enum value cleanly: confirmed -> accepted
    op.execute("ALTER TYPE order_status RENAME VALUE 'confirmed' TO 'accepted'")

    # Server-validated budget override & high-value ack bindings on order_confirmations
    op.add_column(
        "order_confirmations",
        sa.Column("effective_budget_paise", sa.Integer(), nullable=True),
    )
    op.add_column(
        "order_confirmations",
        sa.Column(
            "policy_hash",
            sa.CHAR(length=64),
            server_default=sa.text("''"),
            nullable=False,
        ),
    )
    op.add_column(
        "order_confirmations",
        sa.Column(
            "requires_budget_override",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column(
        "order_confirmations",
        sa.Column(
            "budget_override_authorized_at", sa.DateTime(timezone=True), nullable=True
        ),
    )
    op.add_column(
        "order_confirmations",
        sa.Column("budget_override_amount_paise", sa.Integer(), nullable=True),
    )
    op.add_column(
        "order_confirmations",
        sa.Column("big_order_ack_token_hash", sa.CHAR(length=64), nullable=True),
    )
    op.create_check_constraint(
        "ck_confirmation_eff_budget_pos",
        "order_confirmations",
        "effective_budget_paise IS NULL OR effective_budget_paise > 0",
    )
    op.create_check_constraint(
        "ck_confirmation_override_amt_pos",
        "order_confirmations",
        "budget_override_amount_paise IS NULL OR budget_override_amount_paise > 0",
    )

    # Persistent lifecycle timestamps & restart-safe simulator schedule on orders
    op.add_column(
        "orders",
        sa.Column(
            "budget_override_used",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
    )
    op.add_column(
        "orders",
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "orders",
        sa.Column("preparing_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "orders",
        sa.Column("out_for_delivery_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "orders",
        sa.Column("next_transition_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "idx_orders_next_transition",
        "orders",
        ["next_transition_at"],
        postgresql_where=sa.text(
            "status NOT IN ('delivered', 'cancelled') AND next_transition_at IS NOT NULL"
        ),
    )

    # Prevent duplicate transition events even under concurrent workers
    op.create_unique_constraint(
        "uq_order_events_order_status",
        "order_events",
        ["order_id", "status"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_order_events_order_status", "order_events", type_="unique")
    op.drop_index("idx_orders_next_transition", table_name="orders")
    op.drop_column("orders", "next_transition_at")
    op.drop_column("orders", "out_for_delivery_at")
    op.drop_column("orders", "preparing_at")
    op.drop_column("orders", "accepted_at")
    op.drop_column("orders", "budget_override_used")

    op.drop_constraint(
        "ck_confirmation_override_amt_pos", "order_confirmations", type_="check"
    )
    op.drop_constraint(
        "ck_confirmation_eff_budget_pos", "order_confirmations", type_="check"
    )
    op.drop_column("order_confirmations", "big_order_ack_token_hash")
    op.drop_column("order_confirmations", "budget_override_amount_paise")
    op.drop_column("order_confirmations", "budget_override_authorized_at")
    op.drop_column("order_confirmations", "requires_budget_override")
    op.drop_column("order_confirmations", "policy_hash")
    op.drop_column("order_confirmations", "effective_budget_paise")

    op.execute("ALTER TYPE order_status RENAME VALUE 'accepted' TO 'confirmed'")

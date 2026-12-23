"""Phase 8A audit remediation: effective cart policy, confirmation scope & idempotency.

Revision ID: e5b1c3d7f905
Revises: d4a9b2c1e604
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "e5b1c3d7f905"
down_revision: str | None = "d4a9b2c1e604"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "carts",
        sa.Column(
            "effective_policy_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column(
        "carts",
        sa.Column("policy_version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.create_check_constraint("ck_cart_policy_ver_pos", "carts", "policy_version >= 1")

    op.add_column(
        "order_confirmations",
        sa.Column(
            "confirmation_scope",
            sa.String(length=16),
            nullable=False,
            server_default="personal",
        ),
    )
    op.add_column(
        "order_confirmations",
        sa.Column(
            "group_session_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("group_sessions.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "order_confirmations",
        sa.Column("group_version", sa.Integer(), nullable=True),
    )
    op.add_column(
        "order_confirmations",
        sa.Column("group_snapshot_hash", sa.CHAR(length=64), nullable=True),
    )
    op.create_check_constraint(
        "ck_confirmation_scope",
        "order_confirmations",
        "confirmation_scope IN ('personal', 'group')",
    )

    op.create_table(
        "agent_client_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("client_message_id", sa.String(length=96), nullable=False),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "status", sa.String(length=24), nullable=False, server_default="in_progress"
        ),
        sa.Column("response_text", sa.Text(), nullable=True),
        sa.Column("final_state", sa.String(length=40), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "user_id", "client_message_id", name="uq_agent_client_req_user_msg"
        ),
    )


def downgrade() -> None:
    op.drop_table("agent_client_requests")
    op.drop_constraint("ck_confirmation_scope", "order_confirmations", type_="check")
    op.drop_column("order_confirmations", "group_snapshot_hash")
    op.drop_column("order_confirmations", "group_version")
    op.drop_column("order_confirmations", "group_session_id")
    op.drop_column("order_confirmations", "confirmation_scope")
    op.drop_constraint("ck_cart_policy_ver_pos", "carts", type_="check")
    op.drop_column("carts", "policy_version")
    op.drop_column("carts", "effective_policy_json")

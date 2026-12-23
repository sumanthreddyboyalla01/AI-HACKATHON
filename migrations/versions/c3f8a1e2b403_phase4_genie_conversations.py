"""Phase 4 Genie conversations, messages, tool traces & LLM usage tables.

Revision ID: c3f8a1e2b403
Revises: b2e4c7f19a02
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c3f8a1e2b403"
down_revision: str | None = "b2e4c7f19a02"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_agent_state = postgresql.ENUM(
    "IDLE",
    "CLARIFICATION_REQUIRED",
    "SEARCHING",
    "OPTIONS_PRESENTED",
    "CART_EDITING",
    "BUDGET_APPROVAL_REQUIRED",
    "HIGH_VALUE_APPROVAL_REQUIRED",
    "AWAITING_ORDER_CONFIRMATION",
    "ORDER_PLACED",
    "TRACKING",
    "CANCELLED",
    "ERROR",
    name="agent_state",
    create_type=False,
)


def upgrade() -> None:
    _agent_state.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "conversations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("title", sa.String(200), nullable=True),
        sa.Column("state", _agent_state, nullable=False, server_default="IDLE"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "constraints_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("pending_approval_json", postgresql.JSONB(), nullable=True),
        sa.Column(
            "last_order_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("orders.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "total_prompt_tokens", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "total_completion_tokens", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "total_estimated_cost_usd",
            sa.Numeric(12, 6),
            nullable=False,
            server_default="0",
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
        sa.CheckConstraint("version >= 1", name="ck_conversation_version_pos"),
    )
    op.create_index(
        "idx_conversations_user_updated", "conversations", ["user_id", "updated_at"]
    )

    op.create_table(
        "conversation_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("client_message_id", sa.String(96), nullable=True),
        sa.Column("language_hint", sa.String(16), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "role IN ('user', 'assistant', 'system_event')",
            name="ck_conv_msg_role",
        ),
        sa.UniqueConstraint(
            "conversation_id", "client_message_id", name="uq_conv_msg_client_id"
        ),
    )
    op.create_index(
        "idx_conv_messages_conv_created",
        "conversation_messages",
        ["conversation_id", "created_at"],
    )

    op.create_table(
        "tool_call_traces",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversation_messages.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("tool_name", sa.String(64), nullable=False),
        sa.Column(
            "sanitized_args_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "result_summary_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("policy_decision", sa.String(32), nullable=False),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column(
            "is_error", sa.Boolean(), nullable=False, server_default=sa.text("false")
        ),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index(
        "idx_tool_traces_conv_created",
        "tool_call_traces",
        ["conversation_id", "created_at"],
    )

    op.create_table(
        "agent_usage_records",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("model", sa.String(120), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "completion_tokens", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "estimated_cost_usd",
            sa.Numeric(12, 6),
            nullable=False,
            server_default="0",
        ),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_index(
        "idx_agent_usage_user_created", "agent_usage_records", ["user_id", "created_at"]
    )


def downgrade() -> None:
    op.drop_index("idx_agent_usage_user_created", table_name="agent_usage_records")
    op.drop_table("agent_usage_records")
    op.drop_index("idx_tool_traces_conv_created", table_name="tool_call_traces")
    op.drop_table("tool_call_traces")
    op.drop_index("idx_conv_messages_conv_created", table_name="conversation_messages")
    op.drop_table("conversation_messages")
    op.drop_index("idx_conversations_user_updated", table_name="conversations")
    op.drop_table("conversations")
    _agent_state.drop(op.get_bind(), checkfirst=True)
